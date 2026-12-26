"""Open a chat by name, pressing the button inside its row rather than the row.

The lookup is text-based on purpose: the accessibility tree publishes the exact
title the app drew, so the match survives themes, fonts and DPI changes. What to
click afterwards is a separate decision — by default the row's own ``Open``
button, because clicking the row does something else (it selects it).

The step polls the tree until the chat appears, because the list can still be
loading right after the account switches.
"""

from __future__ import annotations

import logging
import time
from typing import Literal

from tg_launcher.chats import chats
from tg_launcher.core import logfmt
from tg_launcher.core.config import get_settings
from tg_launcher.core.runner import Context, Step, StepResult
from tg_launcher.desktop import uia
from tg_launcher.desktop.interaction import click_at_screen, move_to_screen

log = logging.getLogger(__name__)

#: What to click once the row is found.
ChatClick = Literal["open", "row"]

#: A chat list can be a deep tree, so the window is read a little further than the
#: small probes elsewhere in the tool — but still bounded, and cheap enough to
#: repeat while waiting for the chat to appear.
TREE_LIMITS = {"max_depth": 14, "max_nodes": 3000, "budget": 2.0}

#: Seconds between tree reads. Polling COM faster only burns CPU.
MIN_POLL = 0.1

#: A chat row's action button often appears only while the pointer is over the
#: row, so when it is missing: hover the row, give the app a moment, look again.
HOVER_SETTLE = 0.15
HOVER_ATTEMPTS = 3

#: Where an app draws a row's action pill: flush right, centred vertically, about a
#: third of the row's height in from the edge. Used for the hover, and for the click
#: when the app draws the pill without publishing it as a control.
ACTION_INSET = 0.3

__all__ = ["ChatClick", "find_chat", "list_chats", "open_chat_step"]


def find_chat(hwnd: int, title: str, *, action: str = "open") -> chats.ChatRow | None:
    """Locate ``title`` in the window's tree, with the action button inside it."""
    tree = uia.window_tree(hwnd, **TREE_LIMITS)
    if tree is None:
        return None
    row = chats.find_chat_row(tree, title, action=action)
    log.debug("chat lookup %r → %r", title, row)
    return row


def list_chats(hwnd: int) -> list[str]:
    """The chat titles the locator can see (empty when the tree is unreadable)."""
    tree = uia.window_tree(hwnd, **TREE_LIMITS)
    if tree is None:
        return []
    return chats.list_chat_titles(tree)


def _action_point(rect: tuple[int, int, int, int]) -> tuple[int, int]:
    """Screen point of the pill a row draws: right end, middle of the row."""
    _left, top, right, bottom = rect
    height = max(1, bottom - top)
    return right - max(6, round(height * ACTION_INSET)), top + height // 2


def _hover_for_button(
    ctx: Context, title: str, label: str, row: chats.ChatRow
) -> tuple[chats.ChatRow, bool]:
    """Hover the row and look again for its ``label`` button.

    Returns the (possibly improved) row and whether the pointer was moved at all.
    Telegram Desktop publishes a row's ``Open`` pill as a button only while the
    pointer is over that row: without the hover the row looks button-less and the
    step would report a missing button that is right there.
    """
    if row.rect is None:
        return row, False
    # Hover the pill's place, not the row's middle: that is where the app expects
    # the pointer before it draws the pill.
    point = _action_point(row.rect)
    if not move_to_screen(ctx, point[0], point[1]):
        return row, False

    for _ in range(HOVER_ATTEMPTS):
        time.sleep(HOVER_SETTLE)
        tree = uia.window_tree(ctx.hwnd, **TREE_LIMITS)
        if tree is None:
            break
        again = chats.find_chat_row(tree, title, action=label)
        if again is not None and again.action is not None:
            log.debug("the %r button appeared once the row was hovered", label)
            return again, True
    return row, True


