"""NYSE market clock pinned to America/New_York.

The app server runs in UTC (Streamlit Cloud), so ``date.today()`` can be a
day ahead of the trading calendar near midnight ET. Everything market-date
related should go through :func:`et_today` / :func:`et_now` instead.

Holiday and early-close dates are hardcoded from the NYSE Group 2026-2028
calendar (published Dec 23, 2025). Extend before 2028; dates outside the
table fall back to weekday-only logic, which is wrong on holidays — the
``calendar_covers`` helper lets callers/tests notice.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

PRE_OPEN = time(4, 0)        # pre-market session start (ET)
REGULAR_OPEN = time(9, 30)
REGULAR_CLOSE = time(16, 0)
EARLY_CLOSE = time(13, 0)
AFTER_CLOSE = time(20, 0)    # after-hours session end (ET)

# Full NYSE closures.
NYSE_HOLIDAYS: frozenset[date] = frozenset({
    # 2026
    date(2026, 1, 1),    # New Year's Day
    date(2026, 1, 19),   # Martin Luther King Jr. Day
    date(2026, 2, 16),   # Washington's Birthday
    date(2026, 4, 3),    # Good Friday
    date(2026, 5, 25),   # Memorial Day
    date(2026, 6, 19),   # Juneteenth
    date(2026, 7, 3),    # Independence Day (observed; Jul 4 is Saturday)
    date(2026, 9, 7),    # Labor Day
    date(2026, 11, 26),  # Thanksgiving
    date(2026, 12, 25),  # Christmas
    # 2027
    date(2027, 1, 1),    # New Year's Day
    date(2027, 1, 18),   # Martin Luther King Jr. Day
    date(2027, 2, 15),   # Washington's Birthday
    date(2027, 3, 26),   # Good Friday
    date(2027, 5, 31),   # Memorial Day
    date(2027, 6, 18),   # Juneteenth (observed; Jun 19 is Saturday)
    date(2027, 7, 5),    # Independence Day (observed; Jul 4 is Sunday)
    date(2027, 9, 6),    # Labor Day
    date(2027, 11, 25),  # Thanksgiving
    date(2027, 12, 24),  # Christmas (observed; Dec 25 is Saturday)
})

# 1:00 PM ET closes. 2027 has only one: Christmas Eve is the observed
# holiday itself, so there is no half day before it.
NYSE_EARLY_CLOSES: frozenset[date] = frozenset({
    date(2026, 11, 27),  # day after Thanksgiving
    date(2026, 12, 24),  # Christmas Eve
    date(2027, 11, 26),  # day after Thanksgiving
})

CALENDAR_YEARS = (2026, 2027)

MARKET_STATES = ("pre", "open", "after", "closed")


def et_now(now_utc: datetime | None = None) -> datetime:
    """Current time in America/New_York (aware)."""
    if now_utc is None:
        return datetime.now(ET)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    return now_utc.astimezone(ET)


def et_today(now_utc: datetime | None = None) -> date:
    """Today's date on the trading calendar (ET), not the server's."""
    return et_now(now_utc).date()


def calendar_covers(day: date) -> bool:
    return day.year in CALENDAR_YEARS


def is_trading_day(day: date) -> bool:
    return day.weekday() < 5 and day not in NYSE_HOLIDAYS


def session_close(day: date) -> time:
    return EARLY_CLOSE if day in NYSE_EARLY_CLOSES else REGULAR_CLOSE


def market_state(now_utc: datetime | None = None) -> str:
    """One of 'pre', 'open', 'after', 'closed' for the given instant."""
    now = et_now(now_utc)
    if not is_trading_day(now.date()):
        return "closed"
    t = now.time()
    close = session_close(now.date())
    if REGULAR_OPEN <= t < close:
        return "open"
    if PRE_OPEN <= t < REGULAR_OPEN:
        return "pre"
    # After-hours runs to 8 PM; on early-close days late sessions end 5 PM,
    # but quote display policy treats 1-8 PM the same, so keep one bound.
    if close <= t < AFTER_CLOSE:
        return "after"
    return "closed"


def is_market_open(now_utc: datetime | None = None) -> bool:
    return market_state(now_utc) == "open"


def next_trading_day(day: date) -> date:
    nxt = day + timedelta(days=1)
    while not is_trading_day(nxt):
        nxt += timedelta(days=1)
    return nxt


def previous_trading_day(day: date) -> date:
    prv = day - timedelta(days=1)
    while not is_trading_day(prv):
        prv -= timedelta(days=1)
    return prv


def last_completed_trading_day(now_utc: datetime | None = None) -> date:
    """Most recent day whose regular session has fully closed.

    During today's session (or pre-market) that is the previous trading
    day; after the close it is today. This is the newest date a daily
    bar can honestly carry.
    """
    now = et_now(now_utc)
    today = now.date()
    if is_trading_day(today) and now.time() >= session_close(today):
        return today
    return previous_trading_day(today)
