"""Tests for the dm daemon against a fake SDK and the Sight driver config."""
import json
import logging
import math
import pathlib
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from types import ModuleType, SimpleNamespace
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
from libby.expression import parse_comparison

INST = DMConfig.load(SIGHT_CONFIG)
SHIPPED_CONFIG = pathlib.Path(__file__).resolve().parents[2] / "config" / "sg" / "sg_dm.yaml"
STEP = 0.05


def _sdk() -> FakeBmcDm:
    """The one fake mirror the test opened."""
    assert len(FakeBmcDm.instances) == 1
    return FakeBmcDm.instances[0]


def _flat(name: str) -> np.ndarray:
    return INST.actuator_map.to_vector(INST.flats[name])


def _last_command(keyword: dict[str, Any]) -> str:
    return str(get(keyword["status"])["lastcommand"])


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
    assert get(keyword["status"]) == {
        "state": "zeroed", "min": 0.0, "max": 0.0, "minvolts": 0.0, "maxvolts": 0.0,
        "neighborstep": 0.0, "atlimit": 0, "lastcommand": "", "lastcommandtime": "",
        "clipped": 0}
    assert get(keyword["held"]) == "none"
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
    assert get(keyword["isconnected"]) is True
    settings = get(keyword["settings"])
    assert (settings["maxneighborstep"], settings["rampstep"]) == (0.15, STEP)
    assert daemon.limits.dwell_s == 0.01
    daemon.on_stop()


def test_identity_and_settings(started: Started) -> None:
    """Identity and settings come from the driver config and the daemon's guard and ramp."""
    _daemon, keyword = started
    assert get(keyword["serialnumber"]) == "30CW009#052"
    assert get(keyword["settings"]) == {
        "name": "Sight DM", "serialnumber": "30CW009#052", "actuators": 648, "vlim": 248.0,
        "minimum": 0.0, "maximum": 0.98, "maxneighborstep": 0.15, "rampstep": STEP,
        "defaultflat": "inst"}
    assert get(keyword["flats"]).split(";") == sorted(INST.flats)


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


REPORTS = ("status", "settings", "cardstatus")


def _readbacks(keyword: dict[str, Any]) -> dict[str, Any]:
    """Every keyword that reads now, by name; triggers and refused reads are left out."""
    replies = {name: item.handle({}) for name, item in keyword.items()
               if KEYWORDS.get(name, None) is None or KEYWORDS[name].kind != "trigger"}
    return {name: reply["value"] for name, reply in replies.items() if reply["ok"]}


def test_readbacks_are_plain_json(started: Started) -> None:
    """Scripts get every readback through JSON: no numpy types, NaN or tuples, in any state."""
    _daemon, keyword = started
    for step in ({}, {"flat": "inst"}, {"isconnected": False}):
        for name, value in step.items():
            assert put(keyword[name], value)["ok"]
        for name, value in _readbacks(keyword).items():
            assert json.loads(json.dumps(value, allow_nan=False)) == value, name


def test_reports_have_their_declared_fields_and_are_read_only(started: Started) -> None:
    """status and settings always carry exactly the fields describe lists, so a script can
    index them without checking (cardstatus is checked with the card), and no report takes
    a write."""
    _daemon, keyword = started
    declared = {name: set(KEYWORDS[name].fields or {}) for name in REPORTS}
    for step in ({}, {"flat": "inst"}, {"isconnected": False}):
        for name, value in step.items():
            assert put(keyword[name], value)["ok"]
        values = _readbacks(keyword)
        for name in REPORTS:
            if name in values:
                assert set(values[name]) == declared[name], name
    for name in REPORTS:
        assert not put(keyword[name], {})["ok"], name


def test_waitfor_reads_the_scalar_states(started: Started) -> None:
    """libby waitfor compares one keyword with one literal; the states scripts wait on are
    scalars it can compare."""
    _daemon, keyword = started

    def holds(expression: str) -> bool:
        comparison = parse_comparison(expression)
        return comparison.evaluate(get(keyword[comparison.address.rsplit(".", 1)[-1]]))

    assert holds("$sg.dm.isconnected == true") and holds("$sg.dm.held == none")
    assert holds("$sg.dm.mirrorstate == zeroed") and holds("$sg.dm.routinestatus == idle")
    assert put(keyword["flat"], "inst")["ok"]
    assert holds("$sg.dm.mirrorstate == holding") and holds("$sg.dm.flat == inst")


