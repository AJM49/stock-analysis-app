"""Plain-English learning content for the Backtesting Lab.

Pure Python on purpose: no Streamlit import, so the content is unit-testable
and reusable by other pages. Tone rules: explain, never advise; no return
promises; every metric gets a "watch out" so learners see the trap, not just
the number.
"""

from __future__ import annotations

DISCLAIMER = (
    "For education only — this is not financial advice. Backtests replay the "
    "past with simplified assumptions; past performance does not guarantee "
    "future results. Real investing involves risk of loss, taxes, and costs "
    "this tool only approximates. Do your own research or talk to a licensed "
    "financial professional before making investment decisions."
)

# key -> (title, plain_english, watch_out)
METRIC_EXPLAINERS: dict[str, tuple[str, str, str]] = {
    "total_return": (
        "Total Return",
        "How much the strategy's pretend account grew or shrank over the "
        "whole period, as a percentage. +20% means $10,000 became $12,000.",
        "A big number over a long, rising period can flatter any strategy. "
        "Always compare it with the benchmarks below — the market may have "
        "done the heavy lifting.",
    ),
    "excess_vs_buy_hold": (
        "Excess vs Buy-and-Hold",
        "The strategy's return minus what you would have made by simply "
        "buying the same stock on day one and never touching it. Positive "
        "means all that trading added value; negative means it subtracted.",
        "If this is negative, the honest conclusion is that doing nothing "
        "beat the strategy on this stock in this period. That is a useful "
        "result, not a failure of the experiment.",
    ),
    "excess_vs_spy": (
        "Excess vs SPY",
        "The strategy's return minus the return of SPY, a fund that tracks "
        "the S&P 500 index. This is the real-world bar: could you have done "
        "better by owning the whole market instead?",
        "Beating one stock is easier than beating the index. Most active "
        "strategies struggle against this bar over long periods — check it "
        "before celebrating.",
    ),
    "max_drawdown": (
        "Maximum Drawdown",
        "The worst peak-to-bottom fall the account suffered along the way. "
        "A -30% drawdown means at the worst moment you were down 30% from "
        "your highest point, even if you later recovered.",
        "This is the pain metric. A strategy can end profitable yet pass "
        "through a drop so deep that a real person might have quit at the "
        "bottom. Ask whether you could actually sit through it.",
    ),
    "sharpe": (
        "Sharpe Ratio",
        "Return earned per unit of bumpiness (volatility). Higher means the "
        "ride was smoother for the return received. Around 1 is decent; "
        "above 2 over a long period is rare.",
        "Short periods produce flattering Sharpe ratios by luck. It also "
        "treats upside and downside swings as equally bad, which is not how "
        "most people feel.",
    ),
    "sortino": (
        "Sortino Ratio",
        "Like the Sharpe ratio, but it only counts downside bumpiness — the "
        "swings that actually hurt. Higher is better.",
        "It can look great for strategies that rarely lose but lose big when "
        "they do, because rare disasters barely register in the average.",
    ),
    "volatility": (
        "Volatility",
        "How much the account value typically swings, annualized. 20% "
        "volatility means moves of roughly that size over a year are normal "
        "for this strategy.",
        "Volatility is not the same as risk of permanent loss, but high "
        "volatility makes it harder to stick with any plan — behavior is "
        "part of the risk.",
    ),
    "win_rate": (
        "Win Rate",
        "The share of completed trades that made money. Winning 6 of 10 "
        "trades is a 60% win rate.",
        "Win rate alone means little: winning small often and losing big "
        "rarely can still lose money overall. Read it next to average gain, "
        "average loss, and total return.",
    ),
    "exposure": (
        "Exposure",
        "The percentage of days the strategy actually held the stock, versus "
        "sitting in cash. 50% exposure means it was invested half the time.",
        "Low exposure in a rising market usually means missed gains; in a "
        "falling market it can mean dodged losses. Judge it against what "
        "the market did while the strategy was out.",
    ),
    "transaction_costs": (
        "Transaction Costs & Slippage",
        "Every trade leaks a little: commissions/fees (transaction cost) and "
        "the gap between the price you saw and the price you got (slippage). "
        "This tool models both in basis points — 100 bps = 1% per trade.",
        "Costs compound with trading frequency. A strategy that trades "
        "weekly at 50 bps each way gives up a large slice of return before "
        "it starts. Try the guided experiment to feel it.",
    ),
    "next_bar": (
        "Next-Bar Execution (No Lookahead)",
        "A crossover signal is only known after the day closes, so this "
        "engine trades on the next day's close — never the same price that "
        "created the signal. Using information before it existed is called "
        "lookahead bias, and it makes backtests lie.",
        "If another tool shows suspiciously perfect entries, ask when its "
        "signals execute. Same-bar execution is one of the most common "
        "backtest illusions.",
    ),
    "benchmark": (
        "Benchmark",
        "A yardstick portfolio you compare against — here, buy-and-hold of "
        "the same stock and SPY for the broad market. A strategy only "
        "earns its complexity if it beats the yardstick.",
        "Pick the benchmark before looking at results. Choosing whichever "
        "yardstick makes a strategy look best afterwards is self-deception.",
    ),
}

