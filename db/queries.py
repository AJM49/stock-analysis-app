import os
from datetime import UTC
from datetime import datetime

import streamlit as st
from sqlalchemy import Boolean
from sqlalchemy import Column
from sqlalchemy import DateTime
from sqlalchemy import Date
from sqlalchemy import Float
from sqlalchemy import Integer
from sqlalchemy import String
from sqlalchemy import Text
from sqlalchemy import create_engine
from sqlalchemy import inspect
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import declarative_base
from sqlalchemy.orm import sessionmaker

from db.models import Base, CompanyProfileCache, LOCAL_DATABASE_URL, MarketDataCache, PaperAccount, PaperOrder, PaperPosition, PaperTrade, PortfolioPosition, PortfolioScenario, PortfolioSnapshot, SecCashFlowCache, SessionLocal, WatchlistStock, engine, ensure_company_profile_valuation_columns, ensure_paper_order_strategy_metadata_column, utc_now

def read_sec_cash_flow_snapshot(ticker: str) -> str | None:
    with get_database_session() as session:
        row = session.get(SecCashFlowCache, ticker)
        return row.snapshot_json if row else None


def seed_sec_cash_flow_snapshot(ticker: str, snapshot_json: str) -> bool:
    """Insert the audited baseline without replacing a newer SEC snapshot."""
    with get_database_session() as session:
        if session.get(SecCashFlowCache, ticker) is not None:
            return False
        session.add(SecCashFlowCache(ticker=ticker, snapshot_json=snapshot_json))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            return False
    return True


def replace_sec_cash_flow_snapshot_if_unchanged(
    ticker: str, prior_json: str, snapshot_json: str,
) -> bool:
    """Use optimistic locking so a concurrent newer import is never clobbered."""
    with get_database_session() as session:
        rows_updated = session.query(SecCashFlowCache).filter_by(
            ticker=ticker, snapshot_json=prior_json
        ).update({SecCashFlowCache.snapshot_json: snapshot_json})
        session.commit()
        return rows_updated == 1


def init_database():
    Base.metadata.create_all(bind=engine)
    ensure_company_profile_valuation_columns()
    ensure_paper_order_strategy_metadata_column()


def get_database_session():
    return SessionLocal()


def get_watchlist():
    session = get_database_session()

    try:
        stocks = (
            session.query(WatchlistStock)
            .order_by(WatchlistStock.ticker.asc())
            .all()
        )
        return stocks

    finally:
        session.close()


def add_to_watchlist(ticker):
    clean_ticker = ticker.upper().strip()

    if not clean_ticker:
        return False, "Ticker cannot be empty."

    session = get_database_session()

    try:
        existing_stock = (
            session.query(WatchlistStock)
            .filter(WatchlistStock.ticker == clean_ticker)
            .first()
        )

        if existing_stock:
            message = clean_ticker + " is already in your watchlist."
            return False, message

        stock = WatchlistStock(ticker=clean_ticker)

        session.add(stock)
        session.commit()

        message = clean_ticker + " added to watchlist."
        return True, message

    except Exception as error:
        session.rollback()
        return False, "Database error: " + str(error)

    finally:
        session.close()


def remove_from_watchlist(ticker):
    clean_ticker = ticker.upper().strip()

    session = get_database_session()

    try:
        stock = (
            session.query(WatchlistStock)
            .filter(WatchlistStock.ticker == clean_ticker)
            .first()
        )

        if not stock:
            message = clean_ticker + " was not found."
            return False, message

        session.delete(stock)
        session.commit()

        message = clean_ticker + " removed from watchlist."
        return True, message

    except Exception as error:
        session.rollback()
        return False, "Database error: " + str(error)

    finally:
        session.close()


def get_portfolio_positions():
    session = get_database_session()

    try:
        positions = (
            session.query(PortfolioPosition)
            .order_by(PortfolioPosition.ticker.asc())
            .all()
        )

        if positions is None:
            return []

        return positions

    except Exception:
        return []

    finally:
        session.close()


