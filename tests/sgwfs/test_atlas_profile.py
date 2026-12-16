"""Tests for the atlas profile that shows the Nuvu camera stream."""
import pathlib

import yaml
from atlas.config import loader

PROFILE = "sight_nuvu"
NUVU_CONFIG = pathlib.Path(__file__).parents[2] / "config" / "sgwfs" / "sgwfs_nuvu.yaml"


def test_profile_is_found_through_the_entry_point() -> None:
    """The installed sight package offers sight_nuvu to atlas."""
    assert PROFILE in loader.available_profiles()


def test_profile_follows_the_daemon_stream() -> None:
    """The profile reads the stream the Nuvu daemon's grabber writes."""
    config = loader.load_config(profile=PROFILE)
    daemon_stream = yaml.safe_load(NUVU_CONFIG.read_text())["grabber"]["stream"]

    assert config.tools.shm.enabled
    assert config.tools.shm.segment_name == daemon_stream
    # Empty resolves MILK_SHM_DIR, then /milk/shm, the same lookup the daemon uses
    assert config.tools.shm.shm_dir == ""
