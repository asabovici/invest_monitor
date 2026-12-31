import os
import tempfile
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import duckdb
from typing import List, Optional
from src.models import Asset, AssetType, Constituent, Position, Portfolio

ASSETS_FILE = "assets.parquet"
CONSTITUENTS_FILE = "constituents.parquet"
PORTFOLIOS_FILE = "portfolios.parquet"
POSITIONS_FILE = "positions.parquet"
TRADES_FILE = "trades.parquet"
FUND_HOLDINGS_FILE = "fund_holdings.parquet"
FUND_HOLDINGS_REFRESH_FILE = "fund_holdings_refresh.parquet"
FUND_HOLDINGS_COLUMNS = [
    "fund_ticker", "as_of_date", "holding_ticker", "holding_name", "weight", "sector", "asset_type",
    "cusip", "isin", "lei", "value_usd", "asset_category", "issuer_category", "country", "currency",
    "payoff", "is_derivative", "maturity_date", "coupon", "source", "filing_id",
]
_FUND_HOLDINGS_FLOAT_COLUMNS = ("weight", "value_usd", "coupon")
HOLDINGS_REFRESH_COLUMNS = ["fund_ticker", "last_tried_at", "status", "message", "filing_id"]
FUND_PROFILES_FILE = "fund_profiles.parquet"
SECTOR_BETAS_FILE  = "sector_betas.parquet"
DAILY_SECURITY_METRICS_FILE   = "daily_security_metrics.parquet"
DAILY_PORTFOLIO_METRICS_FILE  = "daily_portfolio_metrics.parquet"
DAILY_ATTRIBUTION_FILE        = "daily_attribution.parquet"
PRODUCTION_JOBS_FILE          = "production_jobs.parquet"
PRODUCTION_RUNS_FILE          = "production_runs.parquet"
GROUPS_FILE                   = "groups.parquet"
PORTFOLIO_GROUPS_FILE         = "portfolio_groups.parquet"
UNDERLYINGS_FILE = "underlyings.parquet"
UNDERLYING_PRICES_FILE = "underlying_prices.parquet"
UNDERLYING_COLUMNS = [
    "key", "isin", "cusip", "ticker", "name", "country", "holding_currency",
    "symbol", "currency", "exch_code", "symbol_source", "mapped_at",
    "price_status", "first_price_date", "last_price_date", "price_count", "prices_tried_at",
]
UNDERLYING_PRICE_COLUMNS = ["symbol", "date", "close"]
PRICES_DIR = "prices"


# os.umask can only be read by setting it, which is process-wide and racy with other
# threads creating files. Read it once at import, before any server threads exist.
_UMASK = os.umask(0)
os.umask(_UMASK)


