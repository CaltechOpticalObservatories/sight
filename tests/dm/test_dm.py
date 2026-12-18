"""Tests for the dm daemon against a fake SDK and the Sight driver config."""
import json
import logging
import math
import pathlib
from collections.abc import Callable, Iterator
from types import ModuleType
from typing import Any

import bmc_dm
import numpy as np
import pytest
import yaml
from bmc_dm import LAST_COMMAND_FILE, DMConfig
from dm_keywords import KEYWORDS
from dm_shapes import PATTERNS, ROUTINES
from fake_bmc import SIGHT_CONFIG, FakeBmcDm, ltest_output, write_ltest
from keyword_client import Started, get, keywords, put, wait_for

INST = DMConfig.load(SIGHT_CONFIG)
SHIPPED_CONFIG = pathlib.Path(__file__).resolve().parents[2] / "config" / "sg" / "sg_dm.yaml"
STEP = 0.05


def _sdk() -> FakeBmcDm:
    """The one fake mirror the test opened."""
    assert len(FakeBmcDm.instances) == 1
    return FakeBmcDm.instances[0]


def _flat(name: str) -> np.ndarray:
    return INST.actuator_map.to_vector(INST.flats[name])


def _assert_ramped(sent: list[list[float]], start: np.ndarray, target: np.ndarray) -> None:
    """The commands step from start to target, no actuator moving more than STEP at once."""
    count = max(1, math.ceil(float(np.max(np.abs(target - start))) / STEP - 1e-9))
    assert len(sent) == count
    assert np.abs(np.diff([start, *sent], axis=0)).max() <= STEP + 1e-12
    np.testing.assert_allclose(sent[-1], target)


def test_connect_sends_nothing(started: Started) -> None:
    """Starting connects and reads only; the mirror reports zeroed."""
    _daemon, keyword = started
    assert get(keyword["isconnected"]) is True
    assert not _sdk().sent
    assert get(keyword["mirrorstate"]) == "zeroed"
    assert get(keyword["commandrange"]) == "0.0000,0.0000"
    assert get(keyword["lastcommand"]) == ""
    assert get(keyword["status"]).startswith("zeroed: 0.0000,0.0000")
    assert get(keyword["held"]) == "confirmed"
    assert "nothing to confirm" in put(keyword["held"], "saved")["error"]


def test_shipped_config_starts(make_daemon: Callable[[dict[str, Any]], Any],
                               tmp_path: pathlib.Path) -> None:
    """The config sight deploys finds the driver config in the checkout and the interim
    guard and ramp values."""
    config = yaml.safe_load(SHIPPED_CONFIG.read_text(encoding="utf-8"))
    daemon = make_daemon({**config, "state_dir": str(tmp_path / "state"),
                          "history_dir": str(tmp_path / "history")})
    daemon.on_start()
    keyword = keywords(daemon)
    assert get(keyword["configname"]) == "Sight DM" and get(keyword["isconnected"]) is True
    assert (get(keyword["maxneighborstep"]), get(keyword["rampstep"])) == (0.15, STEP)
    assert daemon.limits.dwell_s == 0.01
    daemon.on_stop()


def test_identity_and_limits(started: Started) -> None:
    """Identity and limits come from the driver config and the daemon's guard and ramp."""
    _daemon, keyword = started
    assert get(keyword["serialnumber"]) == "30CW009#052"
    assert get(keyword["configname"]) == "Sight DM"
    assert get(keyword["actuators"]) == 648
    assert get(keyword["vlim"]) == 248.0
    assert (get(keyword["minimum"]), get(keyword["maximum"])) == (0.0, 0.98)
    assert (get(keyword["maxneighborstep"]), get(keyword["rampstep"])) == (0.15, STEP)
    assert get(keyword["flats"]).split(";") == sorted(INST.flats)
    assert get(keyword["defaultflat"]) == "inst"


