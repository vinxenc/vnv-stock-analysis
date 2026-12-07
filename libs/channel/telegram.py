"""A Telegram channel through the Bot API: `sendMessage` as plain text (no `parse_mode`, so nothing to escape), and
`sendDocument` for a file."""

import json
import mimetypes
import os
import time

import niquests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exception

from .base import Channel, ChannelError

URL = "https://api.telegram.org/bot{token}/{method}"  # the token is in the URL: never log it
LIMIT = 4000  # characters of one message: the API takes 4096 "after entities parsing", the rest is margin
PACE = 3  # seconds between two messages (a file is one): a bot may send 20 a minute to one group
TIMEOUT = 30  # seconds
RETRY_WAIT = 5  # seconds before the one retry, unless Telegram says how long (`parameters.retry_after`)
MAX_RETRY_WAIT = 60  # a longer wait is not worth the job's time


class TransientChannelError(ChannelError):
    """A network error, a 429 or a 5xx: worth one more try."""

    def __init__(self, message: str, retry_after: float = RETRY_WAIT) -> None:
        super().__init__(message)
        self.retry_after = retry_after


def split(text: str, limit: int = LIMIT) -> list[str]:
    """`text` in pieces of at most `limit` characters, cut between lines; a longer line is cut where it must be."""
    pieces: list[str] = []
    for line in text.split("\n"):
        while len(line) > limit:
            pieces.append(line[:limit])
            line = line[limit:]
        if pieces and len(pieces[-1]) + 1 + len(line) <= limit:
            pieces[-1] += "\n" + line
        else:
            pieces.append(line)
    return [piece for piece in pieces if piece.strip()]  # the API refuses an empty text


class Telegram(Channel):
    name = "telegram"

    def __init__(self, token: str | None = None, chat_id: str | None = None) -> None:
        # an unset GitHub secret arrives as an empty string: refuse it here, not as a 404 on the first message
        self.token = token or os.environ.get("TELEGRAM_BOT_TOKEN")
        self.chat_id = chat_id or os.environ.get("TELEGRAM_CHAT_ID")
        if not self.token or not self.chat_id:
            raise ChannelError("telegram: $TELEGRAM_BOT_TOKEN and $TELEGRAM_CHAT_ID must both be set")
        self._next = 0.0  # time.monotonic() before which the next message waits

    def send(self, text: str) -> None:
        for piece in split(text):
            payload = {"chat_id": self.chat_id, "text": piece, "link_preview_options": {"is_disabled": True}}
            self._paced("sendMessage", json=payload)

    def send_file(self, name: str, content: bytes, caption: str) -> None:
        """A document (up to 50 MB through the Bot API); the caption is plain text, at most 1024 characters."""
        self._paced(
            "sendDocument",
            data={"chat_id": self.chat_id, "caption": caption},
            files={"document": (name, content, mimetypes.guess_type(name)[0])},
        )

    def _paced(self, method: str, **request: object) -> None:
        time.sleep(max(0.0, self._next - time.monotonic()))
        self._post(method, **request)
        self._next = time.monotonic() + PACE

    @retry(
        retry=retry_if_exception_type(TransientChannelError),
        stop=stop_after_attempt(2),
        wait=wait_exception(lambda error: error.retry_after),
        reraise=True,
    )
    def _post(self, method: str, **request: object) -> None:
        try:
            response = niquests.post(URL.format(token=self.token, method=method), **request, timeout=TIMEOUT)
        except niquests.RequestException as error:
            raise TransientChannelError(f"telegram: {type(error).__name__}") from None  # its message has the URL
        try:
            body = json.loads(response.content or b"")
        except ValueError:
            body = None
        body = body if isinstance(body, dict) else {}
        if response.status_code < 400 and body.get("ok") is True:
            return
        code = body.get("error_code", response.status_code)
        message = f"telegram: HTTP {response.status_code}, error {code}: {str(body.get('description'))[:200]}"
        if isinstance(code, int) and (code == 429 or code >= 500):
            parameters = body.get("parameters")
            wait = parameters.get("retry_after") if isinstance(parameters, dict) else None
            raise TransientChannelError(message, min(wait, MAX_RETRY_WAIT) if isinstance(wait, int) else RETRY_WAIT)
        raise ChannelError(message)
