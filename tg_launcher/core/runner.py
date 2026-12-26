"""Step orchestration: the pure control flow of a workflow.

This module deliberately knows nothing about Windows, screenshots or mice. A
step is just a callable taking a :class:`Context` and returning a
:class:`StepResult`; :func:`run_steps` runs them in order, retries the flaky
ones, records timings and reports what happened.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from tg_launcher.core import logfmt
from tg_launcher.core.config import get_settings

log = logging.getLogger(__name__)

StepStatus = Literal["ok", "failed", "skipped"]


@dataclass
class Context:
    """State shared between the steps of one run."""

    hwnd: int
    last_click: tuple[int, int] | None = None
    results: dict[str, Any] = field(default_factory=dict)
    launched: bool = False
    #: Detect and report, but never move the mouse or type anything.
    dry_run: bool = False

    def record(self, key: str, value: Any) -> None:
        self.results[key] = value


@dataclass(frozen=True)
class StepResult:
    """Outcome of a single step attempt."""

    ok: bool
    #: The machine-readable account of what happened: the evidence on success
    #: (``clicked (134,133), score=0.56``), the reason on failure.
    detail: str = ""
    #: Abort the workflow even when the step is optional. Use it for outcomes
    #: that make the rest of the recipe meaningless — an unrecognized screen,
    #: a wrong passcode — because the following steps would click blind.
    fatal: bool = False
    #: What the step *did*, in words, for the log's happy path:
    #: ``Opened the account switcher``. Empty means "nothing worth saying" — the
    #: step then reports itself only at ``-v``, where ``detail`` is printed.
    sentence: str = ""

    def __bool__(self) -> bool:
        return self.ok


@dataclass(frozen=True)
class Step:
    """A named unit of work, optionally retried on failure."""

    name: str
    fn: Callable[[Context], StepResult]
    required: bool = True
    #: Extra attempts after the first one fails.
    retries: int = 0
    retry_delay: float = 0.25


@dataclass(frozen=True)
class StepOutcome:
    """What actually happened for one step."""

    name: str
    status: StepStatus
    detail: str = ""
    elapsed_ms: float = 0.0
    attempts: int = 1

    @property
    def ok(self) -> bool:
        return self.status != "failed"


@dataclass(frozen=True)
class RunReport:
    """Result of running a whole workflow."""

    outcomes: tuple[StepOutcome, ...] = ()
    elapsed_ms: float = 0.0

    @property
    def ok(self) -> bool:
        """True only if steps ran and none of them failed."""
        return bool(self.outcomes) and all(outcome.ok for outcome in self.outcomes)

    @property
    def failed(self) -> tuple[StepOutcome, ...]:
        return tuple(outcome for outcome in self.outcomes if not outcome.ok)

    def __bool__(self) -> bool:
        return self.ok

    def summary(self) -> str:
        """One line describing the run, in the same shape the log uses."""
        return self._footer(include_label=True)

    def tally(self) -> str:
        """The footer without its ``done``/``failed`` label, for a caller's own wording."""
        return self._footer(include_label=False)

    def _footer(self, *, include_label: bool) -> str:
        if not self.outcomes:
            return "no steps ran (the app never became ready)"
        return logfmt.summary_line(
            [outcome.status for outcome in self.outcomes],
            self.elapsed_ms / 1000,
            skipped=[outcome.name for outcome in self.outcomes if outcome.status == "skipped"],
            failed=[outcome.name for outcome in self.failed],
            include_label=include_label,
        )


def _run_once(step: Step, ctx: Context) -> StepResult:
    try:
        result: Any = step.fn(ctx)
    except Exception as exc:  # a broken step must not kill the workflow
        log.debug("step %s raised", step.name, exc_info=True)
        return StepResult(False, f"error: {exc}")
    if not isinstance(result, StepResult):
        # Callers may pass hand-written callables; fail loudly, not with an AttributeError.
        return StepResult(False, f"error: step returned {type(result).__name__}")
    return result


#: The level of a step's line mirrors its outcome, so filtering by level keeps the
#: lines that matter: ``--quiet`` still shows what was skipped and what failed.
_LEVEL_FOR_STATUS: dict[StepStatus, int] = {
    "ok": logging.INFO,
    "skipped": logging.WARNING,
    "failed": logging.ERROR,
}


def run_steps(
    ctx: Context,
    steps: Sequence[Step],
    *,
    log_steps: bool = True,
) -> RunReport:
    """Run ``steps`` in order, stopping at the first failed required step.

    Optional steps that fail are reported as ``skipped`` and do not abort the
    run, which is how a best-effort unlock step coexists with mandatory clicks.
    A failure marked ``fatal`` stops the run even for an optional step.
    """
    started = time.perf_counter()
    outcomes: list[StepOutcome] = []
    color = get_settings().color

    for step in steps:
        step_started = time.perf_counter()
        attempts = 0
        result = StepResult(False, "not run")
        while attempts <= max(0, step.retries):
            attempts += 1
            result = _run_once(step, ctx)
            if result.ok or attempts > step.retries:
                break
            log.debug(
                "step %s failed (attempt %d/%d): %s",
                step.name,
                attempts,
                step.retries + 1,
                result.detail,
            )
            if step.retry_delay:
                time.sleep(step.retry_delay)

        elapsed_ms = (time.perf_counter() - step_started) * 1000
        if result.ok:
            status: StepStatus = "ok"
        elif step.required or result.fatal:
            status = "failed"
        else:
            status = "skipped"

        outcome = StepOutcome(step.name, status, result.detail, elapsed_ms, attempts)
        outcomes.append(outcome)

        if log_steps:
            evidence = logfmt.step_line(
                len(outcomes),
                len(steps),
                step.name,
                status,
                elapsed_ms / 1000,
                result.detail,
                attempts=attempts,
                color=color,
            )
            if status == "ok":
                # The happy path reads as prose; the evidence waits for `-v`.
                if result.sentence:
                    log.info("%s", result.sentence)
                log.debug("%s", evidence)
            else:
                log.log(_LEVEL_FOR_STATUS[status], "%s", evidence)

        if status == "failed":
            if result.fatal and not step.required:
                log.error("Stopped: %s - %s", step.name, result.detail or "fatal failure")
            break

    total_ms = (time.perf_counter() - started) * 1000
    report = RunReport(tuple(outcomes), total_ms)
    if log_steps:
        if report.ok:
            log.info("%s", report.summary())
        else:
            # Errors go to stderr, which is all `--quiet` keeps: the footer is the
            # one line a failed run must show, whatever the log level.
            log.error("%s", report.summary())
    return report