def test_every_keyword_says_what_it_takes(started: Started, tmp_path: pathlib.Path) -> None:
    """libby describe shows a description for every keyword and every dict field, naming
    the driver's patterns and routines and the folder the service can read shape files from."""
    _daemon, keyword = started
    described = {name: item.describe() for name, item in keyword.items()}
    assert all(entry.get("description") for entry in described.values())
    assert all(field.get("description") for entry in described.values()
               for field in entry.get("fields", {}).values())
    assert described["pattern"]["fields"]["name"]["description"] == ", ".join(PATTERNS)
    assert described["routine"]["fields"]["name"]["description"] == ", ".join(ROUTINES)
    assert str(tmp_path / "state" / "files") in described["shape"]["description"]
    # lasterror and uptime are libby's own
    assert set(described) - {"lasterror", "uptime"} == set(KEYWORDS)


def test_flatten_ramps_to_the_default_flat(started: Started, tmp_path: pathlib.Path) -> None:
    """flatten ramps from zero to inst; reports and history follow."""
    _daemon, keyword = started
    assert put(keyword["flatten"], True)["ok"]
    inst = _flat("inst")
    _assert_ramped(_sdk().sent, np.zeros(648), inst)
    assert get(keyword["mirrorstate"]) == "holding"
    assert get(keyword["flat"]) == "inst"
    assert get(keyword["lastcommand"]) == "flat inst"
    assert get(keyword["lastcommandtime"])
    assert get(keyword["volts"]) == ",".join(f"{v * 248:.4f}" for v in (inst.min(), inst.max()))
    (history,) = (tmp_path / "history").glob("commands_*.jsonl")
    (entry,) = [json.loads(line) for line in history.read_text(encoding="utf-8").splitlines()]
    assert entry["description"] == "flat inst" and entry["clipped"] == 0
    np.testing.assert_allclose(entry["values"], inst)
    np.testing.assert_allclose(np.load(tmp_path / "state" / LAST_COMMAND_FILE), inst)


def test_flat_by_name_ramps_from_the_current_shape(started: Started) -> None:
    """Changing flats ramps from the one held, and a zero ramps back down."""
    _daemon, keyword = started
    assert put(keyword["flat"], "inst")["ok"]
    before = len(_sdk().sent)
    assert put(keyword["flat"], "mean250")["ok"]
    _assert_ramped(_sdk().sent[before:], _flat("inst"), _flat("mean250"))
    before = len(_sdk().sent)
    assert put(keyword["zero"], True)["ok"]
    _assert_ramped(_sdk().sent[before:], _flat("mean250"), np.zeros(648))
    assert get(keyword["flat"]) == ""


@pytest.mark.parametrize(("name", "error"), [
    ("bmc_basic", "exceeds maxneighborstep"),
    ("nonesuch", "no flat 'nonesuch'"),
])
def test_refused_flat_sends_nothing(started: Started, name: str, error: str,
                                    caplog: pytest.LogCaptureFixture) -> None:
    """BMC's factory flat bends too sharply for the guard, and unknown flats are refused;
    each refusal is logged with its reason."""
    _daemon, keyword = started
    with caplog.at_level(logging.WARNING):
        reply = put(keyword["flat"], name)
    assert not reply["ok"] and error in reply["error"]
    assert f"Refused flat {name!r}: " in caplog.text and error in caplog.text
    assert not _sdk().sent
    assert get(keyword["mirrorstate"]) == "zeroed"


@pytest.fixture(name="crashed")
def fixture_crashed(make_daemon: Callable[[dict[str, Any]], Any], dm_config: dict[str, Any],
                    tmp_path: pathlib.Path) -> Iterator[Started]:
    """A daemon started after a session that crashed holding inst; it is stopped afterwards."""
    (tmp_path / "state").mkdir()
    np.save(tmp_path / "state" / LAST_COMMAND_FILE, _flat("inst"))
    daemon = make_daemon(dm_config)
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.on_stop()


