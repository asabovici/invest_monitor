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


class _Report:
    reporting_period = "2026-03-31"
    series_id = "S000002848"

    class filing:
        accession_no = "0001-26-000001"

    def investment_data(self):
        return _raw()


def _client_with_fund(monkeypatch, fund_cls):
    import edgar

    monkeypatch.setattr(edgar, "Fund", fund_cls)
    monkeypatch.setattr(edgar, "set_identity", lambda _identity: None)
    from src.data.edgar import EdgarClient

    return EdgarClient(identity="Test Client test@example.com")


def test_fetch_latest_company_not_found_is_none(monkeypatch):
    from edgar.exceptions import CompanyNotFoundError

    class Fund:
        def __init__(self, ident):
            raise CompanyNotFoundError(ident)

    assert _client_with_fund(monkeypatch, Fund).fetch_latest("ZZZZX") is None


def test_fetch_latest_no_report_is_none(monkeypatch):
    class Fund:
        def __init__(self, ident): ...
        def get_latest_report(self):
            return None

    assert _client_with_fund(monkeypatch, Fund).fetch_latest("VTI") is None


def test_fetch_latest_series_mismatch_raises(monkeypatch):
    class Fund:
        def __init__(self, ident): ...
        def get_latest_report(self):
            return _Report()

    client = _client_with_fund(monkeypatch, Fund)
    with pytest.raises(ValueError, match="S000009999") as exc:
        client.fetch_latest("BASMX", "S000009999")
    assert "S000002848" in str(exc.value)


def test_fetch_latest_maps_snapshot(monkeypatch):
    seen = []

    class Fund:
        def __init__(self, ident):
            seen.append(ident)

        def get_latest_report(self):
            return _Report()

    snap = _client_with_fund(monkeypatch, Fund).fetch_latest("BASMX", "s000002848")
    assert seen == ["s000002848"]
    assert snap.as_of_date == "2026-03-31"
    assert snap.filing_id == "0001-26-000001"
    assert snap.series_id == "S000002848"
    assert len(snap.holdings) == 4
