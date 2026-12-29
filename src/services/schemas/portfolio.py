"""Pydantic schemas for portfolio endpoints.

These double as the service-layer return types — see
``src/services/portfolios.py``. Keeping a single set of models avoids
duplicate validation logic; if/when the internal shape needs to diverge
from the wire shape, split into ``PortfolioInternal`` vs
``PortfolioResponse``.
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from src.services.tickers import Ticker

# Database.set_position drops a row at or below this quantity, so a request for
# less would answer success and keep nothing (or delete the position on an edit).
MIN_QUANTITY = 1e-8


class PositionView(BaseModel):
    """One row of a portfolio's position table, as exposed to clients."""

    ticker: str
    asset_type: str
    name: str
    sector: str | None = None
    currency: str = "USD"
    quantity: float
    cost_basis_per_share: float = Field(
        ...,
        description="Cost basis is always per share, never total. Total = quantity × cost_basis_per_share.",
    )


class PortfolioSummary(BaseModel):
    """Lightweight portfolio listing entry. No positions inlined."""

    name: str
    position_count: int
    total_cost: float = Field(
        ..., description="Σ(quantity × cost_basis_per_share) across positions."
    )


class PortfolioDetail(BaseModel):
    """Full portfolio with all positions."""

    name: str
    positions: list[PositionView]
    total_cost: float


class PositionInput(BaseModel):
    """A position payload accepted by write endpoints.

    ``cost_basis_per_share`` matches the storage convention — never pass
    total cost.

    The asset-side fields (``asset_type``, ``name``, ``sector``, ``currency``)
    are **ignored** by ``PUT /portfolios/{name}/positions``: that endpoint
    writes position data only, and every ticker must already be in the
    security master. They are still accepted so existing clients validate.
    ``asset_type`` takes any value of ``src.models.AssetType``
    (``Stock``, ``Bond``, ``ETF``, ``Fund``, ``Cash``, ``CD``, ``Crypto``).
    """

    ticker: Ticker
    quantity: float = Field(..., gt=MIN_QUANTITY, allow_inf_nan=False)
    cost_basis_per_share: float = Field(..., ge=0, allow_inf_nan=False)
    asset_type: str = "Stock"
    name: str | None = None
    sector: str | None = None
    currency: str = "USD"


class AddPositionRequest(BaseModel):
    """Body for ``POST /portfolios/{name}/positions``: add shares to one position.

    A ticker already held is blended into its average cost (no trade is
    recorded). A ticker not yet in the security master needs ``name`` and
    ``asset_type`` so the asset can be created; for a known ticker the asset
    fields are ignored and the stored asset is left exactly as it is.
    """

    ticker: Ticker
    quantity: float = Field(..., gt=MIN_QUANTITY, allow_inf_nan=False)
    cost_basis_per_share: float = Field(..., ge=0, allow_inf_nan=False)
    name: str | None = None
    asset_type: str | None = None
    sector: str | None = None
    currency: str | None = None


class UpdatePositionRequest(BaseModel):
    """Body for ``PATCH /portfolios/{name}/positions/{ticker}``.

    Send only what changes. A quantity of zero is refused; delete the
    position instead.
    """

    quantity: float | None = Field(None, gt=MIN_QUANTITY, allow_inf_nan=False)
    cost_basis_per_share: float | None = Field(None, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _something_to_change(self) -> "UpdatePositionRequest":
        if self.quantity is None and self.cost_basis_per_share is None:
            raise ValueError("send quantity, cost_basis_per_share, or both")
        return self


class CreatePortfolioRequest(BaseModel):
    """Body for ``POST /portfolios``."""

    name: str = Field(..., min_length=1)


class UpdatePositionsRequest(BaseModel):
    """Body for ``PUT /portfolios/{name}/positions``.

    Full-replacement semantics: any position not in the payload is removed
    from the portfolio. Empty list clears all positions.
    """

    positions: list[PositionInput]


class LoadCsvRequest(BaseModel):
    """Body for ``POST /portfolios/load-csv``.

    The CSV format matches the existing Ingester: columns ``Ticker``,
    ``Name``, ``Type``, ``Quantity``, ``CostBasis`` (total, will be
    converted to per-share), ``Currency`` (optional), ``Sector`` (optional),
    plus optional ``ConstituentTickers`` / ``ConstituentWeights`` for
    composite assets.
    """

    name: str = Field(..., min_length=1)
    csv_text: str = Field(..., min_length=1)
    replace_existing: bool = Field(
        True,
        description=(
            "When false and a portfolio with this exact name exists, answer 409 and "
            "write nothing. The default replaces its positions (trades are kept)."
        ),
    )
