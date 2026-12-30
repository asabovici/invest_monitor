"""Tests for src/services/wealth.py: presets, the yearly model and the projection."""

import math

import numpy as np
import pytest

from src.scenarios import WEALTH_MC_ASSET_TYPES, WEALTH_MC_PRESETS
from src.services import wealth


def test_presets_start_with_the_default():
    ps = wealth.list_presets()
    assert ps[0].name == "Default (forward-looking)"
    assert ps[0].returns_pct == {"Stock": 8.0, "ETF": 7.0, "Bond": 3.5, "Fund": 6.0, "Cash": 4.5, "CD": 4.5}
    assert ps[0].vols_pct == {"Stock": 18.0, "ETF": 14.0, "Bond": 5.0, "Fund": 11.0, "Cash": 0.5, "CD": 0.0}
    assert [p.name for p in ps[1:]] == list(WEALTH_MC_PRESETS)
    for p in ps:
        assert list(p.correlations) == WEALTH_MC_ASSET_TYPES
        assert all(p.correlations[t][t] == 1.0 for t in WEALTH_MC_ASSET_TYPES)
