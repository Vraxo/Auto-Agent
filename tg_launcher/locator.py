import os
from typing import Sequence

from .config import START_MENU_PROGRAMS


def _search_start_menu(name: str) -> str | None:
    """Find `<name>.lnk` inside the Start Menu Programs folder."""
    if not START_MENU_PROGRAMS or not os.path.isdir(START_MENU_PROGRAMS):
        return None

    # Common layouts first (fast path, no recursive scan).
    quick = [
        os.path.join(START_MENU_PROGRAMS, f"{name}.lnk"),
        os.path.join(START_MENU_PROGRAMS, f"{name} Desktop", f"{name}.lnk"),
        os.path.join(START_MENU_PROGRAMS, name, f"{name}.lnk"),
    ]
    for path in quick:
        if os.path.isfile(path):
            return path

    # Fallback: walk the Programs folder looking for any *<name>*.lnk
    needle = name.lower()
    try:
        for root, _dirs, files in os.walk(START_MENU_PROGRAMS):
            for filename in files:
                if filename.lower().endswith(".lnk") and needle in filename.lower():
                    return os.path.join(root, filename)
    except OSError:
        pass
    return None


def find_launcher(
    name: str, install_candidates: Sequence[str] = ()
) -> str | None:
    """
    Return the best path to launch an app:
      1. The shortcut in the Start Menu Programs folder (preferred).
      2. A caller-supplied executable path (fallback, e.g. standard install dirs).
    """
    shortcut = _search_start_menu(name)
    if shortcut:
        return shortcut

    for path in install_candidates:
        if path and os.path.isfile(path):
            return path
    return None