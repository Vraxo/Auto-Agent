"""Environment diagnostics (``tg-launcher --doctor``).

Answers the questions that come up first when a run misbehaves: is this
Windows, are the dependencies importable, do the templates exist, where is
Telegram, and is the window reachable?
"""

from __future__ import annotations

import importlib
import logging
import platform
import sys
from dataclasses import dataclass
from typing import Any, Literal

from tg_launcher.core.config import get_settings

log = logging.getLogger(__name__)

Status = Literal["ok", "warn", "error"]

_DEPENDENCIES = {
    "numpy": "numpy (required)",
    "cv2": "opencv-python",
    "PIL": "Pillow",
    "mss": "mss (optional, faster capture)",
    "win32gui": "pywin32 (Windows only)",
    "uiautomation": "uiautomation (Windows only)",
}


@dataclass(frozen=True)
class Check:
    """One diagnostic line."""

    name: str
    status: Status
    detail: str

    def render(self) -> str:
        marker = {"ok": "[ ok ]", "warn": "[warn]", "error": "[FAIL]"}[self.status]
        return f"{marker} {self.name}: {self.detail}"


def _module_version(module_name: str) -> str | None:
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:
        log.debug("import %s failed: %s", module_name, exc)
        return None
    for attribute in ("__version__", "VERSION", "version"):
        value = getattr(module, attribute, None)
        if isinstance(value, str):
            return value
    return "installed"


def check_platform() -> Check:
    if sys.platform == "win32":
        return Check("platform", "ok", f"Windows ({platform.platform()})")
    return Check(
        "platform",
        "error",
        f"{platform.system()} — this tool drives Windows UI Automation and needs Windows",
    )


def check_python() -> Check:
    version = ".".join(str(part) for part in sys.version_info[:3])
    return Check("python", "ok", version)


def check_dependencies() -> list[Check]:
    checks: list[Check] = []
    for module_name, description in _DEPENDENCIES.items():
        version = _module_version(module_name)
        if version is not None:
            checks.append(Check(module_name, "ok", f"{description} → {version}"))
            continue
        # Off Windows every dependency is informational; on Windows a missing
        # required package is fatal.
        required = "optional" not in description
        status: Status = "error" if required and sys.platform == "win32" else "warn"
        checks.append(Check(module_name, status, f"{description} not importable"))
    return checks


def check_recipes() -> Check:
    from tg_launcher.app.recipes import RECIPES

    return Check("recipes", "ok", ", ".join(recipe.name for recipe in RECIPES))


def check_templates() -> list[Check]:
    from tg_launcher.telegram.steps import REQUIRED_TEMPLATES, missing_templates

    missing = missing_templates()
    if missing:
        return [Check("templates", "error", f"missing: {', '.join(missing)}")]
    return [Check("templates", "ok", f"{len(REQUIRED_TEMPLATES)} template(s) found")]


def check_telegram() -> list[Check]:
    from tg_launcher.desktop.locator import find_launcher
    from tg_launcher.telegram.recipe import TELEGRAM

    checks: list[Check] = []
    launcher = find_launcher(TELEGRAM.launcher_name, TELEGRAM.install_candidates)
    if launcher:
        checks.append(Check("telegram launcher", "ok", launcher))
    else:
        checks.append(
            Check(
                "telegram launcher",
                "warn",
                "no Start Menu shortcut or known install path found",
            )
        )

    if sys.platform != "win32":
        return checks

    from tg_launcher.desktop.process import get_pids
    from tg_launcher.desktop.windows import (
        find_window_for_pids,
        foreground_title,
        is_usable,
        window_status,
    )

    pids = get_pids(TELEGRAM.executable, use_cache=False)
    if not pids:
        checks.append(Check("telegram process", "warn", "not running"))
        return checks
    checks.append(Check("telegram process", "ok", f"pids {sorted(pids)}"))

    hwnd = find_window_for_pids(pids, TELEGRAM.title_match, include_hidden=True)
    if hwnd:
        checks.append(
            Check("telegram window", "ok" if is_usable(hwnd) else "warn", window_status(hwnd))
        )
        try:
            checks.append(check_window_state(hwnd))
        except Exception as exc:  # pragma: no cover - diagnostics only
            checks.append(Check("window state", "warn", f"could not inspect: {exc}"))
    else:
        checks.append(Check("telegram window", "warn", "no matching window"))
    checks.append(Check("foreground window", "ok", foreground_title() or "(none)"))
    return checks


