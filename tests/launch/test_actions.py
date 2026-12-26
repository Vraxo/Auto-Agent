"""Composable step constructors from :mod:`tg_launcher.launch.actions`."""

from __future__ import annotations

import pytest

from tg_launcher.core.runner import Context, Step, StepResult, run_steps
from tg_launcher.core.vision import Detection
from tg_launcher.desktop.steps import detect as detect_probe
from tg_launcher.desktop.steps import wait_target, whole_frame
from tg_launcher.launch import actions


def step(name: str, ok: bool = True, log: list[str] | None = None) -> Step:
    def fn(ctx: Context) -> StepResult:
        if log is not None:
            log.append(name)
        return StepResult(ok, "" if ok else f"{name} failed")

    return Step(name, fn)


def test_to_step_wraps_a_callable() -> None:
    wrapped = actions.to_step("custom", lambda ctx: StepResult(True, "done"), retries=2)
    assert wrapped.name == "custom"
    assert wrapped.retries == 2
    assert wrapped.fn(Context(hwnd=1)).detail == "done"


def test_click_step_uses_the_target_name() -> None:
    target = wait_target("panel", detect_probe(whole_frame(), lambda roi: Detection(1, 2)))
    built = actions.click_step(target, retries=1)
    assert built.name == "panel"
    assert built.retries == 1


def test_sequence_runs_inner_steps_in_order() -> None:
    log: list[str] = []
    step_ = actions.sequence("group", step("a", log=log), step("b", log=log))
    result = step_.fn(Context(hwnd=1))
    assert result.ok is True
    assert log == ["a", "b"]
    assert result.detail.startswith("Done: 2 steps")
    assert result.sentence == "Completed group"


def test_sequence_stops_at_the_first_failure() -> None:
    log: list[str] = []
    step_ = actions.sequence(
        "group", step("a", log=log), step("b", ok=False, log=log), step("c", log=log)
    )
    result = step_.fn(Context(hwnd=1))
    assert result.ok is False
    assert log == ["a", "b"]
    assert "b" in result.detail


def test_optional_and_required_toggle_requirement() -> None:
    original = step("x")
    assert actions.optional(original).required is False
    assert actions.required(actions.optional(original)).required is True
    # The original is untouched: steps are immutable.
    assert original.required is True


def test_with_retries() -> None:
    stepped = actions.with_retries(step("x"), retries=3, delay=0.0)
    assert (stepped.retries, stepped.retry_delay) == (3, 0.0)
    assert actions.with_retries(step("x"), retries=-5).retries == 0


def test_when_skips_and_runs() -> None:
    log: list[str] = []
    guarded = actions.when(step("x", log=log), lambda ctx: ctx.launched)

    context = Context(hwnd=1, launched=False)
    result = guarded.fn(context)
    assert result.ok is True
    assert result.detail == "condition not met"
    assert result.sentence == "Skipped x (condition not met)"
    assert log == []

    assert guarded.fn(Context(hwnd=1, launched=True)).ok is True
    assert log == ["x"]


def test_guard_passes_and_fails() -> None:
    precondition = actions.guard("focus", lambda ctx: ctx.hwnd == 1, "no window")
    assert precondition.fn(Context(hwnd=1)).ok is True

    failed = precondition.fn(Context(hwnd=2))
    assert failed.ok is False
    assert failed.detail == "no window"


def test_press_keys_types(monkeypatch) -> None:
    typed: list[tuple[str, float]] = []
    monkeypatch.setattr(
        actions, "type_text", lambda ctx, text, interval=0.01: typed.append((text, interval))
    )

    step_ = actions.press_keys("{Esc}", name="close")
    assert step_.name == "close"
    result = step_.fn(Context(hwnd=1))
    assert result.ok is True
    assert typed == [("{Esc}", 0.01)]


def test_press_keys_respects_dry_run(monkeypatch) -> None:
    typed: list[str] = []
    monkeypatch.setattr(actions, "type_text", lambda ctx, text, interval=0.01: typed.append(text))

    result = actions.press_keys("{Esc}").fn(Context(hwnd=1, dry_run=True))
    assert result.ok is True
    assert "dry-run" in result.detail
    assert typed == []


def test_wait_seconds(monkeypatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr(actions.time, "sleep", slept.append)

    step_ = actions.wait_seconds(0.5)
    assert step_.name == "wait 0.5s"
    assert step_.fn(Context(hwnd=1)).ok is True
    assert slept == [0.5]


def test_wait_seconds_is_skipped_in_dry_run(monkeypatch) -> None:
    slept: list[float] = []
    monkeypatch.setattr(actions.time, "sleep", slept.append)

    result = actions.wait_seconds(0.5).fn(Context(hwnd=1, dry_run=True))
    assert result.ok is True
    assert "dry-run" in result.detail
    assert slept == []


def test_composed_recipe_shares_one_context() -> None:
    """A sequence, a conditional and a retry compose into an ordinary step list."""
    seen: list[str] = []

    def record(name: str, ok: bool = True):
        def fn(ctx: Context) -> StepResult:
            seen.append(f"{name}:{ctx.results.get('phase', 0)}")
            ctx.results["phase"] = ctx.results.get("phase", 0) + 1
            return StepResult(ok, "")

        return Step(name, fn)

    steps = [
        actions.sequence("open", record("a"), record("b")),
        actions.when(record("c"), lambda ctx: ctx.results["phase"] >= 2),
        actions.with_retries(record("d"), retries=1),
    ]
    report = run_steps(Context(hwnd=1), steps, log_steps=False)
    assert report.ok is True
    assert seen == ["a:0", "b:1", "c:2", "d:3"]


def test_sequence_inside_a_workflow_reports_nested_timing(caplog) -> None:
    report = run_steps(
        Context(hwnd=1),
        [actions.sequence("group", step("a"), step("b"))],
        log_steps=False,
    )
    assert report.outcomes[0].name == "group"
    assert report.outcomes[0].elapsed_ms >= 0
    assert len(report.outcomes) == 1


@pytest.mark.parametrize("keys", ["{Enter}", "^a", "hello"])
def test_press_keys_accepts_uiautomation_syntax(keys: str, monkeypatch) -> None:
    typed: list[str] = []
    monkeypatch.setattr(actions, "type_text", lambda ctx, text, interval=0.01: typed.append(text))
    assert actions.press_keys(keys).fn(Context(hwnd=1)).ok is True
    assert typed == [keys]


def test_wait_step_alias_matches_click_step() -> None:
    target = wait_target("p", detect_probe(whole_frame(), lambda roi: (1, 1)))
    assert actions.wait_step(target).name == actions.click_step(target).name == "p"


def test_unlock_step_is_exported_for_recipe_authors() -> None:
    assert callable(actions.unlock_step)