def _other_button_detail(title: str, label: str, row: chats.ChatRow) -> str:
    """The row publishes buttons, just not the wanted one.

    Deliberately a dead end: clicking where the pill would be could press whatever
    button *is* there — mute, archive — so name the labels and let the caller pick.
    """
    offers = ", ".join(f'"{name}"' for name in row.buttons)
    return (
        f'chat "{title}" is there, but its row has no "{label}" button - '
        f"the row offers {offers} (pass the label you want with --chat-button, "
        f"or click the row itself with --chat-click row)"
    )


def _seen(seen: list[str]) -> str:
    if not seen:
        return "no chats visible"
    shown = ", ".join(f'"{title}"' if len(title) <= 40 else f'"{title[:39]}…"' for title in seen)
    return f"visible: {shown}"


def open_chat_step(
    title: str,
    *,
    click: ChatClick = "open",
    button: str | None = None,
    timeout: float | None = None,
    required: bool = True,
) -> Step:
    """A step that clicks ``button`` inside the row titled ``title``."""
    label = (button or get_settings().chat_button or "open").strip()

    def run(ctx: Context) -> StepResult:
        settings = get_settings()
        budget = settings.chat_timeout if timeout is None else timeout
        deadline = time.monotonic() + budget
        interval = max(settings.poll_interval, MIN_POLL)
        seen: list[str] = []
        read_any = False

        while True:
            tree = uia.window_tree(ctx.hwnd, **TREE_LIMITS)
            if tree is not None:
                read_any = True
                row = chats.find_chat_row(tree, title, action=label)
                if row is not None:
                    break
                seen = chats.list_chat_titles(tree, limit=12)
            if time.monotonic() >= deadline:
                if settings.debug:
                    from tg_launcher.unlock.lockscreen import dump_uia_tree

                    dump_uia_tree(ctx.hwnd)
                if not read_any:
                    return StepResult(
                        False,
                        f"could not read the accessibility tree of the Telegram window "
                        f'while looking for "{title}" (run with --debug to see what it says)',
                    )
                return StepResult(
                    False,
                    f'chat "{title}" not found in {budget:g}s ({_seen(seen)})',
                )
            time.sleep(interval)

        log.debug('chat "%s" matched row "%s"', title, logfmt.shorten(row.title))
        drawn_pill = False
        if click == "open" and row.action is None:
            row, _hovered = _hover_for_button(ctx, title, label, row)
            if row.action is None:
                if row.buttons:
                    return StepResult(False, _other_button_detail(title, label, row))
                if row.rect is None:
                    return StepResult(
                        False,
                        f'chat "{title}" is there, but its row reports no bounds, so there '
                        f"is nothing to click (run with --debug to dump the tree)",
                    )
                # The pill is drawn but never published as a control: click where it is.
                drawn_pill = True
        if click == "open" and row.action is not None:
            target = row.action.rect
        elif drawn_pill and row.rect is not None:
            point = _action_point(row.rect)
            target = (point[0], point[1], point[0], point[1])
        else:
            target = row.rect
        centre = (
            None
            if target is None
            else (
                (target[0] + target[2]) // 2,
                (target[1] + target[3]) // 2,
            )
        )
        if centre is None:
            return StepResult(False, f'chat "{title}" has no clickable bounds')

        what = (
            f'"{label}" button in chat "{row.title}"'
            if click == "open"
            else f'chat row "{row.title}"'
        )
        if drawn_pill:
            what = "pill the row draws (nothing published as a button)"
        if ctx.dry_run:
            return StepResult(
                True,
                f"dry-run: would click the {what} at screen {centre}",
                sentence=f'Dry run: would open the chat "{row.title}"',
            )

        cx, cy = click_at_screen(ctx, centre[0], centre[1])
        ctx.record("chat", row.title)
        ctx.record("chat_clicked", what)
        return StepResult(
            True,
            f"clicked the {what} at client ({cx}, {cy})",
            sentence=f'Opened the chat "{row.title}"',
        )

    return Step(_step_name(title), run, required=required)


def _step_name(title: str) -> str:
    short = " ".join(title.split())
    return f'open_chat "{short[:40]}"'
