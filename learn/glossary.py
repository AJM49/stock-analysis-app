"""Curated glossary of core investing terms (Learn layer v2).

Every definition is written in this project's own words — explain, never
advise, no return promises (same tone rules as ui/learn_content.py). Each
term carries an "in this app" pointer so a learner can go see the concept
in the tool, plus an Investopedia link for deeper reading. Links use the
standard investopedia.com/terms/<letter>/<slug>.asp pattern only where the
slug is a well-known one; anything less certain links to an Investopedia
search for the term instead of guessing a URL that might 404.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from urllib.parse import quote_plus

from core.market_clock import et_today

INVESTOPEDIA_TERMS_BASE = "https://www.investopedia.com/terms"
INVESTOPEDIA_SEARCH_BASE = "https://www.investopedia.com/search"


@dataclass(frozen=True)
class GlossaryTerm:
    slug: str
    term: str
    category: str
    definition: str
    in_this_app: str
    # Path under /terms/ (e.g. "r/rsi.asp") when the slug is well-known;
    # None means "link to Investopedia search for this term".
    investopedia_path: str | None = None

    @property
    def investopedia_url(self) -> str:
        if self.investopedia_path:
            return f"{INVESTOPEDIA_TERMS_BASE}/{self.investopedia_path}"
        return f"{INVESTOPEDIA_SEARCH_BASE}?q={quote_plus(self.term)}"


def _t(slug, term, category, definition, in_this_app, path=None):
    return GlossaryTerm(slug, term, category, definition, in_this_app, path)


GLOSSARY: tuple[GlossaryTerm, ...] = (
    # -- Technical indicators -------------------------------------------------
    _t("rsi", "RSI (Relative Strength Index)", "Technical indicators",
       "A 0-100 gauge of how fast and far a price has moved lately. "
       "Readings above roughly 70 are often called overbought and below 30 "
       "oversold, though strong trends can stay extreme for a long time.",
       "Research dashboard → Technical Indicator Summary shows the latest "
       "RSI and an RSI chart; the RSI strategy in Backtesting trades on it.",
       "r/rsi.asp"),
    _t("macd", "MACD", "Technical indicators",
       "The gap between a fast and a slow exponential moving average, plus "
       "a signal line smoothed from that gap. When MACD crosses above its "
       "signal line, short-term momentum is strengthening relative to the "
       "longer trend, and vice versa.",
       "Research dashboard → Technical Indicator Summary and MACD chart; "
       "a MACD strategy is available in Backtesting.",
       "m/macd.asp"),
    _t("moving-average", "Moving Average", "Technical indicators",
       "The average closing price over a trailing window (say 20 or 50 "
       "days), recalculated each day. It smooths daily noise so the "
       "underlying trend is easier to see.",
       "Research dashboard plots MA20 and MA50 over price; the moving-"
       "average crossover is the classic Backtesting strategy here.",
       "m/movingaverage.asp"),
    _t("momentum", "Momentum", "Technical indicators",
       "The tendency of prices that have been rising to keep rising for a "
       "while, and falling prices to keep falling. Momentum strategies "
       "buy recent strength instead of trying to catch bottoms.",
       "Backtesting includes a momentum strategy; the factor table ranks "
       "recent price strength across tickers.",
       "m/momentum.asp"),
    _t("mean-reversion", "Mean Reversion", "Technical indicators",
       "The idea that prices stretched far from their average tend to "
       "drift back toward it. It is the opposite bet from momentum, and "
       "which one works depends on the market and the time frame.",
       "Compare the mean-reversion style RSI strategy against momentum "
       "in Backtesting on the same ticker and period.",
       "m/meanreversion.asp"),
    _t("support-and-resistance", "Support and Resistance", "Technical indicators",
       "Price levels where buying (support) or selling (resistance) has "
       "repeatedly shown up before. Traders watch them as possible "
       "turning points, but they are tendencies, not walls.",
       "Look for flat shelves and ceilings on the Research price chart; "
       "the app does not draw these levels for you — spotting them is "
       "the exercise.",
       "s/support.asp"),
    _t("breakout", "Breakout", "Technical indicators",
       "A price pushing through a level that previously held it back, "
       "such as a resistance line or a recent high. Breakouts can start "
       "new trends, but many fail and fall back inside the range.",
       "Use the price chart plus volume: a breakout on unusually heavy "
       "volume is the version technicians take most seriously.",
       "b/breakout.asp"),
    _t("candlestick", "Candlestick", "Technical indicators",
       "A chart bar showing one period's open, high, low, and close: the "
       "thick body spans open-to-close and thin wicks reach the extremes. "
       "One candle summarizes who won that period, buyers or sellers.",
       "Daily bars in this app store exactly those four prices (OHLC) "
       "plus volume — the raw material every candle is drawn from.",
       "c/candlestick.asp"),
    _t("volume", "Volume", "Technical indicators",
       "How many shares changed hands in a period. Rising volume behind "
       "a price move suggests conviction; a move on thin volume is "
       "easier to reverse.",
       "Cached daily bars include volume; compare a big price day's "
       "volume against its recent average before trusting the move.",
       "v/volume.asp"),
    # -- Risk and performance -------------------------------------------------
    _t("sharpe-ratio", "Sharpe Ratio", "Risk and performance",
       "Return earned per unit of overall bumpiness (volatility). Around "
       "1 is decent and above 2 over a long stretch is rare; short "
       "periods flatter it by luck.",
       "Backtesting results and Portfolio Optimization report Sharpe; "
       "the Learn explainers there walk through reading it.",
       "s/sharperatio.asp"),
    _t("sortino-ratio", "Sortino Ratio", "Risk and performance",
       "Like the Sharpe ratio, but only downside swings count as risk — "
       "upside surprises are not penalized. Higher is better, though "
       "rare-but-huge losses can hide from it.",
       "Shown next to Sharpe in Backtesting results so you can compare "
       "the two views of the same ride.",
       "s/sortinoratio.asp"),
    _t("drawdown", "Drawdown (Maximum Drawdown)", "Risk and performance",
       "The worst peak-to-bottom fall an account suffered along the way. "
       "A -30% maximum drawdown means that at the worst moment you were "
       "down 30% from your highest point, even if you later recovered.",
       "Every Backtesting result reports Max Drawdown for the strategy "
       "and its benchmarks — the pain metric to read before total return."),
    _t("volatility", "Volatility", "Risk and performance",
       "How much a price or account value typically swings, usually "
       "annualized. At 20% volatility, yearly moves of roughly that size "
       "are normal rather than shocking.",
       "Research dashboard shows a volatility reading with the technical "
       "indicators; Backtesting reports strategy volatility too.",
       "v/volatility.asp"),
    _t("beta", "Beta", "Risk and performance",
       "How much a stock tends to move when the broad market moves. A "
       "beta of 1.5 suggests it amplifies market swings by about half "
       "again; below 1 means it usually moves less.",
       "Compare a ticker's swings against SPY on the comparison chart — "
       "that visual gap is beta in action.",
       "b/beta.asp"),
    _t("alpha", "Alpha", "Risk and performance",
       "Return beyond what the market's movement alone would explain. "
       "Positive alpha is the part a strategy or manager supposedly "
       "earned through skill rather than by riding the market.",
       "Excess vs SPY in Backtesting is this app's plain-English cousin "
       "of alpha: what you got beyond owning the index.",
       "a/alpha.asp"),
    _t("diversification", "Diversification", "Risk and performance",
       "Spreading money across holdings that do not all move together, "
       "so one bad position cannot sink the whole account. It trims the "
       "extremes in both directions.",
       "Portfolio Optimization builds diversified mixes and shows how "
       "the combined risk compares with single-stock risk.",
       "d/diversification.asp"),
    _t("correlation", "Correlation", "Risk and performance",
       "How closely two things move together, from -1 (opposite) through "
       "0 (unrelated) to +1 (lockstep). Diversification only works when "
       "holdings are not highly correlated.",
       "Portfolio tools use correlations between holdings; two tech "
       "stocks at 0.9 correlation are nearly one bet, not two.",
       "c/correlation.asp"),
    # -- Valuation and fundamentals -------------------------------------------
    _t("pe-ratio", "P/E Ratio (Price-to-Earnings)", "Valuation and fundamentals",
       "Share price divided by earnings per share: how many dollars "
       "investors pay for each dollar of yearly profit. High P/E means "
       "big growth is expected — and must actually arrive.",
       "Company profile and valuation views on the Research dashboard "
       "show P/E-style multiples next to the price.",
       "p/price-earningsratio.asp"),
    _t("eps", "EPS (Earnings per Share)", "Valuation and fundamentals",
       "A company's profit divided by its share count — the slice of "
       "earnings belonging to each share. It is the denominator of the "
       "P/E ratio and the number earnings reports are judged against.",
       "SEC-backed EPS snapshots feed the valuation research panel for "
       "covered tickers.",
       "e/eps.asp"),
    _t("free-cash-flow", "Free Cash Flow", "Valuation and fundamentals",
       "Cash a business generates after paying to run and maintain "
       "itself. Unlike accounting profit, it is money that could "
       "actually be returned to owners or reinvested.",
       "SEC cash-flow snapshots in the valuation panel show this for "
       "covered tickers, straight from filings.",
       "f/freecashflow.asp"),
    _t("dividend-yield", "Dividend Yield", "Valuation and fundamentals",
       "Yearly dividend payments as a percentage of the share price. A "
       "4% yield pays $4 a year per $100 invested, before any price "
       "change — and dividends can be cut.",
       "Company profile data includes dividend information when the "
       "provider supplies it; check it beside price trend, not alone.",
       "d/dividendyield.asp"),
    _t("market-cap", "Market Cap", "Valuation and fundamentals",
       "Share price times shares outstanding: the market's total price "
       "tag for the whole company. It sorts companies into large-, mid-, "
       "and small-cap buckets.",
       "Shown in the company profile on the Research dashboard; useful "
       "context before comparing two stocks' P/E ratios.",
       "m/marketcapitalization.asp"),
    _t("revenue", "Revenue", "Valuation and fundamentals",
       "The top line: total sales before any costs are subtracted. "
       "Revenue growth shows demand; profit shows whether that demand "
       "is being served efficiently.",
       "Fundamentals and SEC snapshots in the valuation panel trace "
       "revenue alongside earnings.",
       "r/revenue.asp"),
    _t("gross-margin", "Gross Margin", "Valuation and fundamentals",
       "Revenue minus the direct cost of making the product, as a "
       "percentage of revenue. A wide, stable gross margin often "
       "signals pricing power or a cost advantage.",
       "Compare gross margin across competitors in the fundamentals "
       "view rather than judging one company in isolation.",
       "g/grossmargin.asp"),
    _t("debt-to-equity", "Debt-to-Equity Ratio", "Valuation and fundamentals",
       "How much a company owes compared with what its owners have put "
       "in. Higher means more borrowed fuel: returns get amplified in "
       "good times and trouble arrives faster in bad ones.",
       "Fundamentals snapshots include leverage figures; read them "
       "next to free cash flow, which services the debt.",
       "d/debtequityratio.asp"),
    _t("roe", "ROE (Return on Equity)", "Valuation and fundamentals",
       "Yearly profit as a percentage of shareholders' equity — how "
       "hard the owners' money is working. Very high ROE can reflect a "
       "great business or simply a lot of debt.",
       "Check ROE beside debt-to-equity in the fundamentals view so "
       "leverage does not disguise itself as skill.",
       "r/returnonequity.asp"),
    _t("peg-ratio", "PEG Ratio", "Valuation and fundamentals",
       "The P/E ratio divided by expected earnings growth rate, an "
       "attempt to ask whether a high multiple is justified by fast "
       "growth. It is only as honest as the growth forecast inside it.",
       "A useful cross-check in valuation research when a P/E looks "
       "extreme in either direction.",
       "p/pegratio.asp"),
    _t("earnings", "Earnings", "Valuation and fundamentals",
       "A company's profit for a period, usually reported quarterly. "
       "The report also updates the story — margins, segments, outlook — "
       "which often moves the stock more than the headline number.",
       "Earnings dates and results are core research-hub material; the "
       "journal is where you record what you expected beforehand.",
       "e/earnings.asp"),
    _t("guidance", "Guidance", "Valuation and fundamentals",
       "Management's own forecast for upcoming revenue or earnings, "
       "given with the quarterly report. Stocks frequently jump or drop "
       "on guidance even when reported earnings beat expectations.",
       "Record guidance versus results in the research journal; the "
       "gap between the two is where earnings-day moves come from."),
    _t("fundamental-vs-technical", "Fundamental vs Technical Analysis",
       "Valuation and fundamentals",
       "Fundamental analysis values the business (sales, profits, cash, "
       "debt); technical analysis studies price and volume patterns. "
       "This app deliberately gives you both lenses and lets you see "
       "where they disagree.",
       "Research dashboard pairs company fundamentals with RSI/MACD "
       "technicals on one page for exactly that comparison.",
       "f/fundamentalanalysis.asp"),
    # -- Company events and filings -------------------------------------------
    _t("sec-10k", "SEC Form 10-K", "Filings and events",
       "The audited annual report every public company files with the "
       "SEC: full financials, business description, and risk factors. "
       "It is the primary source behind most fundamentals data.",
       "This app's SEC snapshots are built from filings like the 10-K; "
       "the filing itself is always the ground truth."),
    _t("sec-10q", "SEC Form 10-Q", "Filings and events",
       "The quarterly sibling of the 10-K: unaudited financials and "
       "updates for the three months just ended. Earnings headlines "
       "come from the release; the 10-Q holds the detail.",
       "Quarterly SEC snapshots in the valuation panel trace back to "
       "10-Q filings for covered tickers."),
    _t("sec-8k", "SEC Form 8-K", "Filings and events",
       "A current report filed within days of a major event — a deal, a "
       "leadership change, a restatement. If something big just "
       "happened at a company, the 8-K is where it is disclosed.",
       "When a holding gaps on news, the 8-K on EDGAR is the first "
       "document to read before reacting."),
    _t("insider-trading", "Insider Trading", "Filings and events",
       "Buying or selling by officers, directors, and large holders. "
       "Legal when disclosed on schedule (and watched as a signal); "
       "illegal when done on material information the public does not "
       "have yet.",
       "Insider filings are public SEC documents — the same EDGAR "
       "system this app's filing snapshots come from.",
       "i/insidertrading.asp"),
    _t("analyst-consensus", "Analyst Consensus", "Filings and events",
       "The average of Wall Street analysts' estimates for earnings or "
       "revenue. Reports are graded against it: 'beat expectations' "
       "means beating this number, not beating last year.",
       "Note the consensus in your journal before earnings so the "
       "result is judged against the real bar, not memory."),
    _t("price-target", "Price Target", "Filings and events",
       "An analyst's estimate of where a stock could trade in about a "
       "year. Treat it as one model's opinion with assumptions inside, "
       "not a promise — targets cluster and herd.",
       "Compare any target you read against the valuation multiples "
       "in this app and ask what growth it assumes."),
    _t("stock-split", "Stock Split", "Filings and events",
       "Cutting each share into several smaller ones (2-for-1 doubles "
       "the count, halves the price). The company's total value is "
       "unchanged; only the slice size differs.",
       "Split-adjusted prices keep this app's charts continuous across "
       "a split instead of showing a fake crash.",
       "s/stocksplit.asp"),
    # -- Trading mechanics ------------------------------------------------------
    _t("backtest", "Backtest", "Trading mechanics",
       "Replaying a strategy's rules over historical prices to see how "
       "it would have done. Useful for killing bad ideas cheaply; "
       "dangerous when the rules were tuned until history looked good.",
       "The Backtesting page is built for this, with benchmarks, costs, "
       "and next-bar execution to keep it honest.",
       "b/backtesting.asp"),
    _t("walk-forward", "Walk-Forward Testing", "Trading mechanics",
       "Testing a strategy on data it was not tuned on, in rolling "
       "windows: fit on one stretch, judge on the next, repeat. It is "
       "the main defense against overfitting a backtest.",
       "Backtesting includes walk-forward runs; a strategy that only "
       "works in-sample has told you its secret."),
    _t("slippage", "Slippage", "Trading mechanics",
       "The gap between the price you expected and the price your order "
       "actually got, caused by movement and thin liquidity. It is a "
       "real cost that never appears on a statement as its own line.",
       "Backtesting and paper trading here charge slippage in basis "
       "points on every fill — try the guided experiment to feel it.",
       "s/slippage.asp"),
    _t("position-sizing", "Position Sizing", "Trading mechanics",
       "Deciding how much money goes into each trade before entering. "
       "Sizing, more than entry timing, determines whether a losing "
       "streak is a lesson or a wipeout.",
       "Portfolio Rebalancing includes position-sizing inputs (risk per "
       "trade, max position weight) with the math shown."),
    _t("stop-loss", "Stop Loss", "Trading mechanics",
       "A pre-set exit price that caps how much a single trade can lose. "
       "It converts 'I will sell if it goes wrong' from a hope into a "
       "rule decided while calm.",
       "Position-sizing inputs in Portfolio Rebalancing include "
       "stop-loss distance — the two decisions belong together."),
    _t("short-selling", "Short Selling", "Trading mechanics",
       "Borrowing shares to sell them now, hoping to buy them back "
       "cheaper later. Gains are capped at the sale price; losses are "
       "theoretically unlimited if the price keeps rising.",
       "Paper trading here is long-only by design — shorting's risk "
       "profile deserves its own deliberate step.",
       "s/shortselling.asp"),
    _t("margin", "Margin", "Trading mechanics",
       "Borrowing from your broker to buy more than your cash allows. "
       "It magnifies gains and losses alike, and the broker can force "
       "sales (a margin call) when the account thins out.",
       "Nothing in this app trades on margin; paper accounts use cash "
       "only, which keeps the risk arithmetic clean.",
       "m/margin.asp"),
    _t("options-basics", "Options (Basics)", "Trading mechanics",
       "Contracts giving the right, not the obligation, to buy (call) or "
       "sell (put) shares at a set price by a set date. The premium "
       "paid can expire worthless even when the stock moves your way "
       "too slowly.",
       "Options are not traded in this app; learn the vocabulary here "
       "before touching them anywhere.",
       "o/option.asp"),
    _t("limit-vs-market-order", "Limit vs Market Order", "Trading mechanics",
       "A market order trades immediately at the best available price; "
       "a limit order trades only at your price or better, and may "
       "never fill. One buys certainty of execution, the other "
       "certainty of price.",
       "Paper trading fills model next-open execution with costs — a "
       "reminder that the price you see is rarely the price you get.",
       "l/limitorder.asp"),
    _t("bid-ask-spread", "Bid-Ask Spread", "Trading mechanics",
       "The gap between the highest price a buyer offers (bid) and the "
       "lowest a seller accepts (ask). Crossing it is an instant small "
       "cost, widest in thinly traded names.",
       "Spread is part of why this app models slippage: the quoted "
       "price and the fill price are cousins, not twins.",
       "b/bid-askspread.asp"),
    _t("liquidity", "Liquidity", "Trading mechanics",
       "How easily you can trade a meaningful amount without moving the "
       "price. Liquid stocks have tight spreads and deep volume; "
       "illiquid ones punish hurried exits.",
       "Volume in the cached bars is your quick liquidity check before "
       "trusting any backtest fill assumption.",
       "l/liquidity.asp"),
    # -- Markets and instruments ------------------------------------------------
    _t("etf", "ETF (Exchange-Traded Fund)", "Markets and instruments",
       "A basket of securities packaged into a single tradable share. "
       "One purchase can own hundreds of companies, which is why ETFs "
       "are the usual first step into diversification.",
       "SPY, this app's benchmark, is an ETF tracking the S&P 500 — "
       "the yardstick every strategy here must answer to.",
       "e/etf.asp"),
    _t("index", "Index", "Markets and instruments",
       "A calculated basket level (like the S&P 500) that summarizes a "
       "market segment. You cannot buy an index directly; funds like "
       "SPY exist to mirror one.",
       "Excess vs SPY in Backtesting measures you against the index "
       "fund, not against doing nothing.",
       "i/index.asp"),
    _t("sector-rotation", "Sector Rotation", "Markets and instruments",
       "Money shifting between industry groups as the economy cycles — "
       "defensives in downturns, cyclicals in expansions. Watching "
       "relative strength by sector is how traders spot the shift.",
       "Company profiles show each holding's sector; a portfolio "
       "concentrated in one sector is a rotation bet whether intended "
       "or not."),
    # -- Macro backdrop ---------------------------------------------------------
    _t("federal-funds-rate", "Federal Funds Rate", "Macro backdrop",
       "The overnight interest rate banks charge each other, steered by "
       "the Federal Reserve. It is the anchor under most other rates: "
       "raise it and borrowing gets pricier everywhere; cut it and "
       "money gets cheaper.",
       "The macro strip on the Research workspace shows the current "
       "rate (FRED series FEDFUNDS) beside your charts.",
       "f/federalfundsrate.asp"),
    _t("inflation", "Inflation (CPI)", "Macro backdrop",
       "The pace at which everyday prices rise, measured by the "
       "Consumer Price Index. The year-over-year percentage is the "
       "headline number: at 3%, a dollar buys about 3% less than a "
       "year ago.",
       "The macro strip computes CPI year-over-year from FRED series "
       "CPIAUCSL — compare it with the fed funds rate to see whether "
       "policy is tight or loose.",
       "i/inflation.asp"),
    _t("unemployment-rate", "Unemployment Rate", "Macro backdrop",
       "The share of people in the labor force who want work but do "
       "not have it. It tends to rise late in a downturn, so markets "
       "read it as a health check on the economy, not a forecast.",
       "The macro strip shows the latest reading (FRED series UNRATE) "
       "with its as-of month.",
       "u/unemploymentrate.asp"),
    _t("treasury-yield", "Treasury Yield (10-Year)", "Macro backdrop",
       "The interest rate the U.S. government pays to borrow for ten "
       "years, set by bond-market trading. Because it is treated as "
       "nearly risk-free, it anchors mortgage rates and the discount "
       "rate behind stock valuations.",
       "The macro strip shows the 10-year yield (FRED series DGS10) — "
       "when it jumps, growth-stock multiples usually feel it first."),
)

_BY_SLUG: dict[str, GlossaryTerm] = {term.slug: term for term in GLOSSARY}


def get_term(slug: str) -> GlossaryTerm | None:
    """Return a glossary term by slug, or None."""
    return _BY_SLUG.get(slug)


def search_glossary(query: str) -> list[GlossaryTerm]:
    """Case-insensitive substring search over term, definition, category.

    An empty query returns the whole glossary in curated order. Every
    whitespace-separated word in the query must match somewhere, so
    "cash flow" narrows instead of widening.
    """
    words = query.lower().split()
    if not words:
        return list(GLOSSARY)
    results = []
    for term in GLOSSARY:
        haystack = f"{term.term} {term.definition} {term.category}".lower()
        if all(word in haystack for word in words):
            results.append(term)
    return results


def term_of_the_day(on_date: date | None = None) -> GlossaryTerm:
    """Deterministic term for a calendar day (ET by default).

    Same date always yields the same term, for every visitor, with no
    stored state: the date's ordinal modulo the glossary size.
    """
    day = on_date if on_date is not None else et_today()
    return GLOSSARY[day.toordinal() % len(GLOSSARY)]
