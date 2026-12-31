"""Tests for the debug artifacts: the picture the step decided on."""

from __future__ import annotations

import sys

import fake_win32
import numpy as np
import pytest

from tg_launcher.core.config import configure

FRAME = np.zeros((120, 200, 3), dtype=np.uint8)


@pytest.fixture
def debug_module(monkeypatch):
    """``desktop.debug`` needs Windows' modules; the fakes stand in for them."""
    fake_win32.uninstall()
    fake_win32.install()
    for name in fake_win32.DEPENDENT_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    from tg_launcher.desktop import debug

    yield debug
    fake_win32.uninstall()


def test_save_image_writes_the_frame_with_what_was_found_on_it(debug_module, tmp_path) -> None:
    """The file is the frame itself, with the cards and the button outlined on it."""
    from PIL import Image

    configure(debug=True, debug_dir=tmp_path)

    path = debug_module.save_image(FRAME, "claim_rewards", [(10, 40)], [(20, 15, 60, 35)])

    assert path is not None and path.exists()
    assert path.suffix == ".png"
    pixels = np.array(Image.open(path).convert("RGB"))
    assert pixels.shape[:2] == FRAME.shape[:2]
    assert (pixels[..., 0] == 255).any(), "the card band was not outlined"
    assert (pixels[..., 1] == 255).any(), "the button was not outlined"
