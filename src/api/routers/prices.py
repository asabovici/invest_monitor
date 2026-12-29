"""HTTP routes for prices (slice 3)."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from src.api.deps import data_dir_dep
from src.services.schemas.price import (
    CollectPricesRequest,
    CollectionResult,
    LatestPriceResponse,
    PriceHistory,
    PriceReturns,
)
from src.services import prices as prices_service

router = APIRouter(prefix="/prices", tags=["prices"])


def _parse_tickers(raw: str) -> list[str]:
    """Split a comma-separated ?tickers= query into a deduped, ordered list."""
    seen: set[str] = set()
    out: list[str] = []
    for t in (raw or "").split(","):
        t = t.strip()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    if not out:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one ticker is required (comma-separated).",
        )
    return out


@router.get("/latest", response_model=LatestPriceResponse)
def get_latest_prices(
    data_dir: Annotated[str, Depends(data_dir_dep)],
    tickers: Annotated[str, Query(description="Comma-separated tickers, e.g. AAPL,MSFT")],
) -> LatestPriceResponse:
    """Latest stored close per ticker. Missing tickers map to null."""
    return prices_service.get_latest_prices(data_dir, _parse_tickers(tickers))


@router.get("/history", response_model=PriceHistory)
def get_price_history(
    data_dir: Annotated[str, Depends(data_dir_dep)],
    tickers: Annotated[str, Query(description="Comma-separated tickers")],
    start: Annotated[
        date | None,
        Query(description="ISO date; only samples on/after this date are returned."),
    ] = None,
) -> PriceHistory:
    """Aligned-date price history for one or more tickers."""
    return prices_service.get_price_history(data_dir, _parse_tickers(tickers), start=start)


@router.get("/returns", response_model=PriceReturns)
def get_price_returns(
    data_dir: Annotated[str, Depends(data_dir_dep)],
    tickers: Annotated[str, Query(description="Comma-separated tickers, at most 20.")],
    start: Annotated[
        date | None,
        Query(description="ISO date; the window starts here. Omit for all history."),
    ] = None,
) -> PriceReturns:
    """Prices, daily returns and cumulative returns, aligned by date.

    Tickers with no stored price in the window are listed in ``missing``.
    """
    return prices_service.get_price_returns(data_dir, _parse_tickers(tickers), start=start)


@router.post("/collect", response_model=CollectionResult)
def collect_prices(
    body: CollectPricesRequest,
    data_dir: Annotated[str, Depends(data_dir_dep)],
) -> CollectionResult:
    """Fetch prices from yfinance and store them.

    **Long-running, synchronous.** Each ticker triggers an outbound yfinance
    download. A request covering dozens of tickers can hold the worker for
    minutes. Set generous client timeouts and avoid running this against a
    web-facing instance under load. A streaming / background-job version is
    planned for the production-jobs slice.

    Failures are recorded per-ticker in ``CollectionResult.tickers_failed``
    rather than aborting the batch; a single bad ticker won't drop the rest.

    404 if ``portfolio_name`` is unknown.
    """
    return prices_service.collect_prices(
        data_dir, period=body.period, portfolio_name=body.portfolio_name,
    )
