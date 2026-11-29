"""Cron expressions for the `schedule` trigger.

Pure and dependency-free: five fields (minute hour day-of-month month
day-of-week) in UTC, each `*`, a number, a range `a-b`, a list `a,b`, or any
of those with a step `/n`. Day-of-week is 0-6 with 0 (and 7) Sunday. As in
cron, when both day-of-month and day-of-week are restricted a time matching
either fires.

civex never runs a schedule by itself: a host calls `next_after` from its own
tick. A project on a device ignores the trigger.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
_NAMES = ("minute", "hour", "day of month", "month", "day of week")


def _field(text: str, lo: int, hi: int, name: str) -> frozenset[int]:
    out: set[int] = set()
    for part in text.split(","):
        base, _, step_text = part.partition("/")
        step = 1
        if step_text:
            if not step_text.isdigit() or int(step_text) < 1:
                raise ValueError(f"cron {name}: bad step '{step_text}'")
            step = int(step_text)
        if base == "*":
            start, end = lo, hi
        else:
            a, _, b = base.partition("-")
            if not a.isdigit() or (b and not b.isdigit()):
                raise ValueError(f"cron {name}: can't read '{part}'")
            start = int(a)
            end = int(b) if b else (hi if step_text else start)
        if not (lo <= start <= hi and lo <= end <= hi and start <= end):
            raise ValueError(f"cron {name}: '{part}' is outside {lo}-{hi}")
        out.update(range(start, end + 1, step))
    return frozenset(out)


class Cron:
    def __init__(self, expression: str) -> None:
        parts = expression.split()
        if len(parts) != 5:
            raise ValueError(
                "a cron schedule has five fields: minute hour day-of-month month "
                f"day-of-week (got {len(parts)})"
            )
        sets = [
            _field(p, lo, hi, name) for p, (lo, hi), name in zip(parts, _RANGES, _NAMES)
        ]
        self.minutes, self.hours, self.days, self.months, dows = sets
        self.weekdays = frozenset(d % 7 for d in dows)
        self._any_day = parts[2].startswith("*")
        self._any_weekday = parts[4].startswith("*")

    def _day_ok(self, t: datetime) -> bool:
        dom = t.day in self.days
        dow = (t.weekday() + 1) % 7 in self.weekdays  # Python Monday=0 -> cron Sunday=0
        if self._any_day or self._any_weekday:
            return dom and dow
        return dom or dow

    def matches(self, t: datetime) -> bool:
        return (
            t.minute in self.minutes
            and t.hour in self.hours
            and t.month in self.months
            and self._day_ok(t)
        )

    def next_after(self, after: datetime) -> datetime:
        """The first matching minute strictly after `after` (UTC; a naive time
        is taken as UTC)."""
        t = after.astimezone(timezone.utc) if after.tzinfo else after
        t = t.replace(second=0, microsecond=0, tzinfo=timezone.utc) + timedelta(
            minutes=1
        )
        limit = t + timedelta(days=366 * 5)
        while t < limit:
            if t.month not in self.months or not self._day_ok(t):
                t = (t + timedelta(days=1)).replace(hour=0, minute=0)
            elif t.hour not in self.hours:
                t = (t + timedelta(hours=1)).replace(minute=0)
            elif t.minute not in self.minutes:
                t += timedelta(minutes=1)
            else:
                return t
        raise ValueError("this schedule never comes due")


def parse_cron(expression: str) -> Cron:
    return Cron(expression)
