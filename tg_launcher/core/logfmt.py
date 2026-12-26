"""How a run prints itself: one line per event, in the standard log shape.

Every line the launcher writes is ``<time>  <LEVEL>  <message>``. The time and
the level come from the logging formatter (:mod:`tg_launcher.app.cli`), so a
step, a note, a warning and a failure all read the same way::

    14:52:31.118  INFO     2/5  menu       ok        0.13 s  clicked (45,60)
    14:52:38.420  ERROR    5/5  open_chat  failed    6.02 s  chat "X" not found

Inside its message a step keeps a small table — position (``3/5``), name, status
word, right-aligned duration — because that is the part a human scans, and every
step says where it is so a run that stopped early cannot look finished.

Anything that is not a step says so in the position column (``--``), so a note is
never mistaken for work that ran::

    14:52:30.900  INFO      --  run     tg-launcher 1.6.0 · telegram · 5 steps
    14:52:30.940  INFO      --  window  Telegram · client 1254x1347 · focused
    14:52:32.010  INFO      --  chat    "Baraye Azadi App" matched row "Bot, …"
    14:52:32.230  INFO      --  done    5/5 ok · 1.33 s

Step names are never truncated — a failing line has to name the step that failed
— so the name column is as wide as the recipe's longest name.

Colour is decoration, never information: the status word is coloured only when
someone is watching a terminal, and ``--no-color`` / ``NO_COLOR`` / ``TG_COLOR``
decide that; the words are always there.

Everything here is a pure string function over primitives, so the shapes are
tested without a run, a clock or a terminal.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

#: ANSI styles per status; ``ok`` is green, ``failed`` bold red, ``skipped`` dim.
STATUS_STYLES = {"ok": "\033[32m", "failed": "\033[1;31m", "skipped": "\033[2m"}
RESET = "\033[0m"

#: Field separator and size separator, spelled out so the code stays ASCII.
SEP = "\u00b7"  # middle dot, the field separator
TIMES = "\u00d7"  # multiplication sign, as in "1254x1347"

#: Width of the position column: ``  3/5`` for a step, ``   --`` for a note.
POSITION_WIDTH = 5
#: Width of a note's name column (``run``, ``window``, ``chat``, ``done``).
NOTE_WIDTH = 8
#: The name column stops growing here; longer names are left un-padded, never cut.
MAX_NAME = 28
#: Width of the status column: the longest word (``skipped``).
STATUS_WIDTH = 7
#: Durations are right-aligned in this many characters (``1 m 05 s`` is the widest).
DURATION_WIDTH = 8
#: Default cut for long free text, e.g. a chat row title in a note.
SHORTEN_WIDTH = 60

_NOTE_POSITION = "--".rjust(POSITION_WIDTH)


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


def name_width(names: Iterable[str], *, minimum: int = NOTE_WIDTH, maximum: int = MAX_NAME) -> int:
    """Column width for a set of names: their longest, clamped, never truncated."""
    longest = max((len(name) for name in names), default=0)
    return max(minimum, min(maximum, longest))


def _position(index: int, total: int) -> str:
    """``  3/5`` — the position column, shared by steps and notes."""
    return f"{index}/{total}".rjust(POSITION_WIDTH)


def note_line(kind: str, text: str = "", *, width: int = 0) -> str:
    """A line that is not a step, e.g. ``   --  window  Telegram · client 900x700``."""
    column = width or name_width([kind])
    return f"{_NOTE_POSITION}  {kind.ljust(column)}  {text}".rstrip()


def step_line(
    index: int,
    total: int,
    name: str,
    status: str,
    seconds: float,
    detail: str = "",
    *,
    attempts: int = 1,
    width: int = 0,
    color: bool = False,
) -> str:
    """One step, e.g. ``  3/5  chevron   ok        0.48 s  switcher already open``.

    ``width`` is the run's name column (:func:`name_width` over every step name),
    which keeps the status and duration columns lined up across a run; a name
    longer than the column is left whole rather than cut.
    """
    column = width or name_width([name])
    word = paint(status.ljust(STATUS_WIDTH), status, color=color)
    line = f"{_position(index, total)}  {name.ljust(column)}  {word}"
    line += f"{format_duration(seconds):>{DURATION_WIDTH}}"
    if attempts > 1:
        detail = f"{detail} ({attempts} attempts)" if detail else f"{attempts} attempts"
    if detail:
        line += f"  {detail}"
    return line.rstrip()


def header_line(
    version: str,
    recipe: str,
    total: int,
    *,
    dry_run: bool = False,
) -> str:
    """``   --  run     tg-launcher 1.6.0 · telegram · 5 steps``."""
    steps = f"{total} step" + ("" if total == 1 else "s")
    suffix = f" {SEP} dry run" if dry_run else ""
    return note_line("run", f"tg-launcher {version} {SEP} {recipe} {SEP} {steps}{suffix}")


def window_line(app: str, client: tuple[int, int] | None, note: str = "") -> str:
    """``   --  window  Telegram · client 1254x1347 · focused``."""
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
    label = paint(kind.ljust(name_width([kind])), kind, color=color)
    return f"{_NOTE_POSITION}  {label}  {tally}"


__all__ = [
    "MAX_NAME",
    "NOTE_WIDTH",
    "POSITION_WIDTH",
    "SEP",
    "SHORTEN_WIDTH",
    "TIMES",
    "format_duration",
    "header_line",
    "name_width",
    "note_line",
    "paint",
    "shorten",
    "step_line",
    "summary_line",
    "window_line",
]
