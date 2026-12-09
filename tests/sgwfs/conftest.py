"""Fixtures for the sgwfs daemons: the Nuvu daemon wired to a fake camera and a fake edttake.

Streams go to a temporary MILK_SHM_DIR. The stream tests use libImageStreamIO at
IMAGESTREAMIO_LIBRARY or the MILK install path, and skip where it is not installed (CI).
"""
# pylint: disable=redefined-outer-name
import ctypes
import functools
import importlib.machinery
import importlib.util
import os
import pathlib
import stat
import sys
from collections.abc import Callable, Iterator
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from fake_camera import FRAME_SHAPE, FakeCamera
from fake_edttake import LIBRARY_ENV as FAKE_LIBRARY_ENV
from fake_edttake import LOG_ENV, SHAPE_ENV, shape_text
from image_stream import DEFAULT_LIBRARY, load_library
from keyword_client import Started, keywords
from libby.keyword_registry import KeywordRegistry
from nuvu_serial import NuvuSerialCamera

TEST_DIR = pathlib.Path(__file__).resolve().parent
DAEMON_DIR = TEST_DIR.parents[1] / "daemons" / "sgwfs"
LIBRARY_ENV = "IMAGESTREAMIO_LIBRARY"
EXECUTABLE_MODE = stat.S_IRWXU


@pytest.fixture(scope="session", autouse=True)
def milk_shm_dir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[pathlib.Path]:
    """Keep every stream of the session in a temporary directory.

    libImageStreamIO reads MILK_SHM_DIR once per process, so it is set before any test runs.
    """
    directory = tmp_path_factory.mktemp("milk_shm")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MILK_SHM_DIR", str(directory))
        yield directory


@pytest.fixture(scope="session")
def milk_library_path() -> str:
    """Path of the libImageStreamIO the tests use."""
    return os.environ.get(LIBRARY_ENV, DEFAULT_LIBRARY)


@pytest.fixture(scope="session")
def milk_library(milk_library_path: str) -> ctypes.CDLL:
    """libImageStreamIO; tests that need it skip where it is not installed."""
    try:
        library = load_library(milk_library_path)
    except OSError as error:
        pytest.skip(f"libImageStreamIO not available: {error}")
    return library


def load_daemon_script(name: str) -> ModuleType:
    """Import an extensionless daemon script from daemons/sgwfs."""
    # The script shares its name with the SDK driver package, so load it under another
    module_name = f"{name}_daemon"
    loader = importlib.machinery.SourceFileLoader(module_name, str(DAEMON_DIR / name))
    spec = importlib.util.spec_from_loader(module_name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.fixture
def fake_camera(nuvu_daemon: ModuleType, tmp_path: pathlib.Path,
                monkeypatch: pytest.MonkeyPatch) -> FakeCamera:
    """A powered, warm, idle camera on the serial line of every driver the daemon builds.

    The channel lock goes to a temporary directory.
    """
    fake = FakeCamera()
    monkeypatch.setattr(nuvu_daemon, "LOCK_DIRECTORY", tmp_path)
    monkeypatch.setattr(nuvu_daemon, "NuvuSerialCamera", functools.partial(
        NuvuSerialCamera, port_factory=lambda _board, _channel: fake))
    return fake


@pytest.fixture
def grabber_log(tmp_path: pathlib.Path, milk_library_path: str,
                monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """The fake edttake's log, with it set to make streams of the fake camera's size."""
    log = tmp_path / "edttake.log"
    log.touch()
    monkeypatch.setenv(LOG_ENV, str(log))
    monkeypatch.setenv(FAKE_LIBRARY_ENV, milk_library_path)
    monkeypatch.setenv(SHAPE_ENV, shape_text(FRAME_SHAPE))
    return log


@pytest.fixture
def fake_edttake(tmp_path: pathlib.Path,
                 grabber_log: pathlib.Path  # pylint: disable=unused-argument
                 ) -> pathlib.Path:
    """An executable that runs fake_edttake.py with this interpreter, as edttake is run."""
    script = tmp_path / "edttake"
    script.write_text(f"#!/bin/sh\nPYTHONPATH={DAEMON_DIR}:{TEST_DIR} exec {sys.executable} "
                      f"{TEST_DIR / 'fake_edttake.py'} \"$@\"\n", encoding="utf-8")
    script.chmod(EXECUTABLE_MODE)
    return script


@pytest.fixture
def nuvu_config(milk_library_path: str, fake_edttake: pathlib.Path,
                request: pytest.FixtureRequest) -> dict[str, Any]:
    """A daemon config like config/sgwfs/sgwfs_nuvu.yaml, with a stream of the test's own."""
    return {
        "peer_id": "nuvu",
        "group_id": "sgwfs",
        "hardware": {
            "expected_serial": "SN06283454", "board": 0, "channel": 0,
            "em_gain_limit": 1000, "em_gain_requires_cold": True, "em_gain_max_ccd_temp": -30.0,
            # A camera that is off fails to connect after this, so keep it short
            "timeout_s": 0.2,
        },
        "grabber": {"executable": str(fake_edttake), "library": milk_library_path,
                    "stream": f"t{abs(hash(request.node.name)) % 10**9}"},
    }


@pytest.fixture(scope="session")
def nuvu_daemon() -> ModuleType:
    """The Nuvu daemon script as a module, for tests that patch its constants."""
    return load_daemon_script("nuvu")


@pytest.fixture
def make_daemon(nuvu_daemon: ModuleType,
                fake_camera: FakeCamera  # pylint: disable=unused-argument
                ) -> Callable[[dict[str, Any]], Any]:
    """Build a NuvuDaemon from a config, with a keyword registry in place of the broker.

    Depends on fake_camera so every driver the daemon builds talks to the fake.
    """
    def build(config: dict[str, Any]) -> Any:
        daemon = nuvu_daemon.NuvuDaemon.from_config(config)
        daemon.libby = SimpleNamespace(keyword_registry=KeywordRegistry())
        return daemon

    return build


@pytest.fixture
def started(make_daemon: Callable[[dict[str, Any]], Any],
            nuvu_config: dict[str, Any]) -> Iterator[Started]:
    """A started daemon and its keywords by name; its monitor and grabber stop afterwards."""
    daemon = make_daemon(nuvu_config)
    daemon.on_start()
    yield daemon, keywords(daemon)
    daemon.monitor.stop()
    daemon.grabber.stop()
