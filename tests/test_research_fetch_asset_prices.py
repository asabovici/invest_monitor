"""fetch_asset_prices must not overwrite an asset the security master already holds.

It used to rewrite the asset row from Yahoo data for every ticker, which reset a
held asset's income rate, payment frequency and constituents, and could turn a
Bond or CD into a Stock (Yahoo's quote types map to Stock by default).
"""

import json

import pandas as pd
import pytest

from src.agent import research_skills
from src.agent.research_skills import create_research_skills
from src.database import Database
from src.models import Asset, AssetType, Constituent
from src.reporting import ReportingEngine


class _FakeTicker:
    def __init__(self, symbol):
        self.info = {
            "quoteType": "EQUITY", "longName": f"Yahoo {symbol}",
            "sector": "Yahoo Sector", "currency": "GBP",
        }


class _FakeYF:
    @staticmethod
    def download(ticker, period="1y", progress=False, auto_adjust=True):
        idx = pd.date_range("2024-01-02", periods=5, freq="B")
        return pd.DataFrame({"Close": [10.0, 10.5, 10.2, 10.8, 11.0]}, index=idx)

    Ticker = _FakeTicker


@pytest.fixture
def tool(tmp_path, monkeypatch):
    monkeypatch.setattr(research_skills, "yf", _FakeYF)
    db = Database(str(tmp_path))
    skills = create_research_skills(db, ReportingEngine(db))
    fetch = next(s for s in skills if s.name == "fetch_asset_prices")
    return db, lambda csv: json.loads(fetch.call({"tickers_csv": csv}))


def _curated(db):
    db.add_asset(Asset(ticker="BNDX", name="Curated Bond Fund", asset_type=AssetType.BOND,
                       currency="USD", sector="Fixed Income", income_rate=3.5, payment_frequency=2,
                       constituents=[Constituent(ticker="AAA", weight=0.5), Constituent(ticker="BBB", weight=0.5)]))


def test_a_held_asset_is_left_exactly_as_stored(tool) -> None:
    db, fetch = tool
    _curated(db)
    before = db.get_asset("BNDX")
    result = fetch("bndx")
    assert result["BNDX"]["status"] == "ok"
    assert db.get_asset("BNDX") == before          # name, type, sector, income, frequency, constituents
    assert db.get_asset("BNDX").asset_type == AssetType.BOND   # not flipped to Stock by Yahoo's quote type


def test_prices_are_still_stored_for_a_held_asset(tool, tmp_path) -> None:
    db, fetch = tool
    _curated(db)
    assert fetch("BNDX")["BNDX"]["rows_stored"] == 5
    assert (tmp_path / "prices" / "BNDX.parquet").exists()


def test_the_report_names_the_stored_asset_not_yahoos(tool) -> None:
    db, fetch = tool
    _curated(db)
    report = fetch("BNDX")["BNDX"]
    assert (report["name"], report["sector"], report["asset_type"]) == ("Curated Bond Fund", "Fixed Income", "Bond")


def test_an_unknown_ticker_still_gets_yahoos_metadata_and_the_defaults(tool) -> None:
    db, fetch = tool
    result = fetch("NEWCO")
    assert result["NEWCO"]["status"] == "ok"
    new = db.get_asset("NEWCO")
    assert (new.name, new.sector, new.currency, new.asset_type) == ("Yahoo NEWCO", "Yahoo Sector", "GBP", AssetType.STOCK)
    assert (new.income_rate, new.payment_frequency, new.constituents) == (0.0, 1, [])


def test_one_call_can_mix_held_and_new_tickers(tool) -> None:
    db, fetch = tool
    _curated(db)
    before = db.get_asset("BNDX")
    result = fetch("BNDX, NEWCO")
    assert {k: v["status"] for k, v in result.items()} == {"BNDX": "ok", "NEWCO": "ok"}
    assert db.get_asset("BNDX") == before and db.get_asset("NEWCO") is not None
