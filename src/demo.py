"""Demo-mode seed data: a sample dataset that lives in a separate data_dir
so live portfolios stay hidden when showing off the app.
"""
import os
import shutil
from datetime import date, timedelta
from typing import List, Tuple

import numpy as np
import pandas as pd

from src.attribution import AttributionEngine
from src.data.underlyings import set_manual_symbol, sync_underlyings, underlyings_lock
from src.database import Database
from src.identifiers import isin_check_digit
from src.models import Asset, AssetType, Portfolio, Position

DEMO_DATA_DIR = "data_demo"

# Files a reset leaves in place. Sector betas are 20 years of sector ETF data
# from Yahoo Finance (read by Streamlit's Stress tab): market data, not demo
# data, and they can't be rebuilt offline.
KEPT_ON_RESET: tuple[str, ...] = ("sector_betas.parquet",)

# Each row: (ticker, name, asset_type, sector, qty, cost_basis,
#            income_rate, payment_frequency).
# Units of income_rate depend on asset_type:
#   • Stock/ETF/Fund → $ per share PER PAYMENT (annual = rate × payment_frequency)
#   • Bond/CD/Cash   → annual %
_AssetRow = Tuple[str, str, str, str | None, float, float, float, int]

DEMO_PORTFOLIOS: dict[str, List[_AssetRow]] = {
    "Demo Brokerage": [
        ("ACME", "Acme Holdings",          "Stock", "Technology",          50, 230.00, 0.46,  4),
        ("BDRK", "Bedrock Industrial",     "Stock", "Industrials",         30, 165.00, 0.62,  4),
        ("CRST", "Crestpoint Healthcare",  "Stock", "Healthcare",          20, 388.00, 0.49,  4),
        ("DMND", "Diamond S&P Index ETF",  "ETF",   None,                 100, 510.00, 2.04,  4),
        ("EMRD", "Emerald Aggregate Bond", "ETF",   None,                 200,  73.00, 0.26, 12),
    ],
    "Demo Retirement": [
        ("FRTS", "Fortis Total Market",    "ETF",   None,                 150, 300.00, 1.09,  4),
        ("GRNT", "Granite Bond Fund",      "Fund",  None,                 400,  11.50, 0.11,  4),
        ("HRBR", "Harbor Treasury Bond",   "Bond",  None,                 100,  95.50, 4.25,  2),
    ],
    "Demo Cash & CDs": [
        ("USD_DEMO", "Demo USD",           "Cash",  None,               25000,   1.00, 4.50,  1),
        ("CD_18M",   "18-Month CD",        "CD",    None,               50000,   1.00, 4.85, 12),
        ("CD_5Y",    "5-Year CD",          "CD",    None,               30000,   1.00, 4.50, 12),
    ],
}


def _price_demo_underlyings(db: Database, dates: pd.DatetimeIndex) -> None:
    """Sync the underlyings table, then give ZENO a manual symbol and synthetic closes.

    ACME/BDRK/CRST resolve as direct (demo stocks with prices); the ISIN-only
    Nimbus row stays pending so the demo shows an unpriced name. No network.
    """
    rng = np.random.default_rng(seed=20260512)  # separate from the price generator's sequence
    path = np.cumprod(1 + rng.normal(0.00040, 0.014, len(dates)))
    closes = path * (60.0 / path[-1])
    with underlyings_lock(db):
        sync_underlyings(db)
        set_manual_symbol(db, "TICKER:ZENO", "ZENO")
        db.upsert_underlying_prices(pd.DataFrame({"symbol": "ZENO", "date": dates, "close": closes}))
        stats = db.underlying_price_stats(["ZENO"]).iloc[0]
        u = db.get_underlyings().astype(object)
        i = u.index[u["key"] == "TICKER:ZENO"][0]
        last = pd.Timestamp(stats["last"]).date().isoformat()
        for col, v in {"price_status": "ok", "first_price_date": pd.Timestamp(stats["first"]).date().isoformat(),
                       "last_price_date": last, "price_count": int(stats["count"]),
                       "prices_tried_at": last}.items():
            u.at[i, col] = v
        db.save_underlyings(u)


