"""HTTP route for the demo dataset.

``POST /demo/reset`` always acts on ``data_demo/``. It takes no data-dir
dependency, so ``X-Data-Dir`` is ignored and the live dataset can't be reached
through it; the server's data-dir allowlist still applies to ``data_demo``.
The body must be JSON ``{"confirm": true}``, so a cross-site page can't trigger
it without a CORS preflight. Synchronous; under a second on the demo.
"""

from __future__ import annotations

from fastapi import APIRouter

from src.api.deps import ensure_data_dir_allowed
from src.demo import DEMO_DATA_DIR
from src.services import demo as demo_service
from src.services.schemas.demo import DemoResetRequest, DemoResetResult

router = APIRouter(prefix="/demo", tags=["demo"])


@router.post("/reset", response_model=DemoResetResult)
def reset_demo(body: DemoResetRequest) -> DemoResetResult:
    """Empty ``data_demo/`` (sector betas kept) and seed it again, metrics included."""
    ensure_data_dir_allowed(DEMO_DATA_DIR)
    return demo_service.reset_demo(DEMO_DATA_DIR)
