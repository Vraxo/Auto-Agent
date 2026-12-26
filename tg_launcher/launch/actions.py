"""Composable actions: reusable pieces for building a recipe.

A recipe is just a list of :class:`~tg_launcher.core.runner.Step` objects. This
module holds the step constructors that are app-agnostic, so a new recipe is
written by combining them instead of writing new control flow:

    steps = [
        unlock_step("unlock", MY_SCREEN),
        click_step(MY_MENU_TARGET),
        wait_step(MAIN_UI_VISIBLE),
        press_keys("{Esc}", name="close-menu"),
        sequence("open-settings",
                 click_step(SETTINGS_TARGET),
                 with_retries(click_step(ADVANCED_TARGET), retries=2)),
        when(click_step(LANGUAGE_TARGET), lambda ctx: ctx.launched),
    ]

Everything here is pure control flow: the actual screen I/O happens inside the
steps these helpers wrap, and every helper respects ``ctx.dry_run``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import replace

from tg_launcher.core.runner import Context, Step, StepResult, run_steps
from tg_launcher.desktop.interaction import type_text
from tg_launcher.desktop.steps import ClickTarget, build_click_step
from tg_launcher.unlock.unlock import PasscodeScreen, unlock_step

log = logging.getLogger(__name__)

Predicate = Callable[[Context], bool]

__all__ = [
    "PasscodeScreen",
    "Predicate",
    "click_step",
    "guard",
    "optional",
    "press_keys",
    "required",
    "sequence",
    "to_step",
    "unlock_step",
    "wait_seconds",
    "wait_step",
    "when",
    "with_retries",
]


def to_step(
    name: str,
    fn: Callable[[Context], StepResult],
    *,
    required: bool = True,
    retries: int = 0,
    retry_delay: float = 0.25,
) -> Step:
    """Wrap any callable as a step (the escape hatch for custom logic)."""
    return Step(name, fn, required=required, retries=retries, retry_delay=retry_delay)


def click_step(target: ClickTarget, *, required: bool = True, retries: int = 0) -> Step:
    """A step that waits for a visual target, then does what the target says."""
    return Step(target.name, build_click_step(target), required=required, retries=retries)


def wait_step(target: ClickTarget, *, required: bool = True, retries: int = 0) -> Step:
    """A step that waits for a visual target without clicking it.

    Pair with :func:`tg_launcher.desktop.steps.wait_target`, or any target whose action
    is :func:`~tg_launcher.desktop.steps.detect_action`.
    """
    return click_step(target, required=required, retries=retries)


def sequence(
    name: str,
    *steps: Step,
    required: bool = True,
    retries: int = 0,
) -> Step:
    """Run several steps as one, stopping at the first failure.

    Useful to group a sub-task ("open settings") that should be retried or
    skipped as a unit.
    """
    inner = tuple(step for step in steps if step is not None)

    def fn(ctx: Context) -> StepResult:
        report = run_steps(ctx, inner, log_steps=False)
        sentence = f"Completed {name}" if report.ok else ""
        return StepResult(report.ok, report.summary(), sentence=sentence)

    return Step(name, fn, required=required, retries=retries)


def optional(step: Step) -> Step:
    """The same step, but a failure does not abort the workflow."""
    return replace(step, required=False)


def required(step: Step) -> Step:
    """The same step, but a failure aborts the workflow."""
    return replace(step, required=True)


def with_retries(step: Step, retries: int = 1, delay: float | None = None) -> Step:
    """The same step, retried up to ``retries`` extra times."""
    return replace(
        step,
        retries=max(0, retries),
        retry_delay=step.retry_delay if delay is None else delay,
    )


def when(
    step: Step,
    predicate: Predicate,
    *,
    skip_detail: str = "condition not met",
) -> Step:
    """Run the step only when ``predicate(ctx)`` is true."""

    def fn(ctx: Context) -> StepResult:
        if not predicate(ctx):
            return StepResult(True, skip_detail, sentence=f"Skipped {step.name} ({skip_detail})")
        return step.fn(ctx)

    return replace(step, fn=fn)


def guard(
    name: str,
    predicate: Predicate,
    message: str,
    *,
    required: bool = True,
) -> Step:
    """Fail unless ``predicate(ctx)`` holds; use it to assert a precondition."""

    def fn(ctx: Context) -> StepResult:
        ok = bool(predicate(ctx))
        return StepResult(ok, "" if ok else message)

    return Step(name, fn, required=required)


def press_keys(
    keys: str,
    name: str | None = None,
    *,
    required: bool = True,
    retries: int = 0,
    interval: float = 0.01,
) -> Step:
    """A step that types ``keys`` into the app (uiautomation syntax)."""

    def fn(ctx: Context) -> StepResult:
        if ctx.dry_run:
            return StepResult(
                True, f"dry-run: would type {keys!r}", sentence=f"Dry run: would type {keys!r}"
            )
        type_text(ctx, keys, interval=interval)
        return StepResult(True, f"typed {keys!r}", sentence=f"Typed {keys!r}")

    return Step(name or f"type {keys!r}", fn, required=required, retries=retries)


def wait_seconds(seconds: float, name: str | None = None, *, required: bool = True) -> Step:
    """A step that simply waits (skipped in dry-run mode)."""

    def fn(ctx: Context) -> StepResult:
        if ctx.dry_run:
            return StepResult(
                True,
                f"dry-run: would wait {seconds:g}s",
                sentence=f"Dry run: would wait {seconds:g}s",
            )
        time.sleep(max(0.0, seconds))
        return StepResult(True, f"waited {seconds:g}s", sentence=f"Waited {seconds:g}s")

    return Step(name or f"wait {seconds:g}s", fn, required=required)