def _write_parquet_atomic(df: pd.DataFrame, path: str) -> None:
    """Write ``df`` to a temp file beside ``path`` and ``os.replace`` it in, so readers never see a partial file."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".tmp-", suffix=".parquet")
    os.close(fd)
    try:
        df.to_parquet(tmp, index=False)
        os.chmod(tmp, 0o666 & ~_UMASK)  # mkstemp creates 0600; keep the default mode of a normal write
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


class Database:
    def __init__(self, data_dir: str = "data"):
        self.data_dir = data_dir
        self._init_store()

    # Default backfill values for columns added via schema migrations. Keyed by column name
    # across all tables: "source" only exists on fund_holdings.
    _MIGRATION_DEFAULTS = {"income_rate": 0.0, "payment_frequency": 1, "source": "csv"}

    def _init_store(self):
        os.makedirs(os.path.join(self.data_dir, PRICES_DIR), exist_ok=True)

        if not os.path.exists(self._underlying_prices_path()):
            _write_parquet_atomic(self._empty_underlying_prices(), self._underlying_prices_path())

        defaults = {
            self._underlyings_path(): UNDERLYING_COLUMNS,
            self._underlying_prices_path(): UNDERLYING_PRICE_COLUMNS,
            self._assets_path(): ["ticker", "name", "asset_type", "currency", "sector", "income_rate", "payment_frequency", "cusip", "isin", "edgar_id"],
            self._constituents_path(): ["parent_ticker", "constituent_ticker", "weight"],
            self._portfolios_path(): ["name", "created_at"],
            self._positions_path(): ["portfolio_name", "ticker", "quantity", "cost_basis"],
            self._trades_path(): ["trade_id", "portfolio_name", "ticker", "side", "quantity", "trade_price", "trade_date"],
            self._fund_holdings_path(): FUND_HOLDINGS_COLUMNS,
            self._fund_holdings_refresh_path(): HOLDINGS_REFRESH_COLUMNS,
            self._fund_profiles_path(): ["fund_ticker", "as_of_date", "category", "key", "weight"],
            self._sector_betas_path(): ["sector_a", "sector_b", "beta", "as_of_date"],
            self._daily_security_metrics_path(): [
                "date", "ticker", "price", "daily_return", "cum_return", "rolling_vol_21d",
            ],
            self._daily_portfolio_metrics_path(): [
                "date", "portfolio_name", "total_value", "daily_return",
                "cum_return", "rolling_vol_21d", "drawdown", "max_drawdown",
            ],
            self._daily_attribution_path(): [
                "date", "portfolio_name", "ticker", "weight",
                "position_return", "contribution_to_return", "asset_type", "sector",
            ],
            self._production_jobs_path(): [
                "job_name", "enabled", "interval_minutes", "last_run_at",
                "last_status", "last_error", "last_duration_seconds",
            ],
            self._production_runs_path(): [
                "run_id", "job_name", "started_at", "ended_at",
                "status", "error_message", "details", "duration_seconds",
            ],
            self._groups_path():            ["name", "description", "created_at"],
            self._portfolio_groups_path():  ["group_name", "portfolio_name"],
        }
        for path, columns in defaults.items():
            if not os.path.exists(path):
                _write_parquet_atomic(pd.DataFrame(columns=columns), path)
                continue
            # Backfill any newly-added columns on existing parquet files; the schema alone says
            # whether any is missing, so a large file is read whole only when it needs a backfill.
            present = set(pq.read_schema(path).names)
            if all(c in present for c in columns):
                continue
            df = pd.read_parquet(path)
            for c in columns:
                if c not in df.columns:
                    df[c] = self._MIGRATION_DEFAULTS.get(c, None)
            _write_parquet_atomic(df, path)

    # ── Paths ──────────────────────────────────────────────────────────────────

    def _assets_path(self) -> str:
        return os.path.join(self.data_dir, ASSETS_FILE)

    def _constituents_path(self) -> str:
        return os.path.join(self.data_dir, CONSTITUENTS_FILE)

    def _portfolios_path(self) -> str:
        return os.path.join(self.data_dir, PORTFOLIOS_FILE)

    def _positions_path(self) -> str:
        return os.path.join(self.data_dir, POSITIONS_FILE)

    def _trades_path(self) -> str:
        return os.path.join(self.data_dir, TRADES_FILE)

    def _fund_holdings_path(self) -> str:
        return os.path.join(self.data_dir, FUND_HOLDINGS_FILE)

    def _fund_holdings_refresh_path(self) -> str:
        return os.path.join(self.data_dir, FUND_HOLDINGS_REFRESH_FILE)

    def _fund_profiles_path(self) -> str:
        return os.path.join(self.data_dir, FUND_PROFILES_FILE)

    def _sector_betas_path(self) -> str:
        return os.path.join(self.data_dir, SECTOR_BETAS_FILE)

    def _daily_security_metrics_path(self) -> str:
        return os.path.join(self.data_dir, DAILY_SECURITY_METRICS_FILE)

    def _daily_portfolio_metrics_path(self) -> str:
        return os.path.join(self.data_dir, DAILY_PORTFOLIO_METRICS_FILE)

    def _daily_attribution_path(self) -> str:
        return os.path.join(self.data_dir, DAILY_ATTRIBUTION_FILE)

    def _production_jobs_path(self) -> str:
        return os.path.join(self.data_dir, PRODUCTION_JOBS_FILE)

    def _production_runs_path(self) -> str:
        return os.path.join(self.data_dir, PRODUCTION_RUNS_FILE)

    def _groups_path(self) -> str:
        return os.path.join(self.data_dir, GROUPS_FILE)

    def _portfolio_groups_path(self) -> str:
        return os.path.join(self.data_dir, PORTFOLIO_GROUPS_FILE)

    def _underlyings_path(self) -> str:
        return os.path.join(self.data_dir, UNDERLYINGS_FILE)

    def _underlying_prices_path(self) -> str:
        return os.path.join(self.data_dir, UNDERLYING_PRICES_FILE)

    def _prices_path(self, ticker: str) -> str:
        return os.path.join(self.data_dir, PRICES_DIR, f"{ticker}.parquet")

    # ── Assets ─────────────────────────────────────────────────────────────────

    _IDENTIFIER_COLUMNS = ("cusip", "isin", "edgar_id")

    def add_asset(self, asset: Asset):
        """Upsert an asset. An identifier left at ``None`` keeps the stored value."""
        assets_df = pd.read_parquet(self._assets_path())
        stored = assets_df[assets_df["ticker"] == asset.ticker]
        ids = {}
        for col in self._IDENTIFIER_COLUMNS:
            value = getattr(asset, col)
            if value is None and not stored.empty:
                old = stored.iloc[0][col]
                value = None if pd.isna(old) else str(old)
            ids[col] = value
        assets_df = assets_df[assets_df["ticker"] != asset.ticker]
        new_row = pd.DataFrame([{
            "ticker": asset.ticker,
            "name": asset.name,
            "asset_type": asset.asset_type.value,
            "currency": asset.currency,
            "sector": asset.sector,
            "income_rate": float(asset.income_rate or 0.0),
            "payment_frequency": int(asset.payment_frequency or 1),
            **ids,
        }])
        pd.concat([assets_df, new_row], ignore_index=True).to_parquet(self._assets_path(), index=False)

        constituents_df = pd.read_parquet(self._constituents_path())
        constituents_df = constituents_df[constituents_df["parent_ticker"] != asset.ticker]
        if asset.constituents:
            new_constituents = pd.DataFrame([{
                "parent_ticker": asset.ticker,
                "constituent_ticker": c.ticker,
                "weight": c.weight,
            } for c in asset.constituents])
            constituents_df = pd.concat([constituents_df, new_constituents], ignore_index=True)
        constituents_df.to_parquet(self._constituents_path(), index=False)

    def get_asset(self, ticker: str) -> Optional[Asset]:
        """The stored asset for ``ticker`` with its constituents, or ``None``.

        Exact match on ``ticker`` (callers that accept user input resolve case
        first, see ``src.services.tickers.stored_ticker``).
        """
        assets_df = self.get_all_assets()
        match = assets_df[assets_df["ticker"] == ticker]
        if match.empty:
            return None
        row = match.iloc[0]
        constituents_df = pd.read_parquet(self._constituents_path())
        mine = constituents_df[constituents_df["parent_ticker"] == ticker]
        return Asset(
            ticker=str(row["ticker"]),
            name=str(row["name"]),
            asset_type=AssetType(row["asset_type"]),
            currency=str(row["currency"]),
            sector=str(row["sector"]),
            income_rate=float(row["income_rate"]),
            payment_frequency=int(row["payment_frequency"]),
            constituents=[
                Constituent(ticker=str(c.constituent_ticker), weight=float(c.weight))
                for c in mine.itertuples()
            ],
            cusip=row["cusip"],
            isin=row["isin"],
            edgar_id=row["edgar_id"],
        )

    def get_all_tickers(self) -> List[str]:
        return pd.read_parquet(self._assets_path())["ticker"].tolist()

    # ── Portfolios ─────────────────────────────────────────────────────────────

    def save_portfolio(self, portfolio: Portfolio):
        """Upsert a portfolio and replace all its positions."""
        # Upsert portfolio metadata
        portfolios_df = pd.read_parquet(self._portfolios_path())
        # Keep the original created_at: it orders the portfolio list, and
        # replacing positions must not make a portfolio look newly created.
        previous = portfolios_df.loc[portfolios_df["name"] == portfolio.name, "created_at"]
        created_at = previous.iloc[0] if not previous.empty else pd.Timestamp.now().isoformat()
        portfolios_df = portfolios_df[portfolios_df["name"] != portfolio.name]
        new_portfolio = pd.DataFrame([{
            "name": portfolio.name,
            "created_at": created_at,
        }])
        pd.concat([portfolios_df, new_portfolio], ignore_index=True).to_parquet(
            self._portfolios_path(), index=False
        )

        # Replace positions for this portfolio
        positions_df = pd.read_parquet(self._positions_path())
        positions_df = positions_df[positions_df["portfolio_name"] != portfolio.name]
        if portfolio.positions:
            new_positions = pd.DataFrame([{
                "portfolio_name": portfolio.name,
                "ticker": pos.asset.ticker,
                "quantity": pos.quantity,
                "cost_basis": pos.cost_basis,
            } for pos in portfolio.positions])
            positions_df = pd.concat([positions_df, new_positions], ignore_index=True)
        positions_df.to_parquet(self._positions_path(), index=False)

    def list_portfolios(self) -> List[str]:
        """Return names of all saved portfolios."""
        con = duckdb.connect()
        result = con.execute(
            f"SELECT name FROM read_parquet('{self._portfolios_path()}') ORDER BY created_at DESC"
        ).fetchdf()
        return result["name"].tolist()

    def get_portfolio(self, name: str) -> Portfolio:
        """Load a portfolio with full position and asset data via a DuckDB join.

        Returns an empty Portfolio if the name exists in portfolios.parquet but
        has no positions yet (e.g. just created via the UI).
        """
        portfolios_df = pd.read_parquet(self._portfolios_path())
        if name not in portfolios_df["name"].values:
            raise ValueError(f"Portfolio '{name}' not found")

        con = duckdb.connect()
        rows = con.execute(f"""
            SELECT
                pos.ticker,
                pos.quantity,
                pos.cost_basis,
                a.name        AS asset_name,
                a.asset_type,
                a.currency,
                a.sector,
                a.income_rate,
                a.payment_frequency
            FROM read_parquet('{self._positions_path()}') pos
            JOIN read_parquet('{self._assets_path()}')    a
              ON pos.ticker = a.ticker
            WHERE pos.portfolio_name = ?
        """, [name]).fetchdf()

        if rows.empty:
            return Portfolio(name=name, positions=[])

        constituents_df = pd.read_parquet(self._constituents_path())

        def _clean_str(v, default=None):
            if v is None or pd.isna(v):
                return default
            s = str(v).strip()
            return s if s else default

        def _clean_float(v, default=0.0):
            if v is None or pd.isna(v):
                return default
            try:
                return float(v)
            except (TypeError, ValueError):
                return default

        def _clean_int(v, default=1):
            if v is None or pd.isna(v):
                return default
            try:
                return int(v)
            except (TypeError, ValueError):
                return default

        positions = []
        for _, row in rows.iterrows():
            cons = constituents_df[constituents_df["parent_ticker"] == row["ticker"]]
            asset = Asset(
                ticker=row["ticker"],
                name=_clean_str(row["asset_name"], default=row["ticker"]),
                asset_type=AssetType(row["asset_type"]),
                currency=_clean_str(row["currency"], default="USD"),
                sector=_clean_str(row["sector"]),
                income_rate=_clean_float(row.get("income_rate"), 0.0),
                payment_frequency=_clean_int(row.get("payment_frequency"), 1),
                constituents=[
                    Constituent(ticker=c["constituent_ticker"], weight=c["weight"])
                    for _, c in cons.iterrows()
                ],
            )
            positions.append(Position(asset=asset, quantity=row["quantity"], cost_basis=row["cost_basis"]))

        return Portfolio(name=name, positions=positions)

    def delete_portfolio(self, name: str):
        """Remove a portfolio and every trace of it.

        Deletes its rows from every table keyed by portfolio name: the
        portfolio itself, positions, trades, group memberships, daily
        portfolio metrics and daily attribution. Other portfolios are
        untouched, and a portfolio later created under the same name starts
        empty. Irreversible; there is no backup.
        """
        # The portfolio row goes LAST. If a write fails partway, the portfolio is
        # still listed, so the delete can be retried; removing it first would
        # leave its trades behind for a later portfolio of the same name to
        # inherit, with nothing left to retry against.
        for path in (
            self._positions_path(),
            self._trades_path(),
            self._portfolio_groups_path(),
            self._daily_portfolio_metrics_path(),
            self._daily_attribution_path(),
        ):
            df = pd.read_parquet(path)
            df[df["portfolio_name"] != name].to_parquet(path, index=False)

        portfolios_df = pd.read_parquet(self._portfolios_path())
        portfolios_df[portfolios_df["name"] != name].to_parquet(self._portfolios_path(), index=False)

    # ── Trades ─────────────────────────────────────────────────────────────────

    def record_trade(
        self,
        portfolio_name: str,
        ticker: str,
        side: str,
        quantity: float,
        trade_price: float,
        trade_date: str,
    ) -> None:
        """Append a trade to the ledger and apply it to positions.

        side must be 'BUY' or 'SELL'.  Buys use average-cost blending;
        sells reduce quantity (position removed if quantity reaches zero).

        Trades take effect in date order (ties by trade_id), not arrival
        order. A trade dated before an existing trade in the same ticker
        is applied by replaying that ticker's ledger; that is refused when
        the position holds quantity no trade accounts for (an imported
        opening balance), because a replay would erase it.

        Raises:
            ValueError: a SELL larger than the quantity held at that point,
                or a back-dated trade over an opening balance. Nothing is
                written in either case.
        """
        trades_df = pd.read_parquet(self._trades_path())
        trade_id = int(trades_df["trade_id"].max()) + 1 if not trades_df.empty else 1
        mine = trades_df[
            (trades_df["portfolio_name"] == portfolio_name) & (trades_df["ticker"] == ticker)
        ]
        new_ts = pd.Timestamp(trade_date)
        backdated = bool((pd.to_datetime(mine["trade_date"]) > new_ts).any()) if not mine.empty else False

        stored_qty, stored_cost = self._stored_position(portfolio_name, ticker)
        if not backdated:
            self._check_sell(ticker, side, quantity, stored_qty)
            final = self._apply_one(stored_qty, stored_cost, side, quantity, trade_price)
        else:
            final = self._replay_with(
                mine, trade_id, side, quantity, trade_price, trade_date, ticker, stored_qty, stored_cost,
            )

        new_row = pd.DataFrame([{
            "trade_id": trade_id,
            "portfolio_name": portfolio_name,
            "ticker": ticker,
            "side": side,
            "quantity": quantity,
            "trade_price": trade_price,
            "trade_date": trade_date,
        }])
        pd.concat([trades_df, new_row], ignore_index=True).to_parquet(self._trades_path(), index=False)
        self._set_position(portfolio_name, ticker, *final)

    @staticmethod
    def _apply_one(qty: float, cost: float, side: str, quantity: float, price: float) -> tuple[float, float]:
        """Position arithmetic for one trade: (new quantity, new cost basis per share)."""
        if side == "BUY":
            if qty <= 0:
                return quantity, price
            new_qty = qty + quantity
            return new_qty, round((qty * cost + quantity * price) / new_qty, 6)
        return qty - quantity, cost  # SELL keeps the average cost

    @staticmethod
    def _check_sell(ticker: str, side: str, quantity: float, held: float) -> None:
        if side == "SELL" and quantity > held + 1e-8:
            raise ValueError(f"cannot sell {quantity:g} {ticker}: only {held:g} held at that point")

    def _stored_position(self, portfolio_name: str, ticker: str) -> tuple[float, float]:
        positions_df = pd.read_parquet(self._positions_path())
        row = positions_df[(positions_df["portfolio_name"] == portfolio_name) & (positions_df["ticker"] == ticker)]
        if row.empty:
            return 0.0, 0.0
        return float(row["quantity"].iloc[0]), float(row["cost_basis"].iloc[0])

    def _replay_with(
        self, existing: pd.DataFrame, trade_id: int, side: str, quantity: float,
        price: float, trade_date: str, ticker: str, stored_qty: float, stored_cost: float,
    ) -> tuple[float, float]:
        """Replay one ticker's ledger plus a back-dated trade, in date order."""
        def ordered(df: pd.DataFrame) -> pd.DataFrame:
            return df.assign(_d=pd.to_datetime(df["trade_date"])).sort_values(["_d", "trade_id"])

        def untracked(qty: float, cost: float) -> ValueError:
            return ValueError(
                f"cannot back-date a trade in {ticker}: the position holds an opening balance "
                f"or an edit made outside the ledger that no trade accounts for "
                f"(stored {stored_qty:g} @ {stored_cost:g}, the trades give {qty:g} @ {cost:g})"
            )

        qty, cost = 0.0, 0.0
        for _, r in ordered(existing).iterrows():
            qty, cost = self._apply_one(qty, cost, str(r["side"]), float(r["quantity"]), float(r["trade_price"]))
            if qty < -1e-8:
                # The trades alone sell more than they bought, so something that
                # is not in the ledger was held. A later BUY would hide that.
                raise untracked(qty, cost)
        # A position sold to zero is stored as nothing while its replay still carries
        # the old average cost, so the cost is only comparable while shares are held.
        held = stored_qty > 1e-8
        if abs(qty - stored_qty) > 1e-6 or (held and abs(cost - stored_cost) > 1e-6 * max(1.0, abs(stored_cost))):
            raise untracked(qty, cost)
        incoming = pd.DataFrame([{
            "trade_id": trade_id, "side": side, "quantity": quantity,
            "trade_price": price, "trade_date": trade_date,
        }])
        qty, cost = 0.0, 0.0
        for _, r in ordered(pd.concat([existing, incoming], ignore_index=True)).iterrows():
            self._check_sell(ticker, str(r["side"]), float(r["quantity"]), qty)
            qty, cost = self._apply_one(qty, cost, str(r["side"]), float(r["quantity"]), float(r["trade_price"]))
        return qty, cost

    def _set_position(self, portfolio_name: str, ticker: str, qty: float, cost: float) -> None:
        positions_df = pd.read_parquet(self._positions_path())
        mask = (positions_df["portfolio_name"] == portfolio_name) & (positions_df["ticker"] == ticker)
        if qty <= 1e-8:
            positions_df = positions_df[~mask]
        elif mask.any():
            positions_df.loc[mask, "quantity"] = qty
            positions_df.loc[mask, "cost_basis"] = cost
        else:
            positions_df = pd.concat([positions_df, pd.DataFrame([{
                "portfolio_name": portfolio_name, "ticker": ticker,
                "quantity": qty, "cost_basis": cost,
            }])], ignore_index=True)
        positions_df.to_parquet(self._positions_path(), index=False)

    def list_trades(self, portfolio_name: Optional[str] = None) -> pd.DataFrame:
        """Return all trades sorted by date descending, optionally filtered by portfolio."""
        df = pd.read_parquet(self._trades_path())
        if portfolio_name:
            df = df[df["portfolio_name"] == portfolio_name]
        return df.sort_values("trade_date", ascending=False).reset_index(drop=True)

    def _apply_trade_to_positions(
        self,
        portfolio_name: str,
        ticker: str,
        side: str,
        quantity: float,
        trade_price: float,
    ) -> None:
        """Apply one trade to the stored position (no ledger write, no checks)."""
        qty, cost = self._stored_position(portfolio_name, ticker)
        if side == "SELL" and qty <= 0:
            return
        self._set_position(portfolio_name, ticker, *self._apply_one(qty, cost, side, quantity, trade_price))

    def get_position(self, portfolio_name: str, ticker: str) -> tuple[float, float] | None:
        """``(quantity, cost basis per share)`` of one position, or ``None`` if not held."""
        qty, cost = self._stored_position(portfolio_name, ticker)
        return None if qty <= 1e-8 else (qty, cost)

    def set_position(self, portfolio_name: str, ticker: str, quantity: float, cost_basis: float) -> None:
        """Set one position exactly. A quantity at or below 1e-8 removes it.

        Writes the positions table only: no trade is recorded and no asset is
        touched.
        """
        self._set_position(portfolio_name, ticker, quantity, cost_basis)

    def add_to_position(self, portfolio_name: str, ticker: str, quantity: float, cost_basis: float) -> None:
        """Add shares to a position, blending the average cost (a BUY without a ledger row)."""
        qty, cost = self._stored_position(portfolio_name, ticker)
        self._set_position(portfolio_name, ticker, *self._apply_one(qty, cost, "BUY", quantity, cost_basis))

    def update_positions_direct(self, portfolio_name: str, rows: list[dict]) -> None:
        """Replace positions for a portfolio with the given rows.

        Each row must have keys: ticker, quantity, cost_basis.
        """
        positions_df = pd.read_parquet(self._positions_path())
        positions_df = positions_df[positions_df["portfolio_name"] != portfolio_name]
        if rows:
            new_rows = pd.DataFrame([{
                "portfolio_name": portfolio_name,
                "ticker": r["ticker"],
                "quantity": r["quantity"],
                "cost_basis": r["cost_basis"],
            } for r in rows])
            positions_df = pd.concat([positions_df, new_rows], ignore_index=True)
        positions_df.to_parquet(self._positions_path(), index=False)

    def get_all_assets(self) -> pd.DataFrame:
        """Return the full assets table."""
        df = pd.read_parquet(self._assets_path())
        for col in ("name", "sector", "currency"):
            if col in df.columns:
                df[col] = df[col].fillna("").astype(str)
        if "income_rate" in df.columns:
            df["income_rate"] = pd.to_numeric(df["income_rate"], errors="coerce").fillna(0.0)
        else:
            df["income_rate"] = 0.0
        if "payment_frequency" in df.columns:
            df["payment_frequency"] = (
                pd.to_numeric(df["payment_frequency"], errors="coerce").fillna(1).astype(int)
            )
        else:
            df["payment_frequency"] = 1
        for col in self._IDENTIFIER_COLUMNS:
            if col not in df.columns:
                df[col] = None
            df[col] = df[col].astype(object).where(df[col].notna() & (df[col] != ""), None)
        return df

    def update_assets_direct(self, assets_df: pd.DataFrame) -> None:
        """Overwrite the assets table with the supplied DataFrame.

        Identifier columns absent from the frame are kept from the stored table by ticker.
        """
        missing = [c for c in self._IDENTIFIER_COLUMNS if c not in assets_df.columns]
        if missing:
            stored = self.get_all_assets().drop_duplicates("ticker").set_index("ticker")
            assets_df = assets_df.copy()
            for col in missing:
                assets_df[col] = assets_df["ticker"].map(stored[col])
        assets_df.to_parquet(self._assets_path(), index=False)

    # ── Prices ─────────────────────────────────────────────────────────────────

    def save_prices(self, ticker: str, df: pd.DataFrame):
        """df should have a DatetimeIndex and a 'Close' column."""
        new_df = df[["Close"]].copy()
        new_df.index = pd.to_datetime(new_df.index)
        new_df.index.name = "date"
        new_df.columns = ["price"]

        prices_path = self._prices_path(ticker)
        if os.path.exists(prices_path):
            existing = pd.read_parquet(prices_path)
            combined = pd.concat([existing, new_df])
            combined = combined[~combined.index.duplicated(keep="last")]
            combined.sort_index(inplace=True)
            combined.to_parquet(prices_path)
        else:
            new_df.sort_index(inplace=True)
            new_df.to_parquet(prices_path)

    # ── Fund holdings (lookthrough) ────────────────────────────────────────────

    def _read_fund_holdings(self) -> pd.DataFrame:
        df = pd.read_parquet(self._fund_holdings_path())
        for c in _FUND_HOLDINGS_FLOAT_COLUMNS:
            df[c] = df[c].astype(float)
        return df

    def save_fund_holdings(
        self,
        fund_ticker: str,
        as_of_date: str,
        holdings: pd.DataFrame,
        source: str = "csv",
        filing_id: Optional[str] = None,
    ) -> None:
        """Store a holdings snapshot for a fund/ETF.

        holdings needs holding_ticker, holding_name, weight, sector, asset_type; any other
        FUND_HOLDINGS_COLUMNS missing from it are stored as None.
        Replaces any existing snapshot for the same (fund_ticker, as_of_date, source).
        """
        df = self._read_fund_holdings()
        same = (df["fund_ticker"] == fund_ticker) & (df["as_of_date"] == as_of_date) & (df["source"] == source)
        df = df[~same]
        new_rows = holdings.copy()
        new_rows["fund_ticker"] = fund_ticker
        new_rows["as_of_date"] = as_of_date
        new_rows["source"] = source
        new_rows["filing_id"] = filing_id
        for c in FUND_HOLDINGS_COLUMNS:
            if c not in new_rows.columns:
                new_rows[c] = None
        new_rows = new_rows[FUND_HOLDINGS_COLUMNS]
        out = pd.concat([df.astype(object), new_rows.astype(object)], ignore_index=True)
        for c in _FUND_HOLDINGS_FLOAT_COLUMNS:
            out[c] = out[c].astype(float)
        _write_parquet_atomic(out, self._fund_holdings_path())

    def get_fund_holdings(
        self, fund_ticker: str, as_of_date: Optional[str] = None, sources: tuple = ("csv",)
    ) -> pd.DataFrame:
        """Return holdings for a fund.  If as_of_date is None, returns the latest snapshot.

        Only rows from ``sources`` are considered (CSV uploads by default).
        """
        df = self._read_fund_holdings()
        df = df[(df["fund_ticker"] == fund_ticker) & df["source"].isin(sources)]
        if df.empty:
            return df
        if as_of_date is None:
            as_of_date = df["as_of_date"].max()
        return df[df["as_of_date"] == as_of_date].reset_index(drop=True)

    def list_fund_holdings_dates(self, fund_ticker: str, sources: tuple = ("csv",)) -> List[str]:
        """Return all snapshot dates for a fund, newest first."""
        df = pd.read_parquet(self._fund_holdings_path())
        df = df[(df["fund_ticker"] == fund_ticker) & df["source"].isin(sources)]
        return sorted(df["as_of_date"].unique().tolist(), reverse=True)

    def delete_fund_holdings(self, fund_ticker: str, as_of_date: str, source: str = "csv") -> None:
        """Remove a specific holdings snapshot."""
        df = pd.read_parquet(self._fund_holdings_path())
        same = (df["fund_ticker"] == fund_ticker) & (df["as_of_date"] == as_of_date) & (df["source"] == source)
        _write_parquet_atomic(df[~same], self._fund_holdings_path())

    def list_funds_with_holdings(self, sources: tuple = ("csv",)) -> List[str]:
        """Return all fund tickers that have at least one holdings snapshot."""
        df = pd.read_parquet(self._fund_holdings_path())
        return df[df["source"].isin(sources)]["fund_ticker"].unique().tolist()

    def list_fund_holdings_snapshots(self) -> pd.DataFrame:
        """One row per (fund_ticker, as_of_date, source) with its filing_id and holding count."""
        df = pd.read_parquet(self._fund_holdings_path())
        cols = ["fund_ticker", "as_of_date", "source", "filing_id", "holdings"]
        if df.empty:
            return pd.DataFrame(columns=cols)
        g = df.groupby(["fund_ticker", "as_of_date", "source"], dropna=False)
        out = g.agg(filing_id=("filing_id", "first"), holdings=("holding_ticker", "size")).reset_index()
        return out[cols]

    def record_holdings_refresh(
        self, fund_ticker: str, status: str, message: str = "", filing_id: Optional[str] = None
    ) -> None:
        """Upsert the last refresh attempt for a fund (status: ok | unchanged | not_found | error)."""
        df = pd.read_parquet(self._fund_holdings_refresh_path())
        df = df[df["fund_ticker"] != fund_ticker]
        row = pd.DataFrame([{
            "fund_ticker": fund_ticker,
            "last_tried_at": pd.Timestamp.now(tz="UTC").isoformat(),
            "status": status,
            "message": message,
            "filing_id": filing_id,
        }])
        _write_parquet_atomic(
            pd.concat([df.astype(object), row.astype(object)], ignore_index=True),
            self._fund_holdings_refresh_path(),
        )

    def get_holdings_refresh(self) -> pd.DataFrame:
        return pd.read_parquet(self._fund_holdings_refresh_path())

    # ── Underlyings (equities held inside funds) ──────────────────────────────

    @staticmethod
    def _empty_underlying_prices() -> pd.DataFrame:
        return pd.DataFrame({
            "symbol": pd.Series(dtype="string"),
            "date": pd.Series(dtype="datetime64[ns]"),
            "close": pd.Series(dtype=float),
        })

    def get_underlyings(self) -> pd.DataFrame:
        df = pd.read_parquet(self._underlyings_path())
        for c in UNDERLYING_COLUMNS:
            if c not in df.columns:
                df[c] = None
        df = df[UNDERLYING_COLUMNS].copy()
        df["price_count"] = pd.to_numeric(df["price_count"], errors="coerce").fillna(0).astype(int)
        return df

    def save_underlyings(self, df: pd.DataFrame) -> None:
        """Atomically replace the underlyings table, keeping only UNDERLYING_COLUMNS in order."""
        out = df.copy()
        for c in UNDERLYING_COLUMNS:
            if c not in out.columns:
                out[c] = None
        out = out[UNDERLYING_COLUMNS].reset_index(drop=True)
        counts = pd.to_numeric(out["price_count"], errors="coerce").fillna(0).astype(int)
        out = out.astype(object).where(out.notna(), None)
        out["price_count"] = counts
        _write_parquet_atomic(out, self._underlyings_path())

    def get_underlying_prices(self, symbols: List[str], start: Optional[str] = None) -> pd.DataFrame:
        """Wide closes (DatetimeIndex 'date', one column per requested symbol with data).

        A symbol that is a held asset's ticker with a prices/<T>.parquet file is read from that file.
        """
        symbols = list(dict.fromkeys(symbols))
        if not symbols:
            return pd.DataFrame()
        held = set(self.get_all_assets()["ticker"])
        frames = {}
        rest = []
        for sym in symbols:
            path = self._prices_path(sym)
            if sym in held and os.path.exists(path):
                series = pd.read_parquet(path)["price"].dropna()
                if not series.empty:
                    frames[sym] = series
            else:
                rest.append(sym)
        if rest:
            try:
                long = pd.read_parquet(self._underlying_prices_path(), filters=[("symbol", "in", rest)])
            except (pa.ArrowTypeError, pa.ArrowInvalid):  # an old empty file has a null-typed symbol column
                long = pd.read_parquet(self._underlying_prices_path())
                long = long[long["symbol"].isin(rest)]
            if not long.empty:
                wide = long.pivot_table(index="date", columns="symbol", values="close", aggfunc="last")
                for sym in wide.columns:
                    frames[sym] = wide[sym].dropna()
        if not frames:
            return pd.DataFrame()
        out = pd.DataFrame({s: frames[s] for s in symbols if s in frames}).sort_index()
        out.index = pd.to_datetime(out.index)
        out.index.name = "date"
        if start:
            out = out[out.index >= pd.Timestamp(start)]
        return out

    def upsert_underlying_prices(self, df_long: pd.DataFrame) -> None:
        """Merge long rows (symbol, date, close) on (symbol, date), keeping the last value."""
        new = df_long[UNDERLYING_PRICE_COLUMNS].copy()
        new["date"] = pd.to_datetime(new["date"])
        new["close"] = new["close"].astype(float)
        existing = pd.read_parquet(self._underlying_prices_path())
        existing["date"] = pd.to_datetime(existing["date"])
        out = pd.concat([existing, new], ignore_index=True)
        out = out.drop_duplicates(["symbol", "date"], keep="last")
        out = out.sort_values(["symbol", "date"]).reset_index(drop=True)
        _write_parquet_atomic(out, self._underlying_prices_path())

    def rescale_underlying_prices(self, symbol: str, before_date, factor: float) -> int:
        """Multiply ``symbol``'s stored closes dated before ``before_date`` by ``factor``; returns rows changed."""
        df = pd.read_parquet(self._underlying_prices_path())
        df["date"] = pd.to_datetime(df["date"])
        mask = (df["symbol"] == symbol) & (df["date"] < pd.Timestamp(before_date))
        n = int(mask.sum())
        if n:
            df.loc[mask, "close"] = df.loc[mask, "close"].astype(float) * float(factor)
            _write_parquet_atomic(df, self._underlying_prices_path())
        return n

    def underlying_price_stats(self, symbols: Optional[List[str]] = None) -> pd.DataFrame:
        if symbols is None:
            df = pd.read_parquet(self._underlying_prices_path())
        else:
            try:
                df = pd.read_parquet(self._underlying_prices_path(), filters=[("symbol", "in", list(symbols))])
            except (pa.ArrowTypeError, pa.ArrowInvalid):  # an old empty file has a null-typed symbol column
                df = pd.read_parquet(self._underlying_prices_path())
                df = df[df["symbol"].isin(symbols)]
        if df.empty:
            return pd.DataFrame(columns=["symbol", "first", "last", "count"])
        g = df.groupby("symbol")["date"]
        return pd.DataFrame({"first": g.min(), "last": g.max(), "count": g.size()}).reset_index()

    # ── Fund profiles (asset class + sector weightings) ───────────────────────

    def save_fund_profile(
        self,
        fund_ticker: str,
        as_of_date: str,
        asset_classes: dict,
        sector_weightings: dict,
    ) -> None:
        """Store an aggregate fund profile snapshot from yfinance FundsData.

        asset_classes: dict like {'stockPosition': 0.99, 'bondPosition': 0.0, ...}
        sector_weightings: dict like {'technology': 0.35, 'healthcare': 0.08, ...}

        Replaces any existing profile for the same (fund_ticker, as_of_date).
        """
        df = pd.read_parquet(self._fund_profiles_path())
        df = df[~((df["fund_ticker"] == fund_ticker) & (df["as_of_date"] == as_of_date))]
        rows = []
        for k, v in (asset_classes or {}).items():
            rows.append({
                "fund_ticker": fund_ticker,
                "as_of_date": as_of_date,
                "category": "asset_class",
                "key": k,
                "weight": float(v) if v is not None else 0.0,
            })
        for k, v in (sector_weightings or {}).items():
            rows.append({
                "fund_ticker": fund_ticker,
                "as_of_date": as_of_date,
                "category": "sector",
                "key": k,
                "weight": float(v) if v is not None else 0.0,
            })
        if rows:
            df = pd.concat([df, pd.DataFrame(rows)], ignore_index=True)
        df.to_parquet(self._fund_profiles_path(), index=False)

    def get_fund_profile(self, fund_ticker: str, as_of_date: Optional[str] = None) -> dict:
        """Return {'as_of_date', 'asset_classes', 'sector_weightings'} for a fund.
        If as_of_date is None, returns the latest snapshot.
        Returns empty dicts if no profile exists.
        """
        df = pd.read_parquet(self._fund_profiles_path())
        df = df[df["fund_ticker"] == fund_ticker]
        if df.empty:
            return {"as_of_date": None, "asset_classes": {}, "sector_weightings": {}}
        if as_of_date is None:
            as_of_date = df["as_of_date"].max()
        snap = df[df["as_of_date"] == as_of_date]
        asset_classes = dict(zip(
            snap[snap["category"] == "asset_class"]["key"],
            snap[snap["category"] == "asset_class"]["weight"],
        ))
        sectors = dict(zip(
            snap[snap["category"] == "sector"]["key"],
            snap[snap["category"] == "sector"]["weight"],
        ))
        return {"as_of_date": as_of_date, "asset_classes": asset_classes, "sector_weightings": sectors}

    def list_fund_profile_dates(self, fund_ticker: str) -> List[str]:
        """Return all profile snapshot dates for a fund, newest first."""
        df = pd.read_parquet(self._fund_profiles_path())
        dates = df[df["fund_ticker"] == fund_ticker]["as_of_date"].unique().tolist()
        return sorted(dates, reverse=True)

    def delete_fund_profile(self, fund_ticker: str, as_of_date: str) -> None:
        """Remove a specific profile snapshot."""
        df = pd.read_parquet(self._fund_profiles_path())
        df[~((df["fund_ticker"] == fund_ticker) & (df["as_of_date"] == as_of_date))].to_parquet(
            self._fund_profiles_path(), index=False
        )

    # ── Sector betas ──────────────────────────────────────────────────────────

    def save_sector_betas(self, betas: pd.DataFrame, as_of_date: Optional[str] = None) -> None:
        """Store a pairwise sector-beta snapshot.

        `betas` must have columns: sector_a, sector_b, beta. Replaces any
        existing snapshot for the same as_of_date (default = today).
        """
        if as_of_date is None:
            as_of_date = pd.Timestamp.today().date().isoformat()

        existing = pd.read_parquet(self._sector_betas_path())
        existing = existing[existing["as_of_date"] != as_of_date]

        new_rows = betas[["sector_a", "sector_b", "beta"]].copy()
        new_rows["as_of_date"] = as_of_date
        pd.concat([existing, new_rows], ignore_index=True).to_parquet(
            self._sector_betas_path(), index=False
        )

    def get_sector_betas(self, as_of_date: Optional[str] = None) -> pd.DataFrame:
        """Return sector betas as a long DataFrame (sector_a, sector_b, beta).
        If as_of_date is None, returns the latest snapshot. Empty if none."""
        df = pd.read_parquet(self._sector_betas_path())
        if df.empty:
            return df
        if as_of_date is None:
            as_of_date = df["as_of_date"].max()
        return df[df["as_of_date"] == as_of_date].reset_index(drop=True)

    def list_sector_beta_dates(self) -> List[str]:
        """Return all sector-beta snapshot dates, newest first."""
        df = pd.read_parquet(self._sector_betas_path())
        return sorted(df["as_of_date"].unique().tolist(), reverse=True)

    # ── Daily metrics (returns, risk, attribution) ─────────────────────────────

    @staticmethod
    def _upsert_parquet(path: str, df: pd.DataFrame, key_cols: List[str]) -> None:
        """Drop rows in the existing parquet whose key_cols overlap with df,
        then append df and rewrite. No-op if df is empty."""
        if df is None or df.empty:
            return
        existing = pd.read_parquet(path)
        if not existing.empty:
            # Index both sides on the key tuple for an O(n) anti-join.
            new_keys = pd.MultiIndex.from_frame(df[key_cols])
            old_keys = pd.MultiIndex.from_frame(existing[key_cols])
            existing = existing[~old_keys.isin(new_keys)]
        pd.concat([existing, df], ignore_index=True).to_parquet(path, index=False)

    @staticmethod
    def _replace_parquet(path: str, df: pd.DataFrame, scope_cols: List[str]) -> None:
        """Replace every stored row whose scope appears in ``df``.

        Use this instead of ``_upsert_parquet`` for frames carrying
        path-dependent columns — a running compound like ``cum_return`` or
        ``max_drawdown`` is only meaningful relative to the start of the
        series it was computed over. Merging such a column per-date leaves
        rows compounded from different baselines in one series, which
        silently reports a wrong total. Replacing by scope keeps each
        series whole and single-baselined.

        No-op when ``df`` is empty, so a failed recompute cannot delete a
        portfolio's stored history.
        """
        if df is None or df.empty:
            return
        existing = pd.read_parquet(path)
        if not existing.empty:
            new_scopes = pd.MultiIndex.from_frame(df[scope_cols].drop_duplicates())
            old_scopes = pd.MultiIndex.from_frame(existing[scope_cols])
            existing = existing[~old_scopes.isin(new_scopes)]
        pd.concat([existing, df], ignore_index=True).to_parquet(path, index=False)

    def save_daily_security_metrics(self, df: pd.DataFrame) -> None:
        """Replace each ticker's whole series (it carries ``cum_return``)."""
        self._replace_parquet(
            self._daily_security_metrics_path(), df, ["ticker"],
        )

    def get_daily_security_metrics(
        self, ticker: Optional[str] = None,
        start_date: Optional[str] = None,
    ) -> pd.DataFrame:
        df = pd.read_parquet(self._daily_security_metrics_path())
        if ticker is not None and not df.empty:
            df = df[df["ticker"] == ticker]
        if start_date is not None and not df.empty:
            df = df[pd.to_datetime(df["date"]) >= pd.to_datetime(start_date)]
        return df.reset_index(drop=True)

    def latest_security_metric_date(self) -> Optional[pd.Timestamp]:
        df = pd.read_parquet(self._daily_security_metrics_path())
        if df.empty:
            return None
        return pd.to_datetime(df["date"]).max()

    def save_daily_portfolio_metrics(self, df: pd.DataFrame) -> None:
        """Replace each portfolio's whole series.

        Carries ``cum_return``, ``drawdown`` and ``max_drawdown``, all
        path-dependent — see :meth:`_replace_parquet`.
        """
        self._replace_parquet(
            self._daily_portfolio_metrics_path(), df, ["portfolio_name"],
        )

    def get_daily_portfolio_metrics(
        self, portfolio_name: Optional[str] = None,
        start_date: Optional[str] = None,
    ) -> pd.DataFrame:
        df = pd.read_parquet(self._daily_portfolio_metrics_path())
        if portfolio_name is not None and not df.empty:
            df = df[df["portfolio_name"] == portfolio_name]
        if start_date is not None and not df.empty:
            df = df[pd.to_datetime(df["date"]) >= pd.to_datetime(start_date)]
        return df.reset_index(drop=True)

    def latest_portfolio_metric_date(self, portfolio_name: Optional[str] = None) -> Optional[pd.Timestamp]:
        df = self.get_daily_portfolio_metrics(portfolio_name=portfolio_name)
        if df.empty:
            return None
        return pd.to_datetime(df["date"]).max()

    def save_daily_attribution(self, df: pd.DataFrame) -> None:
        """Replace each portfolio's whole attribution set.

        Per-row ``contribution_to_return`` is path-independent, but readers
        sum it over a window, so a row set mixed from runs with different
        position sets double-counts. The series is replaced as a unit for
        the same reason the portfolio metrics are.
        """
        self._replace_parquet(
            self._daily_attribution_path(), df, ["portfolio_name"],
        )

    def get_daily_attribution(
        self, portfolio_name: Optional[str] = None,
        start_date: Optional[str] = None,
    ) -> pd.DataFrame:
        df = pd.read_parquet(self._daily_attribution_path())
        if portfolio_name is not None and not df.empty:
            df = df[df["portfolio_name"] == portfolio_name]
        if start_date is not None and not df.empty:
            df = df[pd.to_datetime(df["date"]) >= pd.to_datetime(start_date)]
        return df.reset_index(drop=True)

    # ── Production: scheduled job state + run log ─────────────────────────────

    def get_production_jobs(self) -> pd.DataFrame:
        df = pd.read_parquet(self._production_jobs_path())
        if df.empty:
            return df
        if "enabled" in df.columns:
            df["enabled"] = df["enabled"].fillna(True).astype(bool)
        if "interval_minutes" in df.columns:
            df["interval_minutes"] = (
                pd.to_numeric(df["interval_minutes"], errors="coerce").fillna(0).astype(int)
            )
        if "last_run_at" in df.columns:
            df["last_run_at"] = pd.to_datetime(df["last_run_at"], errors="coerce")
        return df.reset_index(drop=True)

    def upsert_production_job(
        self,
        job_name: str,
        *,
        enabled: Optional[bool] = None,
        interval_minutes: Optional[int] = None,
        last_run_at: Optional[pd.Timestamp] = None,
        last_status: Optional[str] = None,
        last_error: Optional[str] = None,
        last_duration_seconds: Optional[float] = None,
    ) -> None:
        """Upsert a single job row keyed on `job_name`. Only the keyword args
        you pass in are written — `None` means "leave the existing value"."""
        df = self.get_production_jobs()
        # Existing row (if any) — preserve fields we aren't updating.
        if not df.empty and job_name in df["job_name"].values:
            existing = df[df["job_name"] == job_name].iloc[0].to_dict()
            df = df[df["job_name"] != job_name]
        else:
            existing = {
                "job_name": job_name,
                "enabled": True,
                "interval_minutes": 0,
                "last_run_at": pd.NaT,
                "last_status": "never_run",
                "last_error": None,
                "last_duration_seconds": None,
            }

        if enabled              is not None: existing["enabled"]              = bool(enabled)
        if interval_minutes     is not None: existing["interval_minutes"]     = int(interval_minutes)
        if last_run_at          is not None: existing["last_run_at"]          = last_run_at
        if last_status          is not None: existing["last_status"]          = last_status
        if last_error           is not None: existing["last_error"]           = last_error
        if last_duration_seconds is not None: existing["last_duration_seconds"] = float(last_duration_seconds)

        pd.concat([df, pd.DataFrame([existing])], ignore_index=True).to_parquet(
            self._production_jobs_path(), index=False
        )

    def append_production_run(
        self,
        job_name: str,
        started_at: pd.Timestamp,
        ended_at: pd.Timestamp,
        status: str,
        error_message: Optional[str] = None,
        details: Optional[str] = None,
        duration_seconds: Optional[float] = None,
    ) -> int:
        """Append a row to the run log. Returns the new run_id."""
        df = pd.read_parquet(self._production_runs_path())
        if df.empty or "run_id" not in df.columns or df["run_id"].dropna().empty:
            run_id = 1
        else:
            run_id = int(df["run_id"].max()) + 1
        row = pd.DataFrame([{
            "run_id":          run_id,
            "job_name":        job_name,
            "started_at":      started_at,
            "ended_at":        ended_at,
            "status":          status,
            "error_message":   error_message,
            "details":         details,
            "duration_seconds": duration_seconds,
        }])
        pd.concat([df, row], ignore_index=True).to_parquet(self._production_runs_path(), index=False)
        return run_id

    # ── Portfolio groups (many-to-many tagging) ───────────────────────────────

    def list_groups(self) -> List[str]:
        """Return all group names, sorted alphabetically."""
        df = pd.read_parquet(self._groups_path())
        if df.empty:
            return []
        return sorted(df["name"].dropna().tolist())

    def get_group_description(self, name: str) -> Optional[str]:
        df = pd.read_parquet(self._groups_path())
        match = df[df["name"] == name]
        if match.empty:
            return None
        v = match.iloc[0].get("description")
        return None if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)

    def create_group(self, name: str, description: str = "") -> None:
        """Upsert a group. Idempotent — re-creating preserves the original
        `created_at` and just updates the description."""
        df = pd.read_parquet(self._groups_path())
        existing_at = None
        if not df.empty and name in df["name"].values:
            existing_at = df.loc[df["name"] == name, "created_at"].iloc[0]
            df = df[df["name"] != name]
        row = pd.DataFrame([{
            "name":        name,
            "description": description,
            "created_at":  existing_at or pd.Timestamp.now().isoformat(),
        }])
        pd.concat([df, row], ignore_index=True).to_parquet(
            self._groups_path(), index=False
        )

    def delete_group(self, name: str) -> None:
        """Remove a group and clear all its memberships."""
        df = pd.read_parquet(self._groups_path())
        df[df["name"] != name].to_parquet(self._groups_path(), index=False)
        mem = pd.read_parquet(self._portfolio_groups_path())
        mem[mem["group_name"] != name].to_parquet(
            self._portfolio_groups_path(), index=False
        )

    def get_group_members(self, group_name: str) -> List[str]:
        """Return portfolio names that belong to this group, sorted."""
        mem = pd.read_parquet(self._portfolio_groups_path())
        if mem.empty:
            return []
        return sorted(mem.loc[mem["group_name"] == group_name, "portfolio_name"].tolist())

    def get_groups_for_portfolio(self, portfolio_name: str) -> List[str]:
        """Return groups that this portfolio belongs to, sorted."""
        mem = pd.read_parquet(self._portfolio_groups_path())
        if mem.empty:
            return []
        return sorted(mem.loc[mem["portfolio_name"] == portfolio_name, "group_name"].tolist())

    def add_to_group(self, group_name: str, portfolio_name: str) -> None:
        """Idempotent — adding the same (group, portfolio) twice is a no-op."""
        mem = pd.read_parquet(self._portfolio_groups_path())
        already = (
            not mem.empty
            and ((mem["group_name"] == group_name) & (mem["portfolio_name"] == portfolio_name)).any()
        )
        if already:
            return
        row = pd.DataFrame([{"group_name": group_name, "portfolio_name": portfolio_name}])
        pd.concat([mem, row], ignore_index=True).to_parquet(
            self._portfolio_groups_path(), index=False
        )

    def remove_from_group(self, group_name: str, portfolio_name: str) -> None:
        mem = pd.read_parquet(self._portfolio_groups_path())
        mem[~((mem["group_name"] == group_name) & (mem["portfolio_name"] == portfolio_name))
            ].to_parquet(self._portfolio_groups_path(), index=False)

    def set_group_members(self, group_name: str, portfolio_names: List[str]) -> None:
        """Replace the membership list for a group atomically."""
        mem = pd.read_parquet(self._portfolio_groups_path())
        kept = mem[mem["group_name"] != group_name]
        new = pd.DataFrame([
            {"group_name": group_name, "portfolio_name": p} for p in portfolio_names
        ])
        pd.concat([kept, new], ignore_index=True).to_parquet(
            self._portfolio_groups_path(), index=False
        )

    def set_groups_for_portfolio(self, portfolio_name: str, group_names: List[str]) -> None:
        """Replace the group memberships for a single portfolio atomically.
        Mirror of `set_group_members` but keyed on the portfolio side — used by
        the per-portfolio quick-edit UI."""
        mem = pd.read_parquet(self._portfolio_groups_path())
        kept = mem[mem["portfolio_name"] != portfolio_name]
        new = pd.DataFrame([
            {"group_name": g, "portfolio_name": portfolio_name} for g in group_names
        ])
        pd.concat([kept, new], ignore_index=True).to_parquet(
            self._portfolio_groups_path(), index=False
        )

    def get_production_runs(
        self,
        job_name: Optional[str] = None,
        status: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> pd.DataFrame:
        df = pd.read_parquet(self._production_runs_path())
        if df.empty:
            return df
        if "started_at" in df.columns:
            df["started_at"] = pd.to_datetime(df["started_at"], errors="coerce")
        if "ended_at" in df.columns:
            df["ended_at"] = pd.to_datetime(df["ended_at"], errors="coerce")
        if job_name is not None:
            df = df[df["job_name"] == job_name]
        if status is not None:
            df = df[df["status"] == status]
        df = df.sort_values("started_at", ascending=False)
        if limit is not None:
            df = df.head(limit)
        return df.reset_index(drop=True)

    def get_historical_prices(self, tickers: List[str], start_date: Optional[str] = None) -> pd.DataFrame:
        frames = {}
        missing = []
        for ticker in tickers:
            path = self._prices_path(ticker)
            if not os.path.exists(path):
                missing.append(ticker)
                continue
            ticker_df = pd.read_parquet(path)
            if start_date:
                ticker_df = ticker_df[ticker_df.index >= start_date]
            frames[ticker] = ticker_df["price"]

        if not frames and not missing:
            return pd.DataFrame()

        result = pd.DataFrame(frames)

        # Fill missing tickers with a constant price of 1.0, aligned to the
        # same date index as the tickers that do have data.  If no tickers
        # have data at all and any missing ticker is cash, synthesize a 1-year
        # daily date range so downstream metrics (pct_change, vol, drawdown)
        # compute cleanly (cash is constant 1.0 USD by definition).  Otherwise
        # fall back to a single row at today's date.
        if missing:
            if result.empty:
                cash_tickers = self._cash_tickers()
                if any(t in cash_tickers for t in missing):
                    end = pd.Timestamp.today().normalize()
                    result = pd.DataFrame(
                        index=pd.date_range(end=end, periods=252, freq="B")
                    )
                else:
                    result = pd.DataFrame(
                        index=pd.DatetimeIndex([pd.Timestamp.today().normalize()])
                    )
            for ticker in missing:
                result[ticker] = 1.0

        return result

    def _cash_tickers(self) -> set[str]:
        """Tickers whose price should be treated as constant 1.0 — i.e. Cash
        and CDs (both held at par)."""
        try:
            assets_df = pd.read_parquet(self._assets_path())
            mask = assets_df["asset_type"].isin(["Cash", "CD"])
            return set(assets_df.loc[mask, "ticker"].tolist())
        except Exception:
            return set()
