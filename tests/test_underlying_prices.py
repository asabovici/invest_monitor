from datetime import date, timedelta

import pandas as pd
import pytest
import yfinance as yf
from yfinance import shared

from src.data.openfigi import RateLimited
from src.data.underlying_prices import YFinancePriceSource, collect_underlying_prices, get_fx_rates, history_start
from src.database.database import Database
from src.models import Asset, AssetType


class FakeSource:
    def __init__(self, rate_limit_on=None, boom_on=None):
        self.calls = []
        self.rate_limit_on = rate_limit_on
        self.boom_on = boom_on

    def download(self, symbols, start):
        self.calls.append((list(symbols), start))
        if self.rate_limit_on == len(self.calls):
            raise RateLimited("429")
        if self.boom_on == len(self.calls):
            raise RuntimeError("connection reset")
        idx = pd.bdate_range(start, "2026-12-30")
        data = {s: [100.0 + k for k in range(len(idx))] for s in symbols if s not in ("DEAD.L", "ERR.T")}
        errors = {"ERR.T": "No data found"} if "ERR.T" in symbols else {}
        return pd.DataFrame(data, index=idx), errors

    def requested(self):
        return [s for c, _ in self.calls for s in c]


def _row(key, sym, source="holding", status="pending", **kw):
    cur = "JPY" if sym.endswith(".T") else "USD"
    base = {"key": key, "isin": None, "cusip": None, "ticker": None, "name": key, "country": None,
            "holding_currency": None, "symbol": sym, "currency": cur, "exch_code": None,
            "symbol_source": source, "mapped_at": None, "price_status": status,
            "first_price_date": None, "last_price_date": None, "price_count": 0, "prices_tried_at": None}
    return {**base, **kw}


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path))
    d.add_asset(Asset(ticker="VTI", name="V", asset_type=AssetType.ETF))
    d.save_prices("VTI", pd.DataFrame({"Close": range(1, 11)}, index=pd.date_range("2026-11-01", periods=10)))
    d.add_asset(Asset(ticker="CASH", name="C", asset_type=AssetType.CASH))
    d.save_prices("CASH", pd.DataFrame({"Close": [1.0] * 5}, index=pd.date_range("2020-01-01", periods=5)))
    d.save_underlyings(pd.DataFrame([
        _row("a", "AAPL"), _row("b", "7203.T"), _row("c", "DEAD.L"), _row("d", "ERR.T"),
        _row("e", "BABA", source="direct", status="direct"),
    ]))
    return d


def _st(db, sym):
    df = db.get_underlyings()
    return df[df["symbol"] == sym].iloc[0]


def test_history_start_ignores_cash(db):
    assert history_start(db) == "2026-11-01"


def test_history_start_default(tmp_path):
    d = Database(str(tmp_path))
    assert history_start(d, date(2026, 12, 30)) == (date(2026, 12, 30) - timedelta(days=5 * 365)).isoformat()


def test_first_fill(db):
    src = FakeSource()
    res = collect_underlying_prices(db, src, "2026-12-30", sleep=lambda s: None)
    assert res["downloaded"] == 2 and res["no_data"] == 2 and res["error"] is None and not res["rate_limited"]
    assert {c[1] for c in src.calls if "AAPL" in c[0]} == {"2026-11-01"}
    a = _st(db, "AAPL")
    assert a["price_status"] == "ok" and a["price_count"] > 0 and a["prices_tried_at"] == "2026-12-30"
    assert _st(db, "DEAD.L")["price_status"] == "no_data" and _st(db, "ERR.T")["price_status"] == "no_data"
    assert set(db.underlying_price_stats()["symbol"]) == {"AAPL", "7203.T", "JPYUSD=X"}
    assert res["fx"] == ["JPY"] and "JPYUSD=X" in src.requested()


