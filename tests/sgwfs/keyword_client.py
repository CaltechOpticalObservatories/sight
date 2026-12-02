"""Read and write libby keywords the way a client would, for daemon tests."""
from typing import Any

from libby.keyword import Keyword


def get(keyword: Keyword) -> Any:
    """Read a keyword; return its value."""
    reply = keyword.handle({})
    assert reply["ok"], reply
    return reply["value"]


def put(keyword: Keyword, value: Any) -> dict[str, Any]:
    """Write a keyword; return the reply."""
    reply: dict[str, Any] = keyword.handle({"value": value})
    return reply
