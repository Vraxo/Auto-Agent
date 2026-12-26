"""Template matching for UI elements.

A :class:`TemplateMatcher` loads PNG templates from ``assets/``, trims the
uniform padding around the glyph (so a template captured on one theme still
matches on another), and matches at several scales to survive DPI scaling.

Matching is grayscale normalized cross-correlation. Templates are converted to
grayscale once and cached per scale, which matters because the match loop runs
several times per second while waiting for a UI element to appear.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

from tg_launcher.core.config import get_settings

log = logging.getLogger(__name__)

#: Scales tried, ordered by how likely they are to be the screen's DPI factor.
_SCALES: tuple[float, ...] = (1.0, 0.9, 1.1, 0.8, 1.2, 0.7, 1.35, 0.6, 1.5, 0.5, 1.75, 2.0)

#: A score this high is accepted without trying the remaining scales.
_EARLY_ACCEPT_SCORE = 0.90


@dataclass(frozen=True)
class TemplateSpec:
    """One way to recognize a UI element: a template plus how to match it."""

    name: str
    flip_y: bool = False
    state: str | None = None


@dataclass(frozen=True)
class Detection:
    """A positive visual match: client-space center, score, and its state."""

    cx: int
    cy: int
    score: float = 0.0
    state: str | None = None


def trim_uniform_border(img: np.ndarray, tol: int = 12, margin: int = 4) -> np.ndarray:
    """Crop away uniform background padding so matching is theme-independent."""
    h, w = img.shape[:2]
    if h < 8 or w < 8:
        return img
    border = np.concatenate([img[0, :], img[-1, :], img[:, 0], img[:, -1]], axis=0)
    bg = np.median(border, axis=0)
    diff = np.abs(img.astype(np.int16) - bg.astype(np.int16)).max(axis=2)
    ys, xs = np.where(diff > tol)
    if ys.size == 0:
        return img
    y0 = max(0, int(np.min(ys)) - margin)
    y1 = min(h, int(np.max(ys)) + 1 + margin)
    x0 = max(0, int(np.min(xs)) - margin)
    x1 = min(w, int(np.max(xs)) + 1 + margin)
    if (y1 - y0) < 6 or (x1 - x0) < 6:
        return img
    return img[y0:y1, x0:x1]


def _to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 2:
        return img
    return cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)


class TemplateMatcher:
    """Loads PNG templates from disk, trims padding, and matches at many scales."""

    def __init__(
        self,
        assets_dir: str | os.PathLike[str],
        scales: Sequence[float] = _SCALES,
        threshold: float | None = None,
        min_std: float | None = None,
        early_accept: float | None = _EARLY_ACCEPT_SCORE,
    ) -> None:
        settings = get_settings()
        self.assets_dir = os.fspath(assets_dir)
        self.scales = tuple(scales)
        self.threshold = settings.match_threshold if threshold is None else threshold
        self.min_std = settings.min_template_std if min_std is None else min_std
        self.early_accept = early_accept
        self._orig: dict[tuple[str, bool], np.ndarray | None] = {}
        self._gray: dict[tuple[str, float, bool], np.ndarray | None] = {}

    # -- templates ---------------------------------------------------------

    def path(self, name: str) -> str:
        return os.path.join(self.assets_dir, name)

    def available(self, name: str) -> bool:
        """True if the template file exists on disk."""
        return os.path.isfile(self.path(name))

    def missing(self, names: Iterable[str]) -> list[str]:
        """The subset of ``names`` that has no template file."""
        return [name for name in names if not self.available(name)]

    def load(self, name: str, flip_y: bool = False) -> np.ndarray | None:
        """Load a template as RGB, trimmed and optionally flipped vertically.

        Returns ``None`` when the file is missing, unreadable, or too uniform
        to be a reliable target (a flat template matches every flat area with a
        perfect score, which would produce phantom clicks).
        """
        key = (name, flip_y)
        if key in self._orig:
            return self._orig[key]

        path = self.path(name)
        if not os.path.isfile(path):
            log.debug("template %s not found at %s", name, path)
            self._orig[key] = None
            return None

        try:
            with Image.open(path) as image:
                arr = np.asarray(image.convert("RGB"))
            arr = trim_uniform_border(arr)
            if flip_y:
                arr = arr[::-1, :, :].copy()
        except Exception as exc:  # unreadable/corrupt asset
            log.warning("could not load template %s: %s", path, exc)
            self._orig[key] = None
            return None

        std = float(_to_gray(arr).std())
        if std < self.min_std:
            log.warning(
                "template %s is nearly uniform (std %.1f < %.1f); ignoring it "
                "because it would match any flat region",
                name,
                std,
                self.min_std,
            )
            self._orig[key] = None
            return None

        self._orig[key] = arr
        return arr

    def _gray_at_scale(self, name: str, scale: float, flip_y: bool) -> np.ndarray | None:
        key = (name, scale, flip_y)
        if key in self._gray:
            return self._gray[key]

        orig = self.load(name, flip_y=flip_y)
        if orig is None:
            self._gray[key] = None
            return None

        if scale == 1.0:
            tpl = orig
        else:
            h, w = orig.shape[:2]
            resized = Image.fromarray(orig).resize(
                (max(1, round(w * scale)), max(1, round(h * scale))),
                Image.Resampling.BILINEAR,
            )
            tpl = np.asarray(resized)

        gray = _to_gray(tpl)
        self._gray[key] = gray
        return gray

    # -- matching ----------------------------------------------------------

    def match_gray(
        self, roi_gray: np.ndarray, name: str, flip_y: bool = False
    ) -> tuple[int, int, float] | None:
        """Match a template against an already-grayscale ROI.

        Returns ``(center_x, center_y, score)`` in ROI coordinates, or ``None``
        when nothing scores above :attr:`threshold`.
        """
        if self.load(name, flip_y=flip_y) is None:
            return None

        roi_h, roi_w = roi_gray.shape[:2]
        best: tuple[float, int, int, int, int] | None = None  # score, x, y, w, h

        for scale in self.scales:
            tpl = self._gray_at_scale(name, scale, flip_y=flip_y)
            if tpl is None:
                continue
            th, tw = tpl.shape[:2]
            if th > roi_h or tw > roi_w:
                continue

            res = cv2.matchTemplate(roi_gray, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if best is None or max_val > best[0]:
                best = (float(max_val), int(max_loc[0]), int(max_loc[1]), tw, th)
                if self.early_accept is not None and best[0] >= self.early_accept:
                    break

        if best is None:
            return None
        score, x, y, tw, th = best
        if not np.isfinite(score) or score < self.threshold:
            return None
        return x + tw // 2, y + th // 2, score

    def match(
        self, roi_rgb: np.ndarray, name: str, flip_y: bool = False
    ) -> tuple[int, int, float] | None:
        """Multi-scale normalized cross-correlation inside an RGB ROI.

        ``flip_y=True`` matches the template flipped vertically (e.g. an
        up-pointing chevron where the asset points down).
        """
        return self.match_gray(_to_gray(roi_rgb), name, flip_y=flip_y)


# Backwards-compatible re-export: the account-row detector used to live here.
from tg_launcher.core.detectors import find_first_account_in_roi  # noqa: E402  (circular-safe)

__all__ = [
    "Detection",
    "TemplateMatcher",
    "TemplateSpec",
    "find_first_account_in_roi",
    "trim_uniform_border",
]