def test_after_a_crash_commands_wait_for_held(crashed: Started) -> None:
    """A clean stop saves zero, so a saved shape means a crash: the box holds it or was
    power-cycled to zero, so commands and readbacks wait until held says which."""
    _daemon, keyword = crashed
    assert get(keyword["mirrorstate"]) == "unconfirmed" and get(keyword["held"]) == "unconfirmed"
    for name, value in (("restore", True), ("zero", True), ("saveshape", {"name": "crash"})):
        reply = put(keyword[name], value)
        assert not reply["ok"] and "held saved" in reply["error"], (name, reply)
    assert not keyword["commandrange"].handle({})["ok"]
    assert not put(keyword["held"], "maybe")["ok"] and not _sdk().sent


@pytest.mark.parametrize(("held", "sent", "state"),
                         [("saved", 0, "holding"), ("zero", 1, "zeroed")])
def test_held_then_restore(crashed: Started, tmp_path: pathlib.Path, held: str, sent: int,
                           state: str) -> None:
    """held saved sends nothing, held zero sends one zero; restore then ramps to the shape."""
    _daemon, keyword = crashed
    assert put(keyword["held"], held)["ok"]
    np.testing.assert_allclose(_sdk().sent, [np.zeros(648)] * sent)
    assert get(keyword["mirrorstate"]) == state and get(keyword["held"]) == "confirmed"
    assert _history_descriptions(tmp_path) == [f"held {held}"]
    assert put(keyword["restore"], True)["ok"]
    _assert_ramped(_sdk().sent[sent:], _flat("inst") if held == "saved" else np.zeros(648),
                   _flat("inst"))
    assert "nothing to confirm" in put(keyword["held"], held)["error"]


def test_stop_before_held_closes_without_the_ramp(crashed: Started,
                                                 make_daemon: Callable[[dict[str, Any]], Any],
                                                 dm_config: dict[str, Any]) -> None:
    """A stop before held sends nothing and closes, and the next start asks again."""
    daemon, _keyword = crashed
    daemon.on_stop()
    assert not _sdk().sent and _sdk().close_count == 1
    again = make_daemon(dm_config)
    again.on_start()
    assert get(keywords(again)["mirrorstate"]) == "unconfirmed"
    again.on_stop()


def test_restore_after_a_clean_close(started: Started) -> None:
    """restore ramps to the shape held at the last disconnect; a zero before it is skipped."""
    _daemon, keyword = started
    reply = put(keyword["restore"], True)
    assert not reply["ok"] and "nothing to restore" in reply["error"]
    assert put(keyword["flatten"], True)["ok"]
    for zero_first in (False, True):
        if zero_first:
            assert put(keyword["zero"], True)["ok"]
        assert put(keyword["isconnected"], False)["ok"]
        assert put(keyword["isconnected"], True)["ok"]
        assert get(keyword["mirrorstate"]) == "zeroed"
        assert put(keyword["restore"], True)["ok"]
        _assert_ramped(FakeBmcDm.instances[-1].sent, np.zeros(648), _flat("inst"))
        assert get(keyword["lastcommand"]) == "restore"


def test_disconnect_ramps_to_zero_then_closes(started: Started) -> None:
    """isconnected false ramps down, closes once, and nothing reaches the SDK afterwards."""
    _daemon, keyword = started
    assert put(keyword["flatten"], True)["ok"]
    before = len(_sdk().sent)
    assert put(keyword["isconnected"], False)["ok"]
    _assert_ramped(_sdk().sent[before:], _flat("inst"), np.zeros(648))
    assert _sdk().close_count == 1
    assert get(keyword["mirrorstate"]) == "off"
    assert get(keyword["status"]) == "off: not connected"
    for name in ("flatten", "zero", "restore", "safe"):
        assert not put(keyword[name], True)["ok"], name
    assert _sdk().calls_after_close == 0
    assert put(keyword["isconnected"], True)["ok"]
    assert len(FakeBmcDm.instances) == 2 and get(keyword["mirrorstate"]) == "zeroed"


def test_stop_ramps_to_zero_and_closes(make_daemon: Callable[[dict[str, Any]], Any],
                                       dm_config: dict[str, Any]) -> None:
    """A service stop leaves the mirror at zero and closed."""
    daemon = make_daemon(dm_config)
    daemon.on_start()
    keyword = keywords(daemon)
    assert put(keyword["flatten"], True)["ok"]
    daemon.on_stop()
    assert _sdk().sent[-1] == [0.0] * 648 and _sdk().close_count == 1
    daemon.on_stop()
    assert _sdk().close_count == 1


