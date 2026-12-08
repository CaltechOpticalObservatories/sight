"""Tests for what the DM daemon sends: shapes, pokes, Zernikes, patterns and routine steps."""
import json
from pathlib import Path
from typing import Any

import bmc_dm
import dm_shapes
import numpy as np
import pytest
from bmc_dm import ActuatorMap
from dm_shapes import (
    ShapeStore,
    build_routine,
    parse_terms,
    pattern_surface,
    poke_surface,
    zernike_surface,
)

KILO = ActuatorMap.circular(28)
BIAS = np.where(KILO.mask, 0.4, 0.0)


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


def test_parse_terms() -> None:
    """Terms are 'index,amplitude' separated by ';', with spaces and a trailing ';' allowed."""
    assert parse_terms("12,0.1; 30,-0.05;", "actuator") == [(12, 0.1), (30, -0.05)]


@pytest.mark.parametrize("text", ["", ";", "12", "12,0.1,3", "a,0.1", "1.5,0.1", "12,x"])
def test_parse_terms_refuses(text: str) -> None:
    """Missing, short, long or non-numeric terms are refused, naming what was expected."""
    with pytest.raises(ValueError, match="actuator,amplitude"):
        parse_terms(text, "actuator")


def test_poke_surface_adds_each_term() -> None:
    """Each actuator gets its amplitude, repeated ones summed."""
    vector = KILO.to_vector(poke_surface(KILO, [(5, 0.1), (5, 0.05), (600, -0.2)]))
    assert vector[5] == pytest.approx(0.15) and vector[600] == pytest.approx(-0.2)
    assert np.count_nonzero(vector) == 2
    with pytest.raises(ValueError, match="actuator 648 is not 0 to 647"):
        poke_surface(KILO, [(648, 0.1)])


def test_zernike_surface_sums_the_basis(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each Noll index picks its basis term, scaled by its amplitude."""
    basis = np.arange(5 * 28 * 28, dtype=np.float64).reshape(5, 28, 28)
    monkeypatch.setattr(bmc_dm, "zernike_basis", lambda _map, max_noll: basis[:max_noll])
    surface = zernike_surface(KILO, [(2, 0.5), (5, -1.0)])
    np.testing.assert_allclose(surface, 0.5 * basis[1] - basis[4])
    with pytest.raises(ValueError, match="Noll indices start at 1"):
        zernike_surface(KILO, [(0, 0.1)])


def test_zernike_without_poppy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without poppy the error names the extra to install."""
    def missing(_map: ActuatorMap, _max_noll: int) -> None:
        raise ModuleNotFoundError("No module named 'poppy'")
    monkeypatch.setattr(bmc_dm, "zernike_basis", missing)
    with pytest.raises(RuntimeError, match="--extra zernike"):
        zernike_surface(KILO, [(4, 0.1)])


def test_pattern_surface_scales_the_driver_pattern() -> None:
    """A named pattern is the driver's function times amplitude, called with parameters."""
    surface = pattern_surface(KILO, "grid", 0.2, {"row": 1, "column": 2, "spacing": 4})
    np.testing.assert_allclose(surface, 0.2 * bmc_dm.grid(KILO, 1, 2, 4))
    assert set(dm_shapes.PATTERNS) == {"grid", "rows", "columns", "crosshair", "letter_f",
                                         "edge"}


@pytest.mark.parametrize(("name", "parameters", "message"), [
    ("sine", {}, "no pattern 'sine'"),
    ("grid", {}, "pattern grid parameters"),
    ("crosshair", {"thickness": 2}, "pattern crosshair parameters"),
    ("rows", {"indices": [40]}, "pattern rows parameters"),
    ("grid", {"row": 0, "column": 0, "spacing": 0}, "spacing >= 1"),
])
def test_pattern_surface_refuses(name: str, parameters: dict[str, Any], message: str) -> None:
    """Unknown patterns and missing, unknown or out-of-range parameters are refused."""
    with pytest.raises(ValueError, match=message):
        pattern_surface(KILO, name, 0.1, parameters)


def test_flash_edge_alternates_two_edge_sets_on_the_bias() -> None:
    """Steps alternate the two interleaved edge sets at the default -0.05, held for pause_s."""
    routine = build_routine(KILO, BIAS, "inst", "flash_edge", {"iterations": 3, "pause_s": 0.5})
    assert len(routine.steps) == 6 and routine.hold_s == 0.5
    first, second = (KILO.to_vector(BIAS + -0.05 * bmc_dm.edge(KILO, start, 3))
                     for start in (0, 1))
    for index, step in enumerate(routine.steps):
        np.testing.assert_allclose(step, first if index % 2 == 0 else second)
    np.testing.assert_allclose(routine.bias, KILO.to_vector(BIAS))
    assert routine.description == "routine flash_edge {'iterations': 3, 'pause_s': 0.5} on inst"


def test_turbulence_repeats_with_a_seed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Random Zernike sums on the bias, rate_hz per second; one seed gives one run."""
    pistons = np.stack([np.where(KILO.mask, 1.0 + k, 0.0) for k in range(4)])
    monkeypatch.setattr(bmc_dm, "zernike_basis", lambda _map, max_noll: pistons[:max_noll])
    parameters: dict[str, Any] = {"nolls": [2, 4], "amplitudes": 0.01, "rate_hz": 10.0,
                                  "duration_s": 2.0, "seed": 7}
    first = build_routine(KILO, BIAS, "inst", "turbulence", parameters)
    again = build_routine(KILO, BIAS, "inst", "turbulence", parameters)
    assert len(first.steps) == 20 and first.hold_s == pytest.approx(0.1)
    for one, other in zip(first.steps, again.steps, strict=True):
        np.testing.assert_array_equal(one, other)
    assert np.std([step[0] for step in first.steps]) > 0


@pytest.mark.parametrize(("name", "parameters", "message"), [
    ("wiggle", {}, "no routine 'wiggle'"),
    ("flash_edge", {"speed": 2}, "routine flash_edge parameters"),
    ("flash_edge", {"iterations": 0}, "iterations >= 1"),
    ("turbulence", {}, "routine turbulence parameters"),
    ("turbulence", {"nolls": [4], "rate_hz": 0.0}, "rate_hz > 0"),
    ("turbulence", {"nolls": [4], "amplitudes": [0.1, 0.2]}, "one per Noll index"),
    ("flash_edge", {"iterations": 2000}, "more than 3000"),
])
def test_bad_routines(name: str, parameters: dict[str, Any], message: str) -> None:
    """Unknown routines, parameters and out-of-range values are refused before running."""
    with pytest.raises(ValueError, match=message):
        build_routine(KILO, BIAS, "inst", name, parameters)
