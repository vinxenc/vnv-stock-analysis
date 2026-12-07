"""Where a message is delivered, as an interface (like `LLMProvider` for the language models).

A sender only knows `Channel`; which channels get the messages is decided once, where they are created
(`scripts/vn_stock_decision_notify.py`). To add one (email, Slack, ...), subclass `Channel` in this package and export
it in `__init__.py`. A message is plain text of any length: a channel with markup or a size limit handles it itself. A
file is a name and its bytes, with a short caption (the daily HTML report, docs/plans/daily-html-report.md).
"""

import sys
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path


class ChannelError(RuntimeError):
    """The channel did not take the message. Its text never quotes the message or a secret: the job logs are public."""


class Channel(ABC):
    name: str

    @abstractmethod
    def send(self, text: str) -> None:
        """Deliver `text`. Raises ChannelError when it was not delivered."""

    @abstractmethod
    def send_file(self, name: str, content: bytes, caption: str) -> None:
        """Deliver the file `name` with its caption. Raises ChannelError when it was not delivered."""


def send_all(channels: list[Channel], text: str) -> list[str]:
    """Deliver `text` to every channel; a channel that fails does not stop the others. Returns the failures, one
    `"<channel>: <error>"` each (empty: all delivered)."""
    return _each(channels, lambda channel: channel.send(text))


def send_file_all(channels: list[Channel], name: str, content: bytes, caption: str) -> list[str]:
    """`send_all` for a file."""
    return _each(channels, lambda channel: channel.send_file(name, content, caption))


def _each(channels: list[Channel], deliver: Callable[[Channel], None]) -> list[str]:
    failures = []
    for channel in channels:
        try:
            deliver(channel)
        except ChannelError as error:
            failures.append(f"{channel.name}: {error}")
    return failures


class Console(Channel):
    """Prints the message: a local preview without sending anything. Never in the workflow, its log is public."""

    name = "console"

    def send(self, text: str) -> None:
        sys.stdout.write(text + "\n\n")

    def send_file(self, name: str, content: bytes, caption: str) -> None:
        """Writes it under `out/` (git-ignored) and prints where."""
        path = Path("out") / name
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        except OSError as error:  # a ChannelError, so the next channels still get the file
            raise ChannelError(f"cannot write {path}: {type(error).__name__}") from None
        sys.stdout.write(f"[{path}] {caption}\n\n")
