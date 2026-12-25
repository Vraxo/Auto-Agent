import numpy as np
import win32gui
from PIL import ImageGrab

from .windows import is_foreground, is_usable

try:
    import mss
    _MSS = mss.mss()
except Exception:
    _MSS = None


def grab_client_rgb(
    hwnd: int,
    require_usable: bool = True,
    require_foreground: bool = True,
) -> np.ndarray | None:
    """
    Capture the window's client area as an RGB numpy array.

    Returns None if the window is not usable (hidden, minimized, cloaked, or
    hung) or — by default — not in the foreground. Without these guards a
    capture of a non-painting window silently grabs whatever is on screen at
    those coordinates, and template matching then "matches" unrelated content.
    """
    if require_usable and not is_usable(hwnd):
        return None
    if require_foreground and not is_foreground(hwnd):
        return None

    try:
        left, top = win32gui.ClientToScreen(hwnd, (0, 0))
        _, _, w, h = win32gui.GetClientRect(hwnd)
        if w < 120 or h < 120:
            return None
    except Exception:
        return None

    if _MSS is not None:
        try:
            shot = _MSS.grab({"left": left, "top": top, "width": w, "height": h})
            arr = np.frombuffer(bytes(shot.rgb), dtype=np.uint8).reshape(
                shot.height, shot.width, 3
            )
            if arr.shape[0] == h and arr.shape[1] == w:
                return arr
        except Exception:
            pass  # fall through to PIL

    try:
        img = ImageGrab.grab(
            bbox=(left, top, left + w, top + h),
            all_screens=True,
        ).convert("RGB")
        return np.asarray(img)
    except Exception:
        return None