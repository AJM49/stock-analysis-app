"""Compatibility shim: implementation moved to db.models / db.queries."""
from db.models import utc_now, normalize_database_url, get_database_url, get_database_status, create_database_engine, WatchlistStock, PortfolioPosition, PortfolioSnapshot, PaperAccount, PaperPosition, PaperOrder, PaperTrade, PaperEquitySnapshot, PaperRebalanceBatch, PaperRebalanceItem, MarketDataCache, CompanyProfileCache, ensure_company_profile_valuation_columns, ensure_paper_order_strategy_metadata_column, SecCashFlowCache, PortfolioScenario, LOCAL_DATABASE_URL, SessionLocal, Base, engine
from db.queries import read_sec_cash_flow_snapshot, seed_sec_cash_flow_snapshot, replace_sec_cash_flow_snapshot_if_unchanged, init_database, get_database_session, get_watchlist, add_to_watchlist, remove_from_watchlist, get_portfolio_positions, is_valid_ticker_value, add_portfolio_position, remove_portfolio_position, get_cached_market_data, get_cached_company_profile, company_profile_row_to_dict, save_company_profile_cache, save_market_data_cache, clear_market_data_cache_for_ticker, get_market_data_cache_summary, get_latest_cached_closes, delete_portfolio_position, get_market_data_freshness_for_ticker, update_portfolio_position, save_portfolio_snapshot, get_portfolio_snapshots, delete_portfolio_snapshot, ensure_portfolio_snapshot_risk_columns, save_portfolio_scenario, get_portfolio_scenarios, delete_portfolio_scenario, ensure_portfolio_scenario_table, get_portfolio_scenario_count, delete_duplicate_portfolio_scenarios, get_portfolio_scenario_database_health, get_watchlist_count, get_portfolio_position_count, get_portfolio_snapshot_count, get_active_paper_account, create_paper_account, get_or_create_paper_account, get_paper_positions, get_paper_orders, get_paper_trades, get_app_database_health


# Keep engine/SessionLocal/Base patchable through this shim (tests and
# scripts monkeypatch database.engine / database.SessionLocal): forward
# assignments to the modules that actually resolve those names.
import sys as _sys
import types as _types

import db.models as _models
import db.queries as _queries


class _DatabaseShim(_types.ModuleType):
    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        if name in ("engine", "SessionLocal", "Base"):
            setattr(_models, name, value)
            setattr(_queries, name, value)


_sys.modules[__name__].__class__ = _DatabaseShim
