"""Where a message is delivered, as an interface (like `LLMProvider` for the language models).

A sender only knows `Channel`; which channels get the messages is decided once, where they are created
(`scripts/vn_stock_decision_notify.py`). To add one (email, Slack, ...), subclass `Channel` in this package and export
it in `__init__.py`. A message is plain text of any length: a channel with markup or a size limit handles it itself.
"""

import sys
from abc import ABC, abstractmethod


class ChannelError(RuntimeError):
    """The channel did not take the message. Its text never quotes the message or a secret: the job logs are public."""


class Channel(ABC):
    name: str

    @abstractmethod
    def send(self, text: str) -> None:
        """Deliver `text`. Raises ChannelError when it was not delivered."""


def send_all(channels: list[Channel], text: str) -> list[str]:
    """Deliver `text` to every channel; a channel that fails does not stop the others. Returns the failures, one
    `"<channel>: <error>"` each (empty: all delivered)."""
    failures = []
    for channel in channels:
        try:
            channel.send(text)
        except ChannelError as error:
            failures.append(f"{channel.name}: {error}")
    return failures


class Console(Channel):
    """Prints the message: a local preview without sending anything. Never in the workflow, its log is public."""

    name = "console"

    def send(self, text: str) -> None:
        sys.stdout.write(text + "\n\n")
