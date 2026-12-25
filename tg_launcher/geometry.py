"""Small geometry helpers over boolean image masks.

Visual detectors locate UI elements by scanning row/column profiles of a
foreground mask. These helpers keep that boilerplate out of the detectors.
"""

from __future__ import annotations

import numpy as np


def row_bands(mask: np.ndarray, min_pixels: int) -> list[tuple[int, int]]:
    """Return inclusive (y0, y1) runs of rows with at least `min_pixels` set."""
    active = mask.sum(axis=1) >= min_pixels

    bands: list[tuple[int, int]] = []
    in_band = False
    start = 0
    for y in range(len(active)):
        if active[y]:
            if not in_band:
                in_band = True
                start = y
        elif in_band:
            bands.append((start, y - 1))
            in_band = False
    if in_band:
        bands.append((start, len(active) - 1))
    return bands


def col_extent(
    mask: np.ndarray, y0: int, y1: int, min_pixels: int = 1
) -> tuple[int, int] | None:
    """Return inclusive (x0, x1) for columns set in rows y0..y1, or None."""
    counts = mask[y0:y1 + 1, :].sum(axis=0)
    cols = np.where(counts >= min_pixels)[0]
    if cols.size == 0:
        return None
    return int(cols[0]), int(cols[-1])


def fill_ratio(
    mask: np.ndarray, y0: int, y1: int, x0: int, x1: int
) -> float:
    """Fraction of set pixels in the inclusive box (x0..x1, y0..y1)."""
    box = mask[y0:y1 + 1, x0:x1 + 1]
    return float(box.sum()) / float(box.size)


def aspect_ratio(width: int, height: int) -> float:
    """width / height, or 0.0 for a zero-height region."""
    return width / height if height else 0.0