# Which explainers to show when a result dict is present. Order = reading order.
RESULT_EXPLAINER_KEYS = [
    "total_return",
    "excess_vs_buy_hold",
    "excess_vs_spy",
    "max_drawdown",
    "sharpe",
    "sortino",
    "volatility",
    "win_rate",
    "exposure",
    "transaction_costs",
    "next_bar",
    "benchmark",
]

GUIDED_EXPERIMENTS: list[dict] = [
    {
        "id": "costs-eat-strategies",
        "title": "Costs eat strategies",
        "lesson": (
            "This run charges 50 bps of transaction cost plus 50 bps of "
            "slippage on every trade — 1% each way. Run it, note the total "
            "return and total costs paid, then set both cost inputs to 0 and "
            "run again. The gap between the two runs is pure friction: money "
            "the strategy made but the trader never kept."
        ),
        "params": {
            "ticker": "AAPL",
            "period": "2y",
            "short": 10,
            "long": 30,
            "cost_bps": 50.0,
            "slippage_bps": 50.0,
        },
        "what_to_watch": (
            "Total costs paid and how much total return falls versus the "
            "zero-cost rerun. Shorter windows trade more often, so friction "
            "bites harder."
        ),
    },
    {
        "id": "beat-spy",
        "title": "Can it beat SPY?",
        "lesson": (
            "A classic 20/60-day crossover on AAPL over five years. The "
            "question is not whether it made money — in a strong market "
            "almost everything does — but whether it beat simply owning SPY, "
            "the broad-market fund, over the same window."
        ),
        "params": {
            "ticker": "AAPL",
            "period": "5y",
            "short": 20,
            "long": 60,
            "cost_bps": 5.0,
            "slippage_bps": 5.0,
        },
        "what_to_watch": (
            "Excess vs SPY and the two drawdowns. If excess is negative but "
            "drawdown is much smaller, the trade-off is return versus pain — "
            "decide which you actually value."
        ),
    },
    {
        "id": "short-history-trap",
        "title": "The short-history trap",
        "lesson": (
            "ANT is a recent IPO, so a 1-year window contains far less "
            "history than the label suggests, and a 60-day average barely "
            "forms. Run it and read the warning the page shows: confident-"
            "looking numbers built on thin data are a trap for beginners."
        ),
        "params": {
            "ticker": "ANT",
            "period": "1y",
            "short": 20,
            "long": 60,
            "cost_bps": 5.0,
            "slippage_bps": 5.0,
        },
        "what_to_watch": (
            "The short-history warning, the actual row count in the data "
            "line, and how few completed trades the result rests on."
        ),
    },
    {
        "id": "whipsaw",
        "title": "Whipsaw: false crossovers",
        "lesson": (
            "Moving-average crossovers shine in trends and suffer in "
            "sideways, choppy markets: the averages cross back and forth, "
            "buying high and selling low in small bites. This illustration "
            "uses fast windows on a range-bound stretch — it demonstrates "
            "the failure mode, it does not predict any stock's future."
        ),
        "params": {
            "ticker": "INTC",
            "period": "2y",
            "short": 5,
            "long": 20,
            "cost_bps": 5.0,
            "slippage_bps": 5.0,
        },
        "what_to_watch": (
            "Trade count versus win rate and average gain/loss. Many small "
            "losses with costs on top is the whipsaw signature — compare "
            "with slower windows (20/60) on the same ticker."
        ),
    },
]


def experiment_by_id(experiment_id: str) -> dict | None:
    """Return a guided experiment by id, or None."""
    for experiment in GUIDED_EXPERIMENTS:
        if experiment["id"] == experiment_id:
            return experiment
    return None
