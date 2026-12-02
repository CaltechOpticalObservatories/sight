"""Fixtures for the sgwfs daemons: the Nuvu daemon wired to the bring-up harness's fake SDK."""
# pylint: disable=redefined-outer-name
import importlib.machinery
import importlib.util
import pathlib
from collections.abc import Callable
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from fake_sdk import FakeSdk
from libby.keyword import Keyword
from libby.keyword_registry import KeywordRegistry
from nuvu import nuvu_camera  # pylint: disable=no-name-in-module

DAEMON_DIR = pathlib.Path(__file__).resolve().parents[2] / "daemons" / "sgwfs"


def load_daemon_script(name: str) -> ModuleType:
    """Import an extensionless daemon script from daemons/sgwfs."""
    # The script shares its name with the driver package it imports, so load it under another
    module_name = f"{name}_daemon"
    loader = importlib.machinery.SourceFileLoader(module_name, str(DAEMON_DIR / name))
    spec = importlib.util.spec_from_loader(module_name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture
def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> FakeSdk:
    """A powered, warm camera behind a fake libnuvu that every driver instance loads."""
    fake = FakeSdk()
    monkeypatch.setattr(nuvu_camera, "load_library", lambda _path: fake)
    return fake


@pytest.fixture
def nuvu_config() -> dict[str, Any]:
    """A daemon config like config/sgwfs/sgwfs_nuvu.yaml."""
    return {
        "peer_id": "nuvu",
        "group_id": "sgwfs",
        "hardware": {
            "camera": {"serial_number": "SN06283454", "unit": 0, "channel": 0},
            "em_gain": {"limit": 1000, "requires_cold": True, "max_ccd_temp": -30.0},
        },
    }


@pytest.fixture
def make_daemon(fake_sdk: FakeSdk  # pylint: disable=unused-argument
                ) -> Callable[[dict[str, Any]], Any]:
    """Build a NuvuDaemon from a config, with a keyword registry in place of the broker.

    Depends on fake_sdk so every driver the daemon builds loads the fake.
    """
    module = load_daemon_script("nuvu")

    def build(config: dict[str, Any]) -> Any:
        daemon = module.NuvuDaemon.from_config(config)
        daemon.libby = SimpleNamespace(keyword_registry=KeywordRegistry())
        return daemon

    return build


@pytest.fixture
def started(make_daemon: Callable[[dict[str, Any]], Any],
            nuvu_config: dict[str, Any]) -> tuple[Any, dict[str, Keyword]]:
    """A started daemon and its keywords by name."""
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    return daemon, {kw.name: kw for kw in daemon.libby.keyword_registry.drain()}
