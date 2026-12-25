"""Small geometry helpers over boolean image masks and rectangles.

Visual detectors locate UI elements by scanning row/column profiles of a
foreground mask. These helpers keep that boilerplate out of the detectors.

All rectangles are inclusive ``(left, top, right, bottom)`` boxes in client
pixel space, matching the rest of the package.
"""

from __future__ import annotations

import numpy as np

Rect = tuple[int, int, int, int]


def row_bands(mask: np.ndarray, min_pixels: int) -> list[tuple[int, int]]:
    """Return inclusive ``(y0, y1)`` runs of rows with at least ``min_pixels`` set."""
    active = np.asarray(mask).sum(axis=1) >= min_pixels
    if not active.any():
        return []

    # Pad with False so every run shows up as a rising then falling edge pair.
    padded = np.concatenate(([False], active, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return [
        (int(start), int(stop) - 1) for start, stop in zip(edges[::2], edges[1::2], strict=True)
    ]


def col_extent(mask: np.ndarray, y0: int, y1: int, min_pixels: int = 1) -> tuple[int, int] | None:
    """Return inclusive ``(x0, x1)`` for columns set in rows ``y0..y1``, or ``None``."""
    counts = np.asarray(mask)[y0 : y1 + 1, :].sum(axis=0)
    cols = np.flatnonzero(counts >= min_pixels)
    if cols.size == 0:
        return None
    return int(cols[0]), int(cols[-1])


def fill_ratio(mask: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> float:
    """Fraction of set pixels in the inclusive box ``(x0..x1, y0..y1)``."""
    box = np.asarray(mask)[y0 : y1 + 1, x0 : x1 + 1]
    if box.size == 0:
        return 0.0
    return float(box.sum()) / float(box.size)


def aspect_ratio(width: int, height: int) -> float:
    """``width / height``, or ``0.0`` for a zero-height region."""
    return width / height if height else 0.0


def clamp_rect(rect: Rect, width: int, height: int) -> Rect:
    """Clamp a rectangle to the ``width x height`` frame.

    The result is still an inclusive box, so coordinates may equal ``width``
    or ``height``; slicing with them is harmless.
    """
    left, top, right, bottom = rect
    return (
        max(0, min(width, int(left))),
        max(0, min(height, int(top))),
        max(0, min(width, int(right))),
        max(0, min(height, int(bottom))),
    )