def test_flat_ramps_from_zero(started: Started, tmp_path: pathlib.Path) -> None:
    """flat ramps from zero to inst; status and history follow."""
    _daemon, keyword = started
    assert put(keyword["flat"], "inst")["ok"]
    inst = _flat("inst")
    _assert_ramped(_sdk().sent, np.zeros(648), inst)
    assert get(keyword["mirrorstate"]) == "holding"
    assert get(keyword["flat"]) == "inst"
    status = get(keyword["status"])
    assert (status["state"], status["atlimit"], status["clipped"]) == ("holding", 0, 0)
    assert (status["min"], status["max"]) == (round(inst.min(), 4), round(inst.max(), 4))
    assert status["maxvolts"] == round(inst.max() * 248, 1)
    assert 0.1 < status["neighborstep"] < 0.15
    assert status["lastcommand"] == "flat inst"
    assert datetime.fromisoformat(status["lastcommandtime"]).tzinfo == UTC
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
    ("bmc_basic", "exceeds the guard's"),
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
    """A disconnect saves zero, so a saved shape means a stop or crash left it: the box holds
    it or was power-cycled to zero, so commands and readbacks wait until held says which."""
    _daemon, keyword = crashed
    assert get(keyword["mirrorstate"]) == "unconfirmed" and get(keyword["held"]) == "unconfirmed"
    for name, value in (("restore", True), ("zero", True), ("saveshape", {"name": "crash"})):
        reply = put(keyword[name], value)
        assert not reply["ok"] and "held saved" in reply["error"], (name, reply)
    assert not keyword["command"].handle({})["ok"]
    status = get(keyword["status"])
    assert status["state"] == "unconfirmed" and status["min"] is None
    assert not put(keyword["held"], "maybe")["ok"] and not _sdk().sent


@pytest.mark.parametrize(("held", "sent", "state"),
                         [("saved", 0, "holding"), ("zero", 1, "zeroed")])
def test_held_then_restore(crashed: Started, tmp_path: pathlib.Path, held: str, sent: int,
                           state: str) -> None:
    """held saved sends nothing, held zero sends one zero; restore then ramps to the shape."""
    _daemon, keyword = crashed
    assert put(keyword["held"], held)["ok"]
    np.testing.assert_allclose(_sdk().sent, [np.zeros(648)] * sent)
    assert get(keyword["mirrorstate"]) == state and get(keyword["held"]) == held
    assert _history_descriptions(tmp_path) == [f"held {held}"]
    assert put(keyword["restore"], True)["ok"]
    _assert_ramped(_sdk().sent[sent:], _flat("inst") if held == "saved" else np.zeros(648),
                   _flat("inst"))
    assert "nothing to confirm" in put(keyword["held"], held)["error"]


def test_stop_before_held_leaves_the_mirror(crashed: Started,
                                            make_daemon: Callable[[dict[str, Any]], Any],
                                            dm_config: dict[str, Any]) -> None:
    """A stop before held sends nothing and keeps the card open; the next start asks again."""
    daemon, _keyword = crashed
    daemon.on_stop()
    assert not _sdk().sent and _sdk().close_count == 0
    again = make_daemon(dm_config)
    again.on_start()
    assert get(keywords(again)["mirrorstate"]) == "unconfirmed"
    again.on_stop()


def test_restore_after_a_clean_close(started: Started) -> None:
    """restore ramps to the shape held at the last disconnect; a zero before it is skipped."""
    _daemon, keyword = started
    reply = put(keyword["restore"], True)
    assert not reply["ok"] and "nothing to restore" in reply["error"]
    assert put(keyword["flat"], "inst")["ok"]
    for zero_first in (False, True):
        if zero_first:
            assert put(keyword["zero"], True)["ok"]
        assert put(keyword["isconnected"], False)["ok"]
        assert put(keyword["isconnected"], True)["ok"]
        assert get(keyword["mirrorstate"]) == "zeroed"
        assert put(keyword["restore"], True)["ok"]
        _assert_ramped(FakeBmcDm.instances[-1].sent, np.zeros(648), _flat("inst"))
        assert _last_command(keyword) == "restore"