def test_incremental_same_day_and_retry(db):
    collect_underlying_prices(db, FakeSource(), "2026-12-30", sleep=lambda s: None)
    src = FakeSource()
    res = collect_underlying_prices(db, src, "2026-12-30", sleep=lambda s: None)
    assert res["downloaded"] == 0 and res["no_data"] == 0 and src.calls == []

    src = FakeSource()
    collect_underlying_prices(db, src, "2026-12-31", sleep=lambda s: None)
    assert "DEAD.L" not in src.requested()
    assert ("2026-12-23" in {c[1] for c in src.calls if "AAPL" in c[0]})
    stats = db.underlying_price_stats()
    assert stats["symbol"].is_unique
    long = pd.read_parquet(db._underlying_prices_path())
    assert not long.duplicated(["symbol", "date"]).any()

    src = FakeSource()
    collect_underlying_prices(db, src, "2027-01-02", sleep=lambda s: None)  # 3 days after first try
    assert "DEAD.L" not in src.requested()

    src = FakeSource()
    collect_underlying_prices(db, src, "2027-01-06", sleep=lambda s: None)  # 7 days
    assert "DEAD.L" in src.requested() and "ERR.T" in src.requested()


def test_rate_limit_mid_run(db):
    src = FakeSource(rate_limit_on=3)  # call 1 is FX, call 2 the first symbol batch
    res = collect_underlying_prices(db, src, "2026-12-30", batch_size=1, sleep=lambda s: None)
    assert res["rate_limited"] and res["fx"] == ["JPY"]
    assert res["remaining"] == 3
    assert _st(db, "AAPL")["price_status"] == "ok"  # equal priority (no exposure): key order, "a" first
    pend = db.get_underlyings()
    pend = pend[pend["price_status"] == "pending"]
    assert len(pend) == 3 and pend["prices_tried_at"].isna().all()
    res2 = collect_underlying_prices(db, FakeSource(), "2026-12-30", batch_size=1, sleep=lambda s: None)
    assert res2["remaining"] == 0 and not res2["rate_limited"]
    assert _st(db, "7203.T")["price_status"] == "ok"


def test_other_exception_stops_with_error(db):
    res = collect_underlying_prices(db, FakeSource(boom_on=3), "2026-12-30", batch_size=1, sleep=lambda s: None)
    assert res["error"] == "connection reset" and not res["rate_limited"] and res["fx"] == ["JPY"]
    pend = db.get_underlyings()
    pend = pend[pend["price_status"] == "pending"]
    assert len(pend) == 3 and pend["prices_tried_at"].isna().all()


def test_direct_symbols_never_requested(db):
    df = db.get_underlyings()
    manual = _row("m", "VTI", source="manual", status="pending")
    db.save_underlyings(pd.concat([df, pd.DataFrame([manual])], ignore_index=True))
    db.add_asset(Asset(ticker="BABA", name="B", asset_type=AssetType.STOCK))
    src = FakeSource()
    collect_underlying_prices(db, src, "2026-12-30", sleep=lambda s: None)
    assert "BABA" not in src.requested() and "VTI" not in src.requested()


def test_unparseable_tried_at_is_stale(db):
    df = db.get_underlyings()
    df.loc[df["symbol"] == "AAPL", "prices_tried_at"] = "garbage"
    db.save_underlyings(df)
    src = FakeSource()
    collect_underlying_prices(db, src, "2026-12-30", sleep=lambda s: None)
    assert "AAPL" in src.requested()


def test_deadline_stops_before_batch(db):
    res = collect_underlying_prices(db, FakeSource(), "2026-12-30", deadline=0.0, sleep=lambda s: None)
    assert res["remaining"] == 4 and res["fx"] == [] and res["error"] is None


def test_fx_rates(db):
    collect_underlying_prices(db, FakeSource(), "2026-12-30", sleep=lambda s: None)
    fx = get_fx_rates(db, ["JPY", "USD"])
    assert list(fx.columns) == ["JPY", "USD"] and (fx["USD"] == 1.0).all() and fx["JPY"].notna().any()


def test_stored_ok_symbol_erroring_stays_ok(db):
    collect_underlying_prices(db, FakeSource(), "2026-12-30", sleep=lambda s: None)
    before = _st(db, "AAPL")["price_count"]

    class ErrSource(FakeSource):
        def download(self, symbols, start):
            return pd.DataFrame(index=pd.DatetimeIndex([])), {s: "boom" for s in symbols if s == "AAPL"}

    collect_underlying_prices(db, ErrSource(), "2026-12-31", sleep=lambda s: None)
    a = _st(db, "AAPL")
    assert a["price_status"] == "ok" and a["price_count"] == before and a["prices_tried_at"] == "2026-12-31"


