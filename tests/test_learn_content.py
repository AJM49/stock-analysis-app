from __future__ import annotations

from ui.learn_content import (
    DISCLAIMER,
    GUIDED_EXPERIMENTS,
    METRIC_EXPLAINERS,
    RESULT_EXPLAINER_KEYS,
    experiment_by_id,
)

REQUIRED_KEYS = {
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
}

BANNED_PHRASES = [
    "guaranteed",
    "will profit",
    "should buy",
    "should sell",
    "can't lose",
    "risk-free profit",
]

PERIOD_OPTIONS = {"6mo", "1y", "2y", "5y"}


def test_explainers_cover_required_keys() -> None:
    assert REQUIRED_KEYS.issubset(METRIC_EXPLAINERS.keys())
    assert set(RESULT_EXPLAINER_KEYS).issubset(METRIC_EXPLAINERS.keys())


def test_explainers_are_non_empty() -> None:
    for key, (title, plain_english, watch_out) in METRIC_EXPLAINERS.items():
        assert title.strip(), key
        assert len(plain_english.strip()) > 40, key
        assert len(watch_out.strip()) > 40, key


def test_no_promise_language() -> None:
    texts = [DISCLAIMER]
    for title, plain_english, watch_out in METRIC_EXPLAINERS.values():
        texts += [title, plain_english, watch_out]
    for experiment in GUIDED_EXPERIMENTS:
        texts += [experiment["title"], experiment["lesson"],
                  experiment["what_to_watch"]]
    for text in texts:
        lowered = text.lower()
        for phrase in BANNED_PHRASES:
            assert phrase not in lowered, (phrase, text[:80])


def test_experiments_have_valid_params_and_unique_ids() -> None:
    ids = [e["id"] for e in GUIDED_EXPERIMENTS]
    assert len(ids) == len(set(ids))
    assert len(GUIDED_EXPERIMENTS) >= 4
    for experiment in GUIDED_EXPERIMENTS:
        params = experiment["params"]
        assert params["ticker"].strip()
        assert params["period"] in PERIOD_OPTIONS
        assert 2 <= params["short"] < params["long"] <= 300
        assert 0 <= params["cost_bps"] <= 500
        assert 0 <= params["slippage_bps"] <= 500
        assert experiment["lesson"].strip()
        assert experiment["what_to_watch"].strip()
        assert experiment_by_id(experiment["id"]) is experiment
    assert experiment_by_id("does-not-exist") is None


def test_disclaimer_covers_education_advice_and_past_performance() -> None:
    lowered = DISCLAIMER.lower()
    assert "education" in lowered
    assert "not financial advice" in lowered
    assert "past performance" in lowered
