"""HTTP routes for fund holdings (look-through data)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from src.api.deps import data_dir_dep
from src.services import fund_holdings as service
from src.services.schemas.fund_holdings import (
    FundHoldingsList,
    FundStatus,
    HoldingsPage,
    HoldingsSource,
    RefreshRequest,
    RefreshResult,
    SymbolRequest,
    UnderlyingRow,
    UploadHoldingsRequest,
)

router = APIRouter(prefix="/fund-holdings", tags=["fund-holdings"])

DataDir = Annotated[str, Depends(data_dir_dep)]


@router.get("", response_model=FundHoldingsList)
def list_funds(data_dir: DataDir) -> FundHoldingsList:
    """Held funds and any fund with a snapshot, with the snapshot in use and the last refresh."""
    return service.list_funds(data_dir)


@router.post("/refresh", response_model=RefreshResult)
def refresh(body: RefreshRequest, data_dir: DataDir) -> RefreshResult:
    """Fetch the latest SEC N-PORT holdings. 400 without EDGAR_IDENTITY."""
    return service.refresh(data_dir, body.tickers)


@router.put("/underlyings/{key:path}/symbol", response_model=UnderlyingRow)
def set_symbol(key: str, body: SymbolRequest, data_dir: DataDir) -> UnderlyingRow:
    """Set or clear (blank) the manual symbol of an underlying; 404 unknown key, 400 bad symbol."""
    return service.set_symbol(data_dir, key, body.symbol)


@router.post("/{ticker}/csv", response_model=FundStatus, status_code=status.HTTP_201_CREATED)
def upload_csv(ticker: str, body: UploadHoldingsRequest, data_dir: DataDir) -> FundStatus:
    """Store a vendor holdings CSV as a snapshot."""
    return service.upload_csv(data_dir, ticker, body)


@router.get("/{ticker}/holdings", response_model=HoldingsPage)
def holdings(
    ticker: str,
    data_dir: DataDir,
    as_of: str | None = None,
    source: HoldingsSource | None = None,
    q: str = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> HoldingsPage:
    """A page of holdings by weight; 404 if the fund has no snapshot."""
    return service.get_holdings_page(data_dir, ticker, as_of, source, q, offset, limit)


@router.delete("/{ticker}/snapshots/{as_of}", status_code=status.HTTP_204_NO_CONTENT)
def delete_snapshot(ticker: str, as_of: str, source: HoldingsSource, data_dir: DataDir) -> Response:
    """Remove one snapshot; 404 if it does not exist."""
    service.delete_snapshot(data_dir, ticker, as_of, source)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
