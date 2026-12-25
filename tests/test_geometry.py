from __future__ import annotations

import numpy as np
import pytest

from tg_launcher.geometry import aspect_ratio, clamp_rect, col_extent, fill_ratio, row_bands


def _mask(rows: list[bool], width: int = 4) -> np.ndarray:
    return np.array([[row] * width for row in rows], dtype=bool)


def test_row_bands_finds_runs() -> None:
    mask = _mask([False, True, True, False, False, True])
    assert row_bands(mask, min_pixels=1) == [(1, 2), (5, 5)]


def test_row_bands_respects_min_pixels() -> None:
    mask = np.zeros((6, 4), dtype=bool)
    mask[1, :2] = True  # two pixels
    mask[3, :4] = True  # four pixels
    assert row_bands(mask, min_pixels=1) == [(1, 1), (3, 3)]
    assert row_bands(mask, min_pixels=3) == [(3, 3)]
    assert row_bands(mask, min_pixels=5) == []


def test_row_bands_full_and_empty() -> None:
    assert row_bands(np.ones((3, 2), dtype=bool), min_pixels=1) == [(0, 2)]
    assert row_bands(np.zeros((3, 2), dtype=bool), min_pixels=1) == []


def test_col_extent_scans_requested_rows() -> None:
    mask = np.zeros((4, 10), dtype=bool)
    mask[1, 2:7] = True
    mask[2, 4:5] = True
    assert col_extent(mask, 1, 2) == (2, 6)
    assert col_extent(mask, 0, 0) is None
    assert col_extent(mask, 1, 2, min_pixels=2) == (4, 4)


def test_fill_ratio() -> None:
    mask = np.zeros((5, 5), dtype=bool)
    mask[1:3, 1:3] = True
    assert fill_ratio(mask, 1, 2, 1, 2) == pytest.approx(1.0)
    assert fill_ratio(mask, 0, 4, 0, 4) == pytest.approx(4 / 25)
    assert fill_ratio(mask, 0, -1, 0, -1) == pytest.approx(0.0)


def test_aspect_ratio() -> None:
    assert aspect_ratio(10, 5) == pytest.approx(2.0)
    assert aspect_ratio(10, 0) == pytest.approx(0.0)


def test_clamp_rect() -> None:
    assert clamp_rect((-10, -5, 50, 40), 100, 100) == (0, 0, 50, 40)
    assert clamp_rect((10, 10, 500, 500), 100, 80) == (10, 10, 100, 80)
    assert clamp_rect((10, 10, 20, 20), 100, 100) == (10, 10, 20, 20)
    assert clamp_rect((0, 0, 0, 0), 0, 0) == (0, 0, 0, 0)
