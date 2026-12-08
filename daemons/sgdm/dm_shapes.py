"""Named mirror shapes for the BMC DM daemon: versioned ones and ones saved on the host.

Versioned shapes ship in the driver's config folder (configs/sight/shapes/) and change only
through git. The daemon saves shapes into a folder of its own on the host, each a .npy
surface with a .json sidecar saying where it came from; keepers are promoted to the
versioned folder at a versioning pass. A promoted shape may still have its saved copy, so a
name in both folders is used only while the two hold the same surface.
"""
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

import numpy as np
from bmc_dm import SHAPE_SUFFIXES, ActuatorMap, FloatArray, read_shape

NAME_PATTERN: Final = re.compile(r"[A-Za-z0-9_-]+")
SAVED_SUFFIX: Final = ".npy"
SIDECAR_SUFFIX: Final = ".json"


def shape_files(folder: Path | None) -> dict[str, Path]:
    """Return the .npy and .txt files in folder by name; a missing folder has none.

    Raises:
        ValueError: if two files share a name
    """
    if folder is None or not folder.is_dir():
        return {}
    files: dict[str, Path] = {}
    for path in sorted(folder.iterdir()):
        if path.suffix not in SHAPE_SUFFIXES or not path.is_file():
            continue
        if path.stem in files:
            raise ValueError(f"shapes {files[path.stem]} and {path} share a name")
        files[path.stem] = path
    return files


@dataclass(frozen=True)
class ShapeStore:
    """The versioned and saved shape folders, read on every use so new files show at once."""

    actuator_map: ActuatorMap
    versioned: Path | None
    saved: Path

    def names(self) -> list[str]:
        """Return every shape name in either folder."""
        return sorted(shape_files(self.versioned).keys() | shape_files(self.saved).keys())

    def read(self, name: str) -> FloatArray:
        """Return a shape's surface.

        Raises:
            ValueError: if there is no such shape, its file is invalid, or the two folders
                hold different shapes under the name
        """
        paths = [path for path in (shape_files(self.versioned).get(name),
                                   shape_files(self.saved).get(name)) if path is not None]
        if not paths:
            raise ValueError(f"no shape {name!r}; shapes are {self.names()}")
        surfaces = [read_shape(path, self.actuator_map) for path in paths]
        if len(surfaces) == 2 and not np.array_equal(surfaces[0], surfaces[1]):
            raise ValueError(f"shape {name!r} differs between {paths[0]} and {paths[1]}; "
                             "remove or rename the saved copy")
        return surfaces[0]

    def check_new_name(self, name: str) -> str | None:
        """Return why a shape cannot be saved under name, or None."""
        if not NAME_PATTERN.fullmatch(name):
            return f"shape name {name!r} must be letters, digits, '_' or '-'"
        if name in self.names():
            return f"shape {name!r} exists already"
        return None

    def save(self, name: str, surface: FloatArray, sidecar: Mapping[str, Any]) -> Path:
        """Save a surface and its sidecar under a new name; return the surface's path.

        Raises:
            ValueError: if the name is invalid or taken
            OSError: if the files cannot be written
        """
        if problem := self.check_new_name(name):
            raise ValueError(problem)
        self.saved.mkdir(parents=True, exist_ok=True)
        path = self.saved / f"{name}{SAVED_SUFFIX}"
        # Exclusive creation, so a shape saved meanwhile is never overwritten
        with path.open("xb") as file:
            np.save(file, surface)
        path.with_suffix(SIDECAR_SUFFIX).write_text(json.dumps(dict(sidecar), indent=2) + "\n",
                                                   encoding="utf-8")
        return path
