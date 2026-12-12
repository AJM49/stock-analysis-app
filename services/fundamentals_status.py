"""Read and persist the latest explicit company-profile refresh outcome."""
from datetime import UTC, datetime, timedelta

from sqlalchemy import Column, DateTime, String
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from database import Base, get_database_session, utc_now


class FundamentalsRefreshStatus(Base):
    __tablename__ = "fundamentals_refresh_status"

    ticker = Column(String(20), primary_key=True)
    outcome = Column(String(20), nullable=False)
    attempted_at = Column(DateTime, nullable=False)


def save_refresh_outcome(ticker: str, outcome: str, attempted_at: datetime) -> bool:
    if outcome not in {"saved", "rate-limited", "failed"}:
        raise ValueError("Unknown refresh outcome")
    row = FundamentalsRefreshStatus.__table__
    try:
        with get_database_session() as session:
            insert = postgres_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
            statement = insert(row).values(ticker=ticker, outcome=outcome, attempted_at=attempted_at)
            session.execute(statement.on_conflict_do_update(
                index_elements=[row.c.ticker],
                set_={"outcome": statement.excluded.outcome, "attempted_at": statement.excluded.attempted_at},
                where=row.c.attempted_at <= statement.excluded.attempted_at,
            ))
            session.commit()
        return True
    except SQLAlchemyError:
        return False


def read_refresh_outcome(ticker: str) -> str | None:
    try:
        with get_database_session() as session:
            status = session.get(FundamentalsRefreshStatus, ticker)
            return status.outcome if status is not None else None
    except SQLAlchemyError:
        return None


def profile_status(profile_fetched_at: datetime | None, outcome: str | None) -> str:
    if profile_fetched_at is None:
        state = "Company profile not loaded"
    else:
        fetched = profile_fetched_at
        if fetched.tzinfo is not None:
            fetched = fetched.astimezone(UTC).replace(tzinfo=None)
        age = utc_now() - fetched
        if age < timedelta(0):
            state = "Company profile date invalid"
        elif age > timedelta(days=7):
            state = "Company profile cache stale"
        else:
            state = "Company profile cached"
    if outcome == "rate-limited":
        return f"{state} · Last fundamentals refresh rate-limited"
    if outcome == "failed":
        return f"{state} · Last fundamentals refresh failed"
    return state
