from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from tg_launcher.core.config import configure
from tg_launcher.core.vision import TemplateMatcher, trim_uniform_border


def _triangle(size: int = 40) -> np.ndarray:
    """An asymmetric glyph: a filled triangle that points up."""
    sprite = np.full((size, size, 3), 255, dtype=np.uint8)
    for row in range(size):
        half = int((row + 1) * size / (2 * size))
        sprite[row, size // 2 - half : size // 2 + half] = (10, 10, 10)
    return sprite


def _checker(size: int = 40, cell: int = 5) -> np.ndarray:
    sprite = np.zeros((size, size, 3), dtype=np.uint8)
    sprite[:: 2 * cell] = 255
    sprite[:, :: 2 * cell] = 255
    return sprite


def _noise(height: int, width: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, (height, width, 3), dtype=np.uint8)


def _write(path, array: np.ndarray) -> None:
    Image.fromarray(array).save(path)


@pytest.fixture
def matcher(tmp_path) -> TemplateMatcher:
    _write(tmp_path / "triangle.png", _triangle())
    _write(tmp_path / "checker.png", _checker())
    return TemplateMatcher(tmp_path)


def test_trim_uniform_border_crops_padding() -> None:
    canvas = np.full((60, 60, 3), 255, dtype=np.uint8)
    canvas[20:40, 20:40] = (0, 0, 0)
    trimmed = trim_uniform_border(canvas, margin=4)
    assert trimmed.shape[0] < canvas.shape[0]
    assert trimmed.shape[1] < canvas.shape[1]
    assert trimmed.shape[0] >= 20


def test_trim_uniform_border_keeps_tiny_images() -> None:
    tiny = np.zeros((4, 4, 3), dtype=np.uint8)
    assert trim_uniform_border(tiny).shape == tiny.shape


def test_missing_template_returns_none(matcher: TemplateMatcher) -> None:
    assert matcher.load("nope.png") is None
    assert matcher.match(_noise(50, 50), "nope.png") is None
    assert matcher.available("triangle.png") is True
    assert matcher.missing(["triangle.png", "nope.png"]) == ["nope.png"]


def test_flat_template_is_rejected(tmp_path) -> None:
    flat = np.full((30, 30, 3), 128, dtype=np.uint8)
    _write(tmp_path / "flat.png", flat)
    matcher = TemplateMatcher(tmp_path)
    # A constant template matches every constant region with score 1.0.
    assert matcher.load("flat.png") is None
    assert matcher.match(np.full((60, 60, 3), 128, dtype=np.uint8), "flat.png") is None


def test_exact_match_is_located(matcher: TemplateMatcher) -> None:
    template = matcher.load("triangle.png")
    assert template is not None
    height, width = template.shape[:2]

    frame = _noise(200, 240, seed=1)
    left, top = 70, 40
    frame[top : top + height, left : left + width] = template

    result = matcher.match(frame, "triangle.png")
    assert result is not None
    cx, cy, score = result
    assert score > 0.95
    assert cx == pytest.approx(left + width // 2, abs=2)
    assert cy == pytest.approx(top + height // 2, abs=2)


def test_flip_y_finds_upside_down_template(matcher: TemplateMatcher) -> None:
    template = matcher.load("triangle.png")
    assert template is not None
    height, width = template.shape[:2]

    frame = _noise(200, 240, seed=2)
    left, top = 30, 60
    frame[top : top + height, left : left + width] = template[::-1]

    flipped = matcher.match(frame, "triangle.png", flip_y=True)
    assert flipped is not None
    assert flipped[0] == pytest.approx(left + width // 2, abs=2)
    assert flipped[2] > 0.95

    upright = matcher.match(frame, "triangle.png", flip_y=False)
    assert upright is None or upright[2] < flipped[2]


def test_detects_downscaled_template(matcher: TemplateMatcher) -> None:
    template = matcher.load("checker.png")
    assert template is not None
    small = np.asarray(
        Image.fromarray(template).resize((template.shape[1] // 2, template.shape[0] // 2))
    )

    frame = _noise(220, 260, seed=3)
    left, top = 120, 150
    frame[top : top + small.shape[0], left : left + small.shape[1]] = small

    result = matcher.match(frame, "checker.png")
    assert result is not None
    cx, cy, score = result
    assert score > 0.8
    assert cx == pytest.approx(left + small.shape[1] // 2, abs=3)
    assert cy == pytest.approx(top + small.shape[0] // 2, abs=3)


def test_unrelated_content_is_rejected(matcher: TemplateMatcher) -> None:
    matcher.threshold = 0.9
    assert matcher.match(_noise(200, 200, seed=4), "checker.png") is None


def test_match_gray_matches_rgb_result(matcher: TemplateMatcher) -> None:
    import cv2

    frame = _noise(160, 160, seed=5)
    template = matcher.load("triangle.png")
    assert template is not None
    frame[10 : 10 + template.shape[0], 10 : 10 + template.shape[1]] = template

    rgb_result = matcher.match(frame, "triangle.png")
    gray_result = matcher.match_gray(cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY), "triangle.png")
    assert rgb_result == gray_result


def test_scaled_templates_are_cached(matcher: TemplateMatcher) -> None:
    matcher.match(_noise(120, 120, seed=6), "triangle.png")
    first = matcher._gray_at_scale("triangle.png", 1.0, False)
    second = matcher._gray_at_scale("triangle.png", 1.0, False)
    assert first is second
    assert first is not None


def test_threshold_comes_from_settings(tmp_path) -> None:
    configure(match_threshold=0.99)
    matcher = TemplateMatcher(tmp_path)
    assert matcher.threshold == pytest.approx(0.99)


def test_template_larger_than_roi_is_not_matched(matcher: TemplateMatcher) -> None:
    assert matcher.match(_noise(8, 8, seed=7), "triangle.png") is None
