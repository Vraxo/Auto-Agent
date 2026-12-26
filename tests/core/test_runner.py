from __future__ import annotations

import logging
from typing import Any, cast

from tg_launcher.core.runner import Context, RunReport, Step, StepResult, run_steps


def ok_step(name: str = "ok", detail: str = "") -> Step:
    return Step(name, lambda ctx: StepResult(True, detail))


def failing_step(name: str = "bad", required: bool = True, retries: int = 0) -> Step:
    return Step(name, lambda ctx: StepResult(False, "nope"), required=required, retries=retries)


def test_steps_run_in_order() -> None:
    ctx = Context(hwnd=1)
    order: list[int] = []

    def first(context: Context) -> StepResult:
        order.append(1)
        return StepResult(True)

    def second(context: Context) -> StepResult:
        order.append(2)
        return StepResult(True)

    report = run_steps(ctx, [Step("first", first), Step("second", second)], log_steps=False)
    assert report.ok
    assert [outcome.name for outcome in report.outcomes] == ["first", "second"]
    assert order == [1, 2]
    assert report.elapsed_ms >= 0


def test_required_failure_aborts() -> None:
    ran: list[str] = []

    def never(ctx: Context) -> StepResult:
        ran.append("never")
        return StepResult(True)

    steps = [failing_step("bad"), Step("never", never)]
    report = run_steps(Context(hwnd=1), steps, log_steps=False)
    assert report.ok is False
    assert len(report.outcomes) == 1
    assert report.outcomes[0].status == "failed"
    assert ran == []


def test_optional_failure_is_skipped() -> None:
    report = run_steps(
        Context(hwnd=1),
        [failing_step("optional", required=False), ok_step("next")],
        log_steps=False,
    )
    assert report.ok is True
    assert report.outcomes[0].status == "skipped"
    assert report.outcomes[1].status == "ok"


def test_exceptions_become_failed_steps() -> None:
    def boom(ctx: Context) -> StepResult:
        raise RuntimeError("kaboom")

    report = run_steps(Context(hwnd=1), [Step("boom", boom)], log_steps=False)
    assert report.ok is False
    assert "kaboom" in report.outcomes[0].detail


def test_non_stepresult_return_is_a_failure() -> None:
    report = run_steps(Context(hwnd=1), [Step("typo", cast(Any, lambda c: True))], log_steps=False)
    assert report.ok is False
    assert "bool" in report.outcomes[0].detail


def test_retries_until_success() -> None:
    attempts: list[int] = []

    def flaky(ctx: Context) -> StepResult:
        attempts.append(1)
        return StepResult(len(attempts) >= 3, "third time lucky")

    report = run_steps(
        Context(hwnd=1),
        [Step("flaky", flaky, retries=3, retry_delay=0)],
        log_steps=False,
    )
    assert report.ok is True
    assert report.outcomes[0].attempts == 3
    assert len(attempts) == 3


def test_retries_are_bounded() -> None:
    report = run_steps(
        Context(hwnd=1),
        [Step("always", lambda c: StepResult(False, "no"), retries=2, retry_delay=0)],
        log_steps=False,
    )
    assert report.ok is False
    assert report.outcomes[0].attempts == 3


def test_report_summary_and_truthiness() -> None:
    good = run_steps(Context(hwnd=1), [ok_step()], log_steps=False)
    bad = run_steps(Context(hwnd=1), [failing_step()], log_steps=False)
    assert bool(good) is True
    assert bool(bad) is False
    assert "1/1 ok" in good.summary()
    assert "bad" in bad.summary()
    assert bad.summary().startswith("Failed: ")

    # Nothing ran: that is not a success (e.g. the app never became ready).
    empty = RunReport()
    assert empty.ok is False
    assert bool(empty) is False
    assert "no steps ran" in empty.summary().lower()


def _step_records(caplog, status: str) -> list[logging.LogRecord]:
    return [
        record
        for record in caplog.records
        if record.getMessage().startswith("Step ") and f": {status}" in record.getMessage()
    ]


