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
    wheels: list[int] = field(default_factory=list)
    keys: list[tuple[int, int]] = field(default_factory=list)
    #: Called after every left-click, e.g. to advance a frame sequence.
    on_click: Any = None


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
        KEYEVENTF_KEYUP=0x0002,
        SW_SHOW=5,
        SW_RESTORE=9,
        SW_MINIMIZE=6,
        MOUSEEVENTF_LEFTDOWN=0x0002,
        MOUSEEVENTF_LEFTUP=0x0004,
        MOUSEEVENTF_WHEEL=0x0800,
    )

    def is_window(hwnd: int) -> bool:
        return hwnd == desktop.hwnd

    def client_to_screen(hwnd: int, point: tuple[int, int]) -> tuple[int, int]:
        return point[0] + desktop.origin[0], point[1] + desktop.origin[1]

    def screen_to_client(hwnd: int, point: tuple[int, int]) -> tuple[int, int]:
        return point[0] - desktop.origin[0], point[1] - desktop.origin[1]

    def enum_windows(callback: Any, param: Any) -> bool:
        callback(desktop.hwnd, param)
        return True

    def set_foreground(hwnd: int) -> int:
        desktop.foreground = hwnd
        return 1

    win32gui = _module("win32gui")
    _bind(
        win32gui,
        IsWindow=is_window,
        IsWindowVisible=lambda hwnd: desktop.visible and is_window(hwnd),
        IsIconic=lambda hwnd: desktop.iconic and is_window(hwnd),
        GetForegroundWindow=lambda: desktop.foreground,
        SetForegroundWindow=set_foreground,
        ShowWindow=lambda hwnd, cmd: None,
        GetWindowText=lambda hwnd: desktop.title if is_window(hwnd) else "",
        GetClientRect=lambda hwnd: (0, 0, *desktop.client_size),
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
            desktop.wheels.append(int(data) // 120)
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
