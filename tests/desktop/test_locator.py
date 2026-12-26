from __future__ import annotations

from pathlib import Path

import pytest

from tg_launcher.core import config
from tg_launcher.desktop.locator import (
    find_executable,
    find_launcher,
    find_shortcuts,
    start_menu_roots,
)


@pytest.fixture
def menus(tmp_path: Path) -> tuple[Path, Path]:
    user = tmp_path / "user" / "Programs"
    machine = tmp_path / "machine" / "Programs"
    user.mkdir(parents=True)
    machine.mkdir(parents=True)
    config.configure(start_menu_programs=user, all_users_start_menu_programs=machine)
    return user, machine


def touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    return path


def test_roots_include_both_start_menus(menus: tuple[Path, Path]) -> None:
    user, machine = menus
    assert start_menu_roots() == (user, machine)


def test_roots_skip_duplicates(tmp_path: Path) -> None:
    same = tmp_path / "Programs"
    config.configure(start_menu_programs=same, all_users_start_menu_programs=same)
    assert start_menu_roots() == (same,)


def test_exact_shortcut_wins(menus: tuple[Path, Path]) -> None:
    user, _ = menus
    touch(user / "Uninstall Telegram.lnk")
    touch(user / "Telegram.lnk")
    assert find_launcher("Telegram") == str(user / "Telegram.lnk")


def test_nested_shortcut_is_found(menus: tuple[Path, Path]) -> None:
    machine = menus[1]
    path = touch(machine / "Telegram Desktop" / "Telegram.lnk")
    assert find_launcher("Telegram") == str(path)


def test_machine_wide_shortcut_is_found_when_user_menu_is_empty(menus: tuple[Path, Path]) -> None:
    machine = menus[1]
    path = touch(machine / "Telegram.lnk")
    assert find_launcher("Telegram") == str(path)


def test_no_shortcut_falls_back_to_install_candidates(
    menus: tuple[Path, Path], tmp_path: Path
) -> None:
    executable = touch(tmp_path / "install" / "Telegram.exe")
    assert find_launcher("Telegram", [str(executable)]) == str(executable)
    assert find_launcher("Telegram", [str(tmp_path / "nope.exe"), str(executable)]) == str(
        executable
    )


def test_nothing_found(menus: tuple[Path, Path]) -> None:
    assert find_launcher("Telegram") is None


def test_executable_candidates_expand_environment(
    menus: tuple[Path, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = touch(tmp_path / "env" / "App.exe")
    monkeypatch.setenv("TG_TEST_DIR", str(tmp_path / "env"))
    assert find_executable(["$TG_TEST_DIR/App.exe"]) == str(executable)
    assert find_executable([""]) is None


def test_shortcut_search_is_case_insensitive(menus: tuple[Path, Path]) -> None:
    user, _ = menus
    path = touch(user / "telegram desktop" / "TELEGRAM.LNK")
    assert find_launcher("Telegram") == str(path)


def test_missing_start_menu_directory_is_harmless(tmp_path: Path) -> None:
    config.configure(
        start_menu_programs=tmp_path / "does-not-exist",
        all_users_start_menu_programs=tmp_path / "also-missing",
    )
    assert find_shortcuts("Telegram") == []