def _demo_isin(body9: str) -> str:
    """A made-up ISIN: prefix XS, a 9-character body and a computed check digit."""
    body11 = "XS" + body9
    return body11 + isin_check_digit(body11)


# Made-up ISINs for the demo stocks; they appear on the fund rows that hold them.
DEMO_ISINS: dict[str, str] = {
    "ACME": _demo_isin("000000011"),
    "BDRK": _demo_isin("000000022"),
    "CRST": _demo_isin("000000033"),
}
_OUTSIDE_ISIN = _demo_isin("000000044")


def _equity_holdings(weights: dict[str, float]) -> pd.DataFrame:
    """Rows for an equity fund: the three demo stocks plus two names that are
    not in the security master, one of them identified by ISIN alone."""
    names = {"ACME": "Acme Holdings", "BDRK": "Bedrock Industrial", "CRST": "Crestpoint Healthcare"}
    sectors = {row[0]: row[3] for row in DEMO_PORTFOLIOS["Demo Brokerage"] if row[2] == "Stock"}
    rows = [
        dict(holding_ticker=t, holding_name=names[t], isin=DEMO_ISINS[t], country="US",
             weight=w, asset_category="EC", asset_type="Stock", sector=sectors[t])
        for t, w in weights.items()
    ]
    rows.append(dict(holding_ticker="ZENO", holding_name="Zenith Outsider Corp", isin=None,
                     country="US", weight=0.20, asset_category="EC", asset_type="Stock",
                     sector="Technology"))
    rows.append(dict(holding_ticker=None, holding_name="Nimbus Overseas Ltd", isin=_OUTSIDE_ISIN,
                     country="GB", weight=0.15, asset_category="EC", asset_type="Stock",
                     sector="Technology"))
    return pd.DataFrame(rows)


def _bond_holdings(coupons: list[float], maturities: list[str]) -> pd.DataFrame:
    n = len(coupons)
    return pd.DataFrame([
        dict(holding_ticker=None, holding_name=f"Demo Bond {i + 1}", country="US",
             weight=1.0 / n, asset_category="DBT", maturity_date=maturities[i],
             coupon=coupons[i], sector="Government", asset_type="Bond")
        for i in range(n)
    ])


def is_seeded(db: Database) -> bool:
    """True if the demo dir already has portfolios in it."""
    return len(db.list_portfolios()) > 0


def reset(data_dir: str = DEMO_DATA_DIR) -> None:
    """Empty the demo data directory, except ``KEPT_ON_RESET``, so the next
    ``seed()`` starts fresh. A missing directory is left missing.

    A demo folder that is a symbolic link is refused: emptying it would empty
    whatever it points to, which could be the live dataset. Links *inside* the
    folder are removed, never followed.

    Raises:
        ValueError: ``data_dir`` is a symbolic link.
    """
    if os.path.islink(os.path.normpath(data_dir)):
        raise ValueError(
            f"{data_dir} is a symbolic link; refusing to reset it, since that would "
            "empty the folder it points to."
        )
    if not os.path.isdir(data_dir):
        return
    for entry in os.listdir(data_dir):
        if entry in KEPT_ON_RESET:
            continue
        path = os.path.join(data_dir, entry)
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)