def test_missing_card_starts_disconnected(started_without_card: Started,
                                          cards: pathlib.Path) -> None:
    """Without the card the daemon starts disconnected and connects once it appears."""
    _daemon, keyword = started_without_card
    assert get(keyword["isconnected"]) is False
    assert not keyword["commandrange"].handle({})["ok"]
    (cards / "bmc_mdrv0").touch()
    assert put(keyword["isconnected"], True)["ok"]
    assert get(keyword["mirrorstate"]) == "zeroed"
    assert not any(sdk.sent for sdk in FakeBmcDm.instances)


def test_unusable_state_folder_stops_the_start(make_daemon: Callable[[dict[str, Any]], Any],
                                               dm_config: dict[str, Any],
                                               tmp_path: pathlib.Path) -> None:
    """The last command must be kept, so a state folder that cannot be made stops the start."""
    (tmp_path / "file").touch()
    daemon = make_daemon({**dm_config, "state_dir": str(tmp_path / "file" / "bmc")})
    with pytest.raises(RuntimeError, match="StateDirectory"):
        daemon.on_start()


@pytest.mark.usefixtures("started")
def test_start_makes_the_shape_files_folder(tmp_path: pathlib.Path) -> None:
    """Operators copy shape files into state/files, so it exists before the first copy."""
    assert (tmp_path / "state" / "files").is_dir()


