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
