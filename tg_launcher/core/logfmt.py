"""How a run prints itself: one plain sentence per event.

Every line is ``<time> <LEVEL> <message>`` — the timestamp and the level come
from the logging formatter (:mod:`tg_launcher.app.cli`), and the message says
what happened, the way any other application logs its work::

    19:23:06.079 INFO Starting tg-launcher 1.6.0 (telegram, 5 steps)
    19:23:06.079 INFO Telegram is open
    19:23:07.334 INFO Already unlocked
    19:23:07.489 INFO Opened the main menu
    19:23:07.793 INFO Opened the account switcher
    19:23:07.922 INFO Selected account 1 of 3
    19:23:08.110 INFO Opened the chat "Baraye Azadi App"
    19:23:08.121 INFO Done: 5 steps in 2.0s

A sentence is what a step *did*, not what the code did: no step counter, no
duration, no pixel coordinates on the happy path. Those are evidence, and they
arrive when they are worth reading — with ``-v`` (:func:`step_line`), or in the
line of a step that failed, which keeps its position and its numbers::

    19:23:09.000 ERROR Step 3/5 chevron: failed in 0.30s - chevron_button.png not found
    19:23:09.001 ERROR Failed: stopped at chevron (step 3 of 5) in 3.0s

Names are never truncated — a failing line has to name the step that failed —
and the output is plain ASCII with single spaces, so it greps, pastes and pipes
cleanly. Free-form events are ordinary ``log.info(...)`` calls; only the lines
that need computed structure live here.

Colour is decoration, never information: the status word and the ``Done`` /
``Failed`` label are coloured only when someone is watching a terminal, and
``--no-color`` / ``NO_COLOR`` / ``TG_COLOR`` decide that; the words are always
there.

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
    """The machine form of a step: ``Step 3/4 chevron: ok in 0.48s - clicked (1,2)``.

    This is the evidence line — printed for a step that failed, and at ``-v`` for
    every step — while the happy path prints the step's sentence instead. Single
    spaces throughout: the line is a sentence, not a row in a table, so it survives
    a narrow terminal, a paste and ``awk`` in equal measure.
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
    """The footer: ``Done: 5 steps in 2.0s`` / ``Failed: stopped at chevron (step 3 of 5)``.

    ``outcomes`` is the status of every step that *ran* (or was skipped), so a run
    that stopped early cannot accidentally report as the whole recipe: the failure
    footer names the step it stopped at and how far it got.
    """
    count = len(outcomes) if total is None else total
    spend = format_duration(seconds)
    if failed:
        where = f"stopped at {', '.join(failed)} (step {len(outcomes)} of {count}"
        if skipped:
            where += f", {len(skipped)} skipped"
        tally = f"{where}) in {spend}"
    else:
        ran = len(outcomes)
        tally = f"{ran} step{'' if ran == 1 else 's'}"
        if skipped:
            tally += f" ({len(skipped)} skipped)"
        tally += f" in {spend}"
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
