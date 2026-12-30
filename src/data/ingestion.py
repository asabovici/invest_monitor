import io
import re
from typing import List, Optional

import pandas as pd

from src.database import Database
from src.models import Asset, AssetType, Constituent, Portfolio, Position


class Ingester:
    def __init__(self, db: Database):
        self.db = db

    def load_portfolio_from_csv(self, file_path: str, portfolio_name: str = "") -> Portfolio:
        """
        Expected CSV columns: Ticker, Name, Type, Quantity, CostBasis, Currency, Sector
        Optional: ConstituentTickers, ConstituentWeights (comma separated)

        Re-importing a ticker already in the security master keeps its income
        rate, payment frequency and (when the row gives none) constituents.

        portfolio_name defaults to the CSV filename stem if not provided.
        """
        if not portfolio_name:
            import pathlib
            portfolio_name = pathlib.Path(file_path).stem

        df = pd.read_csv(file_path, dtype={"Ticker": str})
        return self.load_portfolio_from_frame(df, portfolio_name)

    def load_portfolio_from_frame(self, df: pd.DataFrame, portfolio_name: str) -> Portfolio:
        """Save a portfolio from an already-parsed positions frame.

        The frame has the CSV's columns. A blank or absent ``Sector``,
        ``Currency``, ``CUSIP`` or ``ISIN`` keeps the stored asset's value (``USD`` and an empty sector
        for a ticker the security master does not know yet). Nothing is written
        until every row has been turned into an asset and a position, so a bad
        row cannot leave the earlier rows in the security master.
        """
        def cell(row, column):
            value = row.get(column)
            if value is None or pd.isna(value) or str(value).strip() == "":
                return None
            return str(value).strip()

        built = []
        for _, row in df.iterrows():
            constituents = []
            if cell(row, "ConstituentTickers"):
                tickers = str(row["ConstituentTickers"]).split(",")
                weights = [float(w) for w in str(row["ConstituentWeights"]).split(",")]
                for t, w in zip(tickers, weights):
                    constituents.append(Constituent(ticker=t.strip().upper(), weight=w))

            ticker = str(row["Ticker"]).strip().upper()
            # A CSV has no income columns and usually no constituents. For a ticker
            # the security master already knows, keep what the CSV cannot express
            # instead of resetting it (add_asset rewrites the whole row). The columns
            # the CSV does carry (name, type) still follow it; currency and sector
            # do too, unless the cell is blank.
            stored = self.db.get_asset(ticker)

            asset = Asset(
                ticker=ticker,
                name=str(row["Name"]).strip(),
                asset_type=AssetType(str(row["Type"]).strip()),
                currency=cell(row, "Currency") or (stored.currency if stored else "USD"),
                sector=cell(row, "Sector") or (stored.sector if stored else ""),
                income_rate=stored.income_rate if stored else 0.0,
                payment_frequency=stored.payment_frequency if stored else 1,
                constituents=constituents or (stored.constituents if stored else []),
                cusip=cell(row, "CUSIP") or (stored.cusip if stored else None),
                isin=cell(row, "ISIN") or (stored.isin if stored else None),
                edgar_id=stored.edgar_id if stored else None,
            )
            quantity = float(row["Quantity"])
            built.append((asset, Position(
                asset=asset,
                quantity=quantity,
                cost_basis=float(row["CostBasis"]) / quantity,
            )))

        for asset, _ in built:
            self.db.add_asset(asset)
        portfolio = Portfolio(name=portfolio_name, positions=[pos for _, pos in built])
        self.db.save_portfolio(portfolio)
        return portfolio

    # ── ETF / Fund holdings CSV parser ─────────────────────────────────────────

    def parse_fund_holdings_csv(self, content: bytes, fund_ticker: str) -> pd.DataFrame:
        """Parse an ETF/fund holdings CSV from common vendor formats.

        Supported vendor layouts (auto-detected):
          - iShares: header rows before the data table, columns include
            'Ticker', 'Name', 'Weight (%)', 'Sector', 'Asset Class'
          - Vanguard: 'Holdings', 'Shares', '% of fund', 'Sector'
          - Generic: any CSV that has a weight-like column and a name/ticker column

        Returns a normalised DataFrame with columns:
            holding_ticker, holding_name, weight, sector, asset_type
        where weight is a fraction 0–1.
        """
        text = content.decode("utf-8", errors="replace")

        # Strip BOM
        if text.startswith("\ufeff"):
            text = text[1:]

        # Find the first row that looks like a header (has multiple comma-separated tokens
        # and at least one alphabetic word ≥3 chars).
        lines = text.splitlines()
        data_start = 0
        for i, line in enumerate(lines):
            cells = [c.strip().strip('"') for c in line.split(",")]
            alpha_cells = [c for c in cells if re.search(r"[A-Za-z]{3,}", c)]
            if len(cells) >= 3 and len(alpha_cells) >= 2:
                data_start = i
                break

        csv_text = "\n".join(lines[data_start:])
        raw = pd.read_csv(io.StringIO(csv_text), dtype=str)
        raw.columns = [str(c).strip() for c in raw.columns]

        # Drop completely empty rows
        raw = raw.dropna(how="all").reset_index(drop=True)

        col_map = self._detect_holdings_columns(raw.columns.tolist())

        if col_map.get("weight") is None:
            raise ValueError(
                "Could not find a weight column. Expected something like "
                "'Weight (%)', '% of fund', 'Weighting', or 'Weight'."
            )

        df = pd.DataFrame()

        # Ticker
        if col_map.get("ticker"):
            df["holding_ticker"] = raw[col_map["ticker"]].str.strip().str.upper()
        else:
            df["holding_ticker"] = ""

        # Name
        if col_map.get("name"):
            df["holding_name"] = raw[col_map["name"]].str.strip()
        else:
            df["holding_name"] = df["holding_ticker"]

        # Weight — strip % signs, convert to fraction
        raw_weight = raw[col_map["weight"]].str.replace("%", "", regex=False).str.strip()
        df["weight"] = pd.to_numeric(raw_weight, errors="coerce")
        # If weights sum to ~100 treat as percentages, else assume already fractions
        total = df["weight"].sum(skipna=True)
        if total > 1.5:
            df["weight"] = df["weight"] / 100.0

        # Sector
        if col_map.get("sector"):
            df["sector"] = raw[col_map["sector"]].str.strip().fillna("")
        else:
            df["sector"] = ""

        # Asset type
        if col_map.get("asset_type"):
            df["asset_type"] = raw[col_map["asset_type"]].str.strip().fillna("")
        else:
            df["asset_type"] = ""

        # Drop rows with no weight
        df = df[df["weight"].notna() & (df["weight"] > 0)].reset_index(drop=True)

        # Fill blank tickers with a slugified name
        mask_no_ticker = df["holding_ticker"].isna() | (df["holding_ticker"] == "")
        df.loc[mask_no_ticker, "holding_ticker"] = (
            df.loc[mask_no_ticker, "holding_name"]
            .str.upper()
            .str.replace(r"[^A-Z0-9]", "_", regex=True)
            .str[:12]
        )

        return df[["holding_ticker", "holding_name", "weight", "sector", "asset_type"]]

    @staticmethod
    def _detect_holdings_columns(columns: List[str]) -> dict:
        """Return a mapping of logical name → actual column name via fuzzy matching."""
        cols_lower = {c.lower(): c for c in columns}

        def find(candidates):
            for pat in candidates:
                for k, v in cols_lower.items():
                    if pat in k:
                        return v
            return None

        return {
            "ticker": find(["ticker", "symbol", "sedol", "isin"]),
            "name": find(["name", "holding", "description", "security"]),
            "weight": find(["weight", "% of fund", "weighting", "allocation", "% net"]),
            "sector": find(["sector", "industry", "gics"]),
            "asset_type": find(["asset class", "asset_class", "type", "instrument"]),
        }