def test_disconnect_ramps_to_zero_then_closes(started: Started) -> None:
    """isconnected false ramps down, closes once, and nothing reaches the SDK afterwards."""
    _daemon, keyword = started
    assert put(keyword["flat"], "inst")["ok"]
    before = len(_sdk().sent)
    assert put(keyword["isconnected"], False)["ok"]
    _assert_ramped(_sdk().sent[before:], _flat("inst"), np.zeros(648))
    assert _sdk().close_count == 1
    assert get(keyword["mirrorstate"]) == "off"
    status = get(keyword["status"])
    assert status["state"] == "off" and status["neighborstep"] is None
    for name in ("zero", "restore"):
        assert not put(keyword[name], True)["ok"], name
    assert not put(keyword["flat"], "inst")["ok"]
    assert _sdk().calls_after_close == 0
    assert put(keyword["isconnected"], True)["ok"]
    assert len(FakeBmcDm.instances) == 2 and get(keyword["mirrorstate"]) == "zeroed"


def test_stop_leaves_the_mirror_holding(make_daemon: Callable[[dict[str, Any]], Any],
                                        dm_config: dict[str, Any],
                                        caplog: pytest.LogCaptureFixture) -> None:
    """A service stop sends nothing and keeps the card open; the next start says a stop left
    the shape and waits for held, and held saved then holds it without moving."""
    daemon = make_daemon(dm_config)
    daemon.on_start()
    assert put(keywords(daemon)["flat"], "inst")["ok"]
    sent = len(_sdk().sent)
    daemon.on_stop()
    assert len(_sdk().sent) == sent and _sdk().close_count == 0 and daemon.left_holding
    again = make_daemon(dm_config)
    with caplog.at_level(logging.WARNING):
        again.on_start()
    assert "a service stop left it holding" in caplog.text
    keyword = keywords(again)
    assert get(keyword["mirrorstate"]) == "unconfirmed"
    assert put(keyword["held"], "saved")["ok"]
    assert get(keyword["mirrorstate"]) == "holding" and not FakeBmcDm.instances[-1].sent
    np.testing.assert_allclose(get(keyword["command"])["values"], _flat("inst"))
    again.on_stop()


def test_stop_at_zero_starts_zeroed(make_daemon: Callable[[dict[str, Any]], Any],
                                    dm_config: dict[str, Any]) -> None:
    """A stop with the mirror at zero needs no held on the next start."""
    daemon = make_daemon(dm_config)
    daemon.on_start()
    daemon.on_stop()
    assert daemon.left_holding and _sdk().close_count == 0
    again = make_daemon(dm_config)
    again.on_start()
    assert get(keywords(again)["mirrorstate"]) == "zeroed"
    again.on_stop()


def test_stop_ends_a_routine_where_it_is(started: Started) -> None:
    """A stop during a routine sends nothing more: no step back to the bias."""
    daemon, keyword = started
    slow = {"name": "flash_edge", "parameters": {"pause_s": 10.0}}
    assert put(keyword["routine"], slow)["ok"]
    wait_for(lambda: get(keyword["routinestatus"]).startswith("running flash_edge: step 1"),
             "the first step")
    frame = _sdk().sent[-1]
    daemon.on_stop()
    assert _sdk().sent[-1] == frame and _sdk().close_count == 0
    assert get(keyword["routinestatus"]) == "stopped flash_edge by stop"


