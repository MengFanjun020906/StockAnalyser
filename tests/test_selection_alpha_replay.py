from datetime import date

import pytest

from scripts.selection_alpha_replay import aggregate, headlines, non_overlapping, outcome, replay


def test_non_overlapping_keeps_full_baskets_and_skips_exit_day():
    rows = [{"entry": start, "end": end} for start, end in [(3, 5), (1, 3), (1, 3), (4, 6)]]
    assert [row["entry"] for row in non_overlapping(rows)] == [1, 1, 4]


def test_watch_below_headline_stays_separate_and_repeated_picks_count_once():
    groups = headlines(
        "| 机会首选 | 000001 A |\n| 执行首选 | 000001 A（条件触发） |\n"
        "## 二、推荐排序\n| 可观察标的 | 600519 B |\n## 三、风险\n| 机会首选 | 000002 |"
    )
    assert groups["featured"] == {"000001"}
    assert groups["watch"] == {"600519"}
    assert groups["headline"] == {"000001", "600519"}
    assert headlines("| 首选标的 | 暂无可入手标的 |")["featured"] == set()


def test_adjusted_open_to_close_and_exact_index_dates():
    bars = {1: (100, 110, 90, 102, 1000, 1), 2: (50, 57, 45, 55, 900, 2)}
    index = {1: {"open": 200}, 2: {"close": 210}}
    result, error = outcome(bars, index, 1, 2)
    assert not error
    assert result["alpha_pp"] == pytest.approx(5)
    assert result["net_alpha_pp"] < result["alpha_pp"]
    assert outcome(bars, index, 1, 3)[1] == "missing_bar"
    bars[2] = (55, 55, 55, 55, 900, 2)
    assert outcome(bars, index, 1, 2)[1] == "one_price_endpoint"


def test_weekend_and_friday_share_next_open_and_do_not_double_count(monkeypatch):
    days = [date(2026, 6, day) for day in (5, 8, 9)]
    index = {day: {"open": 100, "close": 100} for day in days}
    prices = {day: (100, 120, 90, 110, 1000, 1) for day in days}
    monkeypatch.setattr("scripts.selection_alpha_replay._prices", lambda *args: prices)
    groups = headlines("| 机会首选 | 000001 |")
    groups["pool"] = {"000001", "000002"}
    result = replay(None, [("a", days[0], groups), ("b", date(2026, 6, 7), groups)], index)
    assert len(result["2"]["rows"]) == 2
    assert result["2"]["paired_pp"]["featured_minus_remaining_pool"]["days"] == 1
    assert result["2"]["rows"][0]["entry"] == "2026-06-08"
    assert result["2"]["rows"][0]["end"] == "2026-06-09"
    assert result["5"]["missing"]["immature_or_uncovered_reports"] == 2


def test_equal_day_weight_and_best_day_stress():
    rows = [dict(entry=day, code=code, return_pct=value, index_pct=0, alpha_pp=value, net_alpha_pp=value)
            for day, code, value in [("a", "x", 10), ("a", "y", 10), ("b", "z", -2)]]
    result = aggregate(rows)
    assert result["alpha_pp"] == 4
    assert result["without_best_day_pp"] == -2
