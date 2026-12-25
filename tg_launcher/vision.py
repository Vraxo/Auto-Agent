import os
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

_SCALES = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1, 1.2, 1.35, 1.5, 1.75, 2.0)
_SCORE_THRESHOLD = 0.55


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


def _trim_uniform_border(img: np.ndarray, tol: int = 12, margin: int = 4) -> np.ndarray:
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
    y0 = max(0, int(ys.min()) - margin)
    y1 = min(h, int(ys.max()) + 1 + margin)
    x0 = max(0, int(xs.min()) - margin)
    x1 = min(w, int(xs.max()) + 1 + margin)
    if (y1 - y0) < 6 or (x1 - x0) < 6:
        return img
    return img[y0:y1, x0:x1]

class TemplateMatcher:
    """Loads PNG templates from disk, trims padding, and matches at multiple scales."""

    def __init__(self, assets_dir: str, scales=_SCALES, threshold: float = _SCORE_THRESHOLD):
        self.assets_dir = assets_dir
        self.scales = scales
        self.threshold = threshold
        self._orig: dict[tuple[str, bool], np.ndarray | None] = {}
        self._scaled: dict[tuple[str, float, bool], np.ndarray] = {}

    def load(self, name: str, flip_y: bool = False) -> np.ndarray | None:
        key = (name, flip_y)
        if key in self._orig:
            return self._orig[key]
        path = os.path.join(self.assets_dir, name)
        if not os.path.isfile(path):
            self._orig[key] = None
            return None
        try:
            arr = np.asarray(Image.open(path).convert("RGB"))
            arr = _trim_uniform_border(arr)
            if flip_y:
                arr = arr[::-1, :, :].copy()
            self._orig[key] = arr
            return arr
        except Exception:
            self._orig[key] = None
            return None

    def _at_scale(self, name: str, scale: float, flip_y: bool = False) -> np.ndarray | None:
        key = (name, scale, flip_y)
        if key in self._scaled:
            return self._scaled[key]
        orig = self.load(name, flip_y=flip_y)
        if orig is None:
            return None
        if scale == 1.0:
            tpl = orig
        else:
            h, w = orig.shape[:2]
            img = Image.fromarray(orig).resize(
                (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                Image.Resampling.BILINEAR,
            )
            tpl = np.asarray(img)
        self._scaled[key] = tpl
        return tpl

    def match(
        self, roi_rgb: np.ndarray, name: str, flip_y: bool = False
    ) -> tuple[int, int, float] | None:
        """
        Multi-scale normalized cross-correlation inside an RGB ROI.
        flip_y=True matches the template flipped vertically (e.g. up-chevron).
        Returns (center_x, center_y, score) in ROI coordinates, or None.
        """
        if self.load(name, flip_y=flip_y) is None:
            return None
        roi_gray = cv2.cvtColor(roi_rgb, cv2.COLOR_RGB2GRAY)

        best = None
        for scale in self.scales:
            tpl = self._at_scale(name, scale, flip_y=flip_y)
            if tpl is None:
                continue
            tpl_gray = cv2.cvtColor(tpl, cv2.COLOR_RGB2GRAY)
            th, tw = tpl_gray.shape[:2]
            if th > roi_gray.shape[0] or tw > roi_gray.shape[1]:
                continue
            res = cv2.matchTemplate(roi_gray, tpl_gray, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if best is None or max_val > best[0]:
                best = (max_val, scale, max_loc[0], max_loc[1], tw, th)

        if best is None:
            return None
        score, scale, x, y, tw, th = best
        if score < self.threshold:
            return None
        return x + tw // 2, y + th // 2, score


def find_first_account_in_roi(roi: np.ndarray) -> tuple[int, int] | None:
    """
    Locate the first account row in the account-switcher ROI below the chevron.
    Returns click coordinates (x, y) in ROI space, or None.

    Strategy:
      1. Estimate panel background (median color).
      2. Find the subtle horizontal divider line under the header.
      3. Mask foreground, remove thin lines/strokes with morphological opening
         (so the divider and text can't attach to the avatar).
      4. Connected components → pick topmost avatar-like blob (roughly square,
         20-130 px) on the left side of the panel, below the divider.
    """
    roi_h, roi_w = roi.shape[:2]
    if roi_h < 60 or roi_w < 120:
        return None

    bg = np.median(roi.reshape(-1, 3), axis=0).astype(np.int16)
    diff = np.abs(roi.astype(np.int16) - bg).max(axis=2)

    # 1. Divider: a nearly full-width, subtle horizontal line near the top.
    divider_y = None
    for y in range(4, min(roi_h - 4, 140)):
        row = diff[y]
        if float(np.mean(row >= 5)) >= 0.70 and float(np.mean(row >= 30)) < 0.30:
            divider_y = y
            break

    search_top = (divider_y + 3) if divider_y is not None else 0

    # 2. Foreground mask + opening to strip thin strokes.
    mask = (diff > 20).astype(np.uint8) * 255
    kernel = np.ones((5, 5), np.uint8)
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)

    n, _labels, stats, centroids = cv2.connectedComponentsWithStats(
        opened, connectivity=8
    )

    candidates: list[tuple[float, float]] = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        cx, cy = centroids[i]
        if cy < search_top:
            continue
        if cx > 160:  # avatars live on the left side of the drawer
            continue
        if not (20 <= w <= 130 and 20 <= h <= 130):
            continue
        aspect = w / h
        if not (0.55 <= aspect <= 1.8):
            continue
        if area < 200:
            continue
        candidates.append((cy, cx))

    if not candidates:
        return None

    candidates.sort(key=lambda t: (t[0], t[1]))
    cy, cx = candidates[0]
    return int(round(cx)), int(round(cy)) 