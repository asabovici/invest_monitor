"""Portfolio service: read + write paths.

Slices 1 (reads) and 2 (mutations) of the API refactor — see
API_REFACTOR_PLAN.md §5.
"""

from __future__ import annotations

import io
import unicodedata

import pandas as pd

from src.services.schemas.portfolio import (
    LoadCsvRequest,
    PortfolioDetail,
    PortfolioSummary,
    AddPositionRequest,
    PositionInput,
    UpdatePositionRequest,
    PositionView,
)
from src.data.ingestion import Ingester
from src.services._db import _get_db
from src.services.tickers import is_valid_ticker, stored_ticker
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

# Characters that render as nothing, or reorder the text around them, so two
# different names can look identical (or one can read as another). Zero-width
# joiners and non-joiners are NOT here: emoji sequences and some scripts need them.
_INVISIBLE_IN_NAMES = frozenset(
    [0x00AD, 0x061C, 0x200B, 0x200E, 0x200F, 0x2028, 0x2029, 0x2060, 0xFEFF]
    + list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))
)


def _clean_name(name: str | None) -> str:
    """Strip and validate a new portfolio name.

    A name ends up in URL paths (``/portfolios/{name}``) and in the hash route,
    so a ``/`` or ``\\`` would make it unreachable, ``.`` and ``..`` would be
    resolved by the browser as path steps (``DELETE /portfolios/..`` is
    ``DELETE /``), and control characters are never intended. Everything else, including spaces, ``&``, ``%``, ``#``
    and ``?``, is fine because clients percent-encode it.
    """
    # NFC, so a composed and a decomposed "é" are the same name.
    name = unicodedata.normalize("NFC", (name or "").strip())
    if not name:
        raise ValueError("Portfolio name is required.")
    if name in (".", ".."):
        raise ValueError("Portfolio name cannot be . or .. (a URL resolves them as path steps).")
    if any(c in "/\\" or ord(c) < 32 or ord(c) == 127 for c in name):
        raise ValueError("Portfolio name cannot contain / or \\ or control characters.")
    if any(ord(c) in _INVISIBLE_IN_NAMES for c in name):
        raise ValueError("Portfolio name cannot contain invisible or text-direction characters.")
    if len(name) > _MAX_NAME_LENGTH:
        raise ValueError(f"Portfolio name is limited to {_MAX_NAME_LENGTH} characters.")
    return name


def _fold(name: str) -> str:
    """The key two names must not share: normalised, then case-folded (so ``ß`` == ``ss``)."""
    return unicodedata.normalize("NFC", name).casefold()


def _refuse_lookalike(db, name: str) -> None:
    """Refuse ``name`` if it differs from a stored portfolio only by case.

    ``Tech`` and ``tech`` would otherwise be two portfolios that read as one, and
    a CSV import into the wrong spelling would silently start a second account
    instead of replacing the first. An exact match is not a look-alike: reloading
    the same name replaces it, as before.
    """
    for existing in db.list_portfolios():
        if existing != name and _fold(existing) == _fold(name):
            raise ValueError(
                f"Portfolio '{existing}' already exists (names are not case-sensitive). "
                f"Use '{existing}', or pick a different name."
            )


def create_portfolio(data_dir: str, name: str) -> PortfolioDetail:
    """Create an empty portfolio.

    Raises:
        ValueError: ``name`` is empty, contains ``/``, ``\\`` or a control character,
            is over 64 characters, or a portfolio with that name already exists
            (ignoring case: ``tech`` clashes with ``Tech``).
    """
    name = _clean_name(name)
    db = _get_db(data_dir)
    if name in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' already exists.")
    _refuse_lookalike(db, name)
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


_CSV_REQUIRED = ["Ticker", "Name", "Type", "Quantity", "CostBasis"]
_CSV_MAX_PROBLEMS = 5


