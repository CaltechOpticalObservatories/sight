"""Tests for nuvu_build/scripts/status.py, the read-only camera check, on the fake SDK."""
# pylint: disable=redefined-outer-name
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
from fake_sdk import FakeSdk, make_factory

SCRIPT = Path(__file__).resolve().parents[2] / "nuvu_build" / "scripts" / "status.py"


@pytest.fixture
def status(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """status.py as a module, writing its logs under a temporary directory."""
    # Loaded by path: a module named status on sys.path would shadow others
    spec = importlib.util.spec_from_file_location("nuvu_status_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "LOGS", tmp_path)
    monkeypatch.setattr(module, "LOCK_DIRECTORY", tmp_path)
    return module


def test_status_is_read_only(status: ModuleType, tmp_path: Path) -> None:
    """status.py sends no setters and ends disconnected with a JSON report."""
    fake = FakeSdk()
    assert status.main([], make_factory(fake)) == 0
    assert not fake.setters()
    assert fake.names()[-1] == "ncCamClose"
    report = json.loads(next(tmp_path.glob("status_*.json")).read_text())
    assert report["identity"]["serial"] == "SN06283454"
    assert report["safe_shutdown_c"] == -60.0
    assert report["temperatures_c"]["ccd"] == 22.0
    assert report["grabber_buffer_bytes_lines"] == [256, 128]
    assert report["grabber_data_region"] == [0, 0, 128, 128]
    assert report["readout_pixel_depth_bits"] == 16
    assert report["readout_taps"] == 1
    assert report["camera_link_mode"] == "base"


def test_status_refused_while_the_channel_is_held(status: ModuleType, tmp_path: Path,
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    """With the daemon connected (holding the lock) the SDK is never loaded."""
    fake = FakeSdk()
    with status.ChannelLock(0, 0, tmp_path):
        assert status.main([], make_factory(fake)) == 1
    assert not fake.names()
    assert "disconnect or stop the daemon first" in capsys.readouterr().out


@pytest.mark.parametrize("cameras, open_fails", [(0, False), (1, True)])
def test_status_fails_cleanly(status: ModuleType, cameras: int, open_fails: bool) -> None:
    """No camera, or one that does not open, gives exit 1 with no setters and no traceback."""
    fake = FakeSdk(cameras=cameras)
    fake.open_fails = open_fails
    assert status.main([], make_factory(fake)) == 1
    assert not fake.setters()
    if not cameras:
        assert "ncCamOpen" not in fake.names()
