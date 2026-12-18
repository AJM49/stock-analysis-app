"""Report-only data-quality checks for daily bars.

Used by the nightly refresh: checks run on each fetched history
before save, issues are logged/counted, and nothing is deleted,
blocked, or altered. A flagged bar is a prompt for a human look
(split not adjusted, provider glitch, halted name), not a verdict.

Gap detection uses the NYSE calendar in core.market_clock, which
only covers 2026-2027; earlier dates are skipped for gaps (holidays
unknown there would false-positive) while other checks still run.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

import pandas as pd

from core.market_clock import CALENDAR_YEARS, is_trading_day

logger = logging.getLogger(__name__)

JUMP_THRESHOLD_PCT = 40.0
MAX_GAP_EXAMPLES = 5


@dataclass
class DataQualityReport:
    ticker: str
    rows: int
    duplicate_dates: int = 0
    nonpositive_closes: int = 0
    zero_volume_days: int = 0
    large_jumps: list[dict] = field(default_factory=list)
    missing_trading_days: int = 0
    missing_examples: list[date] = field(default_factory=list)

    @property
    def issue_count(self) -> int:
        return (
            self.duplicate_dates
            + self.nonpositive_closes
            + self.zero_volume_days
            + len(self.large_jumps)
            + self.missing_trading_days
        )

    @property
    def clean(self) -> bool:
        return self.issue_count == 0

    def summary_line(self) -> str:
        if self.clean:
            return f"{self.ticker}: clean ({self.rows} bars)"
        parts = []
        if self.duplicate_dates:
            parts.append(f"{self.duplicate_dates} duplicate dates")
        if self.nonpositive_closes:
            parts.append(f"{self.nonpositive_closes} non-positive closes")
        if self.zero_volume_days:
            parts.append(f"{self.zero_volume_days} zero-volume days")
        for jump in self.large_jumps:
            parts.append(
                f"{jump['pct']:+.1f}% jump {jump['date']} "
                f"({jump['prev_close']} -> {jump['close']}, split suspect)"
            )
        if self.missing_trading_days:
            examples = ", ".join(str(d) for d in self.missing_examples)
            parts.append(
                f"{self.missing_trading_days} missing trading days ({examples})"
            )
        return f"{self.ticker}: " + "; ".join(parts)


def check_bars(ticker: str, frame: pd.DataFrame) -> DataQualityReport:
    """Run all checks on one ticker's bars. Never raises."""
    report = DataQualityReport(ticker=ticker, rows=0)
    try:
        if frame is None or frame.empty or "Date" not in frame.columns:
            return report
        data = frame.copy()
        data["Date"] = pd.to_datetime(data["Date"], errors="coerce")
        data = data.dropna(subset=["Date"]).sort_values("Date")
        report.rows = len(data)
        if data.empty:
            return report

        days = data["Date"].dt.date
        report.duplicate_dates = int(days.duplicated().sum())

        if "Close" in data.columns:
            closes = pd.to_numeric(data["Close"], errors="coerce")
            report.nonpositive_closes = int((closes <= 0).sum())
            prev = closes.shift(1)
            pct = (closes - prev) / prev * 100
            for idx in pct[pct.abs() > JUMP_THRESHOLD_PCT].index:
                report.large_jumps.append(
                    {
                        "date": data.loc[idx, "Date"].date(),
                        "pct": float(pct.loc[idx]),
                        "prev_close": float(prev.loc[idx]),
                        "close": float(closes.loc[idx]),
                    }
                )

        if "Volume" in data.columns:
            volumes = pd.to_numeric(data["Volume"], errors="coerce")
            trading = days.map(is_trading_day)
            report.zero_volume_days = int(
                ((volumes.fillna(0) <= 0) & trading).sum()
            )

        present = set(days)
        start = max(min(present), date(min(CALENDAR_YEARS), 1, 1))
        end = min(max(present), date(max(CALENDAR_YEARS), 12, 31))
        missing = []
        cursor = start
        while cursor <= end:
            if is_trading_day(cursor) and cursor not in present:
                missing.append(cursor)
            cursor += timedelta(days=1)
        report.missing_trading_days = len(missing)
        report.missing_examples = missing[:MAX_GAP_EXAMPLES]
    except Exception as error:  # report-only: never break the caller
        logger.warning("data-quality check failed for %s: %s", ticker, error)
    return report


def summarize_reports(reports: list[DataQualityReport]) -> dict:
    return {
        "tickers_checked": len(reports),
        "tickers_flagged": sum(1 for r in reports if not r.clean),
        "duplicate_dates": sum(r.duplicate_dates for r in reports),
        "nonpositive_closes": sum(r.nonpositive_closes for r in reports),
        "zero_volume_days": sum(r.zero_volume_days for r in reports),
        "large_jumps": sum(len(r.large_jumps) for r in reports),
        "missing_trading_days": sum(r.missing_trading_days for r in reports),
    }


def stale_backlog(
    summary: list[dict], *, today: date, stale_days: int
) -> dict:
    """Visibility only: how many cached tickers are stale, and the worst.

    Stale = newest bar older than ``stale_days`` (or unknown). Does
    not change refresh budget/schedule; that stays an owner decision.
    """
    stale = []
    for item in summary or []:
        if not isinstance(item, dict):
            continue
        symbol = str(item.get("ticker") or "").strip().upper()
        if not symbol:
            continue
        newest = item.get("newest_date")
        if isinstance(newest, str):
            try:
                newest = date.fromisoformat(newest[:10])
            except ValueError:
                newest = None
        elif newest is not None and not isinstance(newest, date):
            newest = getattr(newest, "date", lambda: None)()
        if newest is None or (today - newest).days > stale_days:
            stale.append((symbol, newest))
    dated = [(s, d) for s, d in stale if d is not None]
    oldest = min(dated, key=lambda pair: pair[1]) if dated else None
    return {
        "stale_count": len(stale),
        "total": len(summary or []),
        "oldest_ticker": oldest[0] if oldest else None,
        "oldest_date": oldest[1] if oldest else None,
    }
