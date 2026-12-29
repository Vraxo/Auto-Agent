"""In-memory stand-ins for the pywin32 modules.

The launcher's interesting logic runs on Windows, so this module builds fake
``win32gui``/``win32api``/... modules that behave like a single small, healthy
window. Tests install them into ``sys.modules`` to run the real workflow,
click and window code on any OS.
"""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field
from typing import Any

PID = 777


@dataclass
class FakeWindow:
    """A top-level window of the app: where it is, how big, what it says."""

    title: str
    origin: tuple[int, int] = (300, 120)
    client_size: tuple[int, int] = (420, 700)
    visible: bool = True
    iconic: bool = False


@dataclass
class FakeDesktop:
    """Minimal desktop state the fake win32 modules read and write."""

    hwnd: int = 4242
    pid: int = PID
    title: str = "Telegram"
    visible: bool = True
    iconic: bool = False
    foreground: int = 4242
    client_size: tuple[int, int] = (900, 700)
    #: Client-to-screen offset, so tests prove screen conversion happens.
    origin: tuple[int, int] = (100, 50)
    cursor: tuple[int, int] = (0, 0)
    clicks: list[tuple[int, int]] = field(default_factory=list)
    moves: list[tuple[int, int]] = field(default_factory=list)
    #: Wheel notches, positive up and negative down, in the order they were sent.
    wheels: list[float] = field(default_factory=list)
    #: Where the pointer was for each of those, in screen pixels.
    wheel_spots: list[tuple[int, int]] = field(default_factory=list)
    keys: list[tuple[int, int]] = field(default_factory=list)
    #: Called after every left-click, e.g. to advance a frame sequence.
    on_click: Any = None
    #: The app's *other* windows, keyed by handle: a bot's page opens in one.
    windows: dict[int, FakeWindow] = field(default_factory=dict)

    def add_window(self, title: str, **kwargs: Any) -> int:
        """Add a second window of the same process; returns its handle."""
        hwnd = 5000 + len(self.windows) + 1
        self.windows[hwnd] = FakeWindow(title, **kwargs)
        return hwnd

    def look(self, hwnd: int) -> tuple[str, tuple[int, int], tuple[int, int], bool, bool] | None:
        """``(title, origin, client_size, visible, iconic)`` for a known window."""
        if hwnd == self.hwnd:
            return self.title, self.origin, self.client_size, self.visible, self.iconic
        window = self.windows.get(hwnd)
        if window is None:
            return None
        return window.title, window.origin, window.client_size, window.visible, window.iconic


def _module(name: str) -> types.ModuleType:
    module = types.ModuleType(name)
    sys.modules[name] = module
    return module


def _bind(module: types.ModuleType, **attributes: Any) -> None:
    for name, value in attributes.items():
        setattr(module, name, value)