def seed(data_dir: str = DEMO_DATA_DIR, with_prices: bool = True) -> Database:
    """Populate the demo data directory with sample portfolios.

    Idempotent: if the directory already has portfolios, returns the existing
    Database without overwriting. Call `reset()` first to force a re-seed.

    With prices, the daily metrics are calculated too, so every screen that
    reads stored metrics (performance, attribution) works straight away.
    """
    db = Database(data_dir)
    if is_seeded(db):
        # A seed whose metrics step failed left portfolios but no metrics;
        # finish it, so the screens that read stored metrics work.
        if with_prices and db.get_daily_portfolio_metrics().empty:
            AttributionEngine(db).refresh_all()
        return db

    # ── Assets ────────────────────────────────────────────────────────────────
    for rows in DEMO_PORTFOLIOS.values():
        for ticker, name, atype, sector, _qty, _cb, income, freq in rows:
            db.add_asset(Asset(
                ticker=ticker,
                name=name,
                asset_type=AssetType(atype),
                currency="USD",
                sector=sector,
                income_rate=float(income),
                payment_frequency=int(freq),
                isin=DEMO_ISINS.get(ticker),
            ))

    # ── Portfolios + positions ────────────────────────────────────────────────
    for pname, rows in DEMO_PORTFOLIOS.items():
        positions = []
        for ticker, name, atype, sector, qty, cb, income, freq in rows:
            asset = Asset(
                ticker=ticker, name=name,
                asset_type=AssetType(atype),
                currency="USD", sector=sector,
                income_rate=float(income), payment_frequency=int(freq),
                isin=DEMO_ISINS.get(ticker),
            )
            positions.append(Position(asset=asset, quantity=qty, cost_basis=cb))
        db.save_portfolio(Portfolio(name=pname, positions=positions))

    # ── Synthetic prices for equity-like tickers ──────────────────────────────
    if with_prices:
        rng = np.random.default_rng(seed=20260511)
        dates = pd.date_range(end=pd.Timestamp.today().normalize(), periods=504, freq="B")
        for rows in DEMO_PORTFOLIOS.values():
            for ticker, _name, atype, _sector, _qty, cb, _income, _freq in rows:
                if atype in ("Cash", "CD"):
                    continue  # constant-1.0 series is auto-generated
                # Per-asset-type drift/vol for realism
                mu, sigma = {
                    "Stock": (0.00040, 0.014),
                    "ETF":   (0.00030, 0.010),
                    "Fund":  (0.00025, 0.008),
                    "Bond":  (0.00010, 0.004),
                }.get(atype, (0.0002, 0.010))
                shocks = rng.normal(mu, sigma, len(dates))
                # Anchor end-of-series to ~ cost_basis × (1 + small drift)
                path = np.cumprod(1 + shocks)
                end_target = cb * float(rng.uniform(0.92, 1.18))
                scale = end_target / path[-1]
                prices = pd.DataFrame(
                    {"Close": path * scale},
                    index=dates,
                )
                db.save_prices(ticker, prices)

    # ── Fake yfinance fund-profile snapshot for the equity ETF ────────────────
    today = pd.Timestamp.today().date().isoformat()
    db.save_fund_profile(
        "DMND", today,
        asset_classes={
            "stockPosition": 0.99, "bondPosition": 0.0, "cashPosition": 0.01,
            "preferredPosition": 0.0, "convertiblePosition": 0.0, "otherPosition": 0.0,
        },
        sector_weightings={
            "technology": 0.30, "healthcare": 0.13, "financial_services": 0.13,
            "consumer_cyclical": 0.11, "consumer_defensive": 0.06,
            "communication_services": 0.10, "industrials": 0.08,
            "energy": 0.04, "utilities": 0.02, "basic_materials": 0.02,
            "realestate": 0.01,
        },
    )
    db.save_fund_profile(
        "EMRD", today,
        asset_classes={
            "stockPosition": 0.0, "bondPosition": 0.99, "cashPosition": 0.01,
            "preferredPosition": 0.0, "convertiblePosition": 0.0, "otherPosition": 0.0,
        },
        sector_weightings={},
    )

    # ── Holdings snapshots, so look-through works on the demo funds ───────────
    holdings_date = (date.today() - timedelta(days=60)).isoformat()
    db.save_fund_holdings(
        "DMND", holdings_date, _equity_holdings({"ACME": 0.35, "BDRK": 0.20, "CRST": 0.10}))
    db.save_fund_holdings(
        "FRTS", holdings_date, _equity_holdings({"ACME": 0.25, "BDRK": 0.25, "CRST": 0.15}))
    db.save_fund_holdings(
        "EMRD", holdings_date,
        _bond_holdings([3.5, 4.0, 4.5, 5.0], ["2029-06-15", "2031-03-01", "2034-09-30", "2036-12-15"]))
    db.save_fund_holdings(
        "GRNT", holdings_date,
        _bond_holdings([2.75, 3.25, 4.75], ["2028-05-15", "2030-11-15", "2033-08-01"]))

    if with_prices:
        _price_demo_underlyings(db, dates)
        AttributionEngine(db).refresh_all()

    return db
