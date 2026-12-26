"""How a run prints itself: one plain line per event.

Every line the launcher writes is ``<time>  <LEVEL>  <message>``. The time and
the level come from the logging formatter (:mod:`tg_launcher.app.cli`), the
message is a sentence — no columns, no padding — so a run greps, pipes and reads
like any other log::

    14:52:31.130  INFO   1/5 unlock ok 0.73 s — already unlocked (main UI visible)
    14:52:38.420  ERROR  5/5 open_chat "Baraye Azadi App" failed 6.02 s — chat "X" not found

A step's message is ``<position> <name> <status> <duration> — <detail>``: one
space between fields, so ``awk``/``cut`` see fields instead of a grid, and a
narrow window cannot wrap the alignment into nonsense. The position (``3/5``)
is what tells a run that stopped early from a finished one.

Anything that is not a step starts with ``--`` instead of a position, so a note
is never mistaken for work that ran::

    14:52:30.900  INFO   -- run tg-launcher 1.6.0 · telegram · 5 steps
    14:52:30.940  INFO   -- window Telegram · client 1254x1347 · focused
    14:52:32.010  INFO   -- chat "Baraye Azadi App" matched row "Bot, …"
    14:52:32.230  INFO   -- done 5/5 ok · 1.33 s

Step names are never truncated — a failing line has to name the step that failed.

Colour is decoration, never information: the status word is coloured only when
someone is watching a terminal, and ``--no-color`` / ``NO_COLOR`` / ``TG_COLOR``
decide that; the words are always there.

Everything here is a pure string function over primitives, so the shapes are
tested without a run, a clock or a terminal.
"""

from __future__ import annotations

from collections.abc import Sequence

#: ANSI styles per status; ``ok`` is green, ``failed`` bold red, ``skipped`` dim.
STATUS_STYLES = {"ok": "\033[32m", "failed": "\033[1;31m", "skipped": "\033[2m"}
RESET = "\033[0m"

#: Field separator and size separator, spelled out so the code stays ASCII.
SEP = "\u00b7"  # middle dot, the field separator
TIMES = "\u00d7"  # multiplication sign, as in "1254x1347"

#: Marker for a line that is not a step, where a step would say ``3/5``.
NOTE_MARK = "--"
#: Default cut for long free text, e.g. a chat row title in a note.
SHORTEN_WIDTH = 60


def format_duration(seconds: float) -> str:
    """``0.73 s``, ``12.4 s``, ``1 m 05 s`` — one unit per magnitude."""
    value = max(0.0, float(seconds))
    if value < 10:
        return f"{value:.2f} s"
    if value < 60:
        return f"{value:.1f} s"
    whole = int(value)
    minutes, rest = divmod(whole, 60)
    return f"{minutes} m {rest:02d} s"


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


def note_line(kind: str, text: str = "") -> str:
    """A line that is not a step, e.g. ``-- window Telegram · client 900x700``."""
    return f"{NOTE_MARK} {kind}" + (f" {text}" if text else "")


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
    """One step, e.g. ``3/5 chevron ok 0.48 s — account switcher already open``.

    Single spaces throughout: the line is a sentence, not a row in a table, so it
    survives a narrow terminal, a paste and ``awk`` in equal measure.
    """
    line = f"{index}/{total} {name} {paint(status, status, color=color)}"
    line += f" {format_duration(seconds)}"
    if attempts > 1:
        line += f" ({attempts} attempts)"
    if detail:
        line += f" — {detail}"
    return line


def header_line(
    version: str,
    recipe: str,
    total: int,
    *,
    dry_run: bool = False,
) -> str:
    """``-- run tg-launcher 1.6.0 · telegram · 5 steps``."""
    steps = f"{total} step" + ("" if total == 1 else "s")
    suffix = f" {SEP} dry run" if dry_run else ""
    return note_line("run", f"tg-launcher {version} {SEP} {recipe} {SEP} {steps}{suffix}")


def window_line(app: str, client: tuple[int, int] | None, note: str = "") -> str:
    """``-- window Telegram · client 1254x1347 · focused``."""
    parts = [app]
    if client is not None:
        parts.append(f"client {client[0]}{TIMES}{client[1]}")
    if note:
        parts.append(note)
    return note_line("window", f" {SEP} ".join(parts))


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
    """The footer: how much worked, what did not, and how long it took.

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
    parts.append(format_duration(seconds))
    tally = f" {SEP} ".join(parts)
    if not include_label:
        return tally

    kind = "failed" if failed else "done"
    return f"{NOTE_MARK} {paint(kind, kind, color=color)} {tally}"


__all__ = [
    "NOTE_MARK",
    "SEP",
    "SHORTEN_WIDTH",
    "TIMES",
    "format_duration",
    "header_line",
    "note_line",
    "paint",
    "shorten",
    "step_line",
    "summary_line",
    "window_line",
]
