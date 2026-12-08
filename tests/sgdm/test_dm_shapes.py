"""Tests for the DM daemon's versioned and saved shapes."""
import json
from pathlib import Path

import numpy as np
import pytest
from bmc_dm import ActuatorMap
from dm_shapes import ShapeStore

KILO = ActuatorMap.circular(28)


def _surface(value: float) -> np.ndarray:
    return np.where(KILO.mask, value, 0.0)


@pytest.fixture(name="store")
def fixture_store(tmp_path: Path) -> ShapeStore:
    """A store with one versioned .npy and one versioned .txt shape, and no saved ones."""
    versioned = tmp_path / "versioned"
    versioned.mkdir()
    np.save(versioned / "tilt.npy", _surface(0.3))
    np.savetxt(versioned / "piston.txt", np.full(648, 0.2))
    return ShapeStore(KILO, versioned, tmp_path / "saved")


def test_names_and_read(store: ShapeStore) -> None:
    """Both formats read as surfaces; a missing saved folder has no shapes."""
    assert store.names() == ["piston", "tilt"]
    np.testing.assert_allclose(store.read("piston"), _surface(0.2))
    with pytest.raises(ValueError, match=r"no shape 'tip'; shapes are \['piston', 'tilt'\]"):
        store.read("tip")


def test_save_writes_the_surface_and_its_sidecar(store: ShapeStore) -> None:
    """A saved shape reads back and its sidecar is beside it."""
    path = store.save("aligned", _surface(0.4), {"note": "after alignment"})
    assert path == store.saved / "aligned.npy"
    np.testing.assert_allclose(store.read("aligned"), _surface(0.4))
    sidecar = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    assert sidecar == {"note": "after alignment"}
    assert store.names() == ["aligned", "piston", "tilt"]


@pytest.mark.parametrize(("name", "message"), [
    ("tilt", "exists already"),
    ("bad name", "letters, digits"),
    ("../escape", "letters, digits"),
    ("", "letters, digits"),
])
def test_save_refuses_names(store: ShapeStore, name: str, message: str) -> None:
    """Names a folder has, or that are not a plain file name, are refused."""
    assert message in (store.check_new_name(name) or "")
    with pytest.raises(ValueError, match=message):
        store.save(name, _surface(0.1), {})
    assert not store.saved.exists()


def test_promoted_shape_in_both_folders(store: ShapeStore) -> None:
    """A name in both folders is used while the surfaces agree, and refused once they do not."""
    store.saved.mkdir()
    np.save(store.saved / "tilt.npy", _surface(0.3))
    assert store.names() == ["piston", "tilt"]
    np.testing.assert_allclose(store.read("tilt"), _surface(0.3))
    np.save(store.saved / "tilt.npy", _surface(0.31))
    with pytest.raises(ValueError, match="differs between"):
        store.read("tilt")


def test_two_files_with_one_name_are_refused(store: ShapeStore) -> None:
    """A .npy and a .txt with one name in a folder make the name ambiguous."""
    assert store.versioned is not None
    np.savetxt(store.versioned / "tilt.txt", np.full(648, 0.3))
    with pytest.raises(ValueError, match="share a name"):
        store.names()
