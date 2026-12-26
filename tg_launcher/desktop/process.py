"""Process discovery.

Windows has no cheap "list processes by image name" in the standard library,
so ``tasklist`` is used. Results are cached for a short time because the window
finder polls this while an app is starting up; spawning ``tasklist`` every
100 ms would otherwise dominate the startup time.
"""

from __future__ import annotations

import csv
import io
import logging
import subprocess
import time

log = logging.getLogger(__name__)

#: Seconds a process list stays valid. Short enough to notice a new launch.
CACHE_TTL = 0.5

_cache: dict[str, tuple[float, set[int]]] = {}


def _tasklist(executable: str) -> set[int]:
    try:
        output = subprocess.check_output(
            ["tasklist", "/FI", f"IMAGENAME eq {executable}", "/FO", "CSV", "/NH"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError) as exc:
        log.debug("tasklist failed for %s: %s", executable, exc)
        return set()

    pids: set[int] = set()
    for row in csv.reader(io.StringIO(output)):
        if len(row) >= 2 and row[0].lower() == executable.lower():
            try:
                pids.add(int(row[1]))
            except ValueError:
                continue
    return pids


def get_pids(executable: str, *, use_cache: bool = True) -> set[int]:
    """PIDs of all running processes for ``executable`` (e.g. ``Telegram.exe``)."""
    key = executable.lower()
    now = time.monotonic()
    if use_cache:
        cached = _cache.get(key)
        if cached is not None and now - cached[0] <= CACHE_TTL:
            return set(cached[1])

    pids = _tasklist(executable)
    _cache[key] = (now, pids)
    return set(pids)


def clear_cache(executable: str | None = None) -> None:
    """Drop cached process lists (all, or one executable's)."""
    if executable is None:
        _cache.clear()
    else:
        _cache.pop(executable.lower(), None)


def is_running(executable: str) -> bool:
    """True if at least one process with that image name is running."""
    return bool(get_pids(executable))
