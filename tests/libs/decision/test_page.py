import datetime as dt
import re

import pytest

from libs.decision.history import Grid, Row
from libs.decision.page import GREENS, legend, render, score_cell, trend, vote_cell

D1, D2 = dt.date(2026, 12, 2), dt.date(2026, 12, 3)


def test_the_legend_has_one_chip_per_band() -> None:
    labels = ["≥80", "70–80", "60–70", "50–60", "40–50", "30–40", "20–30", "&lt;20"]
    assert re.findall(r'">([^<]+)</span>', legend()) == labels


@pytest.mark.parametrize(
    ("scores", "arrow"),
    [
        ([50, 50, 50, 50, 50, 53], "up"),
        ([10, 50, 50, 50, 50, 50, 47], "down"),  # only the 5 sessions before count
        ([50, 50, 52], "flat"),
        ([70], "flat"),  # nothing to compare with
        ([0, 0, 70], "up"),  # not scored before: 0
    ],
)
def test_trend(scores: list[float | None], arrow: str) -> None:
    assert f'class="{arrow}"' in trend(scores)


def test_a_score_takes_the_band_the_message_gives_it() -> None:
    assert score_cell(79.96, "") == '<td class="c" style="background:#a99cf5;color:#1b1b1b">80</td>'  # purple, 🟣 80.0
    assert score_cell(59.6, "") == '<td class="c" style="background:#fde7a6;color:#1b1b1b">59</td>'  # yellow, 🟡 59.6
    assert score_cell(30.04, "") == '<td class="c" style="background:#c0583f;color:#fff">30</td>'  # dark brick
    assert score_cell(25, "") == '<td class="c" style="background:#9b1c1c;color:#fff">25</td>'  # dark red
    assert score_cell(0, " cut") == '<td class="c cut" style="background:#6cb8f6;color:#1b1b1b">0</td>'  # blue


def test_a_vote_is_one_bar_per_buy() -> None:
    assert vote_cell(0, " cut") == '<td class="e cut"></td>'
    three = vote_cell(3, "")
    assert ">▮▮▮</td>" in three and GREENS[2] in three and "color:#1b1b1b" in three
    assert GREENS[-1] in vote_cell(9, "") and "color:#fff" in vote_cell(9, "")


def test_the_page_shows_both_tables_and_marks_the_scale_change() -> None:
    rows = [Row("HPG", [60, 72], [0, 2]), Row("<b>", [0, 41], [0, 0])]
    page = render(Grid([D1, D2], {D2}, rows))
    assert page.startswith("<!DOCTYPE html>") and "<script" not in page
    assert "Phiên 03/12/2026 · 2 mã điểm cao nhất · 2 phiên" in page
    assert page.count("<table>") == 2 and page.count("<th class=cut>03/12</th>") == 2
    assert "vạch dọc tím" in page
    assert "GTGD" not in page
    assert "HOSE:HPG" in page and "&lt;b&gt;" in page and "<b>" not in page
    assert ">▮▮</td>" in page


def test_an_empty_grid_still_renders() -> None:
    page = render(Grid([], set(), []))
    assert "Không có phiên · 0 mã" in page and "vạch dọc tím" not in page
