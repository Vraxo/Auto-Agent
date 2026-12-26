from __future__ import annotations

import subprocess

import pytest

from tg_launcher.desktop import process


def fake_tasklist(output: str, calls: list[list[str]] | None = None):
    def _check_output(cmd, **kwargs):
        if calls is not None:
            calls.append(list(cmd))
        return output

    return _check_output


def test_parses_pids(monkeypatch: pytest.MonkeyPatch) -> None:
    output = (
        '"Telegram.exe","1234","Console","1","150,000 K"\n'
        '"Telegram.exe","5678","Console","1","150,000 K"\n'
    )
    monkeypatch.setattr(subprocess, "check_output", fake_tasklist(output))
    assert process.get_pids("Telegram.exe", use_cache=False) == {1234, 5678}
    assert process.is_running("Telegram.exe") is True


def test_localized_no_tasks_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "check_output",
        fake_tasklist("INFO: No tasks are running which match the specified criteria.\n"),
    )
    assert process.get_pids("Telegram.exe", use_cache=False) == set()
    assert process.is_running("Telegram.exe") is False


def test_ignores_other_images_and_bad_pids(monkeypatch: pytest.MonkeyPatch) -> None:
    output = '"Other.exe","111","Console"\n"Telegram.exe","not-a-pid","Console"\n'
    monkeypatch.setattr(subprocess, "check_output", fake_tasklist(output))
    assert process.get_pids("Telegram.exe", use_cache=False) == set()


def test_missing_tasklist_is_not_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(cmd, **kwargs):
        raise FileNotFoundError("tasklist")

    monkeypatch.setattr(subprocess, "check_output", boom)
    assert process.get_pids("Telegram.exe", use_cache=False) == set()


def test_results_are_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(
        subprocess, "check_output", fake_tasklist('"Telegram.exe","42","Console"\n', calls)
    )
    assert process.get_pids("Telegram.exe") == {42}
    assert process.get_pids("Telegram.exe") == {42}
    assert len(calls) == 1

    process.clear_cache("Telegram.exe")
    assert process.get_pids("Telegram.exe") == {42}
    assert len(calls) == 2


def test_cached_sets_are_copies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "check_output", fake_tasklist('"Telegram.exe","42"\n'))
    pids = process.get_pids("Telegram.exe")
    pids.add(999)
    assert process.get_pids("Telegram.exe") == {42}


def test_cache_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(subprocess, "check_output", fake_tasklist('"Telegram.exe","42"\n', calls))
    clock = iter([0.0, 0.1, 10.0])
    monkeypatch.setattr(process.time, "monotonic", lambda: next(clock))

    process.get_pids("Telegram.exe")
    process.get_pids("Telegram.exe")  # cached
    process.get_pids("Telegram.exe")  # expired
    assert len(calls) == 2


def test_command_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[str]] = []
    monkeypatch.setattr(subprocess, "check_output", fake_tasklist("", calls))
    process.get_pids("Telegram.exe", use_cache=False)
    assert calls[0][:2] == ["tasklist", "/FI"]
    assert calls[0][2] == "IMAGENAME eq Telegram.exe"