def _parse_csv(csv_text: str) -> pd.DataFrame:
    """Parse and validate CSV text into the frame the ingester saves.

    Everything is checked before anything is written, so a refused file changes
    nothing. Row numbers are file rows (the header is row 1). The first
    ``_CSV_MAX_PROBLEMS`` problems are listed. Messages avoid "not found",
    "does not exist" and "already exists" so the API answers 400.

    The ticker rule is the one every other way a ticker enters follows
    (``src.services.tickers``): a ticker becomes a file name and a URL path
    segment, and one made only of dots would let a browser turn
    ``DELETE /portfolios/P/positions/..`` into ``DELETE /portfolios/P``.
    """
    text = csv_text.lstrip("\ufeff")
    try:
        frame = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise ValueError(f"The CSV could not be read: {exc}") from exc
    frame.columns = [str(c).strip() for c in frame.columns]

    missing = [c for c in _CSV_REQUIRED if c not in frame.columns]
    if missing:
        raise ValueError(
            f"The CSV is missing column(s): {', '.join(missing)}. "
            f"It needs {', '.join(_CSV_REQUIRED)}; Currency, Sector, ConstituentTickers "
            "and ConstituentWeights are optional."
        )
    frame = frame.apply(lambda col: col.str.strip())
    frame = frame[~(frame == "").all(axis=1)]  # blank lines
    if frame.empty:
        raise ValueError("The CSV has no data rows.")

    problems: list[str] = []
    valid_types = [t.value for t in AssetType]
    seen: dict[str, int] = {}
    has_constituents = "ConstituentTickers" in frame.columns

    def numbers(column: str) -> pd.Series:
        return pd.to_numeric(frame[column], errors="coerce")

    quantity, cost = numbers("Quantity"), numbers("CostBasis")

    for index, row in frame.iterrows():
        n = int(index) + 2  # type: ignore[arg-type]
        ticker = row["Ticker"]
        if not ticker:
            problems.append(f"row {n}: Ticker is empty")
        elif not is_valid_ticker(ticker):
            problems.append(
                f"row {n}: Invalid ticker {ticker!r} (letters, digits and ^ = . _ - only, "
                "up to 32 characters, not only dots)"
            )
        else:
            key = ticker.upper()
            if key in seen:
                problems.append(f"row {n}: {key} is listed more than once (also row {seen[key]})")
            else:
                seen[key] = n
        if not row["Name"]:
            problems.append(f"row {n}: Name is empty")
        if row["Type"] not in valid_types:
            problems.append(f"row {n}: Type {row['Type']!r} is not one of {', '.join(valid_types)}")
        q, c = quantity[index], cost[index]
        if not (q == q and abs(q) != float("inf")) or q <= 0:
            problems.append(f"row {n}: Quantity {row['Quantity']!r} must be a number above 0 (no thousands separators)")
        if not (c == c and abs(c) != float("inf")) or c < 0:
            problems.append(f"row {n}: CostBasis {row['CostBasis']!r} must be a number, 0 or more (the total for the position, no thousands separators)")
        if has_constituents and row["ConstituentTickers"]:
            names = [t.strip() for t in row["ConstituentTickers"].split(",")]
            raw_weights = row.get("ConstituentWeights", "")
            weights = [w.strip() for w in raw_weights.split(",")] if raw_weights else []
            numeric = pd.to_numeric(pd.Series(weights, dtype=str), errors="coerce")
            if (
                len(weights) != len(names)
                or numeric.isna().any()
                or not all(is_valid_ticker(t) for t in names)
            ):
                problems.append(
                    f"row {n}: ConstituentTickers and ConstituentWeights must be lists of the "
                    "same length, valid tickers and numeric weights"
                )

    if problems:
        shown = "; ".join(problems[:_CSV_MAX_PROBLEMS])
        extra = len(problems) - _CSV_MAX_PROBLEMS
        more = f"; and {extra} more" if extra > 0 else ""
        raise ValueError(f"The CSV has problems, nothing was imported: {shown}{more}")

    frame["Quantity"], frame["CostBasis"] = quantity, cost
    return frame


def load_portfolio_from_csv(
    data_dir: str, name: str, csv_text: str, replace_existing: bool = True,
) -> PortfolioDetail:
    """Import positions from CSV text and upsert them into ``name``.

    Upserts both the portfolio and any new assets. If the portfolio already
    exists its positions are replaced (its trade history is left alone), unless
    ``replace_existing`` is false, which refuses instead. The whole CSV is
    validated first, so a refused import writes nothing.

    Raises:
        ValueError: ``name`` or ``csv_text`` is empty, the CSV has a problem
            (a missing column, a bad type, ticker or number, a repeated ticker,
            no rows), ``name`` differs only by case from an existing portfolio,
            or ``replace_existing`` is false and ``name`` exists.
    """
    name = _clean_name(name)
    if not (csv_text or "").strip():
        raise ValueError("csv_text is empty.")
    frame = _parse_csv(csv_text)

    db = _get_db(data_dir)
    _refuse_lookalike(db, name)
    if not replace_existing and name in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' already exists.")
    Ingester(db).load_portfolio_from_frame(frame, name)
    return _detail_from_portfolio(db.get_portfolio(name))