def is_valid_ticker_value(ticker) -> bool:
    """Return True when ticker input is structurally valid."""
    if ticker is None:
        return False

    clean_ticker = str(ticker).strip().upper()

    if not clean_ticker:
        return False

    if len(clean_ticker) > 10:
        return False

    allowed_characters = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ.-")

    return all(character in allowed_characters for character in clean_ticker)


def add_portfolio_position(ticker, shares, buy_price):
    clean_ticker = ticker.upper().strip()

    if not clean_ticker:
        return False, "Ticker cannot be empty."

    if shares <= 0:
        return False, "Shares must be greater than zero."

    if buy_price <= 0:
        return False, "Buy price must be greater than zero."

    session = get_database_session()

    try:
        existing_position = (
            session.query(PortfolioPosition)
            .filter(PortfolioPosition.ticker == clean_ticker)
            .first()
        )

        if existing_position:
            message = clean_ticker + " is already in your portfolio."
            return False, message

        position = PortfolioPosition(
            ticker=clean_ticker,
            shares=shares,
            buy_price=buy_price
        )

        session.add(position)
        session.commit()

        message = clean_ticker + " added to portfolio."
        return True, message

    except Exception as error:
        session.rollback()
        return False, "Database error: " + str(error)

    finally:
        session.close()


def remove_portfolio_position(ticker):
    clean_ticker = ticker.upper().strip()

    session = get_database_session()

    try:
        position = (
            session.query(PortfolioPosition)
            .filter(PortfolioPosition.ticker == clean_ticker)
            .first()
        )

        if not position:
            message = clean_ticker + " was not found."
            return False, message

        session.delete(position)
        session.commit()

        message = clean_ticker + " removed from portfolio."
        return True, message

    except Exception as error:
        session.rollback()
        return False, "Database error: " + str(error)


def get_cached_market_data(ticker):
    clean_ticker = ticker.upper().strip()

    session = get_database_session()

    try:
        rows = (
            session.query(MarketDataCache)
            .filter(MarketDataCache.ticker == clean_ticker)
            .order_by(MarketDataCache.price_date.asc())
            .all()
        )

        if rows is None:
            return []

        return rows

    except Exception:
        return []

    finally:
        session.close()


def get_cached_company_profile(ticker):
    clean_ticker = ticker.upper().strip()

    if not clean_ticker:
        return None

    session = get_database_session()

    try:
        return (
            session.query(CompanyProfileCache)
            .filter(
                CompanyProfileCache.ticker == clean_ticker
            )
            .first()
        )

    except Exception:
        return None

    finally:
        session.close()


def company_profile_row_to_dict(profile_row):
    if profile_row is None:
        return {}

    return {
        "ticker": profile_row.ticker,
        "longName": (
            profile_row.company_name
            or profile_row.ticker
        ),
        "sector": profile_row.sector or "N/A",
        "industry": profile_row.industry or "N/A",
        "longBusinessSummary": (
            profile_row.description
            or "No company description available."
        ),
        "marketCap": profile_row.market_cap,
        "fiftyTwoWeekHigh": (
            profile_row.fifty_two_week_high
        ),
        "fiftyTwoWeekLow": (
            profile_row.fifty_two_week_low
        ),
        "trailingPE": profile_row.trailing_pe,
        "eps": profile_row.eps,
        "sharesOutstanding": profile_row.shares_outstanding,
        "dividendYield": profile_row.dividend_yield,
        "beta": profile_row.beta,
        "source": (
            profile_row.source
            or "Database Company Profile Cache"
        ),
        "profileFetchedAt": profile_row.fetched_at,
    }


