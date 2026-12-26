"""In-memory stand-in for the ``uiautomation`` package.

The real package needs a Windows UI Automation session. Tests use it for two
things: answering "is the lock screen present?" and handing back a *tree* that
the chat locator can walk. Build trees with :func:`control`/:func:`rect`.
"""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field
from typing import Any, NamedTuple


class FakeRect(NamedTuple):
    """What ``control.BoundingRectangle`` looks like: four edges, screen space."""

    left: int
    top: int
    right: int
    bottom: int


#: Screen rectangle of the whole fake window, so client rectangles are plausible.
WINDOW = FakeRect(100, 50, 1000, 750)


def rect(x: int, y: int, width: int = 200, height: int = 40) -> FakeRect:
    """A screen rectangle from an origin and a size."""
    return FakeRect(x, y, x + width, y + height)


class FakeControl:
    """A UI Automation control, optionally nested and positioned.

    With no ``children`` and no ``rect`` it behaves like the old fake: nothing
    exists, nothing can be enumerated.
    """

    def __init__(
        self,
        exists: bool = False,
        name: str = "",
        kind: str = "PaneControl",
        bounds: FakeRect | None = None,
        children: Any = (),
    ) -> None:
        self._exists = exists
        self.Name = name
        self.ControlTypeName = kind
        self.BoundingRectangle = bounds
        self._children = tuple(children)

    def Exists(self, timeout: float = 0) -> bool:
        return self._exists

    def GetChildren(self) -> list[FakeControl]:
        return list(self._children)

    def __getattr__(self, item: str) -> Any:
        """``EditControl(...)``, ``TextControl(...)``, ... all return a control."""

        def finder(**_kwargs: object) -> FakeControl:
            return FakeControl()

        return finder


def control(
    name: str = "",
    kind: str = "PaneControl",
    bounds: FakeRect | None = None,
    children: Any = (),
) -> FakeControl:
    """A positioned control with nested children, for tree-based tests."""
    return FakeControl(name=name, kind=kind, bounds=bounds, children=children)


def window(children: Any = (), name: str = "Telegram") -> FakeControl:
    """The fake Telegram window root."""
    return FakeControl(name=name, kind="WindowControl", bounds=WINDOW, children=children)


@dataclass
class FakeAutomation:
    """Recorded automation calls."""

    sent_keys: list[str] = field(default_factory=list)
    on_send_keys: Any = None
    #: Root returned by ``ControlFromHandle``; replaced to give tests a tree.
    root: FakeControl | None = None


def install(on_send_keys: Any = None, root: FakeControl | None = None) -> FakeAutomation:
    """Register a fake ``uiautomation`` module and return its recorded state."""
    automation = FakeAutomation(on_send_keys=on_send_keys, root=root)
    module = types.ModuleType("uiautomation")

    def send_keys(text: str, interval: float = 0.01) -> None:
        automation.sent_keys.append(text)
        if callable(automation.on_send_keys):
            automation.on_send_keys(text)

    setattr(module, "SendKeys", send_keys)  # noqa: B010

    def control_from_handle(hwnd: int) -> FakeControl:
        return automation.root if automation.root is not None else FakeControl()

    setattr(module, "ControlFromHandle", control_from_handle)  # noqa: B010
    sys.modules["uiautomation"] = module
    return automation


#: Modules that bind the fake at import time.
DEPENDENT_MODULES = (
    "tg_launcher.desktop.debug",
    "tg_launcher.unlock.lockscreen",
    "tg_launcher.telegram.recipe",
    "tg_launcher.telegram.unlock",
    "tg_launcher.desktop.uia",
)


def uninstall() -> None:
    for name in ("uiautomation", *DEPENDENT_MODULES):
        sys.modules.pop(name, None)
