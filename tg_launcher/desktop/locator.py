"""Find something to launch for an app: a Start Menu shortcut or an executable.

Shortcuts are searched in both the per-user and the machine-wide Start Menu
Programs folders, because an app may be installed for all users. Results are
ranked so that ``Telegram.lnk`` wins over ``Telegram Desktop`` or
``Uninstall Telegram``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from tg_launcher.core.config import get_settings

log = logging.getLogger(__name__)


def start_menu_roots() -> tuple[Path, ...]:
    """Start Menu Programs folders to search, in preference order."""
    settings = get_settings()
    roots: list[Path] = []
    for candidate in (
        settings.start_menu_programs,
        settings.all_users_start_menu_programs,
    ):
        path = Path(candidate) if candidate else None
        if path and str(path) not in {str(existing) for existing in roots}:
            roots.append(path)
    return tuple(roots)


def _rank(shortcut: Path, name: str) -> tuple[int, int]:
    """Lower is better: exact stem match, then prefix, then substring."""
    stem = shortcut.stem.lower()
    needle = name.lower()
    if stem == needle:
        tier = 0
    elif stem.startswith(needle):
        tier = 1
    else:
        tier = 2
    return tier, len(str(shortcut))


def _shortcuts_in(root: Path) -> Iterable[Path]:
    """Every ``.lnk`` below ``root`` (matched case-insensitively, like Windows)."""
    try:
        for path in root.rglob("*"):
            if path.suffix.lower() == ".lnk" and path.is_file():
                yield path
    except OSError as exc:
        log.debug("could not scan %s: %s", root, exc)


def find_shortcuts(name: str, roots: Sequence[Path] | None = None) -> list[Path]:
    """All ``*.lnk`` files in the Start Menu that plausibly belong to ``name``."""
    needle = name.lower()
    found: set[Path] = set()
    for root in roots if roots is not None else start_menu_roots():
        if not root.is_dir():
            continue
        found.update(path for path in _shortcuts_in(root) if needle in path.stem.lower())
    return sorted(found, key=lambda path: _rank(path, name))


def find_executable(candidates: Iterable[str]) -> str | None:
    """First existing executable path among ``candidates`` (env vars expanded)."""
    for candidate in candidates:
        if not candidate:
            continue
        path = os.path.normpath(os.path.expandvars(os.path.expanduser(candidate)))
        if os.path.isfile(path):
            return path
    return None


def find_launcher(name: str, install_candidates: Sequence[str] = ()) -> str | None:
    """Return the best path to launch an app.

    Preference order:
      1. The best-matching shortcut in a Start Menu Programs folder.
      2. A caller-supplied executable path (fallback, e.g. standard install dirs).
    """
    shortcuts = find_shortcuts(name)
    if shortcuts:
        log.debug("using shortcut %s", shortcuts[0])
        return str(shortcuts[0])

    executable = find_executable(install_candidates)
    if executable:
        log.debug("using executable %s", executable)
    return executable
