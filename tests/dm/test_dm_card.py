"""Tests for the dm daemon's read-only card status against a stub bmc_ltest."""
from pathlib import Path

import dm_card
import pytest
from fake_bmc import ltest_output, write_ltest


def test_parse_decodes_the_status_bits() -> None:
    """Register values decode into named bits, and a healthy reading has no problems."""
    status = dm_card.parse(ltest_output(hv=0b1111))
    assert not status.problems
    assert status.flag("fiber", "channel_up") and status.flag("fiber", "lane_up")
    assert not status.flag("fiber", "loss_of_light")
    assert status.flag("hv", "hv_on") and status.flag("hv", "error_since_power_on")
    assert status.report() == {
        "ok": True, "problems": [], "hardware": "v2000_6.0",
        "fiber": {"value": "0x00000018", "set": ["channel_up", "lane_up"]},
        "hv": {"value": "0x0000000F",
               "set": ["hv_on", "data_dropped", "dacs_busy", "error_since_power_on"]},
        "kilo": {"value": "0x00000000", "set": []}}


@pytest.mark.parametrize(("text", "problem"), [
    (ltest_output(hw_rev="v1234_1.0"), "not BMC's design"),
    (ltest_output() + "ERR:   BMCreadKiloStatus gave 'read failed'\n", "ERR:"),
    (ltest_output().replace("1 boards", "2 boards"), "2 boards"),
    (ltest_output().replace("  fiber:    0x00000018\n", ""), "no fiber line"),
])
def test_bad_readings_are_problems(text: str, problem: str) -> None:
    """Errors, a foreign card, extra boards and missing lines are reported."""
    status = dm_card.parse(text)
    assert any(problem in line for line in status.problems), status.problems
    report = status.report()
    assert not report["ok"] and report["problems"] == list(status.problems)


def test_missing_register_cannot_be_read() -> None:
    """A bit of a register the reading lacks is an error, not False."""
    status = dm_card.parse(ltest_output().replace("  HVAcc:    0x00000001\n", ""))
    with pytest.raises(RuntimeError, match="no hv register"):
        status.flag("hv", "hv_on")


def test_read_runs_only_the_read_only_option(tmp_path: Path) -> None:
    """The stub only answers -b 0 -i; another board fails, as would any writing option."""
    stub = write_ltest(tmp_path, ltest_output())
    assert not dm_card.read(stub, 0).problems
    with pytest.raises(RuntimeError, match="exit 99"):
        dm_card.read(stub, 1)


def test_read_failures(tmp_path: Path) -> None:
    """A missing or hanging bmc_ltest is reported."""
    with pytest.raises(RuntimeError, match="not installed"):
        dm_card.read(tmp_path / "missing", 0)
    slow = write_ltest(tmp_path, ltest_output(), delay_s=5.0)
    with pytest.raises(RuntimeError, match="no answer in 0.2 s"):
        dm_card.read(slow, 0, timeout_s=0.2)
