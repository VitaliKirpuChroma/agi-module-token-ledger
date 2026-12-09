"""Periods in local time: today, yesterday, the last 7 days, this or last
month, this year, everything, or a from-to range of dates."""

import datetime
from dataclasses import dataclass
from typing import Optional

from kit import ToolError

NAMES = ("today", "yesterday", "week", "month", "last_month", "year", "all")
PERIOD_HELP = ("today, yesterday, week (the last 7 days), month (this calendar month), last_month, year "
               "(this calendar year) or all")


@dataclass(frozen=True)
class Window:
    start: float
    end: float
    label: str
    name: str

    @property
    def first_day(self) -> datetime.date:
        return datetime.datetime.fromtimestamp(self.start).date()

    @property
    def last_day(self) -> datetime.date:
        return datetime.datetime.fromtimestamp(max(self.start, self.end - 1)).date()


def _midnight(day: datetime.date) -> float:
    return datetime.datetime.combine(day, datetime.time()).timestamp()


def _date(text: str, what: str) -> datetime.date:
    try:
        return datetime.date.fromisoformat(text.strip())
    except ValueError:
        raise ToolError(f"'{what}' must be a date like 2026-12-01 (got '{text}').") from None


def resolve(period: str = "week", start: str = "", end: str = "", now: Optional[float] = None,
            first: Optional[float] = None) -> Window:
    now = datetime.datetime.now().timestamp() if now is None else now
    today = datetime.datetime.fromtimestamp(now).date()
    if start or end:
        a = _date(start, "from") if start else (datetime.datetime.fromtimestamp(first).date() if first else today)
        b = _date(end, "to") if end else today
        if b < a:
            raise ToolError(f"'to' ({b}) is before 'from' ({a}).")
        label = f"{a:%b %d, %Y} to {b:%b %d, %Y}" if a != b else f"{a:%b %d, %Y}"
        return Window(_midnight(a), _midnight(b + datetime.timedelta(days=1)), label, "range")
    name = (period or "week").strip().lower()
    if name == "today":
        return Window(_midnight(today), now + 1, "Today", name)
    if name == "yesterday":
        y = today - datetime.timedelta(days=1)
        return Window(_midnight(y), _midnight(today), "Yesterday", name)
    if name == "week":
        return Window(_midnight(today - datetime.timedelta(days=6)), now + 1, "Last 7 days", name)
    if name == "month":
        return Window(_midnight(today.replace(day=1)), now + 1, f"{today:%B %Y}", name)
    if name == "last_month":
        end_day = today.replace(day=1)
        begin = (end_day - datetime.timedelta(days=1)).replace(day=1)
        return Window(_midnight(begin), _midnight(end_day), f"{begin:%B %Y}", name)
    if name == "year":
        return Window(_midnight(today.replace(month=1, day=1)), now + 1, f"{today:%Y}", name)
    if name == "all":
        return Window(0.0, now + 1, "All time", name)
    raise ToolError(f"Unknown period '{period}': use {PERIOD_HELP}, or from and to dates.")
