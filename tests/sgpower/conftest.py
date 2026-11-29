"""Fixtures for the sgpower daemons: a simulated WTI NPS and a daemon wired to it."""
# pylint: disable=redefined-outer-name
import importlib.machinery
import importlib.util
import pathlib
from types import SimpleNamespace

import pytest
from libby.keyword_registry import KeywordRegistry
from pdu import wti_nps

DAEMON_DIR = pathlib.Path(__file__).resolve().parents[2] / "daemons" / "sgpower"
PROMPT = "NPS> "


def status_screen(states, names, busy=()):
    """Build a /S plug status screen as the NPS prints it."""
    lines = [
        "",
        "Plug Status",
        "",
        " Plug | Name             | Status | Boot Delay | Priority | Default |",
        "------+------------------+--------+------------+----------+---------+",
    ]
    for n, (on, name) in enumerate(zip(states, names), start=1):
        status = ("ON" if on else "OFF") + (" *" if n in busy else "")
        lines.append(f"  {n}   | {name:<16} | {status:^6} |  5.0 Secs  |    {n}     |   ON    |")
    lines += ["", " Temperature: 24.5 C", ""]
    return "\r\n".join(lines)


class FakeNps:
    """Simulated WTI NPS CLI session, standing in for the driver's SSH transport."""

    def __init__(self, outlet_count=8):
        self.states = [False] * outlet_count
        self.names = ["NuvuPSU", "iKonPS29", "PcellPSU", "OIMFSMPSU"] + \
            [f"Plug {n}" for n in range(5, outlet_count + 1)]
        self.busy = set()
        self.commands = []
        self.closed = False
        self._rx = "\r\n" + self._screen() + "\r\n" + PROMPT

    def _screen(self):
        return status_screen(self.states, self.names, self.busy)

    def send(self, data: bytes) -> None:
        """Handle one command line."""
        line = data.decode().rstrip("\r\n")
        self.commands.append(line)
        self._rx += line + "\r\n" + self._respond(line) + "\r\n" + PROMPT

    def _respond(self, line):
        cmd, _, arg = line.partition(" ")
        cmd = cmd.upper()
        if cmd == "/S":
            return self._screen()
        if cmd == "/J":
            return "Model Number: NPS-8HD20-1\r\nSoftware Version: v8.02"
        if cmd in ("/ON", "/OFF", "/BOOT"):
            nums = [int(p) for p in arg.split(",")[0].split("+")]
            for n in nums:
                self.states[n - 1] = cmd != "/OFF"
            return self._screen()
        if cmd == "/X":
            self.closed = True
            return ""
        return "Invalid Command"

    def recv(self, timeout: float) -> bytes:  # pylint: disable=unused-argument
        """Return pending output."""
        data, self._rx = self._rx, ""
        return data.encode()

    def close(self) -> None:
        """Mark the session closed."""
        self.closed = True


def load_daemon_script(name):
    """Import an extensionless daemon script from daemons/sgpower."""
    path = str(DAEMON_DIR / name)
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture
def fake_nps(monkeypatch):
    """Patch the driver's SSH transport so connect() reaches a FakeNps."""
    nps = FakeNps()
    monkeypatch.setattr(wti_nps, "_SshTransport", lambda *args, **kwargs: nps)
    return nps


@pytest.fixture
def nps_config():
    """A daemon config like config/sgpower/sgpower_nps1.yaml."""
    return {
        "peer_id": "nps1",
        "group_id": "sgpower",
        "hardware": {
            "ip_address": "10.0.0.5",
            "outlet_count": 8,
            "outlet_names": {1: "NuvuPSU", 2: "iKonPS29", 3: "PcellPSU", 4: "OIMFSMPSU"},
            "username_env": "SIGHT_NPS_USERNAME",
            "password_env": "SIGHT_NPS1_PASSWORD",
        },
    }


@pytest.fixture
def make_daemon(monkeypatch, fake_nps):  # pylint: disable=unused-argument
    """Build a WtiPdu from a config, with a keyword registry in place of the broker."""
    monkeypatch.setenv("SIGHT_NPS_USERNAME", "ops")
    monkeypatch.setenv("SIGHT_NPS1_PASSWORD", "secret")
    module = load_daemon_script("wti_pdu")

    def build(config):
        daemon = module.WtiPdu.from_config(config)
        daemon.libby = SimpleNamespace(keyword_registry=KeywordRegistry())
        return daemon

    return build


@pytest.fixture
def keywords():
    """Return a function giving the keywords a started daemon registered, by name."""
    def collect(daemon):
        return {kw.name: kw for kw in daemon.libby.keyword_registry.drain()}
    return collect
