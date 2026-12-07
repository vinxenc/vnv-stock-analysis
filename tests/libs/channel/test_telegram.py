import json
from dataclasses import dataclass

import niquests
import pytest

from libs.channel import ChannelError, Telegram
from libs.channel.telegram import LIMIT, MAX_RETRY_WAIT, PACE, RETRY_WAIT, split

TOKEN = "123:secret-token"


@dataclass
class FakeResponse:
    status_code: int
    body: object = None

    @property
    def content(self) -> bytes:
        return self.body if isinstance(self.body, bytes) else json.dumps(self.body).encode()


OK = FakeResponse(200, {"ok": True, "result": {}})


def error(code: int, description: str = "Bad Request: chat not found", **parameters: int) -> FakeResponse:
    body = {"ok": False, "error_code": code, "description": description}
    return FakeResponse(code, body | ({"parameters": parameters} if parameters else {}))


class Calls(list):
    """Every `niquests.post` made; `responses` answers them in order; `slept` the waits (pacing and retries)."""

    responses: list
    slept: list[float]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    made = Calls()
    made.responses = []
    made.slept = []

    def post(url: str, **kwargs: object) -> FakeResponse:
        made.append({"url": url, **kwargs})
        response = made.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr("libs.channel.telegram.niquests.post", post)
    monkeypatch.setattr("libs.channel.telegram.time.sleep", made.slept.append)
    monkeypatch.setattr(Telegram._post.retry, "sleep", made.slept.append)
    return made


def test_sends_plain_text_to_the_chat(calls: Calls) -> None:
    calls.responses.append(OK)
    Telegram(TOKEN, "-1001").send("HPG 71.5 <b>")
    assert calls == [
        {
            "url": f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            "json": {"chat_id": "-1001", "text": "HPG 71.5 <b>", "link_preview_options": {"is_disabled": True}},
            "timeout": 30,
        }
    ]


def test_a_long_text_goes_in_pieces_paced(calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("libs.channel.telegram.time.monotonic", lambda: 100.0)
    calls.responses.extend([OK, OK])
    Telegram(TOKEN, "-1001").send("a" * LIMIT + "\nb")
    assert [call["json"]["text"] for call in calls] == ["a" * LIMIT, "b"]
    assert calls.slept == [0.0, PACE]


def test_a_file_is_a_document_paced_like_a_message(calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("libs.channel.telegram.time.monotonic", lambda: 100.0)
    calls.responses.extend([OK, OK])
    channel = Telegram(TOKEN, "-1001")
    channel.send("overview")
    channel.send_file("vnv-2026-12-07.html", b"<html>", "Điểm 20 phiên")
    assert calls[1] == {
        "url": f"https://api.telegram.org/bot{TOKEN}/sendDocument",
        "data": {"chat_id": "-1001", "caption": "Điểm 20 phiên"},
        "files": {"document": ("vnv-2026-12-07.html", b"<html>", "text/html")},
        "timeout": 30,
    }
    assert calls.slept == [0.0, PACE]


def test_split() -> None:
    assert split("a\nb\n\nc", limit=3) == ["a\nb", "\nc"]
    assert split("abcdefg\nh", limit=3) == ["abc", "def", "g\nh"]
    assert split("\n\n") == []


def test_reads_the_secrets_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-1001")
    channel = Telegram()
    assert (channel.token, channel.chat_id) == (TOKEN, "-1001")


def test_an_empty_secret_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "")  # an unset GitHub secret
    with pytest.raises(ChannelError, match="must both be set"):
        Telegram()


def test_an_api_error_is_not_retried(calls: Calls) -> None:
    calls.responses.append(error(400))
    with pytest.raises(ChannelError, match="HTTP 400, error 400: Bad Request: chat not found") as raised:
        Telegram(TOKEN, "-1001").send("x")
    assert len(calls) == 1
    assert TOKEN not in str(raised.value)


def test_a_429_waits_what_telegram_says_then_retries_once(calls: Calls) -> None:
    calls.responses.extend([error(429, "Too Many Requests", retry_after=7), OK])
    Telegram(TOKEN, "-1001").send("x")
    assert len(calls) == 2
    assert calls.slept[-1] == 7


def test_a_long_retry_after_is_capped_and_a_second_failure_raised(calls: Calls) -> None:
    calls.responses.extend([error(429, retry_after=3600), FakeResponse(502, b"<html>bad gateway</html>")])
    with pytest.raises(ChannelError, match="HTTP 502, error 502"):
        Telegram(TOKEN, "-1001").send("x")
    assert MAX_RETRY_WAIT in calls.slept


def test_a_network_error_never_shows_the_url(calls: Calls) -> None:
    calls.responses.extend([niquests.ConnectionError(f"https://api.telegram.org/bot{TOKEN}"), error(500)])
    with pytest.raises(ChannelError) as raised:
        Telegram(TOKEN, "-1001").send("x")
    assert RETRY_WAIT in calls.slept
    calls.responses.extend([niquests.Timeout(f"bot{TOKEN}")] * 2)
    with pytest.raises(ChannelError, match="telegram: Timeout") as raised:
        Telegram(TOKEN, "-1001").send("x")
    assert TOKEN not in str(raised.value)


def test_ok_false_with_http_200_is_an_error(calls: Calls) -> None:
    calls.responses.append(FakeResponse(200, ["not", "an", "object"]))
    with pytest.raises(ChannelError, match="HTTP 200, error 200"):
        Telegram(TOKEN, "-1001").send("x")
