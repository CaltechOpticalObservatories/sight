"""Tests for the atlas profile that shows the Nuvu camera stream."""
import pathlib

import yaml
from atlas.config import loader

PROFILE = "sight_wfs"
WFS_CONFIG = pathlib.Path(__file__).parents[2] / "config" / "sg" / "sg_wfs.yaml"


def test_profile_is_found_through_the_entry_point() -> None:
    """The installed sight package offers sight_wfs to atlas."""
    assert PROFILE in loader.available_profiles()


def test_profile_follows_the_daemon_stream() -> None:
    """The profile reads the stream the wfs daemon's grabber writes."""
    config = loader.load_config(profile=PROFILE)
    daemon_stream = yaml.safe_load(WFS_CONFIG.read_text())["grabber"]["stream"]

    assert config.tools.shm.enabled
    assert config.tools.shm.segment_name == daemon_stream
    # Empty resolves MILK_SHM_DIR, then /milk/shm, the same lookup the daemon uses
    assert config.tools.shm.shm_dir == ""
