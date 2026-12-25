"""In-memory stand-in for the ``uiautomation`` package.

The real package needs a Windows UI Automation session. Tests only need it to
answer "is the lock screen present?" and to record typed keys.
"""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field
from typing import Any


class FakeControl:
    """A UI Automation control that never reports the lock screen controls."""

    def __init__(self, exists: bool = False, name: str = "", kind: str = "PaneControl") -> None:
        self._exists = exists
        self.Name = name
        self.ControlTypeName = kind

    def Exists(self, timeout: float = 0) -> bool:
        return self._exists

    def GetChildren(self) -> list[FakeControl]:
        return []

    def __getattr__(self, item: str) -> Any:
        """``EditControl(...)``, ``TextControl(...)``, ... all return a control."""

        def finder(**_kwargs: object) -> FakeControl:
            return FakeControl()

        return finder


@dataclass
class FakeAutomation:
    """Recorded automation calls."""

    sent_keys: list[str] = field(default_factory=list)
    on_send_keys: Any = None


def install(on_send_keys: Any = None) -> FakeAutomation:
    """Register a fake ``uiautomation`` module and return its recorded state."""
    automation = FakeAutomation(on_send_keys=on_send_keys)
    module = types.ModuleType("uiautomation")

    def send_keys(text: str, interval: float = 0.01) -> None:
        automation.sent_keys.append(text)
        if callable(automation.on_send_keys):
            automation.on_send_keys(text)

    setattr(module, "SendKeys", send_keys)  # noqa: B010
    setattr(module, "ControlFromHandle", lambda hwnd: FakeControl())  # noqa: B010
    sys.modules["uiautomation"] = module
    return automation


#: Modules that bind the fake at import time.
DEPENDENT_MODULES = (
    "tg_launcher.debug",
    "tg_launcher.lockscreen",
    "tg_launcher.telegram",
    "tg_launcher.telegram_unlock",
)


def uninstall() -> None:
    for name in ("uiautomation", *DEPENDENT_MODULES):
        sys.modules.pop(name, None)