def test_a_failed_step_is_an_error(caplog) -> None:
    """The line that says why the run broke must survive ``--quiet``."""
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [failing_step("chevron")])

    (failed,) = _step_records(caplog, "failed")
    assert failed.levelno == logging.ERROR
    assert failed.getMessage().startswith("Step 1/1 chevron: failed in ")


def test_a_skipped_step_is_a_warning(caplog) -> None:
    """Skipped means "wanted to, did not" — worth a warning, not an error."""
    steps = [Step("unlock", lambda ctx: StepResult(False, "no lock screen"), required=False)]
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        report = run_steps(Context(hwnd=1), steps)

    (skipped,) = _step_records(caplog, "skipped")
    assert skipped.levelno == logging.WARNING
    assert report.ok is True


def test_a_good_step_stays_informational(caplog) -> None:
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [ok_step("menu", "clicked")])

    (ok,) = _step_records(caplog, "ok")
    assert ok.levelno == logging.INFO


def test_step_logging(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="tg_launcher.core.runner"):
        run_steps(
            Context(hwnd=1),
            [ok_step("menu", "clicked (1,2)"), failing_step("chevron")],
        )
    messages = [record.getMessage() for record in caplog.records]
    # Numbered and named: "Step 1/2 menu: ok in 0.00s - clicked (1,2)".
    assert any(
        "1/2" in message and "menu" in message and "clicked (1,2)" in message
        for message in messages
    )
    assert any(
        "2/2" in message and "chevron" in message and "failed" in message for message in messages
    )
    # The footer tallies the run and names the step that broke.
    assert any("1/2 ok" in message and "chevron" in message for message in messages)


def test_optional_step_failure_is_skipped_and_the_run_continues() -> None:
    ran: list[str] = []

    def boom(ctx):
        return StepResult(False, "nope")

    def after(ctx):
        ran.append("after")
        return StepResult(True, "")

    steps = [Step("optional", boom, required=False), Step("after", after)]
    report = run_steps(Context(hwnd=1), steps, log_steps=False)

    assert [outcome.status for outcome in report.outcomes] == ["skipped", "ok"]
    assert ran == ["after"]
    assert report.ok is True


def test_fatal_failure_stops_the_run_even_when_optional(caplog) -> None:
    ran: list[str] = []

    def fatal(ctx):
        return StepResult(False, "screen not recognized", fatal=True)

    def menu(ctx):
        ran.append("menu")
        return StepResult(True, "")

    steps = [Step("unlock", fatal, required=False), Step("menu", menu)]
    with caplog.at_level(logging.ERROR, logger="tg_launcher.core.runner"):
        report = run_steps(Context(hwnd=1), steps, log_steps=True)

    assert [outcome.status for outcome in report.outcomes] == ["failed"]
    assert report.ok is False
    assert ran == []
    # A "stopped" note, not a bracket-prefixed message: one shape for every line.
    assert "Stopped: unlock - screen not recognized" in caplog.text


def test_fatal_failure_reports_the_step_name_in_the_summary() -> None:
    steps = [Step("unlock", lambda ctx: StepResult(False, "unknown", fatal=True), required=False)]
    report = run_steps(Context(hwnd=1), steps, log_steps=False)
    assert report.summary().startswith("Failed: ")
    assert "1 failed at unlock" in report.summary()


def test_colour_comes_from_the_settings(caplog) -> None:
    from tg_launcher.core.config import configure

    configure(color=True)
    with caplog.at_level(logging.INFO, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [ok_step("menu", "clicked")])
    # Records keep the raw message; ``caplog.text`` strips the escapes.
    assert any("\033[32m" in record.getMessage() for record in caplog.records)

    configure(color=False)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [ok_step("menu", "clicked")])
    assert not any("\033[" in record.getMessage() for record in caplog.records)


def test_failed_footer_goes_to_the_error_level(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="tg_launcher.core.runner"):
        report = run_steps(Context(hwnd=1), [failing_step("menu")])

    footer = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert footer, "the failure footer must be visible with --quiet"
    assert footer[-1].getMessage().startswith("Failed: ")
    assert "0/1 ok" in footer[-1].getMessage()
    assert "menu" in footer[-1].getMessage()
    assert report.tally().startswith("0/1 ok")
