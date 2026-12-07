"""Fixtures for the sgdm daemons: the BMC DM daemon on the Sight driver config and a fake SDK.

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
DAEMON_DIR = REPO_DIR / "daemons" / "sgdm"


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
def bmc_daemon() -> ModuleType:
    """The DM daemon script as a module."""
    # The script is named after the SDK's module, so load it under another name
    loader = importlib.machinery.SourceFileLoader("bmc_daemon", str(DAEMON_DIR / "bmc"))
    spec = importlib.util.spec_from_loader("bmc_daemon", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture
def bmc_config(tmp_path: pathlib.Path) -> dict[str, Any]:
    """A daemon config like config/sgdm/sgdm_bmc.yaml, without the ramp's pause."""
    return {
        "peer_id": "bmc",
        "group_id": "sgdm",
        "hardware": {"config": str(SIGHT_CONFIG)},
        "guard": {"max_neighbor_step": 0.15},
        "ramp": {"max_step": 0.05, "dwell_s": 0.0},
        "state_dir": str(tmp_path / "state"),
        "history_dir": str(tmp_path / "history"),
    }


@pytest.fixture
def make_daemon(bmc_daemon: ModuleType) -> Callable[[dict[str, Any]], Any]:
    """Build a BmcDaemon from a config, with a keyword registry in place of the broker."""
    def build(config: dict[str, Any]) -> Any:
        daemon = bmc_daemon.BmcDaemon.from_config(config)
        daemon.libby = SimpleNamespace(keyword_registry=KeywordRegistry())
        return daemon

    return build


@pytest.fixture
def started(make_daemon: Callable[[dict[str, Any]], Any],
            bmc_config: dict[str, Any]) -> Iterator[Started]:
    """A started daemon and its keywords by name; it is stopped afterwards."""
    daemon = make_daemon(bmc_config)
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.on_stop()


@pytest.fixture
def started_without_card(make_daemon: Callable[[dict[str, Any]], Any],
                         bmc_config: dict[str, Any], cards: pathlib.Path) -> Iterator[Started]:
    """A daemon started while the card's device node is missing; it is stopped afterwards."""
    (cards / "bmc_mdrv0").unlink()
    daemon = make_daemon(bmc_config)
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.on_stop()
