"""Top-level workflow layer: launch an app, then run a short list of actions."""

import os
import sys
import time
from dataclasses import dataclass, field
from typing import Callable

import win32gui

from .locator import find_launcher
from .process import get_pids, is_running
from .runner import Context, Step, StepResult, run_steps
from .steps import ClickTarget, build_click_step
from .windows import (
    find_window_for_pids,
    focus_window,
    is_usable,
    reveal_window,
    wait_for_window,
    window_status,
)

TitleMatch = Callable[[str], bool]


@dataclass(frozen=True)
class AppSpec:
    """Everything generic bootstrap needs to know about an application."""

    executable: str
    launcher_name: str
    install_candidates: tuple[str, ...] = ()
    title_match: TitleMatch | None = None


@dataclass
class Workflow:
    app: AppSpec
    steps: list[Step] = field(default_factory=list)
    launch_timeout: float = 12.0

    def run(self) -> bool:
        ctx = ensure_app_ready(self.app, timeout=self.launch_timeout)
        if ctx is None:
            return False
        return run_steps(ctx, self.steps)


def _locate_window(spec: AppSpec) -> tuple[int | None, bool]:
    """Find the app's window. Returns (hwnd, was_hidden).

    was_hidden is True when the window exists but is not visible, e.g. the
    app was minimized to the system tray.
    """
    pids = get_pids(spec.executable)
    hwnd = find_window_for_pids(pids, spec.title_match)
    if hwnd:
        return hwnd, False
    hidden = find_window_for_pids(pids, spec.title_match, include_hidden=True)
    return hidden, hidden is not None


def ensure_app_ready(spec: AppSpec, timeout: float = 12.0) -> Context | None:
    """Focus the app's window, launching or revealing it if necessary."""
    launched = False

    if is_running(spec.executable):
        hwnd, was_hidden = _locate_window(spec)
        if not hwnd:
            # No window at all: ask the app to surface one by re-running its
            # launcher. Single-instance apps (Telegram, Slack, ...) respond by
            # showing the existing window instead of starting a second copy.
            launcher = find_launcher(spec.launcher_name, spec.install_candidates)
            if not launcher:
                print(f"{spec.launcher_name} is running, but no matching window was found.")
                return None
            os.startfile(launcher)
            hwnd = wait_for_window(lambda: _locate_window(spec)[0], timeout=timeout)
            if not hwnd:
                print(f"{spec.launcher_name} is running, but no matching window was found.")
                return None
        elif was_hidden:
            if reveal_window(hwnd):
                print(f"Revealed {spec.launcher_name} window from hidden/minimized state.")
            else:
                print(
                    f"Could not reveal {spec.launcher_name} window "
                    f"({window_status(hwnd)}); try restoring it manually."
                )
                return None
    else:
        launcher = find_launcher(spec.launcher_name, spec.install_candidates)
        if not launcher:
            print(f"Could not find a launcher for {spec.launcher_name}.")
            sys.exit(1)
        os.startfile(launcher)
        print(f"Launched {spec.launcher_name} via: {launcher}")
        launched = True

        hwnd = wait_for_window(lambda: _locate_window(spec)[0], timeout=timeout)
        if not hwnd:
            print(f"Timed out waiting for the {spec.launcher_name} window to appear.")
            return None

    if not focus_window(hwnd):
        print(
            f"Found {spec.launcher_name}, but could not bring it to the foreground "
            f"({window_status(hwnd)})."
        )
        return None
    if not is_usable(hwnd):
        print(
            f"{spec.launcher_name} window is not usable ({window_status(hwnd)})."
        )
        return None

    _, _, cw, ch = win32gui.GetClientRect(hwnd)
    print(f"{spec.launcher_name} window focused (client {cw}x{ch}).")
    time.sleep(0.1)

    return Context(hwnd=hwnd, launched=launched)


def click(target: ClickTarget, required: bool = True) -> Step:
    """A step that waits for a declarative ClickTarget, then clicks it."""
    return Step(target.name, build_click_step(target), required=required)


def unlock(
    name: str, fn: Callable[[Context], StepResult], required: bool = True
) -> Step:
    """A step wrapping an arbitrary callable, e.g. a lock-screen unlock."""
    return Step(name, fn, required=required)