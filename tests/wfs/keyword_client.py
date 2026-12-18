"""Read and write libby keywords the way a client would, for daemon tests."""
import time
from collections.abc import Callable
from typing import Any

from libby.keyword import Keyword

# A started daemon and its keywords by name
Started = tuple[Any, dict[str, Keyword]]
WAIT_S = 5.0
POLL_S = 0.01


def get(keyword: Keyword) -> Any:
    """Read a keyword; return its value."""
    reply = keyword.handle({})
    assert reply["ok"], reply
    return reply["value"]


def put(keyword: Keyword, value: Any) -> dict[str, Any]:
    """Write a keyword; return the reply."""
    reply: dict[str, Any] = keyword.handle({"value": value})
    return reply


def keywords(daemon: Any) -> dict[str, Keyword]:
    """Return the keywords a daemon registered, by name."""
    return {keyword.name: keyword for keyword in daemon.libby.keyword_registry.drain()}


def wait_for(condition: Callable[[], bool], what: str) -> None:
    """Poll condition until it holds; fail with what after a few seconds."""
    deadline = time.monotonic() + WAIT_S
    while not condition():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(POLL_S)
