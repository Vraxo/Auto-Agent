from __future__ import annotations

import logging
from typing import Any, cast

from tg_launcher.core.runner import Context, RunReport, Step, StepResult, run_steps


def ok_step(name: str = "ok", detail: str = "", sentence: str = "") -> Step:
    return Step(name, lambda ctx: StepResult(True, detail, sentence=sentence))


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
    assert good.summary() == "Done: 1 step in 0.00s"
    assert bad.summary().startswith("Failed: stopped at bad (step 1 of 1) in ")

    # Nothing ran: that is not a success (e.g. the app never became ready).
    empty = RunReport()
    assert empty.ok is False
    assert bool(empty) is False
    assert "no steps ran" in empty.summary().lower()


def _messages(caplog, level: int) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.levelno == level]


def test_a_good_step_logs_its_sentence(caplog) -> None:
    """The happy path is prose: what the step did, not how it did it."""
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        run_steps(
            Context(hwnd=1),
            [ok_step("menu", "clicked (134,133), score=0.56", sentence="Opened the main menu")],
        )

    infos = _messages(caplog, logging.INFO)
    assert "Opened the main menu" in infos
    assert not any("clicked" in message for message in infos)
    assert not any(message.startswith("Step ") for message in infos)


def test_verbose_shows_the_evidence_behind_a_sentence(caplog) -> None:
    """With ``-v`` the numbers are still there, on their own line."""
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        run_steps(
            Context(hwnd=1),
            [ok_step("menu", "clicked (134,133), score=0.56", sentence="Opened the main menu")],
        )

    (evidence,) = [message for message in _messages(caplog, logging.DEBUG) if "Step " in message]
    assert evidence.startswith("Step 1/1 menu: ok in ")
    assert "clicked (134,133), score=0.56" in evidence


def test_a_step_with_nothing_to_say_stays_quiet(caplog) -> None:
    """No sentence, no line: a silent step must not invent one."""
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [ok_step("menu")])

    assert not any(
        message.startswith("Step 1/1 menu: ok") for message in _messages(caplog, logging.INFO)
    )
    assert any("Step 1/1 menu: ok" in message for message in _messages(caplog, logging.DEBUG))


def test_a_failed_step_is_an_error(caplog) -> None:
    """The line that says why the run broke must survive ``--quiet``."""
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [failing_step("chevron")])

    (failed,) = [message for message in _messages(caplog, logging.ERROR) if "Step " in message]
    assert failed.startswith("Step 1/1 chevron: failed in ")
    assert "nope" in failed


def test_a_skipped_step_is_a_warning(caplog) -> None:
    """Skipped means "wanted to, did not" — worth a warning, not an error."""
    steps = [Step("unlock", lambda ctx: StepResult(False, "no lock screen"), required=False)]
    with caplog.at_level(logging.DEBUG, logger="tg_launcher.core.runner"):
        report = run_steps(Context(hwnd=1), steps)

    (skipped,) = [message for message in _messages(caplog, logging.WARNING) if "Step " in message]
    assert skipped.startswith("Step 1/1 unlock: skipped in ")
    assert report.ok is True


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
    assert report.summary().startswith("Failed: stopped at unlock")


def test_colour_comes_from_the_settings(caplog) -> None:
    from tg_launcher.core.config import configure

    configure(color=True)
    with caplog.at_level(logging.INFO, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [failing_step("menu")])
    # Records keep the raw message; ``caplog.text`` strips the escapes.
    assert any("\033[1;31m" in record.getMessage() for record in caplog.records)

    configure(color=False)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="tg_launcher.core.runner"):
        run_steps(Context(hwnd=1), [failing_step("menu")])
    assert not any("\033[" in record.getMessage() for record in caplog.records)


def test_failed_footer_goes_to_the_error_level(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="tg_launcher.core.runner"):
        report = run_steps(Context(hwnd=1), [failing_step("menu")])

    footer = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert footer, "the failure footer must be visible with --quiet"
    assert footer[-1].getMessage().startswith("Failed: stopped at menu (step 1 of 1) in ")
    assert report.tally().startswith("stopped at menu (step 1 of 1) in ")