def _fake_yf(monkeypatch, errors, frame=None):
    def fake(symbols, **kw):
        shared._ERRORS.clear()
        shared._ERRORS.update(errors)
        return frame if frame is not None else pd.DataFrame()
    monkeypatch.setattr(yf, "download", fake)


def test_source_connection_failure_raises(monkeypatch):
    _fake_yf(monkeypatch, {"A": "ConnectionError('dns')", "B": "Timeout()"})
    with pytest.raises(RuntimeError, match="yfinance download failed"):
        YFinancePriceSource().download(["A", "B"], "2026-01-01")


def test_source_missing_data_does_not_raise(monkeypatch):
    _fake_yf(monkeypatch, {"A": "possibly delisted; no price data found"})
    frame, errors = YFinancePriceSource().download(["A"], "2026-01-01")
    assert frame.empty and "A" in errors


def test_source_rate_limit_marker(monkeypatch):
    _fake_yf(monkeypatch, {"A": "Too Many Requests. Rate limited"})
    with pytest.raises(RateLimited):
        YFinancePriceSource().download(["A"], "2026-01-01")


def test_source_single_symbol_one_column(monkeypatch):
    idx = pd.date_range("2026-01-01", periods=3)
    _fake_yf(monkeypatch, {}, pd.DataFrame({"Close": [1.0, 2.0, 3.0], "Open": [1.0, 2.0, 3.0]}, index=idx))
    frame, _ = YFinancePriceSource().download(["A"], "2026-01-01")
    assert list(frame.columns) == ["A"] and len(frame) == 3


class SeriesSource(FakeSource):
    """Returns ``value`` for every business day from ``start`` through 2026-12-30."""

    def __init__(self, values):
        super().__init__()
        self.values = values

    def download(self, symbols, start):
        self.calls.append((list(symbols), start))
        idx = pd.bdate_range(start, "2026-12-30")
        return pd.DataFrame({s: [self.values.get(s, 1.0)] * len(idx) for s in symbols}, index=idx), {}


def _stored_spl(tmp_path, close=200.0):
    d = Database(str(tmp_path))
    idx = pd.bdate_range("2026-11-02", "2026-12-23")
    d.upsert_underlying_prices(pd.DataFrame({"symbol": "SPL", "date": idx, "close": close}))
    d.save_underlyings(pd.DataFrame([_row("s", "SPL", status="ok", prices_tried_at="2026-12-23",
                                          last_price_date="2026-12-23", price_count=len(idx))]))
    return d


def _closes(d, sym):
    return d.get_underlying_prices([sym])[sym]


def test_refresh_after_split_rescales_history(tmp_path):
    """F3: a 2:1 split showing up in the refresh overlap rescales older closes, so the series has no step."""
    d = _stored_spl(tmp_path)
    src = SeriesSource({"SPL": 100.0})
    collect_underlying_prices(d, src, "2026-12-30", sleep=lambda s: None)
    assert src.calls[-1] == (["SPL"], "2026-12-16")
    s = _closes(d, "SPL")
    assert s.min() == pytest.approx(100.0) and s.max() == pytest.approx(100.0)
    assert s.index.min() == pd.Timestamp("2026-11-02")


def test_refresh_within_tolerance_leaves_history(tmp_path):
    d = _stored_spl(tmp_path)
    collect_underlying_prices(d, SeriesSource({"SPL": 200.1}), "2026-12-30", sleep=lambda s: None)  # +0.05%
    s = _closes(d, "SPL")
    assert (s[s.index < "2026-12-16"] == 200.0).all()
    assert s[s.index >= "2026-12-16"].tolist() == pytest.approx([200.1] * int((s.index >= "2026-12-16").sum()))


