from pathlib import Path

import pytest

from libs.channel import Console, send_all, send_file_all
from tests.libs.channel.fakes import Fake


def test_a_failing_channel_does_not_stop_the_others() -> None:
    first, broken, last = Fake("a"), Fake("b", fail=True), Fake("c")
    assert send_all([first, broken, last], "hi") == ["b: down"]
    assert first.sent == last.sent == ["hi"]


def test_a_file_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    good, broken = Fake("a"), Fake("b", fail=True)
    assert send_file_all([broken, good], "x.html", b"<html>", "cap") == ["b: down"]
    assert good.files == [("x.html", b"<html>", "cap")]
    monkeypatch.chdir(tmp_path)
    assert send_file_all([Console()], "x.html", b"<html>", "cap") == []
    assert (tmp_path / "out" / "x.html").read_bytes() == b"<html>"
    assert capsys.readouterr().out == "[out/x.html] cap\n\n"
    (tmp_path / "out").chmod(0o500)  # read-only: the write fails
    try:
        assert send_file_all([Console(), good], "y.html", b"<html>", "cap") == [
            "console: cannot write out/y.html: PermissionError"
        ]
    finally:
        (tmp_path / "out").chmod(0o700)
    assert good.files[-1] == ("y.html", b"<html>", "cap")  # the next channel still gets it


def test_console_prints(capsys: pytest.CaptureFixture[str]) -> None:
    assert send_all([Console()], "hi") == []
    assert capsys.readouterr().out == "hi\n\n"
