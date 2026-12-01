import pytest

from libs.channel import Console, send_all
from tests.libs.channel.fakes import Fake


def test_a_failing_channel_does_not_stop_the_others() -> None:
    first, broken, last = Fake("a"), Fake("b", fail=True), Fake("c")
    assert send_all([first, broken, last], "hi") == ["b: down"]
    assert first.sent == last.sent == ["hi"]


def test_console_prints(capsys: pytest.CaptureFixture[str]) -> None:
    assert send_all([Console()], "hi") == []
    assert capsys.readouterr().out == "hi\n\n"