def test_non_missing_error_leaves_never_stored_symbol_pending(db):
    """T4: a per-symbol failure that is not "no data" keeps a never-stored symbol pending, not no_data."""
    class PartialSource(FakeSource):
        def download(self, symbols, start):
            frame, errors = super().download(symbols, start)
            if "AAPL" in symbols:
                frame = frame.drop(columns=["AAPL"])
                errors["AAPL"] = "ReadTimeout('timed out')"
            return frame, errors

    res = collect_underlying_prices(db, PartialSource(), "2026-12-30", sleep=lambda s: None)
    a = _st(db, "AAPL")
    assert a["price_status"] == "pending" and pd.isna(a["prices_tried_at"])
    assert _st(db, "ERR.T")["price_status"] == "no_data" and _st(db, "DEAD.L")["price_status"] == "no_data"
    assert res["remaining"] == 1 and res["no_data"] == 2


def test_fx_first_for_every_mapped_currency(db):
    df = db.get_underlyings()
    df.loc[df["symbol"] == "DEAD.L", "currency"] = "GBP"
    db.save_underlyings(df)
    src = FakeSource()
    collect_underlying_prices(db, src, "2026-12-30", sleep=lambda s: None)
    # FX comes before any symbol batch, for every row with a symbol (DEAD.L has no prices yet)
    assert src.calls[0][0] == ["GBPUSD=X", "JPYUSD=X"]
    assert all("=X" not in s for c, _ in src.calls[1:] for s in c)


def test_fx_group_deadline_stops_before_symbols(db, monkeypatch):
    import src.data.underlying_prices as up
    db.upsert_underlying_prices(pd.DataFrame({"symbol": "JPYUSD=X", "date": pd.bdate_range("2026-12-01", "2026-12-20"),
                                              "close": 0.0065}))
    df = db.get_underlyings()
    df.loc[df["symbol"] == "DEAD.L", "currency"] = "GBP"
    db.save_underlyings(df)
    clock = {"t": 0.0}
    monkeypatch.setattr(up.time, "monotonic", lambda: clock["t"])

    class SlowSource(FakeSource):
        def download(self, symbols, start):
            clock["t"] = 100.0
            return super().download(symbols, start)

    src = SlowSource()
    res = collect_underlying_prices(db, src, "2026-12-30", deadline=50.0, sleep=lambda s: None)
    assert len(src.calls) == 1 and src.calls[0][0] == ["GBPUSD=X"]  # never stored: oldest start first
    assert res["remaining"] == 4 and res["fx"] == ["GBP", "JPY"] and res["downloaded"] == 0


def test_symbols_in_priority_order_and_batch_start(db, monkeypatch):
    """F4: exposure × staleness (capped at 30 days, 30 when never stored), tie-break by key."""
    import src.data.underlying_prices as up
    db.upsert_underlying_prices(pd.DataFrame({"symbol": "AAPL", "date": pd.bdate_range("2026-12-01", "2026-12-29"),
                                              "close": 5.0}))
    df = db.get_underlyings()
    df.loc[df["key"] == "a", ["last_price_date", "price_status", "prices_tried_at"]] = ["2026-12-29", "ok", "2026-12-29"]
    db.save_underlyings(df)
    monkeypatch.setattr(up, "key_exposure", lambda d: {"a": 10.0, "b": 1.0, "d": 2.0})
    src = FakeSource()
    collect_underlying_prices(db, src, "2026-12-30", batch_size=1, sleep=lambda s: None)
    syms = [c[0][0] for c in src.calls if "=X" not in c[0][0]]
    assert syms == ["ERR.T", "7203.T", "AAPL", "DEAD.L"]  # 60, 30, 10 (1 day stale), 0

    src = FakeSource()
    db.save_underlyings(df)  # reset; batch 2 holds AAPL (stored: start 2026-12-22) and DEAD.L (never stored)
    collect_underlying_prices(db, src, "2026-12-30", batch_size=2, sleep=lambda s: None)
    first = [c for c in src.calls if "=X" not in c[0][0]][0]
    assert first == (["ERR.T", "7203.T"], "2026-11-01")
    second = [c for c in src.calls if "=X" not in c[0][0]][1]
    assert second == (["AAPL", "DEAD.L"], "2026-11-01")  # batch start: the earliest member start


def test_pause_only_between_batches(db):
    pauses = []
    collect_underlying_prices(db, FakeSource(), "2026-12-30", batch_size=2, pause=45.0, sleep=pauses.append)
    assert pauses == [45.0]
