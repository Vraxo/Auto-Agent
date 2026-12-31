"""Debug artifacts: screenshots of frames that failed to match.

Enabled by ``TG_DEBUG=1`` (or ``--debug``), these files are the difference
between "the click did not work" and "the drawer was still animating, here is
what the window looked like".
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tg_launcher.core.config import get_settings
from tg_launcher.core.geometry import Rect
from tg_launcher.desktop.capture import grab_client_rgb

log = logging.getLogger(__name__)

_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def debug_dir() -> Path:
    """Directory for debug artifacts, created on demand."""
    directory = Path(get_settings().debug_dir)
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _safe(tag: str) -> str:
    return _SAFE.sub("_", tag).strip("_") or "frame"


def save_frame(ctx, tag: str, rect: Rect | None = None) -> Path | None:
    """Save the window's current client area as a PNG; return the path.

    ``rect`` is outlined when given, so it is obvious where the detector
    looked. Never raises: diagnostics must not break a run.
    """
    frame = grab_client_rgb(ctx.hwnd)
    if frame is None:
        log.debug("no frame available to save for %s", tag)
        return None

    try:
        from PIL import Image, ImageDraw

        image = Image.fromarray(frame)
        if rect is not None:
            ImageDraw.Draw(image).rectangle(rect, outline=(255, 0, 0), width=2)
        path = debug_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}_{_safe(tag)}.png"
        image.save(path)
        log.info("saved debug frame: %s", path)
        return path
    except Exception as exc:  # pragma: no cover - diagnostics only
        log.warning("could not save debug frame for %s: %s", tag, exc)
        return None


def save_image(
    frame: Any,
    tag: str,
    bands: Sequence[tuple[int, int]] = (),
    pills: Sequence[tuple[int, int, int, int]] = (),
) -> Path | None:
    """Save a frame a step has already decided on, with what it found outlined.

    ``bands`` are card bands as ``(cy, top, bottom)``... they are drawn across the
    frame's width in red; ``pills`` are the buttons it found, in green. This is the
    difference between "the step pressed the second card" and "here is the frame the
    step read, outline and all". Never raises: diagnostics must not break a run.
    """
    try:
        from PIL import Image, ImageDraw

        image = Image.fromarray(frame)
        draw = ImageDraw.Draw(image)
        for top, bottom in bands:
            draw.rectangle((0, top, image.width - 1, bottom), outline=(255, 0, 0), width=2)
        for left, top, right, bottom in pills:
            draw.rectangle((left, top, right, bottom), outline=(0, 255, 0), width=2)
        path = debug_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}_{_safe(tag)}.png"
        image.save(path)
        log.info("saved debug frame: %s", path)
        return path
    except Exception as exc:  # pragma: no cover - diagnostics only
        log.warning("could not save debug frame for %s: %s", tag, exc)
        return None


def save_region(ctx, tag: str, rect: Rect | None) -> Path | None:
    """Save just ``rect`` of the current frame (e.g. the ROI a detector saw)."""
    if rect is None:
        return None
    frame = grab_client_rgb(ctx.hwnd)
    if frame is None:
        return None

    height, width = frame.shape[:2]
    left, top = max(0, rect[0]), max(0, rect[1])
    right, bottom = min(width, rect[2]), min(height, rect[3])
    if right <= left or bottom <= top:
        return None

    try:
        from PIL import Image

        path = debug_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}_{_safe(tag)}_roi.png"
        Image.fromarray(frame[top:bottom, left:right]).save(path)
        log.info("saved debug ROI: %s", path)
        return path
    except Exception as exc:  # pragma: no cover - diagnostics only
        log.warning("could not save debug ROI for %s: %s", tag, exc)
        return None

    """Save just ``rect`` of the current frame (e.g. the ROI a detector saw)."""
    if rect is None:
        return None
    frame = grab_client_rgb(ctx.hwnd)
    if frame is None:
        return None

    height, width = frame.shape[:2]
    left, top = max(0, rect[0]), max(0, rect[1])
    right, bottom = min(width, rect[2]), min(height, rect[3])
    if right <= left or bottom <= top:
        return None

    try:
        from PIL import Image

        path = debug_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}_{_safe(tag)}_roi.png"
        Image.fromarray(frame[top:bottom, left:right]).save(path)
        log.info("saved debug ROI: %s", path)
        return path
    except Exception as exc:  # pragma: no cover - diagnostics only
        log.warning("could not save debug ROI for %s: %s", tag, exc)
        return None