def test_host_shutdown_ramps_to_zero_and_closes(make_daemon: Callable[[dict[str, Any]], Any],
                                                dm_config: dict[str, Any], dm_daemon: ModuleType,
                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """While the host shuts down, a stop ramps to zero and closes, as nothing watches the
    mirror until it is back."""
    monkeypatch.setattr(dm_daemon, "_host_stopping", lambda: True)
    daemon = make_daemon(dm_config)
    daemon.on_start()
    assert put(keywords(daemon)["flat"], "inst")["ok"]
    sent = len(_sdk().sent)
    daemon.on_stop()
    _assert_ramped(_sdk().sent[sent:], _flat("inst"), np.zeros(648))
    assert _sdk().close_count == 1 and not daemon.left_holding
    daemon.on_stop()
    assert _sdk().close_count == 1


def test_shutdown_ramps_to_zero_closes_and_stops(started: Started) -> None:
    """shutdown is a command, so it ramps to zero and closes before the daemon stops."""
    daemon, keyword = started
    assert put(keyword["flat"], "inst")["ok"]
    sent = len(_sdk().sent)
    assert put(keyword["shutdown"], True)["ok"]
    _assert_ramped(_sdk().sent[sent:], _flat("inst"), np.zeros(648))
    assert _sdk().close_count == 1
    daemon.on_stop()
    assert not daemon.left_holding and _sdk().close_count == 1


@pytest.mark.parametrize(("left_holding", "exits"), [(True, [0]), (False, [])])
def test_main_skips_the_sdk_close_only_when_left_holding(dm_daemon: ModuleType,
                                                         monkeypatch: pytest.MonkeyPatch,
                                                         left_holding: bool,
                                                         exits: list[int]) -> None:
    """The SDK's destructor would zero the mirror, so main exits without it after a stop that
    left the mirror holding."""
    served = SimpleNamespace(serve=lambda: None, left_holding=left_holding)
    monkeypatch.setattr(dm_daemon.DmDaemon, "from_config_file", lambda _path: served)
    monkeypatch.setattr(sys, "argv", ["dm", "-c", "sg_dm.yaml"])
    calls: list[int] = []
    monkeypatch.setattr(dm_daemon.os, "_exit", calls.append)
    dm_daemon.main()
    assert calls == exits


def test_missing_card_starts_disconnected(started_without_card: Started,
                                          cards: pathlib.Path) -> None:
    """Without the card the daemon starts disconnected and connects once it appears."""
    _daemon, keyword = started_without_card
    assert get(keyword["isconnected"]) is False
    assert not keyword["command"].handle({})["ok"]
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


def test_status_counts_clipped_values(started: Started) -> None:
    """Values over the upper soft limit are clipped to it, and status counts them."""
    _daemon, keyword = started
    assert put(keyword["command"], {"values": [0.99] * 648})["ok"]
    status = get(keyword["status"])
    assert (status["max"], status["maxvolts"]) == (0.98, 243.0)
    assert (status["atlimit"], status["clipped"]) == (648, 648)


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
    assert _last_command(keyword).startswith(name)
    assert _last_command(keyword).endswith(f" on {bias}")


@pytest.mark.parametrize(("name", "value", "error"), [
    ("bias", "nonesuch", "bias must be 'zero' or a flat"),
    ("poke", "309,0.5", "exceeds the guard's"),
    ("pattern", {"name": "letter_f", "amplitude": 0.2}, "exceeds the guard's"),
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
    assert put(keyword["flat"], "inst")["ok"]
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
    assert put(keyword["flat"], "inst")["ok"]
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
    card = get(keyword["cardstatus"])
    assert set(card) == set(KEYWORDS["cardstatus"].fields or {})
    assert json.loads(json.dumps(card)) == card
    assert card["ok"] and card["hardware"] == "v2000_6.0"
    assert card["fiber"] == {"value": "0x00000018", "set": ["channel_up", "lane_up"]}
    write_ltest(tmp_path, ltest_output(fiber=0b100, hv=0))
    card = get(keyword["cardstatus"])
    assert card["fiber"]["set"] == ["loss_of_light"] and card["hv"]["set"] == []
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
    assert put(keyword["flat"], "inst")["ok"]
    before = len(_sdk().sent)
    assert put(keyword["release"], True)["ok"]
    _assert_ramped(_sdk().sent[before:], _flat("inst"), np.zeros(648))
    assert _sdk().close_count == 1
    assert get(keyword["mirrorstate"]) == "released" and get(keyword["isconnected"]) is False
    assert get(keyword["status"])["state"] == "released"
    assert get(keyword["status"])["lastcommand"] == "release: zero"
    assert _history_descriptions(tmp_path)[-1] == "release: zero"
    for name, value in (("flat", "inst"), ("zero", True), ("restore", True),
                        ("isconnected", True), ("poke", "309,0.05"),
                        ("routine", {"name": "flash_edge"})):
        reply = put(keyword[name], value)
        assert not reply["ok"] and "released" in reply["error"], (name, reply)
    for name in ("command", "cardstatus"):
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
    assert put(keyword["flat"], "inst")["ok"]


def test_release_after_a_disconnect_in_between(closing: Started,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    """A client disconnecting while release waits on the routine runner still ends released."""
    daemon, keyword = closing
    assert put(keyword["flat"], "inst")["ok"]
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
