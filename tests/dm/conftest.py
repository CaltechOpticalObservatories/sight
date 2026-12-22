"""Fixtures for the dm daemon on the Sight driver config, with a fake BMC SDK.

The daemon loads the real configs/sight bundle from the bmc_dm submodule, with its state
and history folders and the PCIe device nodes in temporary folders.
"""
# pylint: disable=redefined-outer-name
import importlib.machinery
import importlib.util
import pathlib
import sys
from collections.abc import Callable, Iterator
from types import ModuleType, SimpleNamespace
from typing import Any

import bmc_dm
import pytest
from fake_bmc import NO_ERR, SIGHT_CONFIG, FakeBmcDm
from keyword_client import Started, keywords
from libby.keyword_registry import KeywordRegistry

TEST_DIR = pathlib.Path(__file__).resolve().parent
REPO_DIR = TEST_DIR.parents[1]
DAEMON_DIR = REPO_DIR / "daemons" / "dm"


@pytest.fixture(autouse=True)
def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> type[FakeBmcDm]:
    """A fake bmc module that every controller imports on connect."""
    monkeypatch.setitem(sys.modules, "bmc", SimpleNamespace(BmcDm=FakeBmcDm, NO_ERR=NO_ERR))
    monkeypatch.setattr(FakeBmcDm, "instances", [])
    return FakeBmcDm


@pytest.fixture(autouse=True)
def cards(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> pathlib.Path:
    """The folder holding the fake PCIe card's device node."""
    folder = tmp_path / "dev"
    folder.mkdir()
    (folder / "bmc_mdrv0").touch()
    monkeypatch.setattr(bmc_dm, "PCIE_DEVICE", str(folder / "bmc_mdrv{}"))
    return folder


@pytest.fixture(scope="session")
def dm_daemon() -> ModuleType:
    """The dm daemon script as a module."""
    # The script is named after the SDK's module, so load it under another name
    loader = importlib.machinery.SourceFileLoader("dm_daemon", str(DAEMON_DIR / "dm"))
    spec = importlib.util.spec_from_loader("dm_daemon", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
def host_running(monkeypatch: pytest.MonkeyPatch, dm_daemon: ModuleType) -> None:
    """The host is not shutting down, whatever systemd says on the test machine."""
    monkeypatch.setattr(dm_daemon, "_host_stopping", lambda: False)


@pytest.fixture
def dm_config(tmp_path: pathlib.Path) -> dict[str, Any]:
    """A daemon config like config/sg/sg_dm.yaml, without the ramp's pause."""
    return {
        "peer_id": "dm",
        "group_id": "sg",
        "hardware": {"config": str(SIGHT_CONFIG)},
        "guard": {"max_neighbor_step": 0.15},
        "ramp": {"max_step": 0.05, "dwell_s": 0.0},
        "state_dir": str(tmp_path / "state"),
        "history_dir": str(tmp_path / "history"),
    }


@pytest.fixture
def make_daemon(dm_daemon: ModuleType) -> Callable[[dict[str, Any]], Any]:
    """Build a DmDaemon from a config, with a keyword registry in place of the broker."""
    def build(config: dict[str, Any]) -> Any:
        daemon = dm_daemon.DmDaemon.from_config(config)
        daemon.libby = SimpleNamespace(keyword_registry=KeywordRegistry())
        return daemon

    return build


@pytest.fixture
def started(make_daemon: Callable[[dict[str, Any]], Any],
            dm_config: dict[str, Any]) -> Iterator[Started]:
    """A started daemon and its keywords by name; it is stopped afterwards."""
    daemon = make_daemon(dm_config)
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.on_stop()


@pytest.fixture
def started_without_card(make_daemon: Callable[[dict[str, Any]], Any],
                         dm_config: dict[str, Any], cards: pathlib.Path) -> Iterator[Started]:
    """A daemon started while the card's device node is missing; it is stopped afterwards."""
    (cards / "bmc_mdrv0").unlink()
    daemon = make_daemon(dm_config)
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.on_stop()