def save_company_profile_cache(ticker, profile):
    clean_ticker = ticker.upper().strip()

    if not clean_ticker:
        return False, "Ticker cannot be empty."

    if not profile:
        return False, "No company profile to cache."

    session = get_database_session()

    try:
        cached_profile = (
            session.query(CompanyProfileCache)
            .filter(
                CompanyProfileCache.ticker == clean_ticker
            )
            .first()
        )

        if cached_profile is None:
            cached_profile = CompanyProfileCache(
                ticker=clean_ticker
            )
            session.add(cached_profile)

        cached_profile.company_name = profile.get(
            "longName"
        )
        cached_profile.sector = profile.get("sector")
        cached_profile.industry = profile.get("industry")
        cached_profile.description = profile.get(
            "longBusinessSummary"
        )
        cached_profile.market_cap = profile.get(
            "marketCap"
        )
        cached_profile.fifty_two_week_high = profile.get(
            "fiftyTwoWeekHigh"
        )
        cached_profile.fifty_two_week_low = profile.get(
            "fiftyTwoWeekLow"
        )
        cached_profile.trailing_pe = profile.get(
            "trailingPE"
        )
        cached_profile.eps = profile.get("eps")
        cached_profile.shares_outstanding = profile.get(
            "sharesOutstanding"
        )
        cached_profile.dividend_yield = profile.get(
            "dividendYield"
        )
        cached_profile.beta = profile.get("beta")
        cached_profile.source = profile.get(
            "source",
            "Alpha Vantage Company Overview",
        )
        cached_profile.fetched_at = utc_now()
        cached_profile.updated_at = utc_now()

        session.commit()

        return (
            True,
            clean_ticker + " company profile cached.",
        )

    except Exception as error:
        session.rollback()
        return (
            False,
            "Company profile cache error: " + str(error),
        )

    finally:
        session.close()


def save_market_data_cache(ticker, market_dataframe):
    clean_ticker = ticker.upper().strip()

    if market_dataframe is None or market_dataframe.empty:
        return False, "No market data to cache."

    session = get_database_session()

    try:
        existing_rows = (
            session.query(MarketDataCache)
            .filter(MarketDataCache.ticker == clean_ticker)
            .all()
        )

        for row in existing_rows:
            session.delete(row)

        for _, row in market_dataframe.iterrows():
            cached_row = MarketDataCache(
                ticker=clean_ticker,
                price_date=row["Date"],
                open_price=row.get("Open"),
                high_price=row.get("High"),
                low_price=row.get("Low"),
                close_price=row.get("Close"),
                volume=row.get("Volume"),
                fetched_at=utc_now()
            )

            session.add(cached_row)

        session.commit()

        return True, clean_ticker + " market data cached."

    except Exception as error:
        session.rollback()
        return False, "Database cache error: " + str(error)

    finally:
        session.close()


def clear_market_data_cache_for_ticker(ticker):
    clean_ticker = ticker.upper().strip()

    session = get_database_session()

    try:
        rows = (
            session.query(MarketDataCache)
            .filter(MarketDataCache.ticker == clean_ticker)
            .all()
        )

        for row in rows:
            session.delete(row)

        session.commit()

        return True, clean_ticker + " market cache cleared."

    except Exception as error:
        session.rollback()
        return False, "Database cache error: " + str(error)

    finally:
        session.close()


def get_market_data_cache_summary():
    """Return one summary row per ticker, with aggregation performed in SQL."""
    with get_database_session() as session:
        try:
            rows = (
                session.query(
                    MarketDataCache.ticker,
                    func.count(MarketDataCache.id).label("row_count"),
                    func.min(MarketDataCache.price_date).label("oldest_date"),
                    func.max(MarketDataCache.price_date).label("newest_date"),
                    func.max(MarketDataCache.fetched_at).label("last_fetched"),
                )
                .group_by(MarketDataCache.ticker)
                .order_by(MarketDataCache.ticker)
                .all()
            )
            return [dict(row._mapping) for row in rows]
        except Exception:
            return []


