"""Reading a window's UI Automation tree into plain records.

The tree is *copied* into :class:`Control` values first, so everything that
decides something — which control is a chat row, which button to press — is pure
Python that runs (and is tested) on any OS. The ``uiautomation`` import happens
inside the functions, so this module stays importable outside Windows.

Why the accessibility tree rather than pixels: chat titles are text. Matching
rendered text against a template would break with every theme, font and DPI
change, while the tree gives the exact label the app published.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

#: Inclusive ``(left, top, right, bottom)`` in **screen** coordinates.
ScreenRect = tuple[int, int, int, int]


@dataclass(frozen=True)
class Control:
    """A snapshot of one UI Automation control."""

    name: str = ""
    kind: str = ""
    rect: ScreenRect | None = None
    children: tuple[Control, ...] = ()

    def walk(self) -> Iterator[tuple[Control, tuple[Control, ...]]]:
        """Yield ``(control, ancestors)`` depth-first, this control included."""
        stack: list[tuple[Control, tuple[Control, ...]]] = [(self, ())]
        while stack:
            node, ancestors = stack.pop()
            yield node, ancestors
            for child in reversed(node.children):
                stack.append((child, (*ancestors, node)))

    @property
    def entry(self) -> str:
        """``kind`` without uiautomation's ``Control`` suffix, lower-cased."""
        kind = self.kind[:-7] if self.kind.endswith("Control") else self.kind
        return kind.lower()

    @property
    def centre(self) -> tuple[int, int] | None:
        """Screen coordinates of the control's centre, if it has a rectangle."""
        if self.rect is None:
            return None
        left, top, right, bottom = self.rect
        return (left + right) // 2, (top + bottom) // 2

    @property
    def area(self) -> int:
        if self.rect is None:
            return 0
        left, top, right, bottom = self.rect
        return max(0, right - left) * max(0, bottom - top)


def _rect_of(control: Any) -> ScreenRect | None:
    try:
        bounds = control.BoundingRectangle
    except Exception:  # a control without bounds (offscreen, virtualised, ...)
        return None
    try:
        left, top, right, bottom = (
            int(bounds.left),
            int(bounds.top),
            int(bounds.right),
            int(bounds.bottom),
        )
    except (AttributeError, TypeError, ValueError):
        return None
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def _name_of(control: Any) -> str:
    try:
        name = control.Name
    except Exception:
        return ""
    return name if isinstance(name, str) else ""


def _kind_of(control: Any) -> str:
    try:
        kind = control.ControlTypeName
    except Exception:
        return ""
    return kind if isinstance(kind, str) else ""


def snapshot(
    control: Any,
    *,
    max_depth: int = 12,
    max_nodes: int = 1500,
    budget: float = 3.0,
) -> Control | None:
    """Copy ``control`` and its descendants, bounded in depth, nodes and time."""
    if control is None:
        return None

    deadline = time.monotonic() + budget
    nodes = 0
    root_name, root_kind, root_rect = _name_of(control), _kind_of(control), _rect_of(control)

    def copy(node: Any, depth: int) -> tuple[Control, ...]:
        nonlocal nodes
        if depth > max_depth or nodes >= max_nodes or time.monotonic() > deadline:
            return ()
        try:
            raw_children = node.GetChildren()
        except Exception as exc:
            log.debug("UIA GetChildren failed: %s", exc)
            return ()
        children: list[Control] = []
        for child in raw_children:
            if nodes >= max_nodes or time.monotonic() > deadline:
                break
            nodes += 1
            children.append(
                Control(
                    name=_name_of(child),
                    kind=_kind_of(child),
                    rect=_rect_of(child),
                    children=copy(child, depth + 1),
                )
            )
        return tuple(children)

    return Control(
        name=root_name,
        kind=root_kind,
        rect=root_rect,
        children=copy(control, 0),
    )


def window_tree(hwnd: int, **kwargs: Any) -> Control | None:
    """The accessibility tree of the window ``hwnd``, or ``None``."""
    import uiautomation as auto

    try:
        root = auto.ControlFromHandle(hwnd)
    except Exception as exc:
        log.debug("UIA root for hwnd %r failed: %s", hwnd, exc)
        return None
    return snapshot(root, **kwargs)


def dump_tree(control: Control, *, max_lines: int = 200) -> None:
    """Log an already-copied tree (debugging aid)."""
    for node, ancestors in control.walk():
        if max_lines <= 0:
            return
        max_lines -= 1
        label = f"{node.kind or '?'} {node.name!r}"
        log.info("%s%s %s", "  " * len(ancestors), label, node.rect or "")


__all__ = ["Control", "ScreenRect", "dump_tree", "snapshot", "window_tree"]
