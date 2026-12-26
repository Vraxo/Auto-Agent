"""Shared test fixtures.

Every test starts from settings derived from a clean environment, so a stray
``TG_*`` variable (or a previous test's override) cannot influence results.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from tg_launcher.core import config
from tg_launcher.desktop import process


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Drop TG_* env vars, reset settings and the process cache around each test."""
    for key in list(os.environ):
        if key.startswith("TG_"):
            monkeypatch.delenv(key, raising=False)
    config.reset_settings()
    process.clear_cache()
    yield
    config.reset_settings()
    process.clear_cache()