def get_latest_cached_closes(tickers, *, through_date):
    """Load one valid daily close per requested ticker using a single query."""
    symbols = sorted({ticker.strip().upper() for ticker in tickers if ticker.strip()})
    if not symbols:
        return {}
    with get_database_session() as session:
        ranked = (
            session.query(
                MarketDataCache.ticker,
                MarketDataCache.price_date,
                MarketDataCache.close_price,
                func.row_number().over(
                    partition_by=MarketDataCache.ticker,
                    order_by=(MarketDataCache.price_date.desc(), MarketDataCache.id.desc()),
                ).label("price_rank"),
            )
            .filter(
                MarketDataCache.ticker.in_(symbols),
                MarketDataCache.price_date <= through_date,
                MarketDataCache.close_price > 0,
                MarketDataCache.close_price < float("inf"),
            )
            .subquery()
        )
        rows = (
            session.query(ranked.c.ticker, ranked.c.price_date, ranked.c.close_price)
            .filter(ranked.c.price_rank == 1)
            .all()
        )
        return {row.ticker: (row.close_price, row.price_date) for row in rows}


def delete_portfolio_position(position_id):
    session = get_database_session()

    if session is None:
        return False, "Database session unavailable."

    try:
        position = (
            session.query(PortfolioPosition)
            .filter(PortfolioPosition.id == position_id)
            .first()
        )

        if position is None:
            return False, "Portfolio position not found."

        ticker = position.ticker
        session.delete(position)
        session.commit()

        return True, "Deleted portfolio position for " + ticker + "."

    except Exception as error:
        session.rollback()
        return False, "Failed to delete portfolio position: " + str(error)

    finally:
        session.close()


def get_market_data_freshness_for_ticker(ticker):
    session = get_database_session()

    if session is None:
        return {
            "ticker": ticker,
            "has_cache": False,
            "newest_date": None,
            "is_fresh": False,
            "message": "Database session unavailable.",
        }

    try:
        clean_ticker = str(ticker).strip().upper()

        newest_date = (
            session.query(MarketDataCache.price_date)
            .filter(MarketDataCache.ticker == clean_ticker)
            .order_by(MarketDataCache.price_date.desc())
            .first()
        )

        if newest_date is None:
            return {
                "ticker": clean_ticker,
                "has_cache": False,
                "newest_date": None,
                "is_fresh": False,
                "message": clean_ticker + " is not cached.",
            }

        newest_value = newest_date[0]

        age_days = (utc_now().date() - newest_value).days
        is_fresh = age_days <= 5

        return {
            "ticker": clean_ticker,
            "has_cache": True,
            "newest_date": newest_value,
            "is_fresh": is_fresh,
            "age_days": age_days,
            "message": "Fresh" if is_fresh else "Stale",
        }

    except Exception as error:
        return {
            "ticker": ticker,
            "has_cache": False,
            "newest_date": None,
            "is_fresh": False,
            "message": "Freshness check failed: " + str(error),
        }

    finally:
        session.close()


def update_portfolio_position(position_id: int, ticker, shares, buy_price) -> bool:
    """Update a portfolio position by database id."""
    session = SessionLocal()

    try:
        position = (
            session.query(PortfolioPosition)
            .filter(PortfolioPosition.id == position_id)
            .first()
        )

        if position is None:
            return False

        clean_ticker = str(ticker).strip().upper()

        if not is_valid_ticker_value(clean_ticker):
            return False

        if float(shares) <= 0:
            return False

        if float(buy_price) <= 0:
            return False

        position.ticker = clean_ticker
        position.shares = float(shares)
        position.buy_price = float(buy_price)

        session.commit()
        return True

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()


