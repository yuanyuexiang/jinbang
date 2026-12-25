"""投标业务时间按北京时间解释，保留与截止时刻的差，不能提前舍入。"""
from datetime import datetime

import pytest
from jb_store import Project
from jb_store.projects import days_left, sort_key


def test_deadline_precision_and_date_only():
    now = datetime(2026, 12, 25, 18)
    assert days_left("2026-12-25 17:30", now) == pytest.approx(-1 / 48)
    assert days_left("2026-12-26 09:00", now) == pytest.approx(15 / 24)
    assert days_left("2027-01-01 18:01", now) > 7
    assert days_left("2026-12-25 18:00", now) == 0
    for value in ("2026-12-25", "", "详见公告"):
        assert days_left(value, now) is None


def test_live_deadlines_precede_elapsed_and_unknown():
    now = datetime(2026, 12, 25, 18)
    items = ["2026-12-25", "2026-12-25 18:00", "2026-12-26 09:00"]
    rows = [Project(deadline=value, outcome="", updated_at=now) for value in items]
    assert [p.deadline for p in sorted(rows, key=lambda p: sort_key(p, now))] == items[::-1]
