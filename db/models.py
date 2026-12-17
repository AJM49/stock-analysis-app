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

LOCAL_DATABASE_URL = "sqlite:///stocks.db"

def utc_now():
    """
    Return naive UTC for existing timestamp-without-timezone columns.

    utc_now() is deprecated in Python 3.14.
    """

    return datetime.now(UTC).replace(tzinfo=None)


def normalize_database_url(database_url):
    if database_url.startswith("postgres://"):
        return database_url.replace(
            "postgres://",
            "postgresql://",
            1
        )

    return database_url


def get_database_url():
    environment_url = os.getenv("DATABASE_URL")

    if environment_url:
        return normalize_database_url(environment_url)

    try:
        secrets_url = st.secrets.get("DATABASE_URL")
    except Exception:
        secrets_url = None

    if secrets_url:
        return normalize_database_url(secrets_url)

    return LOCAL_DATABASE_URL


def get_database_status():
    database_url = get_database_url()

    try:
        has_secret = "DATABASE_URL" in st.secrets
    except Exception:
        has_secret = False

    has_environment = os.getenv("DATABASE_URL") is not None

    if database_url.startswith("sqlite"):
        return (
            "SQLite local fallback | "
            + "Secret: "
            + str(has_secret)
            + " | Env: "
            + str(has_environment)
        )

    if database_url.startswith("postgresql"):
        return (
            "Cloud Postgres | "
            + "Secret: "
            + str(has_secret)
            + " | Env: "
            + str(has_environment)
        )

    return (
        "Unknown database | "
        + "Secret: "
        + str(has_secret)
        + " | Env: "
        + str(has_environment)
    )


def create_database_engine():
    database_url = get_database_url()

    if database_url.startswith("sqlite"):
        return create_engine(
            database_url,
            echo=False,
            connect_args={
                "check_same_thread": False
            }
        )

    return create_engine(
        database_url,
        echo=False,
        pool_pre_ping=True,
        pool_recycle=300
    )


engine = create_database_engine()

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False
)

Base = declarative_base()


class WatchlistStock(Base):
    __tablename__ = "watchlist_stocks"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, unique=True, nullable=False, index=True)
    created_at = Column(DateTime, default=utc_now)


class PortfolioPosition(Base):
    __tablename__ = "portfolio_positions"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, unique=True, nullable=False, index=True)
    shares = Column(Float, nullable=False)
    buy_price = Column(Float, nullable=False)
    created_at = Column(DateTime, default=utc_now)


class PortfolioSnapshot(Base):
    """Historical portfolio value snapshot."""

    __tablename__ = "portfolio_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    snapshot_date = Column(DateTime, default=utc_now, index=True)
    total_cost_basis = Column(Float, nullable=False, default=0.0)
    total_current_value = Column(Float, nullable=False, default=0.0)
    total_gain_loss = Column(Float, nullable=False, default=0.0)
    total_gain_loss_pct = Column(Float, nullable=False, default=0.0)
    position_count = Column(Integer, nullable=False, default=0)
    risk_score = Column(Float, nullable=True)
    risk_level = Column(String, nullable=True)
    risk_notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=utc_now)


class PaperAccount(Base):
    """Simulated brokerage account used for paper trading."""

    __tablename__ = "paper_accounts"

    id = Column(Integer, primary_key=True, index=True)
    account_name = Column(
        String,
        nullable=False,
        default="Default Paper Account",
    )
    starting_cash = Column(
        Float,
        nullable=False,
        default=100000.0,
    )
    cash_balance = Column(
        Float,
        nullable=False,
        default=100000.0,
    )
    is_active = Column(
        Boolean,
        nullable=False,
        default=True,
    )
    created_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )
    updated_at = Column(
        DateTime,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )


class PaperPosition(Base):
    """Open simulated position held by a paper account."""

    __tablename__ = "paper_positions"

    id = Column(Integer, primary_key=True, index=True)
    account_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    ticker = Column(
        String,
        nullable=False,
        index=True,
    )
    quantity = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    average_cost = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    realized_profit_loss = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    created_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )
    updated_at = Column(
        DateTime,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )


class PaperOrder(Base):
    """Submitted simulated order and its execution status."""

    __tablename__ = "paper_orders"

    id = Column(Integer, primary_key=True, index=True)
    account_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    ticker = Column(
        String,
        nullable=False,
        index=True,
    )
    side = Column(
        String,
        nullable=False,
    )
    order_type = Column(
        String,
        nullable=False,
        default="MARKET",
    )
    quantity = Column(
        Float,
        nullable=False,
    )
    requested_price = Column(
        Float,
        nullable=True,
    )
    executed_price = Column(
        Float,
        nullable=True,
    )
    order_value = Column(
        Float,
        nullable=True,
    )
    status = Column(
        String,
        nullable=False,
        default="PENDING",
    )
    rejection_reason = Column(
        Text,
        nullable=True,
    )
    # Strategy bridge metadata as JSON text (strategy_id, params,
    # cost/slippage bps, reason). Nullable/additive; legacy pending
    # bridge orders carried this JSON in rejection_reason instead.
    strategy_metadata = Column(
        Text,
        nullable=True,
    )
    submitted_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )
    executed_at = Column(
        DateTime,
        nullable=True,
    )


