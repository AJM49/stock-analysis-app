"""Quota-aware nightly refresh of the market data cache.

Refreshes cached tickers in priority order (portfolio, watchlist, then
stalest-first) within a fixed provider-request budget, stopping
immediately on a quota/rate-limit error. Optionally prunes long-stale
cached tickers that are neither held nor watched.

Headless by design: reads DATABASE_URL and ALPHA_VANTAGE_API_KEY from
the environment and reuses the app's fetch/save code paths. Safe to
run from GitHub Actions or cron.

Examples:
    python scripts/refresh_market_cache.py --dry-run
    python scripts/refresh_market_cache.py --budget 20
    python scripts/refresh_market_cache.py --prune-stale-days 90 --dry-run
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.cache_policy import FRESH_CACHE_DAYS
from core.market_clock import et_today
from core.provider_errors import is_provider_quota_error

DEFAULT_BUDGET = 20


def _parse_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _clean(tickers) -> list[str]:
    seen: list[str] = []
    for ticker in tickers or []:
        symbol = str(ticker or "").strip().upper()
        if symbol and symbol not in seen:
            seen.append(symbol)
    return seen


def build_refresh_queue(
    summary: list[dict],
    portfolio_tickers,
    watchlist_tickers,
    *,
    today: date,
    fresh_days: int = FRESH_CACHE_DAYS,
) -> tuple[list[str], list[str]]:
    """Return (queue, skipped_fresh) in priority order.

    Portfolio tickers first, then watchlist, then remaining cached
    tickers stalest-first. Tickers whose newest cached date is within
    ``fresh_days`` of today are skipped as fresh. Portfolio/watchlist
    tickers missing from the cache are queued (they need seeding).
    """
    newest_by_ticker: dict[str, date | None] = {}
    for item in summary or []:
        if not isinstance(item, dict):
            continue
        symbol = str(item.get("ticker") or "").strip().upper()
        if symbol:
            newest_by_ticker[symbol] = _parse_date(item.get("newest_date"))

    def is_fresh(symbol: str) -> bool:
        newest = newest_by_ticker.get(symbol)
        return newest is not None and (today - newest).days <= fresh_days

    queue: list[str] = []
    skipped_fresh: list[str] = []

    def consider(symbol: str) -> None:
        if symbol in queue or symbol in skipped_fresh:
            return
        if is_fresh(symbol):
            skipped_fresh.append(symbol)
        else:
            queue.append(symbol)

    for symbol in _clean(portfolio_tickers):
        consider(symbol)
    for symbol in _clean(watchlist_tickers):
        consider(symbol)

    remaining = [
        symbol
        for symbol in newest_by_ticker
        if symbol not in queue and symbol not in skipped_fresh
    ]
    # Stalest first; unknown dates count as infinitely stale.
    remaining.sort(
        key=lambda s: (newest_by_ticker[s] is not None, newest_by_ticker[s] or date.min, s)
    )
    for symbol in remaining:
        consider(symbol)

    return queue, skipped_fresh


def select_prune_candidates(
    summary: list[dict],
    portfolio_tickers,
    watchlist_tickers,
    *,
    today: date,
    prune_stale_days: int,
) -> list[dict]:
    """Cached tickers safe to delete: not held/watched and long-stale."""
    protected = set(_clean(portfolio_tickers)) | set(_clean(watchlist_tickers))
    candidates = []
    for item in summary or []:
        if not isinstance(item, dict):
            continue
        symbol = str(item.get("ticker") or "").strip().upper()
        if not symbol or symbol in protected:
            continue
        newest = _parse_date(item.get("newest_date"))
        if newest is None or (today - newest).days > prune_stale_days:
            candidates.append(
                {
                    "ticker": symbol,
                    "row_count": int(item.get("row_count") or 0),
                    "newest_date": newest,
                }
            )
    candidates.sort(key=lambda c: c["ticker"])
    return candidates


def run_refresh(queue: list[str], *, budget: int, fetch_fn, save_fn) -> dict:
    """Fetch+save queued tickers within budget; stop hard on quota."""
    result = {
        "refreshed": [],
        "errors": [],
        "quota_stopped": False,
        "requests_made": 0,
        "remaining": [],
        "data_quality": [],
    }
    for index, symbol in enumerate(queue):
        if result["requests_made"] >= budget:
            result["remaining"] = queue[index:]
            break
        result["requests_made"] += 1
        history, error = fetch_fn(symbol)
        if error:
            if is_provider_quota_error(error):
                result["quota_stopped"] = True
                result["remaining"] = queue[index:]
                break
            result["errors"].append((symbol, str(error)))
            continue
        if history is None or getattr(history, "empty", True):
            result["errors"].append((symbol, "Provider returned no data."))
            continue
        # Report-only DQ: flag suspect bars, never block the save.
        try:
            from services.data_quality import check_bars

            result["data_quality"].append(check_bars(symbol, history))
        except Exception:
            pass
        saved, message = save_fn(symbol, history)
        if saved:
            result["refreshed"].append(symbol)
        else:
            result["errors"].append((symbol, str(message)))
    return result


def _load_state():
    from database import (
        get_market_data_cache_summary,
        get_portfolio_positions,
        get_watchlist,
    )

    summary = get_market_data_cache_summary()
    portfolio = [row.ticker for row in get_portfolio_positions()]
    watchlist = [row.ticker for row in get_watchlist()]
    return summary, portfolio, watchlist


def _delete_cached_tickers(symbols: list[str]) -> int:
    from database import MarketDataCache, get_database_session

    deleted = 0
    with get_database_session() as session:
        for symbol in symbols:
            deleted += (
                session.query(MarketDataCache)
                .filter(MarketDataCache.ticker == symbol)
                .delete(synchronize_session=False)
            )
        session.commit()
    return deleted


def run_auto_filler(fill_fn=None) -> dict:
    """Fill pending strategy bridge orders from the refreshed cache.

    Best-effort: any failure is reported in the returned dict and
    logged, never raised — a fill problem must not fail the cache
    refresh or change its exit code.
    """
    if fill_fn is None:
        from services.strategy_paper_bridge import (
            process_all_pending_bridge_orders,
        )
        fill_fn = process_all_pending_bridge_orders
    try:
        summary = fill_fn()
    except Exception as error:  # fill step is best-effort
        print(f"Auto-filler: FAILED ({error}); refresh result unchanged.")
        return {"filled": 0, "rejected": 0, "still_pending": None,
                "error": str(error)}
    print(f"Auto-filler: {summary.get('filled', 0)} filled, "
          f"{summary.get('rejected', 0)} rejected, "
          f"{summary.get('still_pending')} still pending.")
    for result in summary.get("results", []):
        print(f"  Order #{result.get('order_id')} {result.get('ticker')} "
              f"{result.get('side')} @ {result.get('fill_price')}: "
              f"{result.get('message', '')}")
    return summary


def main(argv: list[str] | None = None, *, auto_fill_fn=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget", type=int, default=DEFAULT_BUDGET,
                        help="Max provider requests this run (default %(default)s).")
    parser.add_argument("--fresh-days", type=int, default=FRESH_CACHE_DAYS,
                        help="Skip tickers cached within this many days.")
    parser.add_argument("--prune-stale-days", type=int, default=None,
                        help="Delete non-portfolio/watchlist tickers whose "
                             "newest cached date is older than N days.")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the plan; no provider calls, no writes.")
    args = parser.parse_args(argv)

    if args.budget < 0:
        parser.error("--budget must be >= 0")

    # ET-pinned: Actions runs UTC; an evening manual run is already
    # tomorrow in UTC, which would skew fresh/prune day math.
    today = et_today()
    try:
        summary, portfolio, watchlist = _load_state()
    except Exception as error:  # DB unreachable etc. — hard failure.
        print(f"ERROR: could not read cache state: {error}")
        return 1

    queue, skipped_fresh = build_refresh_queue(
        summary, portfolio, watchlist, today=today, fresh_days=args.fresh_days
    )

    print(f"Cached tickers: {len(summary)} | portfolio: {len(_clean(portfolio))} "
          f"| watchlist: {len(_clean(watchlist))}")
    print(f"Skipped (fresh within {args.fresh_days}d): "
          f"{', '.join(skipped_fresh) or 'none'}")
    print(f"Refresh queue ({len(queue)}): {', '.join(queue) or 'empty'}")
    print(f"Budget: {args.budget} provider requests")
    from services.data_quality import stale_backlog

    backlog = stale_backlog(summary, today=today, stale_days=args.fresh_days)
    oldest = (
        f"; oldest {backlog['oldest_ticker']} newest "
        f"{backlog['oldest_date']}"
        if backlog["oldest_ticker"] else ""
    )
    print(f"Stale backlog: {backlog['stale_count']}/{backlog['total']} "
          f"tickers stale >{args.fresh_days}d{oldest} "
          f"(visibility only; budget unchanged)")

    prune_candidates = []
    if args.prune_stale_days is not None:
        prune_candidates = select_prune_candidates(
            summary, portfolio, watchlist,
            today=today, prune_stale_days=args.prune_stale_days,
        )
        total_rows = sum(c["row_count"] for c in prune_candidates)
        print(f"Prune candidates (>{args.prune_stale_days}d stale, "
              f"not held/watched): {len(prune_candidates)} tickers, "
              f"{total_rows} rows")
        for candidate in prune_candidates:
            print(f"  {candidate['ticker']}: {candidate['row_count']} rows, "
                  f"newest {candidate['newest_date']}")

    if args.dry_run:
        planned = queue[: args.budget]
        print(f"DRY RUN: would refresh {len(planned)}: "
              f"{', '.join(planned) or 'none'}")
        if prune_candidates:
            print("DRY RUN: would delete the prune candidates above.")
        print("DRY RUN: would check pending strategy orders for fills.")
        print("DRY RUN: no provider calls, no writes made.")
        return 0

    if prune_candidates:
        symbols = [c["ticker"] for c in prune_candidates]
        deleted = _delete_cached_tickers(symbols)
        print(f"Pruned {len(symbols)} tickers ({deleted} rows): "
              f"{', '.join(symbols)}")
        queue = [s for s in queue if s not in symbols]

    from database import save_market_data_cache
    from services.market_data_service import fetch_alpha_vantage_daily_data

    result = run_refresh(
        queue,
        budget=args.budget,
        fetch_fn=fetch_alpha_vantage_daily_data,
        save_fn=save_market_data_cache,
    )

    print(f"Refreshed ({len(result['refreshed'])}): "
          f"{', '.join(result['refreshed']) or 'none'}")
    for symbol, message in result["errors"]:
        print(f"  ERROR {symbol}: {message}")
    if result["quota_stopped"]:
        print("Stopped early: provider quota/rate limit hit.")
    if result["remaining"]:
        print(f"Remaining for next run ({len(result['remaining'])}): "
              f"{', '.join(result['remaining'])}")
    print(f"Requests made: {result['requests_made']}/{args.budget}")
    from services.data_quality import summarize_reports

    dq = summarize_reports(result.get("data_quality", []))
    print(f"Data quality: {dq['tickers_checked']} checked, "
          f"{dq['tickers_flagged']} flagged "
          f"(duplicates {dq['duplicate_dates']}, non-positive closes "
          f"{dq['nonpositive_closes']}, zero-volume {dq['zero_volume_days']}, "
          f"jumps>40% {dq['large_jumps']}, missing trading days "
          f"{dq['missing_trading_days']}) — report only, nothing blocked")
    for report in result.get("data_quality", []):
        if not report.clean:
            print(f"  DQ {report.summary_line()}")

    # New bars may unlock pending strategy orders; fill them now so
    # no manual click is needed. Best-effort: never changes exit code.
    run_auto_filler(auto_fill_fn)

    # Partial progress and quota stops are success; total failure is not.
    if queue and not result["refreshed"] and result["errors"] \
            and not result["quota_stopped"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