def check_window_state(hwnd: int) -> Check:
    """Which screen the detectors see in ``hwnd`` right now.

    The unlock step is the one place that cannot fall back to anything: if it
    reports "neither the passcode screen nor the main UI", this check says what
    the window actually looked like.
    """
    from tg_launcher.core.detectors import lock_screen_in_array
    from tg_launcher.desktop.capture import grab_client_rgb
    from tg_launcher.telegram.steps import is_main_ui_visible

    frame = grab_client_rgb(hwnd)
    if frame is None:
        return Check("window state", "warn", "could not capture the window (minimised?)")

    height, width = frame.shape[:2]
    if lock_screen_in_array(frame):
        return Check("window state", "ok", f"passcode screen recognized ({width}x{height})")
    if is_main_ui_visible(frame):
        return Check("window state", "ok", f"main UI recognized ({width}x{height})")

    brightness = float(frame.mean())
    if brightness < 5:
        hint = "blank frame — the window is probably minimised, hidden or occluded"
    else:
        hint = "--debug saves the frame; then check the templates or the theme"
    detail = f"unrecognized window ({width}x{height}, mean brightness {brightness:.0f}) — {hint}"
    if get_settings().debug:
        from tg_launcher.core.runner import Context
        from tg_launcher.desktop.debug import save_frame

        save_frame(Context(hwnd=hwnd), "doctor-unrecognized")
    return Check("window state", "warn", detail)


def _chat_detail(settings: Any) -> str:
    """What the run will do after the account picker."""
    if not settings.chat:
        return "none (the recipe stops at the account picker)"
    what = (
        "its row itself" if settings.chat_click == "row" else f'its "{settings.chat_button}" button'
    )
    return f"{settings.chat!r} → click {what} within {settings.chat_timeout:g}s"


def check_settings() -> list[Check]:
    settings = get_settings()
    checks = [
        Check(
            "settings",
            "ok",
            (
                f"launch={settings.launch_timeout:g}s step={settings.step_timeout:g}s "
                f"unlock={settings.unlock_timeout:g}s click={settings.click_duration:g}s "
                f"threshold={settings.match_threshold:g}"
            ),
        ),
        Check("chat", "ok", _chat_detail(settings)),
        Check(
            "debug artifacts",
            "ok",
            f"{'on' if settings.debug else 'off'} → {settings.debug_dir}",
        ),
    ]
    if settings.using_default_passcode:
        checks.append(
            Check(
                "passcode",
                "warn",
                "using the built-in default — set TG_PASSCODE to your Telegram passcode",
            )
        )
    else:
        checks.append(Check("passcode", "ok", "configured through the environment"))
    return checks


def check_dpi() -> Check:
    from tg_launcher.desktop.dpi import is_dpi_aware, set_dpi_awareness

    if sys.platform != "win32":
        return Check("dpi awareness", "warn", "only relevant on Windows")
    set_dpi_awareness()
    aware = is_dpi_aware()
    if aware:
        return Check("dpi awareness", "ok", "process is DPI aware")
    return Check("dpi awareness", "warn", "could not enable DPI awareness")


def run_checks() -> list[Check]:
    """Run every diagnostic; returns one entry per check."""
    checks = [check_platform(), check_python()]
    checks.extend(check_dependencies())
    checks.append(check_recipes())
    checks.extend(check_templates())
    checks.extend(check_settings())
    checks.append(check_dpi())

    if sys.platform == "win32":
        try:
            checks.extend(check_telegram())
        except Exception as exc:  # pragma: no cover - defensive
            checks.append(Check("telegram", "error", str(exc)))
    return checks


def exit_code(checks: list[Check]) -> int:
    """0 when healthy, 1 when something needs attention."""
    return 1 if any(check.status == "error" for check in checks) else 0