def install() -> FakeDesktop:
    """Register fake pywin32 modules; returns the mutable desktop state."""
    desktop = FakeDesktop()

    pywintypes = _module("pywintypes")
    _bind(pywintypes, error=type("error", (Exception,), {}), HANDLE=int)

    win32con = _module("win32con")
    _bind(
        win32con,
        VK_MENU=0x12,
        VK_UP=0x26,
        VK_DOWN=0x28,
        VK_PRIOR=0x21,
        VK_NEXT=0x22,
        VK_HOME=0x24,
        VK_END=0x23,
        KEYEVENTF_KEYUP=0x0002,
        SW_SHOW=5,
        SW_RESTORE=9,
        SW_MINIMIZE=6,
        SW_SHOWNORMAL=1,
        MOUSEEVENTF_LEFTDOWN=0x0002,
        MOUSEEVENTF_LEFTUP=0x0004,
        MOUSEEVENTF_WHEEL=0x0800,
    )

    def is_window(hwnd: int) -> bool:
        return desktop.look(hwnd) is not None

    def origin_of(hwnd: int) -> tuple[int, int]:
        found = desktop.look(hwnd)
        return desktop.origin if found is None else found[1]

    def client_to_screen(hwnd: int, point: tuple[int, int]) -> tuple[int, int]:
        origin = origin_of(hwnd)
        return point[0] + origin[0], point[1] + origin[1]

    def screen_to_client(hwnd: int, point: tuple[int, int]) -> tuple[int, int]:
        origin = origin_of(hwnd)
        return point[0] - origin[0], point[1] - origin[1]

    def enum_windows(callback: Any, param: Any) -> bool:
        for hwnd in (desktop.hwnd, *desktop.windows):
            callback(hwnd, param)
        return True

    def window_text(hwnd: int) -> str:
        found = desktop.look(hwnd)
        return found[0] if found is not None else ""

    def client_rect(hwnd: int) -> tuple[int, int, int, int]:
        found = desktop.look(hwnd)
        width, height = desktop.client_size if found is None else found[2]
        return 0, 0, width, height

    def set_foreground(hwnd: int) -> int:
        desktop.foreground = hwnd
        return 1

    def show_window(hwnd: int, cmd: int) -> None:
        """Show, restore or minimize a window: the state the shell would end in.

        A no-op here would let a test drive a reveal that never happens; the fake
        moves the window the way Windows would, so "revealed" and "still hidden"
        are answers the test earned.
        """
        window: Any = desktop if hwnd == desktop.hwnd else desktop.windows.get(hwnd)
        if window is None:
            return
        if cmd in (win32con.SW_SHOW, win32con.SW_SHOWNORMAL, win32con.SW_RESTORE):
            window.visible = True
            window.iconic = False
        elif cmd == win32con.SW_MINIMIZE:
            window.iconic = True

    def looked(hwnd: int, which: int) -> bool:
        """One of the boolean facts about a window, or ``False`` if it is gone."""
        seen = desktop.look(hwnd)
        return bool(seen and seen[which])

    win32gui = _module("win32gui")
    _bind(
        win32gui,
        IsWindow=is_window,
        IsWindowVisible=lambda hwnd: looked(hwnd, 3),
        IsIconic=lambda hwnd: looked(hwnd, 4),
        GetForegroundWindow=lambda: desktop.foreground,
        SetForegroundWindow=set_foreground,
        ShowWindow=show_window,
        GetWindowText=window_text,
        GetClientRect=client_rect,
        ClientToScreen=client_to_screen,
        ScreenToClient=screen_to_client,
        EnumWindows=enum_windows,
    )

    win32process = _module("win32process")
    _bind(win32process, GetWindowThreadProcessId=lambda hwnd: (1, desktop.pid))

    win32api = _module("win32api")

    def set_cursor(point: tuple[int, int]) -> None:
        desktop.cursor = (int(point[0]), int(point[1]))
        desktop.moves.append(desktop.cursor)

    def keybd_event(vk: int, scan: int, flags: int, extra: int) -> None:
        desktop.keys.append((vk, flags))

    def mouse_event(event: int, dx: int, dy: int, data: int, extra: int) -> None:
        if event == win32con.MOUSEEVENTF_WHEEL:
            desktop.wheels.append(data / 120)  # deltas may be a fraction
            desktop.wheel_spots.append(desktop.cursor)
            return
        if event == win32con.MOUSEEVENTF_LEFTUP:
            desktop.clicks.append(desktop.cursor)
            if callable(desktop.on_click):
                desktop.on_click(len(desktop.clicks))

    _bind(
        win32api,
        GetCursorPos=lambda: desktop.cursor,
        SetCursorPos=set_cursor,
        keybd_event=keybd_event,
        mouse_event=mouse_event,
    )

    return desktop


FAKE_MODULES = (
    "pywintypes",
    "win32api",
    "win32con",
    "win32gui",
    "win32process",
)

#: Modules that capture the fakes at import time; dropped after a faked test.
DEPENDENT_MODULES = (
    "tg_launcher.desktop.capture",
    "tg_launcher.desktop.debug",
    "tg_launcher.unlock.lockscreen",
    "tg_launcher.desktop.mouse",
    "tg_launcher.telegram.recipe",
    "tg_launcher.telegram.unlock",
    "tg_launcher.desktop.windows",
    "tg_launcher.launch.workflow",
)


def uninstall() -> None:
    for name in (*DEPENDENT_MODULES, *FAKE_MODULES):
        sys.modules.pop(name, None)
