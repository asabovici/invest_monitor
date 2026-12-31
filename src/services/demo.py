"""Reset the demo dataset: empty it (keeping the sector betas) and seed it
again, metrics included, so every screen works straight away.

Only a folder named ``data_demo`` is accepted, so a caller can't point this at
the live dataset.
"""

from __future__ import annotations

import os
import threading

from src import demo as demo_data
from src.services._db import _get_db, reset_db_cache
from src.services.schemas.demo import DemoResetResult

DEMO_DATA_DIR = demo_data.DEMO_DATA_DIR

# One reset at a time per process: two interleaved resets would delete files
# the other is seeding.
_reset_lock = threading.Lock()


def reset_demo(data_dir: str = demo_data.DEMO_DATA_DIR) -> DemoResetResult:
    """Empty ``data_dir`` (except ``demo.KEPT_ON_RESET``), seed it, and return
    what was rebuilt.

    Raises:
        ValueError: ``data_dir`` is not a folder named ``data_demo``, is a
            symbolic link, or really is another folder (through a linked parent).
    """
    if os.path.basename(os.path.normpath(data_dir)) != demo_data.DEMO_DATA_DIR:
        raise ValueError("Only the demo dataset (data_demo) can be reset.")
    if os.path.islink(os.path.normpath(data_dir)):
        raise ValueError(
            "The demo folder is a symbolic link; refusing to reset it, since that "
            "would empty the folder it points to."
        )
    # Through a linked parent the real folder could be another dataset.
    if os.path.basename(os.path.realpath(data_dir)) != demo_data.DEMO_DATA_DIR:
        raise ValueError("Only the demo dataset (data_demo) can be reset.")

    with _reset_lock:
        demo_data.reset(data_dir)
        # Belt and braces: Database holds no data in memory today, but the
        # cache is keyed by path and a new instance is cheap.
        reset_db_cache()
        demo_data.seed(data_dir)
        reset_db_cache()

    db = _get_db(data_dir)
    metrics = db.get_daily_portfolio_metrics()
    metric_days = int(metrics["date"].nunique()) if not metrics.empty else 0
    kept = [f for f in demo_data.KEPT_ON_RESET if os.path.exists(os.path.join(data_dir, f))]
    return DemoResetResult(
        portfolios=sorted(db.list_portfolios()),
        metric_days=metric_days,
        kept=kept,
    )


__all__ = ["DEMO_DATA_DIR", "reset_demo"]
