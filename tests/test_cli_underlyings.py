"""`invest-monitor underlyings update|status` and the jobs that run the same update. No network."""

import pandas as pd
from click.testing import CliRunner

from src.cli import cli
from src.database.database import Database


class FakeFigi:
    batch_size = 10

    def map(self, jobs):
        return [{"data": []} for _ in jobs]


class FakeSource:
    def download(self, symbols, start):
        return pd.DataFrame(index=pd.DatetimeIndex([])), {}


def _seed(tmp_path):
    db = Database(str(tmp_path))
    base = {"holding_ticker": "AAPL", "holding_name": "n", "weight": 0.1, "sector": "x", "asset_type": "Stock",
            "asset_category": "EC", "isin": "US0378331005", "cusip": None, "country": None, "payoff": "Long",
            "is_derivative": False}
    db.save_fund_holdings("F1", "2026-06-30", pd.DataFrame([base]), source="edgar")
    return db


def _patch(monkeypatch):
    monkeypatch.setattr("src.data.openfigi.OpenFigiClient", lambda: FakeFigi())
    monkeypatch.setattr("src.data.underlying_prices.YFinancePriceSource", lambda: FakeSource())


def test_update_prints_counts(tmp_path, monkeypatch):
    _seed(tmp_path)
    _patch(monkeypatch)
    result = CliRunner().invoke(cli, ["underlyings", "update", "--data-dir", str(tmp_path), "--minutes", "5"])
    assert result.exit_code == 0, result.output
    assert "priced" in result.output


def test_status_prints_three_counts(tmp_path):
    _seed(tmp_path)
    from src.data.underlyings import sync_underlyings
    sync_underlyings(Database(str(tmp_path)))
    result = CliRunner().invoke(cli, ["underlyings", "status", "--data-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "total: 1" in result.output and "mapped: 1" in result.output and "priced: 0" in result.output


def test_holdings_job_skips_underlyings_when_locked(tmp_path, monkeypatch):
    import src.production as prod
    from src.data.underlyings import underlyings_lock

    db = Database(str(tmp_path))
    monkeypatch.setattr("src.data.fund_holdings_refresh.refresh_fund_holdings", lambda d, c: {"refreshed": ["F1"]})
    monkeypatch.setattr("src.data.edgar.EdgarClient", lambda: object())
    _patch(monkeypatch)
    with underlyings_lock(db):
        out = prod._refresh_fund_holdings_job(db)
    assert out == {"refreshed": ["F1"], "underlyings": "skipped: already running"}


def test_holdings_job_records_other_failures(tmp_path, monkeypatch):
    import src.production as prod

    db = Database(str(tmp_path))
    monkeypatch.setattr("src.data.fund_holdings_refresh.refresh_fund_holdings", lambda d, c: {"refreshed": ["F1"]})
    monkeypatch.setattr("src.data.edgar.EdgarClient", lambda: object())

    def boom(*a, **k):
        raise RuntimeError("kaput")

    monkeypatch.setattr("src.data.underlyings.update_underlyings", boom)
    _patch(monkeypatch)
    out = prod._refresh_fund_holdings_job(db)
    assert out["refreshed"] == ["F1"] and out["underlyings"] == "failed: kaput"


def _result(rate_limited=False, remaining=0, error=None):
    sec = {"remaining": remaining, "rate_limited": rate_limited, "error": error}
    return {"sync": {"added": 0}, "map": {"remaining": 0, "rate_limited": False, "error": None},
            "prices": sec, "coverage": {"total": 1, "mapped": 1, "priced": 0}}


def _scripted(monkeypatch, results):
    calls, sleeps = [], []
    seq = iter(results)

    def fake_update(db, figi, source, minutes):
        calls.append(minutes)
        r = next(seq)
        if isinstance(r, BaseException):
            raise r
        return r

    monkeypatch.setattr("src.data.underlyings.update_underlyings", fake_update)
    monkeypatch.setattr("src.cli._sleep", sleeps.append)
    _patch(monkeypatch)
    return calls, sleeps


def test_update_without_minutes_waits_out_rate_limits_until_done(tmp_path, monkeypatch):
    calls, sleeps = _scripted(monkeypatch, [_result(True, 5), _result(True, 2), _result()])
    result = CliRunner().invoke(cli, ["underlyings", "update", "--data-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert calls == [None, None, None] and sleeps == [25 * 60, 25 * 60]
    assert result.output.count("Rate limited; waiting 25 minutes then continuing") == 2


def test_update_loop_stops_on_error_and_when_nothing_remains(tmp_path, monkeypatch):
    calls, sleeps = _scripted(monkeypatch, [_result(True, 5, error="boom")])
    assert CliRunner().invoke(cli, ["underlyings", "update", "--data-dir", str(tmp_path)]).exit_code == 0
    assert calls == [None] and sleeps == []
    calls, sleeps = _scripted(monkeypatch, [_result(True, 0)])
    assert CliRunner().invoke(cli, ["underlyings", "update", "--data-dir", str(tmp_path)]).exit_code == 0
    assert calls == [None] and sleeps == []


def test_update_with_minutes_runs_once(tmp_path, monkeypatch):
    calls, sleeps = _scripted(monkeypatch, [_result(True, 5)])
    result = CliRunner().invoke(cli, ["underlyings", "update", "--data-dir", str(tmp_path), "--minutes", "5"])
    assert result.exit_code == 0 and calls == [5.0] and sleeps == []


def test_update_ctrl_c_exits_cleanly(tmp_path, monkeypatch):
    calls, _ = _scripted(monkeypatch, [_result(True, 5), KeyboardInterrupt()])
    result = CliRunner().invoke(cli, ["underlyings", "update", "--data-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "progress so far is kept" in result.output and len(calls) == 2


def test_update_rejects_negative_minutes(tmp_path):
    result = CliRunner().invoke(cli, ["underlyings", "update", "--data-dir", str(tmp_path), "--minutes", "-1"])
    assert result.exit_code == 2


def test_underlyings_job_skips_when_locked(tmp_path, monkeypatch):
    import src.production as prod
    from src.data.underlyings import underlyings_lock

    db = Database(str(tmp_path))
    _patch(monkeypatch)
    with underlyings_lock(db):
        assert prod._collect_underlying_prices_job(db) == {"skipped": "already running"}
