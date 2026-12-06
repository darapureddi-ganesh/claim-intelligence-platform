"""Date parsing and month math for the rules (SPEC 5 and 7.2)."""

from __future__ import annotations

import datetime as dt
import re

_DATE = re.compile(r"(\d{2})[-/](\d{2})[-/](\d{4})")


def parse_date(s: str | None) -> dt.date | None:
    """DD-MM-YYYY or DD/MM/YYYY only. Anything else returns None (treated as low confidence)."""
    m = _DATE.fullmatch((s or "").strip())
    if not m:
        return None
    try:
        return dt.date(int(m[3]), int(m[2]), int(m[1]))
    except ValueError:  # e.g. 31-02-2026
        return None


def whole_months(start: dt.date, end: dt.date) -> int:
    """Completed months from start to end: 15-01-2025 -> 09-02-2026 is 12."""
    return (end.year - start.year) * 12 + (end.month - start.month) - (1 if end.day < start.day else 0)