def update_positions(
    data_dir: str, name: str, positions: list[PositionInput]
) -> PortfolioDetail:
    """Replace all positions for ``name`` with ``positions`` (PUT semantics).

    Touches position data only. The assets table is never written, so an
    asset's name, type, sector, currency, income rate, payment frequency and
    constituents are exactly as the security master has them, and the
    payload's ``asset_type``/``name``/``sector``/``currency`` are ignored.
    Tickers are matched case-insensitively, including against a lower-case
    ticker already stored. An empty list clears the portfolio.

    Raises:
        ValueError: ``name`` does not exist in ``data_dir``, a ticker is not
            in the security master, or a ticker is listed twice (nothing is
            written in any of those cases).
    """
    db = _get_db(data_dir)
    if name not in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' does not exist.")

    assets = db.get_all_assets()
    stored = {} if assets.empty else assets.set_index("ticker").to_dict("index")

    resolved: list[tuple[str, PositionInput]] = []
    unknown: list[str] = []
    for p in positions:
        ticker = stored_ticker(stored, p.ticker)
        if ticker not in stored:
            unknown.append(ticker)
        resolved.append((ticker, p))
    if unknown:
        raise ValueError(
            f"Unknown ticker(s): {', '.join(sorted(set(unknown)))}. "
            "Add them to the security master first."
        )

    seen = [t for t, _ in resolved]
    repeated = sorted({t for t in seen if seen.count(t) > 1})
    if repeated:
        raise ValueError(
            f"Ticker(s) listed more than once: {', '.join(repeated)}. "
            "Send each position once."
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



def _held_ticker(db, name: str, ticker: str) -> str:
    """The stored spelling of a held ticker, matching case-insensitively."""
    held = {p.asset.ticker for p in db.get_portfolio(name).positions}
    found = stored_ticker(held, ticker)
    if found in held:
        return found
    raise ValueError(f"Position '{ticker.upper()}' does not exist in portfolio '{name}'.")


def add_position(data_dir: str, name: str, body: AddPositionRequest) -> PortfolioDetail:
    """Add shares of one ticker to a portfolio, blending the average cost.

    Records no trade. A ticker already in the security master is used as it
    is: ``body``'s asset fields are ignored and the asset row is untouched.
    An unknown ticker needs ``name`` and ``asset_type`` and is created.

    Raises:
        ValueError: the portfolio does not exist, the ticker is unknown and
            ``name``/``asset_type`` are missing, or ``asset_type`` is invalid.
    """
    db = _get_db(data_dir)
    if name not in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' does not exist.")

    assets = db.get_all_assets()
    known = set() if assets.empty else set(assets["ticker"])
    ticker = stored_ticker(known, body.ticker)
    if ticker not in known:
        if not body.name or not body.asset_type:
            raise ValueError(
                f"Unknown ticker {ticker}: give a name and asset_type to add it to the security master."
            )
        try:
            asset_type = AssetType(body.asset_type)
        except ValueError as exc:
            raise ValueError(f"Invalid asset_type '{body.asset_type}' for ticker '{ticker}'.") from exc
        db.add_asset(Asset(
            ticker=ticker, asset_type=asset_type, name=body.name,
            sector=body.sector or "", currency=body.currency or "USD",
        ))
    db.add_to_position(name, ticker, body.quantity, body.cost_basis_per_share)
    return _detail_from_portfolio(db.get_portfolio(name))


def update_position(
    data_dir: str, name: str, ticker: str, body: UpdatePositionRequest
) -> PortfolioDetail:
    """Change one position's quantity and/or cost basis per share.

    Touches that position row only: no trade is recorded and no asset is
    written. Raises ``ValueError`` if the portfolio or the position does not exist.
    """
    db = _get_db(data_dir)
    if name not in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' does not exist.")
    held = _held_ticker(db, name, ticker)
    qty, cost = db.get_position(name, held)  # type: ignore[misc]  # held was just found
    db.set_position(
        name, held,
        qty if body.quantity is None else body.quantity,
        cost if body.cost_basis_per_share is None else body.cost_basis_per_share,
    )
    return _detail_from_portfolio(db.get_portfolio(name))


def delete_position(data_dir: str, name: str, ticker: str) -> PortfolioDetail:
    """Remove one position. The asset stays in the security master.

    Raises ``ValueError`` if the portfolio or the position does not exist.
    """
    db = _get_db(data_dir)
    if name not in db.list_portfolios():
        raise ValueError(f"Portfolio '{name}' does not exist.")
    db.set_position(name, _held_ticker(db, name, ticker), 0.0, 0.0)
    return _detail_from_portfolio(db.get_portfolio(name))


__all__ = [
    "list_portfolio_names",
    "list_portfolios",
    "get_portfolio",
    "create_portfolio",
    "delete_portfolio",
    "load_portfolio_from_csv",
    "update_positions",
    "add_position",
    "update_position",
    "delete_position",
]
