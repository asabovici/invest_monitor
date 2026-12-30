"""Tests for src/services/benchmarks.py against the demo dataset."""

import os
import shutil

import pandas as pd
import pytest

from src.services._db import reset_db_cache

from src.services.benchmarks import (
    benchmark_returns,
    benchmark_stats,
    compare_to_benchmark,
    list_benchmarks,
)

DEMO = "data_demo"


def test_list_benchmarks_returns_catalogue() -> None:
    items = list_benchmarks()
    names = {b.name for b in items}
    assert "60/40 Classic" in names
    for b in items:
        assert b.weights
        # Weights should sum close to 1.0 by construction.
        assert sum(b.weights.values()) == pytest.approx(1.0, abs=0.01)


def test_benchmark_returns_unknown_raises() -> None:
    with pytest.raises(ValueError):
        benchmark_returns(DEMO, "Not A Real Benchmark")


def test_benchmark_stats_unknown_raises() -> None:
    with pytest.raises(ValueError):
        benchmark_stats(DEMO, "Not A Real Benchmark")


def test_compare_to_benchmark_unknown_portfolio_raises() -> None:
    with pytest.raises(ValueError):
        compare_to_benchmark(DEMO, "no-such-portfolio", "60/40 Classic")


def test_compare_to_benchmark_aligns_dates() -> None:
    """Demo data lacks the public ETF proxies, so the benchmark side will be
    empty — but the portfolio side should still produce a non-empty series and
    the date list should match the longer of the two."""
    comp = compare_to_benchmark(DEMO, "Demo Retirement", "60/40 Classic")
    assert comp.portfolio_name == "Demo Retirement"
    assert comp.benchmark_name == "60/40 Classic"
    assert len(comp.portfolio_cumulative_returns) == len(comp.dates)
    assert len(comp.benchmark_cumulative_returns) == len(comp.dates)
    # Portfolio stats should be populated from the persisted daily metrics.
    assert comp.portfolio_stats.period_return is not None


# ── Proxy coverage ───────────────────────────────────────────────────────────


@pytest.fixture
def bench_dir(tmp_path):
    """Demo data (no benchmark prices) plus a VTI price file only."""
    dest = tmp_path / "data"
    shutil.copytree("data_demo", dest)
    idx = pd.bdate_range("2024-01-02", periods=300)
    prices = [100 * 1.001 ** i for i in range(len(idx))]
    pd.DataFrame({"price": prices}, index=idx).rename_axis("date").to_parquet(
        os.path.join(dest, "prices", "VTI.parquet"))
    reset_db_cache()
    yield str(dest)
    reset_db_cache()


def test_partial_benchmark_reports_missing_proxy(bench_dir):
    r = benchmark_returns(bench_dir, "60/40 Classic")
    assert r.proxies_used == ["VTI"] and r.proxies_missing == ["BND"]
    s = benchmark_stats(bench_dir, "60/40 Classic")
    assert s.proxies_used == ["VTI"] and s.proxies_missing == ["BND"]


def test_benchmark_with_no_prices_reports_all_missing(bench_dir):
    s = benchmark_stats(bench_dir, "Larry Portfolio (Swedroe)")
    assert s.proxies_used == [] and s.proxies_missing == ["IJS", "IEI"]
    assert s.period_return is None


def test_proxy_before_start_counts_as_missing(bench_dir):
    s = benchmark_stats(bench_dir, "60/40 Classic", start="2030-01-01")
    assert s.proxies_used == []


def test_end_trims_returns_and_stats(bench_dir):
    """A benchmark can be cut at the portfolio's last recorded day."""
    whole = benchmark_returns(bench_dir, "60/40 Classic")
    end = whole.dates[100]
    cut = benchmark_returns(bench_dir, "60/40 Classic", end=end)
    assert cut.dates[-1] == end and len(cut.dates) == 101
    s = benchmark_stats(bench_dir, "60/40 Classic", end=end)
    assert s.period_return == pytest.approx(cut.cumulative_returns[-1])
    assert s.period_return != pytest.approx(benchmark_stats(bench_dir, "60/40 Classic").period_return)


def test_proxy_with_file_outside_window_is_left_out_not_zero(bench_dir):
    """BND has a file, but only from before the window: the maths leaves it out
    (weights renormalised), which is not the 0%-at-full-weight of a missing file."""
    idx = pd.bdate_range("2020-01-02", periods=50)
    pd.DataFrame({"price": [80.0] * len(idx)}, index=idx).rename_axis("date").to_parquet(
        os.path.join(bench_dir, "prices", "BND.parquet"))
    reset_db_cache()
    s = benchmark_stats(bench_dir, "60/40 Classic", start="2024-06-03")
    assert s.proxies_used == ["VTI"]
    assert s.proxies_missing == []
    assert s.proxies_left_out == ["BND"]
    vti_only = benchmark_returns(bench_dir, "60/40 Classic", start="2024-06-03")
    # Left out, VTI carries full weight: the benchmark moves like VTI (0.1% a day).
    assert vti_only.daily_returns[1] == pytest.approx(0.001, rel=1e-6)