def test_unmoved_state_folder_stops_the_start(make_daemon: Callable[[dict[str, Any]], Any],
                                              dm_daemon: ModuleType,
                                              dm_config: dict[str, Any],
                                              tmp_path: pathlib.Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """A host still holding the old state folder is told to move it, not given an empty one."""
    state, legacy = tmp_path / "dm", tmp_path / "bmc"
    legacy.mkdir()
    monkeypatch.setattr(dm_daemon, "STATE_DIR", state)
    monkeypatch.setattr(dm_daemon, "LEGACY_STATE_DIR", legacy)
    daemon = make_daemon({**dm_config, "state_dir": str(state)})
    with pytest.raises(RuntimeError, match="move it"):
        daemon.on_start()
    assert not state.exists()


def test_driver_logs_only_into_the_daemon_log(make_daemon: Callable[[dict[str, Any]], Any],
                                              dm_config: dict[str, Any],
                                              tmp_path: pathlib.Path,
                                              monkeypatch: pytest.MonkeyPatch) -> None:
    """The driver writes no log file of its own in the working folder."""
    working = tmp_path / "working"
    working.mkdir()
    monkeypatch.chdir(working)
    daemon = make_daemon(dm_config)
    daemon.on_start()
    daemon.on_stop()
    assert not list(working.iterdir())


def test_humidity_interlock_placeholder(started: Started) -> None:
    """With no sensor, humidity cannot be read and the interlock says it is not enforced."""
    _daemon, keyword = started
    reply = keyword["humidity"].handle({})
    assert not reply["ok"] and "no humidity sensor" in reply["error"]
    assert get(keyword["humidityinterlock"]) == "not enforced: no sensor"


GRID = {"name": "grid", "amplitude": 0.1, "parameters": {"row": 0, "column": 0, "spacing": 4}}


def test_command_values_and_surface(started: Started, tmp_path: pathlib.Path) -> None:
    """command takes 648 values or a surface, reads the values back, and keeps its note."""
    _daemon, keyword = started
    half = 0.5 * _flat("inst")
    assert put(keyword["command"], {"values": half.tolist(), "note": "half flat"})["ok"]
    _assert_ramped(_sdk().sent, np.zeros(648), half)
    np.testing.assert_allclose(get(keyword["command"])["values"], half)
    before = len(_sdk().sent)
    piston = np.where(INST.actuator_map.mask, 0.2, 0.0)
    assert put(keyword["command"], {"values": piston.tolist()})["ok"]
    _assert_ramped(_sdk().sent[before:], half, np.full(648, 0.2))
    (history,) = (tmp_path / "history").glob("commands_*.jsonl")
    notes = [json.loads(line)["note"] for line in history.read_text(encoding="utf-8").splitlines()]
    assert notes == ["half flat", ""]


@pytest.mark.parametrize(("value", "error"), [
    ({}, "values"),
    ({"values": [0.0] * 647}, "values must be 648 or (28, 28), got shape (647,)"),
    ({"values": "flat"}, "values must be numbers"),
    ({"values": [0.0] * 648, "extra": 1}, "extra"),
])
def test_command_refusals(started: Started, value: dict[str, Any], error: str) -> None:
    """Missing, wrongly sized or non-numeric values and unknown fields send nothing."""
    _daemon, keyword = started
    reply = put(keyword["command"], value)
    assert not reply["ok"] and error in reply["error"], reply
    assert not _sdk().sent


def test_actuator_moves_one_and_keeps_the_rest(started: Started) -> None:
    """actuator changes one value of the shape held; a sharp one is refused by the guard."""
    _daemon, keyword = started
    assert put(keyword["flatten"], True)["ok"]
    inst, before = _flat("inst"), len(_sdk().sent)
    assert put(keyword["actuator"], {"index": 309, "value": inst[309] + 0.05})["ok"]
    (sent,) = _sdk().sent[before:]
    assert np.flatnonzero(np.asarray(sent) != inst).tolist() == [309]
    assert get(keyword["lastcommand"]) == f"actuator 309 to {inst[309] + 0.05:.4f}"
    for value, error in (({"index": 648, "value": 0.1}, "actuator 648 is not 0 to 647"),
                         ({"index": 309, "value": 0.9}, "exceeds maxneighborstep")):
        reply = put(keyword["actuator"], value)
        assert not reply["ok"] and error in reply["error"], reply
    assert len(_sdk().sent) == before + 1


@pytest.fixture(name="piston_zernikes")
def fixture_piston_zernikes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make Noll index k a piston of 0.1 k, so Zernike sums are easy to check."""
    pistons = np.stack([np.where(INST.actuator_map.mask, 0.1 * (k + 1), 0.0) for k in range(4)])
    monkeypatch.setattr(bmc_dm, "zernike_basis", lambda _map, max_noll: pistons[:max_noll])


@pytest.mark.usefixtures("piston_zernikes")
@pytest.mark.parametrize(("name", "value", "bias", "added"), [
    ("poke", "309,0.05;310,0.05", "inst", lambda: np.isin(np.arange(648), [309, 310]) * 0.05),
    ("zernike", "2,0.5;4,0.25", "zero", lambda: np.full(648, 0.5 * 0.2 + 0.25 * 0.4)),
    ("pattern", GRID, "zero",
     lambda: INST.actuator_map.to_vector(0.1 * bmc_dm.grid(INST.actuator_map, 0, 0, 4))),
])
def test_bias_commands(started: Started, name: str, value: Any, bias: str,
                       added: Callable[[], np.ndarray]) -> None:
    """poke, zernike and pattern add to the bias, the default flat until another is chosen."""
    _daemon, keyword = started
    assert get(keyword["bias"]) == "inst"
    assert put(keyword["bias"], bias)["ok"]
    assert put(keyword[name], value)["ok"]
    np.testing.assert_allclose(_sdk().sent[-1], (_flat("inst") if bias == "inst" else 0.0)
                               + added())
    assert get(keyword["lastcommand"]).startswith(name)
    assert get(keyword["lastcommand"]).endswith(f" on {bias}")


@pytest.mark.parametrize(("name", "value", "error"), [
    ("bias", "nonesuch", "bias must be 'zero' or a flat"),
    ("poke", "309,0.5", "exceeds maxneighborstep"),
    ("pattern", {"name": "letter_f", "amplitude": 0.2}, "exceeds maxneighborstep"),
    ("pattern", {"name": "edge", "amplitude": 0.1, "parameters": [1]}, "must be a dict"),
])
def test_bias_command_refusals(started: Started, name: str, value: Any, error: str) -> None:
    """An unknown bias, a result too sharp for the guard and bad parameters send nothing."""
    _daemon, keyword = started
    reply = put(keyword[name], value)
    assert not reply["ok"] and error in reply["error"], reply
    assert not _sdk().sent


def test_saveshape_then_apply_it_by_name(started: Started, tmp_path: pathlib.Path) -> None:
    """A saved shape lands in the state folder with its sidecar and applies by name."""
    _daemon, keyword = started
    assert put(keyword["flatten"], True)["ok"]
    assert put(keyword["saveshape"], {"name": "inst_copy", "note": "test"})["ok"]
    saved = tmp_path / "state" / "shapes"
    np.testing.assert_allclose(np.load(saved / "inst_copy.npy"), INST.flats["inst"])
    sidecar = json.loads((saved / "inst_copy.json").read_text(encoding="utf-8"))
    assert sidecar["note"] == "test" and sidecar["last_command"] == "flat inst"
    assert sidecar["config"] == "Sight DM" and sidecar["soft_limits"] == [0.0, 0.98]
    assert {"time", "max_neighbor_step", "sight_commit", "driver_commit"} <= sidecar.keys()
    assert "inst_copy" in get(keyword["shapes"]).split(";")
    assert not put(keyword["saveshape"], {"name": "inst_copy"})["ok"]
    assert put(keyword["zero"], True)["ok"]
    before = len(_sdk().sent)
    assert put(keyword["shape"], "inst_copy")["ok"]
    _assert_ramped(_sdk().sent[before:], np.zeros(648), _flat("inst"))
    assert get(keyword["shape"]) == "inst_copy" and get(keyword["flat"]) == ""


def test_saveshape_keeps_the_command_note(started: Started, tmp_path: pathlib.Path) -> None:
    """A shape saved after a command with a note records that note."""
    _daemon, keyword = started
    assert put(keyword["command"], {"values": [0.1] * 648, "note": "piston"})["ok"]
    assert put(keyword["saveshape"], {"name": "piston"})["ok"]
    sidecar = json.loads((tmp_path / "state" / "shapes" / "piston.json").read_text(
        encoding="utf-8"))
    assert sidecar["last_command"] == "command" and sidecar["last_command_note"] == "piston"


def test_shape_from_an_absolute_path(started: Started, tmp_path: pathlib.Path) -> None:
    """A .txt vector applies by absolute path; a relative path is refused."""
    _daemon, keyword = started
    path = tmp_path / "piston.txt"
    np.savetxt(path, np.full(648, 0.1))
    assert put(keyword["shape"], str(path))["ok"]
    np.testing.assert_allclose(_sdk().sent[-1], np.full(648, 0.1))
    assert get(keyword["shape"]) == str(path)
    before = len(_sdk().sent)
    reply = put(keyword["shape"], "piston.txt")
    assert not reply["ok"] and "absolute path" in reply["error"]
    assert len(_sdk().sent) == before


def _history_descriptions(tmp_path: pathlib.Path) -> list[str]:
    (history,) = (tmp_path / "history").glob("commands_*.jsonl")
    return [json.loads(line)["description"]
            for line in history.read_text(encoding="utf-8").splitlines()]


def test_routine_runs_and_ends_on_the_bias(started: Started, tmp_path: pathlib.Path) -> None:
    """flash_edge runs in the background, ends back on the bias, and the history has only
    its start and end."""
    _daemon, keyword = started
    assert put(keyword["flatten"], True)["ok"]
    flash = {"name": "flash_edge", "parameters": {"iterations": 2, "pause_s": 0.0}}
    assert put(keyword["routine"], flash)["ok"]
    wait_for(lambda: get(keyword["routinestatus"]) == "done flash_edge", "the routine")
    np.testing.assert_allclose(_sdk().sent[-1], _flat("inst"))
    description = "routine flash_edge {'iterations': 2, 'pause_s': 0.0} on inst"
    assert _history_descriptions(tmp_path) == [
        "flat inst", f"{description}: started",
        f"{description}: done flash_edge, back to the bias"]


def test_routine_with_a_sharp_step_never_starts(started: Started) -> None:
    """Flashing the edge by -0.1 on inst, whose edge already steps 0.136, fails the guard, so
    nothing is sent at all."""
    _daemon, keyword = started
    reply = put(keyword["routine"], {"name": "flash_edge", "parameters": {"amplitude": -0.1}})
    assert not reply["ok"] and "step 1: largest neighbor step" in reply["error"], reply
    assert not _sdk().sent and get(keyword["routinestatus"]) == "idle"


@pytest.mark.parametrize(("name", "value", "status", "end"), [
    ("routinestop", True, "stopped flash_edge by routinestop", "inst"),
    ("zero", True, "stopped flash_edge by zero", "zero"),
    ("isconnected", False, "stopped flash_edge by disconnect", "zero"),
])
def test_routine_stops(started: Started, name: str, value: Any, status: str,
                       end: str) -> None:
    """routinestop goes back to the bias; any other command or a disconnect wins instead,
    and restore after the disconnect returns to the bias."""
    _daemon, keyword = started
    slow = {"name": "flash_edge", "parameters": {"pause_s": 10.0}}
    assert put(keyword["routine"], slow)["ok"]
    wait_for(lambda: get(keyword["routinestatus"]).startswith("running flash_edge: step 1"),
             "the first step")
    assert put(keyword[name], value)["ok"]
    assert get(keyword["routinestatus"]) == status
    np.testing.assert_allclose(_sdk().sent[-1], _flat("inst") if end == "inst" else 0.0)
    if name == "isconnected":
        # The restore point is the routine's bias, not the frame it was stopped on
        assert put(keyword["isconnected"], True)["ok"] and put(keyword["restore"], True)["ok"]
        np.testing.assert_allclose(FakeBmcDm.instances[-1].sent[-1], _flat("inst"))


def test_card_status_only_while_disconnected(make_daemon: Callable[[dict[str, Any]], Any],
                                             dm_config: dict[str, Any],
                                             tmp_path: pathlib.Path) -> None:
    """The card is read with bmc_ltest -b 0 -i only once the daemon has let go of it."""
    stub = write_ltest(tmp_path, ltest_output())
    daemon = make_daemon({**dm_config, "card": {"ltest": str(stub)}})
    daemon.on_start()
    keyword = keywords(daemon)
    reply = keyword["cardstatus"].handle({})
    assert not reply["ok"] and "only while disconnected" in reply["error"]
    assert put(keyword["isconnected"], False)["ok"]
    assert get(keyword["cardstatus"]).startswith("ok: hardware v2000_6.0, fiber 0x00000018")
    assert get(keyword["fiberlink"]) is True and get(keyword["highvoltage"]) is True
    write_ltest(tmp_path, ltest_output(fiber=0b100, hv=0))
    assert get(keyword["fiberlink"]) is False and get(keyword["highvoltage"]) is False
    daemon.on_stop()


@pytest.fixture(name="closing")
def fixture_closing(make_daemon: Callable[[dict[str, Any]], Any],
                    dm_config: dict[str, Any]) -> Iterator[Started]:
    """A started daemon whose release closes the card; it is stopped afterwards."""
    daemon = make_daemon({**dm_config, "handoff": {"route": "close"}})
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.on_stop()


def test_release_zeroes_closes_and_refuses_everything(closing: Started,
                                                      tmp_path: pathlib.Path) -> None:
    """release ramps to zero and closes; while released nothing reaches the mirror or card."""
    _daemon, keyword = closing
    assert put(keyword["flatten"], True)["ok"]
    before = len(_sdk().sent)
    assert put(keyword["release"], True)["ok"]
    _assert_ramped(_sdk().sent[before:], _flat("inst"), np.zeros(648))
    assert _sdk().close_count == 1
    assert get(keyword["mirrorstate"]) == "released" and get(keyword["isconnected"]) is False
    assert get(keyword["status"]).startswith("released:")
    assert _history_descriptions(tmp_path)[-1] == "release: zero"
    assert get(keyword["lastcommand"]) == "release: zero"
    for name, value in (("safe", True), ("flatten", True), ("zero", True), ("restore", True),
                        ("isconnected", True), ("poke", "309,0.05"),
                        ("routine", {"name": "flash_edge"})):
        reply = put(keyword[name], value)
        assert not reply["ok"] and "released" in reply["error"], (name, reply)
    for name in ("command", "commandrange", "cardstatus"):
        assert not keyword[name].handle({})["ok"], name
    assert not put(keyword["release"], True)["ok"]
    assert put(keyword["isconnected"], False)["ok"]
    assert _sdk().calls_after_close == 0 and len(FakeBmcDm.instances) == 1


def test_takeover_reads_only(closing: Started, cards: pathlib.Path,
                             tmp_path: pathlib.Path) -> None:
    """takeover fails while the card cannot be opened, then opens it without sending and
    records it in the history."""
    _daemon, keyword = closing
    assert put(keyword["release"], True)["ok"]
    (cards / "bmc_mdrv0").unlink()
    assert not put(keyword["takeover"], True)["ok"]
    assert get(keyword["mirrorstate"]) == "released"
    (cards / "bmc_mdrv0").touch()
    assert put(keyword["takeover"], True)["ok"]
    assert get(keyword["mirrorstate"]) == "zeroed" and not FakeBmcDm.instances[-1].sent
    assert _history_descriptions(tmp_path)[-1] == "takeover"
    assert not put(keyword["takeover"], True)["ok"]
    assert put(keyword["flatten"], True)["ok"]


def test_release_after_a_disconnect_in_between(closing: Started,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """A client disconnecting while release waits on the routine runner still ends released."""
    daemon, keyword = closing
    assert put(keyword["flatten"], True)["ok"]
    # The other client's disconnect lands while release is stopping routines
    monkeypatch.setattr(daemon, "_stop_routine",
                        lambda _why, return_to_bias=False: daemon.dm.disconnect())
    assert put(keyword["release"], True)["ok"]
    assert get(keyword["mirrorstate"]) == "released" and _sdk().close_count == 1


def test_restart_stays_released(make_daemon: Callable[[dict[str, Any]], Any],
                                dm_config: dict[str, Any]) -> None:
    """A daemon stopped while released leaves the mirror alone and starts released."""
    config = {**dm_config, "handoff": {"route": "close"}}
    daemon = make_daemon(config)
    daemon.on_start()
    assert put(keywords(daemon)["release"], True)["ok"]
    daemon.on_stop()
    again = make_daemon(config)
    again.on_start()
    assert len(FakeBmcDm.instances) == 1
    assert get(keywords(again)["mirrorstate"]) == "released"
    again.on_stop()
    assert len(FakeBmcDm.instances) == 1


@pytest.mark.parametrize(("route", "error"), [
    (None, "undecided"),
    ("shared", "shared is not implemented yet"),
    ("close_no_zero", "close_no_zero is not implemented yet"),
])
def test_unready_routes_refuse_release(make_daemon: Callable[[dict[str, Any]], Any],
                                       dm_config: dict[str, Any], route: str | None,
                                       error: str) -> None:
    """Without the close route, release is refused and the mirror stays connected."""
    config = dm_config if route is None else {**dm_config, "handoff": {"route": route}}
    daemon = make_daemon(config)
    daemon.on_start()
    keyword = keywords(daemon)
    reply = put(keyword["release"], True)
    assert not reply["ok"] and error in reply["error"], reply
    assert get(keyword["mirrorstate"]) == "zeroed" and not _sdk().sent
    daemon.on_stop()


def test_bad_route_stops_the_start(make_daemon: Callable[[dict[str, Any]], Any],
                                   dm_config: dict[str, Any]) -> None:
    """An unknown handoff route is a config error."""
    daemon = make_daemon({**dm_config, "handoff": {"route": "teleport"}})
    with pytest.raises(ValueError, match="handoff.route must be one of"):
        daemon.on_start()
