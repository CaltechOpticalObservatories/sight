"""Tests for the SIGHT broker URL and the shared daemon base classes."""
import signal
from types import SimpleNamespace

import pytest
from libby.daemon import LibbyDaemon

from sight import daemon
from sight.driverdaemon import SightDriverDaemon


@pytest.fixture(autouse=True)
def fixture_clean_env(monkeypatch):
    """Start every test with none of the broker variables set."""
    for name in (daemon.BROKER_HOST_ENV, daemon.BROKER_USER_ENV, daemon.BROKER_PASSWORD_ENV):
        monkeypatch.delenv(name, raising=False)


def test_default_host():
    """Without SIGHT_BROKER_HOST the broker on hesperus is used."""
    assert daemon.broker_url() == "amqp://sight.caltech.edu"


def test_host_override(monkeypatch):
    """SIGHT_BROKER_HOST replaces the host."""
    monkeypatch.setenv(daemon.BROKER_HOST_ENV, "localhost")
    assert daemon.broker_url() == "amqp://localhost"


def test_credentials_are_quoted(monkeypatch):
    """Credentials apply to an overridden host, quoted so they cannot split the URL."""
    monkeypatch.setenv(daemon.BROKER_HOST_ENV, "localhost")
    monkeypatch.setenv(daemon.BROKER_USER_ENV, "ops")
    monkeypatch.setenv(daemon.BROKER_PASSWORD_ENV, "p@ss/word")
    assert daemon.broker_url() == "amqp://ops:p%40ss%2Fword@localhost"


def test_user_without_password_is_ignored(monkeypatch):
    """Half a login is not sent; the URL carries no credentials."""
    monkeypatch.setenv(daemon.BROKER_USER_ENV, "ops")
    assert daemon.broker_url() == "amqp://sight.caltech.edu"


def test_empty_host_falls_back(monkeypatch):
    """An empty SIGHT_BROKER_HOST is treated as unset."""
    monkeypatch.setenv(daemon.BROKER_HOST_ENV, "")
    assert daemon.broker_url() == "amqp://sight.caltech.edu"


def test_daemon_defaults():
    """Daemons use RabbitMQ without libby discovery, and the SIGHT broker."""
    built = daemon.SightDaemon.from_config({"peer_id": "x", "group_id": "sgtest"})
    assert built.transport == "rabbitmq"
    assert built.discovery_enabled is False
    assert built.config_rabbitmq_url() == "amqp://sight.caltech.edu"


def test_configured_url_wins():
    """A rabbitmq_url in the config overrides the default broker."""
    built = daemon.SightDaemon.from_config({"peer_id": "x", "rabbitmq_url": "amqp://bench"})
    assert built.config_rabbitmq_url() == "amqp://bench"



def test_hangup_stops_cleanly(monkeypatch):
    """SIGHUP requests a stop like SIGTERM, so on_stop still runs."""
    handlers = {}
    monkeypatch.setattr(signal, "signal",
                        lambda signum, handler: handlers.update({signum: handler}))
    monkeypatch.setattr(LibbyDaemon, "serve", lambda self: None)
    built = daemon.SightDaemon.from_config({"peer_id": "x"})
    stopped = SimpleNamespace(called=False)
    monkeypatch.setattr(built, "request_stop", lambda: setattr(stopped, "called", True))
    built.serve()
    handlers[signal.SIGHUP](signal.SIGHUP, None)
    assert stopped.called

class FakeController:
    """The part of hardware_device_base the driver daemon relies on."""

    def __init__(self, connected=True):
        self.connected = connected

    def is_connected(self):
        """Session state."""
        return self.connected

    def get_status(self):
        """Driver status tuple."""
        return (0, "OK")

    def disconnect(self):
        """Close the session."""
        self.connected = False


def test_status_without_controller():
    """No controller reads as not connected rather than raising."""
    built = SightDriverDaemon()
    assert not built._connected()  # pylint: disable=protected-access
    assert built._status() == "(-1, 'ERROR: Not connected to hardware')"  # pylint: disable=protected-access


def test_status_when_connected():
    """A connected controller reports its own status."""
    built = SightDriverDaemon(FakeController())
    assert built._status() == "(0, 'OK')"  # pylint: disable=protected-access


def test_shutdown_disconnects_and_stops(monkeypatch):
    """shutdown closes the hardware session before stopping the daemon."""
    controller = FakeController()
    built = SightDriverDaemon(controller)
    stopped = SimpleNamespace(called=False)
    monkeypatch.setattr(built, "request_stop", lambda: setattr(stopped, "called", True))
    built._shutdown()  # pylint: disable=protected-access
    assert not controller.connected
    assert stopped.called
