"""Logging of refused keyword writes for the BMC DM daemon.

libby turns an exception from a keyword's setter into the client's error and logs nothing,
so a refusal would leave no trace in the daemon's log. RefusalLog stands in for the keyword
registry while the daemon registers its keywords and wraps each setter, action and validator
so every refusal is logged with its reason before libby returns it.
"""
import logging
from collections.abc import Callable, Mapping
from typing import Any, Final

from bmc_dm import DMError
from libby.keyword import Keyword
from libby.keyword_registry import KeywordRegistry

# What a refused keyword write raises; libby returns each to the client as its error
REFUSALS: Final = (ValueError, RuntimeError, TypeError, KeyError, OSError)


def _shown(values: tuple[Any, ...]) -> str:
    return f" {values[0]!r}" if values else ""


class RefusalLog:
    """Keyword registry front that logs each refused write before libby returns it.

    Annotations here avoid the builtin names, which the methods shadow in the class body.
    """

    def __init__(self, registry: KeywordRegistry, logger: logging.Logger) -> None:
        self._registry = registry
        self._logger = logger

    def bool(self, name: str, **options: Any) -> Keyword:
        """Register a bool keyword."""
        return self._registry.bool(name, **self._logged(name, options))

    def int(self, name: str, **options: Any) -> Keyword:
        """Register an int keyword."""
        return self._registry.int(name, **self._logged(name, options))

    def float(self, name: str, **options: Any) -> Keyword:
        """Register a float keyword."""
        return self._registry.float(name, **self._logged(name, options))

    def string(self, name: str, **options: Any) -> Keyword:
        """Register a string keyword."""
        return self._registry.string(name, **self._logged(name, options))

    def dict(self, name: str, **options: Any) -> Keyword:
        """Register a dict keyword."""
        return self._registry.dict(name, **self._logged(name, options))

    def trigger(self, name: str, **options: Any) -> Keyword:
        """Register a trigger keyword."""
        return self._registry.trigger(name, **self._logged(name, options))

    def _logged(self, name: str, options: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return the options with the setter, action and validator logging refusals."""
        logged = {**options}
        for role in ("setter", "action"):
            if (write := options.get(role)) is not None:
                logged[role] = self._write(name, write)
        if (validator := options.get("validator")) is not None:
            logged["validator"] = self._validate(name, validator)
        return logged

    def _write(self, name: str, write: Callable[..., None]) -> Callable[..., None]:
        def logged(*value: Any) -> None:
            try:
                write(*value)
            except DMError as error:
                self._logger.error("Failed %s%s: %s", name, _shown(value), error)
                raise
            except REFUSALS as error:
                self._logger.warning("Refused %s%s: %s", name, _shown(value), error)
                raise
        return logged

    def _validate(self, name: str,
                  validator: Callable[[Any], str | None]) -> Callable[[Any], str | None]:
        def logged(value: Any) -> str | None:
            if reason := validator(value):
                self._logger.warning("Refused %s %r: %s", name, value, reason)
            return reason
        return logged