def save_portfolio_snapshot(
    total_cost_basis: float,
    total_current_value: float,
    total_gain_loss: float,
    total_gain_loss_pct: float,
    position_count: int,
    risk_score: float | None = None,
    risk_level: str | None = None,
    risk_notes: str | None = None,
) -> bool:
    """Save a portfolio performance snapshot."""
    session = SessionLocal()

    try:
        snapshot = PortfolioSnapshot(
            total_cost_basis=float(total_cost_basis),
            total_current_value=float(total_current_value),
            total_gain_loss=float(total_gain_loss),
            total_gain_loss_pct=float(total_gain_loss_pct),
            position_count=int(position_count),
            risk_score=risk_score,
            risk_level=risk_level,
            risk_notes=risk_notes,
        )

        session.add(snapshot)
        session.commit()
        return True

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()


def get_portfolio_snapshots(limit: int = 100):
    """Return recent portfolio snapshots."""
    session = SessionLocal()

    try:
        return (
            session.query(PortfolioSnapshot)
            .order_by(PortfolioSnapshot.snapshot_date.desc())
            .limit(limit)
            .all()
        )

    finally:
        session.close()


def delete_portfolio_snapshot(snapshot_id: int) -> bool:
    """Delete a portfolio snapshot by database id."""
    session = SessionLocal()

    try:
        snapshot = (
            session.query(PortfolioSnapshot)
            .filter(PortfolioSnapshot.id == snapshot_id)
            .first()
        )

        if snapshot is None:
            return False

        session.delete(snapshot)
        session.commit()
        return True

    except Exception:
        session.rollback()
        raise

    finally:
        session.close()


def ensure_portfolio_snapshot_risk_columns() -> None:
    """Ensure risk columns exist when the snapshot table already exists."""
    inspector = inspect(engine)

    if not inspector.has_table("portfolio_snapshots"):
        return

    engine_name = engine.dialect.name

    with engine.begin() as connection:
        if engine_name == "sqlite":
            existing_columns = {
                row[1]
                for row in connection.exec_driver_sql(
                    "PRAGMA table_info(portfolio_snapshots)"
                ).fetchall()
            }

            if "risk_score" not in existing_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE portfolio_snapshots ADD COLUMN risk_score FLOAT"
                )

            if "risk_level" not in existing_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE portfolio_snapshots ADD COLUMN risk_level VARCHAR"
                )

            if "risk_notes" not in existing_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE portfolio_snapshots ADD COLUMN risk_notes TEXT"
                )

        else:
            connection.exec_driver_sql(
                """
                ALTER TABLE portfolio_snapshots
                ADD COLUMN IF NOT EXISTS risk_score DOUBLE PRECISION
                """
            )
            connection.exec_driver_sql(
                """
                ALTER TABLE portfolio_snapshots
                ADD COLUMN IF NOT EXISTS risk_level VARCHAR
                """
            )
            connection.exec_driver_sql(
                """
                ALTER TABLE portfolio_snapshots
                ADD COLUMN IF NOT EXISTS risk_notes TEXT
                """
            )


ensure_portfolio_snapshot_risk_columns()


def save_portfolio_scenario(
    ticker: str,
    action: str,
    scenario_portfolio_value: float,
    value_delta: float,
    scenario_gain_loss: float,
    gain_loss_delta: float,
    scenario_risk_score: float | None,
    scenario_risk_level: str | None,
    scenario_decision: str | None,
    scenario_notes: str | None,
) -> bool:
    """Save a what-if scenario to the database."""
    session = SessionLocal()

    try:
        scenario = PortfolioScenario(
            ticker=str(ticker).upper(),
            action=str(action),
            scenario_portfolio_value=float(scenario_portfolio_value),
            value_delta=float(value_delta),
            scenario_gain_loss=float(scenario_gain_loss),
            gain_loss_delta=float(gain_loss_delta),
            scenario_risk_score=(
                float(scenario_risk_score)
                if scenario_risk_score is not None
                else None
            ),
            scenario_risk_level=scenario_risk_level,
            scenario_decision=scenario_decision,
            scenario_notes=scenario_notes,
        )

        session.add(scenario)
        session.commit()
        return True

    except Exception:
        session.rollback()
        return False

    finally:
        session.close()