class PaperTrade(Base):
    """Completed simulated trade created from a filled order."""

    __tablename__ = "paper_trades"

    id = Column(Integer, primary_key=True, index=True)
    account_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    order_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    ticker = Column(
        String,
        nullable=False,
        index=True,
    )
    side = Column(
        String,
        nullable=False,
    )
    quantity = Column(
        Float,
        nullable=False,
    )
    execution_price = Column(
        Float,
        nullable=False,
    )
    gross_value = Column(
        Float,
        nullable=False,
    )
    realized_profit_loss = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    executed_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )


class PaperEquitySnapshot(Base):
    """Historical paper-account equity and drawdown snapshot."""

    __tablename__ = "paper_equity_snapshots"

    id = Column(Integer, primary_key=True, index=True)
    account_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    snapshot_time = Column(
        DateTime,
        default=utc_now,
        nullable=False,
        index=True,
    )
    cash_balance = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    market_value = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    account_equity = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    total_profit_loss = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    total_return_pct = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    peak_equity = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    drawdown_value = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    drawdown_pct = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    created_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )


class PaperRebalanceBatch(Base):
    """Persistent audit record for one rebalance execution batch."""

    __tablename__ = "paper_rebalance_batches"

    id = Column(
        Integer,
        primary_key=True,
        index=True,
    )
    batch_uid = Column(
        String,
        unique=True,
        nullable=False,
        index=True,
    )
    account_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    status = Column(
        String,
        nullable=False,
        default="PENDING",
        index=True,
    )
    selected_count = Column(
        Integer,
        nullable=False,
        default=0,
    )
    filled_count = Column(
        Integer,
        nullable=False,
        default=0,
    )
    failed_count = Column(
        Integer,
        nullable=False,
        default=0,
    )
    unexecuted_count = Column(
        Integer,
        nullable=False,
        default=0,
    )
    stop_on_failure = Column(
        Boolean,
        nullable=False,
        default=True,
    )
    estimated_buy_value = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    estimated_sell_value = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    target_allocations_json = Column(
        Text,
        nullable=True,
    )
    risk_settings_json = Column(
        Text,
        nullable=True,
    )
    rebalance_settings_json = Column(
        Text,
        nullable=True,
    )
    pre_portfolio_json = Column(
        Text,
        nullable=True,
    )
    post_portfolio_json = Column(
        Text,
        nullable=True,
    )
    result_message = Column(
        Text,
        nullable=True,
    )
    created_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
        index=True,
    )
    started_at = Column(
        DateTime,
        nullable=True,
    )
    completed_at = Column(
        DateTime,
        nullable=True,
    )


class PaperRebalanceItem(Base):
    """One recommendation and execution result within a batch."""

    __tablename__ = "paper_rebalance_items"

    id = Column(
        Integer,
        primary_key=True,
        index=True,
    )
    batch_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    account_id = Column(
        Integer,
        nullable=False,
        index=True,
    )
    sequence_number = Column(
        Integer,
        nullable=False,
    )
    ticker = Column(
        String,
        nullable=False,
        index=True,
    )
    action = Column(
        String,
        nullable=False,
    )
    requested_quantity = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    requested_price = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    estimated_value = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    status = Column(
        String,
        nullable=False,
        default="PENDING",
        index=True,
    )
    order_id = Column(
        Integer,
        nullable=True,
        index=True,
    )
    trade_id = Column(
        Integer,
        nullable=True,
        index=True,
    )
    owned_quantity_before = Column(
        Float,
        nullable=True,
    )
    quantity_after = Column(
        Float,
        nullable=True,
    )
    cash_balance_after = Column(
        Float,
        nullable=True,
    )
    realized_profit_loss = Column(
        Float,
        nullable=False,
        default=0.0,
    )
    result_message = Column(
        Text,
        nullable=True,
    )
    created_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )
    executed_at = Column(
        DateTime,
        nullable=True,
    )


class MarketDataCache(Base):
    __tablename__ = "market_data_cache"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(String, nullable=False, index=True)
    price_date = Column(Date, nullable=False, index=True)
    open_price = Column(Float)
    high_price = Column(Float)
    low_price = Column(Float)
    close_price = Column(Float)
    volume = Column(Integer)
    fetched_at = Column(DateTime, default=utc_now)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)


