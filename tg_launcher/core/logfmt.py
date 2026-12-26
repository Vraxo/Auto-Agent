"""How a run prints itself: one plain sentence per event.

Every line is ``<time> <LEVEL> <message>`` — the timestamp and the level come
from the logging formatter (:mod:`tg_launcher.app.cli`), and the message is a
sentence, the way any other application logs its work::

    15:16:24.115 INFO Starting tg-launcher 1.6.0 (telegram, 4 steps)
    15:16:24.266 INFO Found window Telegram (900x700, focused)
    15:16:24.367 INFO Step 1/4 unlock: ok in 0.73s - already unlocked
    15:16:25.120 INFO Step 2/4 menu: ok in 0.13s - clicked (45,60)
    15:16:25.500 INFO Done: 4/4 ok in 1.33s

Watching a run you know what day it is, so the console gets the time alone; when
the output is redirected the formatter adds the date (``2026-12-26 15:16:24.115``)
because a file read tomorrow cannot rely on "today".

A step says three things because a run has to be diagnosable from its log alone:
**where it is** (``Step 3/4``, so a run that stopped early cannot look finished),
what happened (``ok``/``failed``/``skipped``) and how long it took. Names are
never truncated — a failing line has to name the step that failed — and the
output is plain ASCII with single spaces, so it greps, pastes and pipes cleanly.

Free-form events (a matched chat, a stopped run) are ordinary
``log.info("Chat %r matched row %r", ...)`` calls; only the lines that need
computed structure live here.

Colour is decoration, never information: the status word is coloured only when
someone is watching a terminal, and ``--no-color`` / ``NO_COLOR`` / ``TG_COLOR``
decide that; the words are always there.

Everything here is a pure string function over primitives, so the shapes are
tested without a run, a clock or a terminal.
"""

from __future__ import annotations

from collections.abc import Sequence

#: ANSI styles per status, matching the level each one logs at: green ``ok``
#: (INFO), yellow ``skipped`` (WARNING), bold red ``failed`` (ERROR).
STATUS_STYLES = {"ok": "\033[32m", "failed": "\033[1;31m", "skipped": "\033[33m"}
RESET = "\033[0m"

#: Default cut for long free text, e.g. a chat row title in a message.
SHORTEN_WIDTH = 60


def format_duration(seconds: float) -> str:
    """``0.73s``, ``12.4s``, ``1m05s`` — one unit per magnitude, no spaces."""
    value = max(0.0, float(seconds))
    if value < 10:
        return f"{value:.2f}s"
    if value < 60:
        return f"{value:.1f}s"
    whole = int(value)
    minutes, rest = divmod(whole, 60)
    return f"{minutes}m{rest:02d}s"


def paint(text: str, status: str, *, color: bool) -> str:
    """Wrap ``text`` in the status' ANSI style when ``color`` is on."""
    style = STATUS_STYLES.get(status)
    if not color or style is None:
        return text
    return f"{style}{text}{RESET}"


def shorten(text: str, width: int = SHORTEN_WIDTH) -> str:
    """Fit free text into ``width`` characters, marking any cut with ``…``."""
    if len(text) <= width:
        return text
    return text[: width - 1] + "…"


def step_line(
    index: int,
    total: int,
    name: str,
    status: str,
    seconds: float,
    detail: str = "",
    *,
    attempts: int = 1,
    color: bool = False,
) -> str:
    """One step, e.g. ``Step 3/4 chevron: ok in 0.48s - switcher already open``.

    Single spaces throughout: the line is a sentence, not a row in a table, so it
    survives a narrow terminal, a paste and ``awk`` in equal measure.
    """
    line = f"Step {index}/{total} {name}: {paint(status, status, color=color)}"
    line += f" in {format_duration(seconds)}"
    if attempts > 1:
        line += f" ({attempts} attempts)"
    if detail:
        line += f" - {detail}"
    return line


def header_line(
    version: str,
    recipe: str,
    total: int,
    *,
    dry_run: bool = False,
) -> str:
    """``Starting tg-launcher 1.6.0 (telegram, 5 steps)``."""
    steps = f"{total} step" + ("" if total == 1 else "s")
    suffix = ", dry run" if dry_run else ""
    return f"Starting tg-launcher {version} ({recipe}, {steps}{suffix})"


def window_line(app: str, client: tuple[int, int] | None, note: str = "") -> str:
    """``Found window Telegram (1254x1347, focused)``."""
    parts = []
    if client is not None:
        parts.append(f"{client[0]}x{client[1]}")
    if note:
        parts.append(note)
    text = f"Found window {app}"
    return f"{text} ({', '.join(parts)})" if parts else text


def summary_line(
    outcomes: Sequence[str],
    seconds: float,
    *,
    skipped: Sequence[str] = (),
    failed: Sequence[str] = (),
    total: int | None = None,
    color: bool = False,
    include_label: bool = True,
) -> str:
    """The footer: ``Done: 4/5 ok in 1.33s`` / ``Failed: 3/5 ok, 1 failed at …``.

    ``outcomes`` is the status of every step that *ran* (or was skipped), so a run
    that stopped early cannot accidentally report as the whole recipe.
    """
    count = len(outcomes) if total is None else total
    ok = sum(1 for status in outcomes if status == "ok")
    parts = [f"{ok}/{count} ok"]
    if failed:
        parts.append(f"{len(failed)} failed at {', '.join(failed)}")
    elif skipped:
        parts.append(f"{len(skipped)} skipped")
    tally = f"{', '.join(parts)} in {format_duration(seconds)}"
    if not include_label:
        return tally

    label = "Failed" if failed else "Done"
    return f"{paint(label, 'failed' if failed else 'ok', color=color)}: {tally}"


__all__ = [
    "SHORTEN_WIDTH",
    "format_duration",
    "header_line",
    "paint",
    "shorten",
    "step_line",
    "summary_line",
    "window_line",
]