def get_portfolio_scenarios(limit: int = 100) -> list[PortfolioScenario]:
    """Return saved what-if scenarios from newest to oldest."""
    session = SessionLocal()

    try:
        return (
            session.query(PortfolioScenario)
            .order_by(PortfolioScenario.scenario_date.desc())
            .limit(limit)
            .all()
        )

    finally:
        session.close()


def delete_portfolio_scenario(scenario_id: int) -> bool:
    """Delete one saved what-if scenario."""
    session = SessionLocal()

    try:
        scenario = (
            session.query(PortfolioScenario)
            .filter(PortfolioScenario.id == scenario_id)
            .first()
        )

        if scenario is None:
            return False

        session.delete(scenario)
        session.commit()
        return True

    except Exception:
        session.rollback()
        return False

    finally:
        session.close()


def ensure_portfolio_scenario_table() -> bool:
    """Ensure the portfolio_scenarios table exists."""
    try:
        Base.metadata.create_all(bind=engine)
        return True
    except Exception:
        return False


def get_portfolio_scenario_count() -> int:
    """Return the number of saved portfolio scenarios."""
    session = SessionLocal()

    try:
        return int(session.query(PortfolioScenario).count())
    except Exception:
        return 0
    finally:
        session.close()


def delete_duplicate_portfolio_scenarios() -> tuple[int, str]:
    """
    Delete duplicate portfolio scenario records.

    A duplicate is defined as same:
    ticker, action, scenario_portfolio_value, value_delta,
    scenario_gain_loss, gain_loss_delta, scenario_risk_score,
    scenario_risk_level, scenario_decision, scenario_notes.
    """
    session = SessionLocal()

    try:
        scenarios = (
            session.query(PortfolioScenario)
            .order_by(PortfolioScenario.scenario_date.asc())
            .all()
        )

        seen = set()
        duplicate_ids = []

        for scenario in scenarios:
            scenario_key = (
                str(scenario.ticker),
                str(scenario.action),
                round(float(scenario.scenario_portfolio_value or 0), 4),
                round(float(scenario.value_delta or 0), 4),
                round(float(scenario.scenario_gain_loss or 0), 4),
                round(float(scenario.gain_loss_delta or 0), 4),
                round(float(scenario.scenario_risk_score or 0), 4),
                str(scenario.scenario_risk_level),
                str(scenario.scenario_decision),
                str(scenario.scenario_notes),
            )

            if scenario_key in seen:
                duplicate_ids.append(scenario.id)
            else:
                seen.add(scenario_key)

        if not duplicate_ids:
            return 0, "No duplicate portfolio scenarios found."

        deleted_count = (
            session.query(PortfolioScenario)
            .filter(PortfolioScenario.id.in_(duplicate_ids))
            .delete(synchronize_session=False)
        )

        session.commit()

        return int(deleted_count), f"Deleted {int(deleted_count)} duplicate scenario record(s)."

    except Exception as error:
        session.rollback()
        return 0, f"Duplicate cleanup failed: {error}"

    finally:
        session.close()


def get_portfolio_scenario_database_health() -> dict:
    """Return basic health information for the portfolio scenario database."""
    table_ready = ensure_portfolio_scenario_table()
    scenario_count = get_portfolio_scenario_count() if table_ready else 0

    return {
        "table_ready": table_ready,
        "scenario_count": scenario_count,
    }


def get_watchlist_count() -> int:
    """Return saved watchlist count."""
    session = SessionLocal()

    try:
        return int(session.query(WatchlistStock).count())
    except Exception:
        return 0
    finally:
        session.close()


def get_portfolio_position_count() -> int:
    """Return saved portfolio position count."""
    session = SessionLocal()

    try:
        return int(session.query(PortfolioPosition).count())
    except Exception:
        return 0
    finally:
        session.close()


