"""How a run prints itself: aligned, numbered, and readable at a glance.

A run is a fixed-shape table, so the shape lives in one place. The rules that
matter, and why:

* **Every step says where it is** (``3/5``) — a log that only names steps cannot
  tell a finished run from one that stopped early.
* **Columns do not move.** Names are padded from the recipe itself, so a run can
  be scanned vertically; durations are right-aligned and use one unit per line.
* **Only steps look like steps.** The header, the window line and the footer have
  their own shapes, so they are never mistaken for work that ran.
* **Colour is decoration, never information.** The words ``ok``/``failed`` are
  always there; colour is added only when someone is watching a terminal, and
  ``--no-color`` / ``NO_COLOR`` / ``TG_COLOR`` decide otherwise.

Everything here is a pure string function over primitives, so it is tested
without a run and reused by the runner, the workflow and the CLI.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

#: ANSI styles per status; ``ok`` is green, ``failed`` bold red, ``skipped`` dim.
STATUS_STYLES = {"ok": "\033[32m", "failed": "\033[1;31m", "skipped": "\033[2m"}
RESET = "\033[0m"

#: Field separator and size separator, spelled out so the code stays ASCII.
SEP = "\u00b7"  # middle dot, the field separator
TIMES = "\u00d7"  # multiplication sign, as in "1254x1347"

#: Longest step name that still leaves room for the rest of the line.
MAX_NAME = 22

#: Width of the status column: the longest word ("skipped") plus padding.
_STATUS_WIDTH = 8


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


def shorten(name: str, width: int = MAX_NAME) -> str:
    """Fit a step name into ``width`` characters, marking any cut with ``…``."""
    if len(name) <= width:
        return name
    return name[: width - 1] + "…"


def name_width(names: Iterable[str], *, minimum: int = 8) -> int:
    """Column width for a set of step names, capped so one long name cannot win."""
    longest = max((len(shorten(name)) for name in names), default=0)
    return max(minimum, min(MAX_NAME, longest))


def header_line(
    version: str,
    recipe: str,
    total: int,
    *,
    dry_run: bool = False,
) -> str:
    """``tg-launcher 1.6.0`` then the recipe and how many steps it has."""
    steps = f"{total} step" + ("" if total == 1 else "s")
    suffix = f" {SEP} dry run" if dry_run else ""
    return f"tg-launcher {version} {SEP} {recipe} {SEP} {steps}{suffix}"


def window_line(app: str, client: tuple[int, int] | None, note: str = "") -> str:
    """The app and the window it was found in, aligned like the step table."""
    parts = [app]
    if client is not None:
        parts.append(f"client {client[0]}{TIMES}{client[1]}")
    if note:
        parts.append(note)
    return f"{'window':<10} " + f" {SEP} ".join(parts)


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
    """One step of the table, e.g. ``  3/5  chevron   ok   0.48 s   …``."""
    column = width or name_width([name])
    label = shorten(name, column).ljust(column)
    word = status.ljust(_STATUS_WIDTH)
    line = f"{index:>3}/{total}  {label}  {paint(word, status, color=color)}"
    line += f"{format_duration(seconds):>9}"
    if attempts > 1:
        line += f"   {attempts} attempts"
    if detail:
        line += f"   {detail}"
    return line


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

    status = "failed" if failed else "ok"
    label = paint(f"{'failed' if failed else 'done':<7}", status, color=color)
    tally = f" {SEP} ".join(parts)
    return f"{label} {tally}" if include_label else tally


def blank() -> str:
    """The empty line that separates the table from the footer."""
    return ""


__all__ = [
    "MAX_NAME",
    "SEP",
    "TIMES",
    "blank",
    "format_duration",
    "header_line",
    "name_width",
    "paint",
    "shorten",
    "step_line",
    "summary_line",
    "window_line",
]
