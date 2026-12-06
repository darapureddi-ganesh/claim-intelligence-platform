import datetime as dt

from src.docreview.rules.dates import parse_date, whole_months


def test_parse_accepted_formats():
    assert parse_date("09-02-2026") == dt.date(2026, 2, 9)
    assert parse_date("09/02/2026") == dt.date(2026, 2, 9)


def test_parse_rejects_everything_else():
    for s in ("2026-02-09", "9-2-2026", "31-02-2026", "Feb 9 2026", "", None):
        assert parse_date(s) is None, s


def test_whole_months():
    # claim 2: inception 15-01-2025, admission 09-02-2026 -> 12 (SPEC 7.2)
    assert whole_months(dt.date(2025, 1, 15), dt.date(2026, 2, 9)) == 12
    assert whole_months(dt.date(2025, 1, 15), dt.date(2026, 2, 15)) == 13
    assert whole_months(dt.date(2025, 1, 15), dt.date(2025, 1, 20)) == 0
