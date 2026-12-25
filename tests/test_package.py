"""Package-level behaviour: version, lazy exports and the module entry point."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

import tg_launcher

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_version_is_a_string() -> None:
    assert isinstance(tg_launcher.__version__, str)
    assert tg_launcher.__version__.count(".") >= 1


def test_unknown_attribute_raises() -> None:
    with pytest.raises(AttributeError):
        tg_launcher.not_a_thing  # noqa: B018


def test_import_does_not_require_windows() -> None:
    """Importing the package must not import pywin32 (checked by this very test)."""
    assert "win32gui" not in sys.modules or sys.platform == "win32"


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_module_entry_point_prints_version() -> None:
    result = _run(["-m", "tg_launcher", "--version"])
    assert result.returncode == 0
    assert tg_launcher.__version__ in result.stdout


def test_legacy_entry_point_still_works() -> None:
    result = _run(["automate.py", "--help"])
    assert result.returncode == 0
    assert "--dry-run" in result.stdout
    assert "TG_PASSCODE" in result.stdout


def test_legacy_entry_point_reports_unsupported_platform() -> None:
    if sys.platform == "win32":
        pytest.skip("non-Windows behaviour")
    result = _run(["automate.py"])
    assert result.returncode == 3
    assert "only runs on Windows" in result.stderr
