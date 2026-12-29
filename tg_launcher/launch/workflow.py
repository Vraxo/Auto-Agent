"""Top-level workflow layer: bring an app to the foreground, then act on it."""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from tg_launcher import __version__
from tg_launcher.core import logfmt
from tg_launcher.core.config import get_settings
from tg_launcher.core.runner import Context, RunReport, Step, StepResult, run_steps
from tg_launcher.desktop.dpi import set_dpi_awareness
from tg_launcher.desktop.locator import find_launcher
from tg_launcher.desktop.process import get_pids, is_running
from tg_launcher.desktop.steps import ClickTarget
from tg_launcher.desktop.windows import (
    find_window_for_pids,
    focus_window,
    get_client_size,
    is_usable,
    reveal_window,
    wait_for_window,
    window_status,
)
from tg_launcher.launch.actions import click_step, to_step

log = logging.getLogger(__name__)

TitleMatch = Callable[[str], bool]


@dataclass(frozen=True)
class AppSpec:
    """Everything the generic bootstrap needs to know about an application."""

    executable: str
    launcher_name: str
    install_candidates: tuple[str, ...] = ()
    title_match: TitleMatch | None = None


@dataclass
class Workflow:
    """An app plus the steps to run once its window is ready."""

    app: AppSpec
    steps: list[Step] = field(default_factory=list)
    launch_timeout: float | None = None

    def execute(self, dry_run: bool = False) -> RunReport:
        """Bring the app up and run every step; returns a detailed report."""
        settings = get_settings()
        timeout = settings.launch_timeout if self.launch_timeout is None else self.launch_timeout
        log.info(
            "%s",
            logfmt.header_line(
                __version__,
                self.app.launcher_name.lower(),
                len(self.steps),
                dry_run=dry_run,
            ),
        )
        ctx = ensure_app_ready(self.app, timeout=timeout, dry_run=dry_run)
        if ctx is None:
            return RunReport()
        return run_steps(ctx, self.steps)

    def run(self, dry_run: bool = False) -> bool:
        """Run the workflow and report whether it completed."""
        return self.execute(dry_run=dry_run).ok


def _locate_window(spec: AppSpec) -> tuple[int | None, bool]:
    """Find the app's window. Returns ``(hwnd, was_hidden)``.

    ``was_hidden`` is True when the window exists but is not visible, e.g. the
    app was minimized to the system tray.
    """
    pids = get_pids(spec.executable)
    hwnd = find_window_for_pids(pids, spec.title_match)
    if hwnd:
        return hwnd, False
    hidden = find_window_for_pids(pids, spec.title_match, include_hidden=True)
    return hidden, hidden is not None


def _start_launcher(spec: AppSpec) -> bool:
    launcher = find_launcher(spec.launcher_name, spec.install_candidates)
    if not launcher:
        log.error("could not find a launcher for %s", spec.launcher_name)
        return False

    startfile = getattr(os, "startfile", None)  # Windows only
    if startfile is None:
        log.error("launching %s is only supported on Windows", spec.launcher_name)
        return False
    try:
        startfile(launcher)
    except OSError as exc:
        log.error("could not start %s via %s: %s", spec.launcher_name, launcher, exc)
        return False
    log.debug("launched %s via: %s", spec.launcher_name, launcher)
    return True


def _reawaken(spec: AppSpec, timeout: float) -> int | None:
    """Ask a running app to show its window, and wait for one that is usable.

    Re-running the launcher is the only lever a second process has over a window
    it cannot see: single-instance apps (Telegram, Slack, …) treat it as "the user
    wants me" and surface the existing window. The window that comes back is then
    waited for on the *usable* test, not merely for existing.
    """
    log.debug("asking %s to bring its window back", spec.launcher_name)
    if not _start_launcher(spec):
        return None

    def ready() -> int | None:
        candidate, _hidden = _locate_window(spec)
        if candidate is None:
            return None
        if is_usable(candidate):
            return candidate
        return candidate if reveal_window(candidate, timeout=0.0) else None

    return wait_for_window(ready, timeout=timeout)


