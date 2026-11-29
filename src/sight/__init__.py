"""SIGHT instrument control software."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    # Seen by IDEs and linters only; at runtime __getattr__ below imports lazily.
    from .daemon import SightDaemon
    from .driverdaemon import SightDriverDaemon

__all__ = ["SightDaemon", "SightDriverDaemon"]


def __getattr__(name):
    # Imported on first use rather than at package import, so that importing
    # sight (or a future sight.cli) does not pull in libby.
    if name == "SightDaemon":
        from .daemon import SightDaemon  # pylint: disable=import-outside-toplevel
        return SightDaemon
    if name == "SightDriverDaemon":
        from .driverdaemon import SightDriverDaemon  # pylint: disable=import-outside-toplevel
        return SightDriverDaemon
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