class CompanyProfileCache(Base):
    __tablename__ = "company_profile_cache"

    id = Column(Integer, primary_key=True, index=True)
    ticker = Column(
        String,
        nullable=False,
        unique=True,
        index=True,
    )
    company_name = Column(String)
    sector = Column(String)
    industry = Column(String)
    description = Column(Text)
    market_cap = Column(Float)
    fifty_two_week_high = Column(Float)
    fifty_two_week_low = Column(Float)
    trailing_pe = Column(Float)
    eps = Column(Float, nullable=True)
    shares_outstanding = Column(Float, nullable=True)
    dividend_yield = Column(Float)
    beta = Column(Float)
    source = Column(String)
    fetched_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )
    created_at = Column(
        DateTime,
        default=utc_now,
        nullable=False,
    )
    updated_at = Column(
        DateTime,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )


def ensure_company_profile_valuation_columns() -> None:
    """Add nullable valuation inputs to an existing profile cache table."""
    dialect = engine.dialect.name
    if dialect not in {"sqlite", "postgresql"}:
        raise RuntimeError(f"Unsupported database dialect: {dialect}")

    with engine.begin() as connection:
        inspector = inspect(connection)
        if not inspector.has_table("company_profile_cache"):
            return

        if dialect == "postgresql":
            for column in ("eps", "shares_outstanding"):
                connection.exec_driver_sql(
                    "ALTER TABLE company_profile_cache "
                    f"ADD COLUMN IF NOT EXISTS {column} DOUBLE PRECISION"
                )
        else:
            existing = {
                column["name"]
                for column in inspector.get_columns("company_profile_cache")
            }
            for column in ("eps", "shares_outstanding"):
                if column not in existing:
                    connection.exec_driver_sql(
                        "ALTER TABLE company_profile_cache "
                        f"ADD COLUMN {column} FLOAT"
                    )



def ensure_paper_order_strategy_metadata_column() -> None:
    """Add nullable strategy_metadata to an existing paper_orders table.

    Additive only: existing rows get NULL, nothing is rewritten, so
    this is safe on the Neon production database. Idempotent.
    """
    dialect = engine.dialect.name
    if dialect not in {"sqlite", "postgresql"}:
        raise RuntimeError(f"Unsupported database dialect: {dialect}")

    with engine.begin() as connection:
        inspector = inspect(connection)
        if not inspector.has_table("paper_orders"):
            return

        if dialect == "postgresql":
            connection.exec_driver_sql(
                "ALTER TABLE paper_orders "
                "ADD COLUMN IF NOT EXISTS strategy_metadata TEXT"
            )
        else:
            existing = {
                column["name"]
                for column in inspector.get_columns("paper_orders")
            }
            if "strategy_metadata" not in existing:
                connection.exec_driver_sql(
                    "ALTER TABLE paper_orders "
                    "ADD COLUMN strategy_metadata TEXT"
                )


class SecCashFlowCache(Base):
    __tablename__ = "sec_cash_flow_cache"

    ticker = Column(String(12), primary_key=True)
    snapshot_json = Column(Text, nullable=False)


class PortfolioScenario(Base):
    """Saved what-if scenario history."""

    __tablename__ = "portfolio_scenarios"

    id = Column(Integer, primary_key=True, index=True)
    scenario_date = Column(DateTime, default=utc_now, nullable=False)
    ticker = Column(String, nullable=False)
    action = Column(String, nullable=False)
    scenario_portfolio_value = Column(Float, nullable=False)
    value_delta = Column(Float, nullable=False)
    scenario_gain_loss = Column(Float, nullable=False)
    gain_loss_delta = Column(Float, nullable=False)
    scenario_risk_score = Column(Float, nullable=True)
    scenario_risk_level = Column(String, nullable=True)
    scenario_decision = Column(String, nullable=True)
    scenario_notes = Column(Text, nullable=True)


class ResearchJournalEntry(Base):
    """Saved backtest run: params, headline metrics, and a user note.

    Params/metrics are JSON text so new strategies/metrics need no
    migration. Provenance (data_source/data_as_of) records what data
    the run actually saw.
    """

    __tablename__ = "research_journal_entries"

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime, default=utc_now, nullable=False, index=True)
    ticker = Column(String, nullable=False, index=True)
    period = Column(String, nullable=False)
    strategy_name = Column(String, nullable=False)
    params_json = Column(Text, nullable=False, default="{}")
    metrics_json = Column(Text, nullable=False, default="{}")
    note = Column(Text, nullable=True)
    data_source = Column(String, nullable=True)
    data_as_of = Column(Date, nullable=True)


class AuditLogEntry(Base):
    """Append-only record of writes to shared app state (journal etc.)."""

    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime, default=utc_now, nullable=False, index=True)
    actor = Column(String, nullable=False)  # owner | demo | system
    action = Column(String, nullable=False)
    details_json = Column(Text, nullable=False, default="{}")
