import pandas as pd
import pytest

from src.data.edgar import edgar_identity, nport_to_holdings


def _raw() -> pd.DataFrame:
    base = dict(
        name="", title="", lei=None, cusip=None, ticker=None, isin=None, balance=1, units="NS",
        value_usd="100.5", pct_value="1.0", payoff_profile="Long", asset_category="EC",
        issuer_category="CORP", currency_code="USD", investment_country="US", is_derivative="N",
        maturity_date=None, annualized_rate=None,
    )
    rows = [
        {**base, "name": "Apple Inc", "ticker": "aapl", "cusip": "037833100", "isin": "US0378331005",
         "pct_value": "7.14", "lei": "HWUPKR0MPOU8FGXBT394"},
        {**base, "name": "Nestle SA", "ticker": None, "isin": "CH0038863350", "investment_country": "CH",
         "currency_code": "CHF"},
        {**base, "name": "UST 4.5% 2030", "asset_category": "DBT", "issuer_category": "UST",
         "maturity_date": "2030-05-15", "annualized_rate": "4.5", "cusip": "91282CKX0"},
        {**base, "name": "Mystery", "cusip": "N/A", "isin": "N/A"},
    ]
    return pd.DataFrame(rows)


def test_nport_to_holdings_maps_columns():
    out = nport_to_holdings(_raw())
    assert len(out) == 4
    aapl = out.iloc[0]
    assert aapl["holding_ticker"] == "AAPL"
    assert aapl["holding_name"] == "Apple Inc"
    assert aapl["weight"] == pytest.approx(0.0714)
    assert aapl["value_usd"] == pytest.approx(100.5)
    assert aapl["asset_type"] == aapl["asset_category"] == "EC"
    assert aapl["sector"] == ""
    assert out.iloc[1]["holding_ticker"] is None
    assert out.iloc[1]["country"] == "CH"
    assert out.iloc[1]["currency"] == "CHF"
    bond = out.iloc[2]
    assert bond["maturity_date"] == "2030-05-15"
    assert bond["coupon"] == pytest.approx(4.5)
    assert bond["payoff"] == "Long"
    assert out.iloc[3]["cusip"] is None and out.iloc[3]["isin"] is None
    assert out.iloc[0]["coupon"] is None


def test_edgar_identity_missing(monkeypatch):
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    with pytest.raises(ValueError, match="EDGAR_IDENTITY is not set"):
        edgar_identity()
    monkeypatch.setenv("EDGAR_IDENTITY", "   ")
    with pytest.raises(ValueError, match="EDGAR_IDENTITY is not set"):
        edgar_identity()
    monkeypatch.setenv("EDGAR_IDENTITY", " Test Client test@example.com ")
    assert edgar_identity() == "Test Client test@example.com"
