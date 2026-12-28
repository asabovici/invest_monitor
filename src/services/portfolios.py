"""Portfolio service: read + write paths.

Slices 1 (reads) and 2 (mutations) of the API refactor — see
API_REFACTOR_PLAN.md §5.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from src.services.schemas.portfolio import (
    LoadCsvRequest,
    PortfolioDetail,
    PortfolioSummary,
    PositionInput,
    PositionView,
)
from src.data.ingestion import Ingester
from src.services._db import _get_db
from src.models import Asset, AssetType, Portfolio, Position


def _to_position_view(pos) -> PositionView:
    return PositionView(
        ticker=pos.asset.ticker,
        asset_type=pos.asset.asset_type.value,
        name=pos.asset.name,
        sector=pos.asset.sector,
        currency=pos.asset.currency,
        quantity=float(pos.quantity),
        cost_basis_per_share=float(pos.cost_basis),
    )


def _to_summary(portfolio: Portfolio) -> PortfolioSummary:
    return PortfolioSummary(
        name=portfolio.name,
        position_count=len(portfolio.positions),
        total_cost=portfolio.total_cost(),
    )


def list_portfolio_names(data_dir: str) -> list[str]:
    """Cheap names-only listing — no position load, no cost roll-up.

    Use this in internal callers that only need the list of names (dashboard
    selectors, membership checks). API responses prefer ``list_portfolios``,
    which adds position count and total cost.
    """
    return _get_db(data_dir).list_portfolios()


def list_portfolios(data_dir: str) -> list[PortfolioSummary]:
    """Return one summary per saved portfolio, newest-first by creation."""
    db = _get_db(data_dir)
    names = db.list_portfolios()
    return [_to_summary(db.get_portfolio(name)) for name in names]


def get_portfolio(data_dir: str, name: str) -> PortfolioDetail:
    """Return the full portfolio with positions, or raise ``ValueError`` if missing.

    Raises:
        ValueError: portfolio ``name`` does not exist in ``data_dir``.
    """
    db = _get_db(data_dir)
    portfolio = db.get_portfolio(name)  # raises ValueError on unknown name
    return _detail_from_portfolio(portfolio)


def _detail_from_portfolio(portfolio: Portfolio) -> PortfolioDetail:
    return PortfolioDetail(
        name=portfolio.name,
        positions=[_to_position_view(p) for p in portfolio.positions],
        total_cost=portfolio.total_cost(),
    )


# ── Mutations ──────────────────────────────────────────────────────────────────


_MAX_NAME_LENGTH = 64


def _clean_name(name: str | None) -> str:
    """Strip and validate a new portfolio name.

    A name ends up in URL paths (``/portfolios/{name}``) and in the hash route,
    so a ``/`` or ``\\`` would make it unreachable, and control characters
    are never intended. Everything else, including spaces, ``&``, ``%``, ``#``
    and ``?``, is fine because clients percent-encode it.
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("Portfolio name is required.")
    if any(c in "/\\" or ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Portfolio name cannot contain / or \\ or control characters.")
    if len(name) > _MAX_NAME_LENGTH:
        raise ValueError(f"Portfolio name is limited to {_MAX_NAME_LENGTH} characters.")
    return name


def create_portfolio(data_dir: str, name: str) -> PortfolioDetail:
    """Create an empty portfolio.

    Raises:
        ValueError: ``name`` is empty, contains ``/``, ``\\`` or a control character,
            is over 64 characters, or a portfolio with that name already exists.
    """
    name = _clean_name(name)
    db = _get_db(data_dir)
    if name in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' already exists.")
    db.save_portfolio(Portfolio(name=name, positions=[]))
    return _detail_from_portfolio(db.get_portfolio(name))


def delete_portfolio(data_dir: str, name: str) -> None:
    """Delete a portfolio.

    Raises:
        ValueError: ``name`` does not exist in ``data_dir``.
    """
    db = _get_db(data_dir)
    if name not in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' does not exist.")
    db.delete_portfolio(name)


def load_portfolio_from_csv(
    data_dir: str, name: str, csv_text: str
) -> PortfolioDetail:
    """Import positions from CSV text and upsert them into ``name``.

    Upserts both the portfolio and any new assets. If the portfolio
    already exists, its positions are replaced (matches the existing
    ``Ingester`` behaviour).

    Raises:
        ValueError: ``name`` or ``csv_text`` is empty.
    """
    name = _clean_name(name)
    if not (csv_text or "").strip():
        raise ValueError("csv_text is empty.")

    db = _get_db(data_dir)
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".csv", delete=False, encoding="utf-8"
    ) as tmp:
        tmp.write(csv_text)
        tmp_path = tmp.name
    try:
        Ingester(db).load_portfolio_from_csv(tmp_path, name)
    finally:
        Path(tmp_path).unlink(missing_ok=True)
    return _detail_from_portfolio(db.get_portfolio(name))


def update_positions(
    data_dir: str, name: str, positions: list[PositionInput]
) -> PortfolioDetail:
    """Replace all positions for ``name`` with ``positions`` (PUT semantics).

    Touches position data only. The assets table is never written, so an
    asset's name, type, sector, currency, income rate, payment frequency and
    constituents are exactly as the security master has them, and the
    payload's ``asset_type``/``name``/``sector``/``currency`` are ignored.
    Tickers are matched case-insensitively. An empty list clears the portfolio.

    Raises:
        ValueError: ``name`` does not exist in ``data_dir``, or a ticker is not
            in the security master (nothing is written in that case).
    """
    db = _get_db(data_dir)
    if name not in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' does not exist.")

    assets = db.get_all_assets()
    stored = {} if assets.empty else assets.set_index("ticker").to_dict("index")

    resolved: list[tuple[str, PositionInput]] = []
    unknown: list[str] = []
    for p in positions:
        ticker = p.ticker if p.ticker in stored else p.ticker.upper()
        if ticker not in stored:
            unknown.append(ticker)
        resolved.append((ticker, p))
    if unknown:
        raise ValueError(
            f"Unknown ticker(s): {', '.join(sorted(set(unknown)))}. "
            "Add them to the security master first."
        )

    rebuilt_positions: list[Position] = []
    for ticker, p in resolved:
        row = stored[ticker]
        asset = Asset(
            ticker=ticker,
            asset_type=AssetType(row["asset_type"]),
            name=row.get("name") or ticker,
            sector=row.get("sector") or "",
            currency=row.get("currency") or "USD",
        )
        rebuilt_positions.append(
            Position(asset=asset, quantity=p.quantity, cost_basis=p.cost_basis_per_share)
        )

    db.save_portfolio(Portfolio(name=name, positions=rebuilt_positions))
    return _detail_from_portfolio(db.get_portfolio(name))


__all__ = [
    "list_portfolio_names",
    "list_portfolios",
    "get_portfolio",
    "create_portfolio",
    "delete_portfolio",
    "load_portfolio_from_csv",
    "update_positions",
]
