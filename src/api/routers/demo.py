"""HTTP route for the demo dataset.

``POST /demo/reset`` always acts on ``data_demo/``. It takes no data-dir
dependency, so ``X-Data-Dir`` is ignored and the live dataset can't be reached
through it. Synchronous; under a second on the demo.
"""

from __future__ import annotations

from fastapi import APIRouter

from src.services import demo as demo_service
from src.services.schemas.demo import DemoResetResult

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/reset", response_model=DemoResetResult)
def reset_demo() -> DemoResetResult:
    """Empty ``data_demo/`` (sector betas kept) and seed it again, metrics included."""
    return demo_service.reset_demo()
