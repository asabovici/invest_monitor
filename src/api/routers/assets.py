"""HTTP routes for the security master."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, status

from src.api.deps import data_dir_dep
from src.services import assets as assets_service
from src.services.schemas.asset import (
    AssetList,
    AssetRow,
    CreateAssetRequest,
    UpdateAssetRequest,
)

router = APIRouter(prefix="/assets", tags=["assets"])


@router.get("", response_model=AssetList)
def list_assets(data_dir: Annotated[str, Depends(data_dir_dep)]) -> AssetList:
    """Every asset in the security master, sorted by ticker."""
    return assets_service.list_assets(data_dir)


@router.post("", response_model=AssetRow, status_code=status.HTTP_201_CREATED)
def create_asset(
    body: CreateAssetRequest,
    data_dir: Annotated[str, Depends(data_dir_dep)],
) -> AssetRow:
    """Add an asset. 409 if the ticker exists (in any case)."""
    return assets_service.create_asset(data_dir, body)


@router.patch("/{ticker}", response_model=AssetRow)
def update_asset(
    ticker: str,
    body: UpdateAssetRequest,
    data_dir: Annotated[str, Depends(data_dir_dep)],
) -> AssetRow:
    """Change the fields sent. 404 if the ticker is unknown. There is no delete."""
    return assets_service.update_asset(data_dir, ticker, body)