def ensure_app_ready(
    spec: AppSpec, timeout: float | None = None, dry_run: bool = False
) -> Context | None:
    """Focus the app's window, launching or revealing it if necessary.

    Returns a :class:`Context` (with ``launched`` set when this call started
    the app) or ``None`` when the window could not be made usable.
    """
    set_dpi_awareness()
    timeout = get_settings().launch_timeout if timeout is None else timeout
    launched = False

    if is_running(spec.executable):
        hwnd, was_hidden = _locate_window(spec)
        if not hwnd:
            # No window at all: ask the app to surface one by re-running its
            # launcher. Single-instance apps (Telegram, Slack, ...) respond by
            # showing the existing window instead of starting a second copy.
            if not _start_launcher(spec):
                log.error(
                    "%s is running, but no matching window was found.",
                    spec.launcher_name,
                )
                return None
            hwnd = wait_for_window(lambda: _locate_window(spec)[0], timeout=timeout)
            if not hwnd:
                log.error(
                    "%s is running, but no matching window appeared within %.0fs.",
                    spec.launcher_name,
                    timeout,
                )
                return None
        elif was_hidden:
            if reveal_window(hwnd):
                log.debug("revealed %s window from hidden/minimized state", spec.launcher_name)
            else:
                # A hidden or minimized window usually comes back on its own. A
                # *cloaked* one does not: the shell cloaks a window that lives on
                # another virtual desktop, and nothing this process does reaches
                # it. Re-activating the app is what does — a single-instance app
                # answers by bringing its window to the desktop in front of the
                # user, which is the difference between a run that works and one
                # that asks them to fix it by hand.
                log.debug(
                    "%s window is not usable yet (%s)",
                    spec.launcher_name,
                    window_status(hwnd, foreground=False),
                )
                recovered = _reawaken(spec, timeout)
                if recovered is None:
                    log.error(
                        "%s is running, but its window stayed out of reach (%s); "
                        "switch to the desktop it is on, or restore it from the tray, "
                        "then run again",
                        spec.launcher_name,
                        window_status(hwnd, foreground=False),
                    )
                    return None
                hwnd = recovered
                log.debug("%s window came back after re-activating the app", spec.launcher_name)
    else:
        if not _start_launcher(spec):
            return None
        launched = True
        hwnd = wait_for_window(lambda: _locate_window(spec)[0], timeout=timeout)
        if not hwnd:
            log.error(
                "timed out after %.0fs waiting for the %s window to appear",
                timeout,
                spec.launcher_name,
            )
            return None

    if not focus_window(hwnd):
        # Not merely behind another window: unusable. A window the shell cloaked
        # cannot be focused by anyone, and asking the app to surface itself is the
        # one lever left — the same second chance a hidden window gets.
        if is_usable(hwnd):
            log.error(
                "found %s, but could not bring it to the foreground (%s)",
                spec.launcher_name,
                window_status(hwnd),
            )
            return None
        recovered = _reawaken(spec, timeout)
        if recovered is None or not focus_window(recovered):
            log.error(
                "found %s, but its window is out of reach (%s); switch to the desktop "
                "it is on, or restore it from the tray, then run again",
                spec.launcher_name,
                window_status(hwnd, foreground=False),
            )
            return None
        hwnd = recovered
    if not is_usable(hwnd):
        log.error("%s window is not usable (%s)", spec.launcher_name, window_status(hwnd))
        return None

    width, height = get_client_size(hwnd)
    note = "launched" if launched else "focused"
    log.info("%s", f"{spec.launcher_name} is open")
    log.debug("%s", logfmt.window_line(spec.launcher_name, (width, height), note))
    time.sleep(0.1)

    return Context(hwnd=hwnd, launched=launched, dry_run=dry_run)


# Kept for compatibility: the app-agnostic constructors live in `actions`.
def click(target: ClickTarget, required: bool = True, retries: int = 0) -> Step:
    """A step that waits for a declarative :class:`ClickTarget`, then acts on it."""
    return click_step(target, required=required, retries=retries)


def unlock(
    name: str,
    fn: Callable[[Context], StepResult],
    required: bool = True,
) -> Step:
    """A step wrapping an arbitrary callable, e.g. a lock-screen unlock."""
    return to_step(name, fn, required=required)
