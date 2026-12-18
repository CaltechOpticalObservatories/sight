"""Tests for the WTI NPS daemon, run against a simulated NPS."""
# pylint: disable=redefined-outer-name
import logging

import pytest


@pytest.fixture
def started(make_daemon, nps_config, keywords):
    """A daemon that started, connected and initialized, and its keywords."""
    daemon = make_daemon(nps_config)
    daemon.on_start()
    return daemon, keywords(daemon)


def get(kw):
    """Read a keyword the way a libby client would; return the value."""
    reply = kw.handle({})
    assert reply["ok"], reply
    return reply["value"]


def put(kw, value):
    """Write a keyword the way a libby client would; return the reply."""
    return kw.handle({"value": value})


def test_start_connects_and_initializes(started, fake_nps):
    """on_start logs in, reads the unit info and the plug table."""
    daemon, kws = started
    assert get(kws["isconnected"]) is True
    assert get(kws["error"]) == ""
    assert daemon.controller.initialized
    assert fake_nps.commands[:2] == ["/J *", "/S"]


def test_keyword_set(started):
    """The NPS gets state, name, busy, bootdelay and cycle per outlet, and no
    rename or lock keywords, which its CLI cannot do."""
    _, kws = started
    for n in range(1, 9):
        assert {f"state{n}", f"name{n}", f"busy{n}", f"bootdelay{n}", f"cycle{n}"} <= set(kws)
    assert not any(name.startswith("switchable") for name in kws)
    assert kws["name1"].readonly
    assert {"model", "firmware", "temperature", "outletcount", "status", "shutdown"} <= set(kws)


def test_device_keywords(started):
    """Unit properties come from /J * and the status screen."""
    _, kws = started
    assert get(kws["model"]) == "NPS-8HD20-1"
    assert get(kws["firmware"]) == "v8.02"
    assert get(kws["temperature"]) == 24.5
    assert get(kws["outletcount"]) == 8


def test_switch_outlet(started, fake_nps):
    """Writing state switches the outlet and reads back."""
    _, kws = started
    assert get(kws["state3"]) is False
    assert put(kws["state3"], True)["ok"]
    assert fake_nps.states[2] is True
    assert "/ON 3,Y" in fake_nps.commands
    assert get(kws["state3"]) is True
    assert put(kws["state3"], False)["ok"]
    assert fake_nps.states[2] is False


def test_outlet_details(started, fake_nps):
    """Name, busy flag and boot delay come from the plug table."""
    _, kws = started
    assert get(kws["name1"]) == "NuvuPSU"
    assert get(kws["bootdelay1"]) == 5.0
    assert get(kws["busy2"]) is False
    fake_nps.busy.add(2)
    assert get(kws["busy2"]) is True


def test_cycle_outlet(started, fake_nps):
    """The cycle trigger sends /BOOT for that outlet."""
    _, kws = started
    assert put(kws["cycle4"], True)["ok"]
    assert "/BOOT 4,Y" in fake_nps.commands


def test_name_mismatch_warns(make_daemon, nps_config, caplog):
    """A configured outlet name the NPS does not have is a warning, not a failure."""
    nps_config["hardware"]["outlet_names"][2] = "Andor"
    daemon = make_daemon(nps_config)
    with caplog.at_level(logging.WARNING):
        daemon.on_start()
    assert daemon.controller.initialized
    assert "outlet 2 (Andor) does not match controller (iKonPS29)" in caplog.text


def test_missing_credentials(make_daemon, nps_config, monkeypatch, keywords):
    """Without a login the daemon still registers its keywords but stays offline."""
    monkeypatch.delenv("SIGHT_NPS1_PASSWORD")
    daemon = make_daemon(nps_config)
    daemon.on_start()
    kws = keywords(daemon)
    assert get(kws["isconnected"]) is False
    assert get(kws["error"]) == "missing PDU connection parameters"
    reply = kws["state1"].handle({})
    assert not reply["ok"]
    assert "Not connected" in reply["error"]


def test_bad_outlet_name_config(make_daemon, nps_config):
    """An outlet number outside the unit is rejected before connecting."""
    nps_config["hardware"]["outlet_names"] = {9: "Laser"}
    daemon = make_daemon(nps_config)
    daemon.on_start()
    assert "outside 1..8" in daemon.state["error"]
    assert not daemon._connected()  # pylint: disable=protected-access


def test_stop_disconnects(started, fake_nps):
    """on_stop logs out and closes the session."""
    daemon, _ = started
    daemon.on_stop()
    assert "/X" in fake_nps.commands
    assert fake_nps.closed
    assert not daemon._connected()  # pylint: disable=protected-access