def get_portfolio_snapshot_count() -> int:
    """Return saved portfolio snapshot count."""
    session = SessionLocal()

    try:
        return int(session.query(PortfolioSnapshot).count())
    except Exception:
        return 0
    finally:
        session.close()


def get_active_paper_account():
    """Return the active paper account, if one exists."""

    session = get_database_session()

    try:
        return (
            session.query(PaperAccount)
            .filter(PaperAccount.is_active.is_(True))
            .order_by(PaperAccount.id.asc())
            .first()
        )
    finally:
        session.close()


def create_paper_account(
    account_name="Default Paper Account",
    starting_cash=100000.0,
):
    """Create a new active paper-trading account."""

    clean_name = str(account_name).strip()
    clean_starting_cash = float(starting_cash)

    if not clean_name:
        return False, "Account name cannot be empty.", None

    if clean_starting_cash <= 0:
        return False, "Starting cash must be greater than zero.", None

    session = get_database_session()


    try:
        existing_accounts = (
            session.query(PaperAccount)
            .filter(PaperAccount.is_active.is_(True))
            .all()
        )

        for account in existing_accounts:
            account.is_active = False

        paper_account = PaperAccount(
            account_name=clean_name,
            starting_cash=clean_starting_cash,
            cash_balance=clean_starting_cash,
            is_active=True,
        )

        session.add(paper_account)
        session.commit()
        session.refresh(paper_account)

        return (
            True,
            "Paper-trading account created.",
            paper_account,
        )

    except Exception as error:
        session.rollback()
        return (
            False,
            "Database error: " + str(error),
            None,
        )

    finally:
        session.close()


def get_or_create_paper_account(
    starting_cash=100000.0,
):
    """Return the active account or create the default
account."""

    account = get_active_paper_account()

    if account:
        return account

    success, message, account = create_paper_account(
        account_name="Default Paper Account",
        starting_cash=starting_cash,
    )

    if not success:
        raise RuntimeError(message)

    return account


def get_paper_positions(account_id):
    """Return all open positions for a paper account."""

    session = get_database_session()

    try:
        return (
            session.query(PaperPosition)
            .filter(
                PaperPosition.account_id == int(account_id),
                PaperPosition.quantity > 0,
            )
            .order_by(PaperPosition.ticker.asc())
            .all()
        )
    finally:
        session.close()


def get_paper_orders(
    account_id,
    limit=100,
):
    """Return recent paper orders."""

    session = get_database_session()

    try:
        return (
            session.query(PaperOrder)
            .filter(PaperOrder.account_id == int(account_id))
            .order_by(PaperOrder.submitted_at.desc())
            .limit(int(limit))
            .all()
        )
    finally:
        session.close()


def get_paper_trades(
    account_id,
    limit=100,
):
    """Return recent completed paper trades."""

    session = get_database_session()

    try:
        return (
            session.query(PaperTrade)
            .filter(PaperTrade.account_id == int(account_id))
            .order_by(PaperTrade.executed_at.desc())
            .limit(int(limit))
            .all()
        )
    finally:
        session.close()


def get_app_database_health() -> dict:
    """Return app-level database health summary."""
    scenario_health = get_portfolio_scenario_database_health()

    try:
        Base.metadata.create_all(bind=engine)
        database_ready = True
    except Exception:
        database_ready = False

    return {
        "database_ready": database_ready,
        "scenario_table_ready": scenario_health.get("table_ready", False),
        "watchlist_count": get_watchlist_count() if database_ready else 0,
        "portfolio_position_count": (
            get_portfolio_position_count() if database_ready else 0
        ),
        "portfolio_snapshot_count": (
            get_portfolio_snapshot_count() if database_ready else 0
        ),
        "portfolio_scenario_count": (
            scenario_health.get("scenario_count", 0) if database_ready else 0
        ),
    }
