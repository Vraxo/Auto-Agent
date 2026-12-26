"""Tests for the run log: durations, one plain sentence per event, colour, footer."""

from __future__ import annotations

import pytest

from tg_launcher.core import logfmt


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0.0, "0.00s"),
        (0.734, "0.73s"),
        (1.0, "1.00s"),
        (9.999, "10.00s"),
        (12.44, "12.4s"),
        (59.9, "59.9s"),
        (60.0, "1m00s"),
        (65.0, "1m05s"),
        (125.0, "2m05s"),
    ],
)
def test_durations_use_one_unit_per_magnitude(seconds: float, expected: str) -> None:
    assert logfmt.format_duration(seconds) == expected


def test_negative_durations_are_clamped() -> None:
    assert logfmt.format_duration(-3) == "0.00s"


def test_a_step_line_is_one_plain_sentence() -> None:
    line = logfmt.step_line(3, 5, "chevron", "ok", 0.483, "switcher already open")

    assert line == "Step 3/5 chevron: ok in 0.48s - switcher already open"


def test_step_lines_are_not_padded_into_a_table() -> None:
    line = logfmt.step_line(1, 2, "menu", "ok", 0.1)

    # Single spaces only: fields stay fields for awk/cut, and no trailing space.
    assert line == "Step 1/2 menu: ok in 0.10s"
    assert "  " not in line
    assert line == line.rstrip()


def test_a_long_name_does_not_drag_the_line_out_of_shape() -> None:
    line = logfmt.step_line(1, 1, "x" * 40, "ok", 0.1, "done")

    assert line == f"Step 1/1 {'x' * 40}: ok in 0.10s - done"


def test_a_failing_step_is_never_reduced_to_an_ellipsis() -> None:
    """The one line that matters has to name the step that failed."""
    name = 'open_chat "Baraye Azadi App"'
    line = logfmt.step_line(5, 5, name, "failed", 6.02, "not found")

    assert name in line
    assert "…" not in line


def test_step_line_says_when_a_step_was_retried() -> None:
    line = logfmt.step_line(2, 3, "menu", "ok", 0.2, "clicked", attempts=3)

    assert line == "Step 2/3 menu: ok in 0.20s (3 attempts) - clicked"


def test_retries_are_reported_even_without_a_detail() -> None:
    line = logfmt.step_line(2, 3, "menu", "ok", 0.2, attempts=2)

    assert line == "Step 2/3 menu: ok in 0.20s (2 attempts)"


def test_failed_and_skipped_keep_their_words_without_colour() -> None:
    failed = logfmt.step_line(4, 5, "menu", "failed", 6.02, color=False)

    assert "failed" in failed
    assert "\033[" not in failed


def test_colour_only_wraps_the_status_word() -> None:
    line = logfmt.step_line(1, 1, "menu", "ok", 0.1, "clicked (1,2)", color=True)

    assert line == "Step 1/1 menu: \033[32mok\033[0m in 0.10s - clicked (1,2)"


def test_colour_matches_the_level_each_status_logs_at() -> None:
    """Green ok/INFO, yellow skipped/WARNING, red failed/ERROR."""
    assert logfmt.paint("ok", "ok", color=True) == "\033[32mok\033[0m"
    assert logfmt.paint("skipped", "skipped", color=True) == "\033[33mskipped\033[0m"
    assert logfmt.paint("failed", "failed", color=True) == "\033[1;31mfailed\033[0m"


def test_unknown_status_is_never_coloured() -> None:
    assert logfmt.paint("weird", "weird", color=True) == "weird"


def test_header_names_the_run() -> None:
    assert (
        logfmt.header_line("1.6.0", "telegram", 5)
        == "Starting tg-launcher 1.6.0 (telegram, 5 steps)"
    )
    assert logfmt.header_line("1.6.0", "telegram", 1).endswith("(telegram, 1 step)")
    assert logfmt.header_line("1.6.0", "telegram", 2, dry_run=True).endswith(
        "(telegram, 2 steps, dry run)"
    )


def test_window_line_shows_the_client_size_and_state() -> None:
    line = logfmt.window_line("Telegram", (1254, 1347), "launched")

    assert line == "Found window Telegram (1254x1347, launched)"


def test_window_line_without_a_client_leaves_the_size_out() -> None:
    assert logfmt.window_line("Telegram", None, "focused") == "Found window Telegram (focused)"
    assert logfmt.window_line("Telegram", None) == "Found window Telegram"


def test_the_footer_counts_what_ran() -> None:
    line = logfmt.summary_line(["ok", "ok", "ok"], 1.472)

    assert line == "Done: 3 steps in 1.47s"


def test_the_footer_says_where_a_run_stopped() -> None:
    """A run that stopped early must not look like the whole recipe."""
    line = logfmt.summary_line(["ok", "failed"], 6.4, failed=["first_account"], total=5)

    assert line == "Failed: stopped at first_account (step 2 of 5) in 6.40s"


def test_the_footer_mentions_skipped_steps() -> None:
    line = logfmt.summary_line(["ok", "skipped"], 2.0, skipped=["unlock"])

    assert line == "Done: 2 steps (1 skipped) in 2.00s"


def test_one_step_is_not_pluralised() -> None:
    assert logfmt.summary_line(["ok"], 0.5) == "Done: 1 step in 0.50s"


def test_a_failure_footer_is_labelled_and_coloured() -> None:
    plain = logfmt.summary_line(["failed"], 1.0, failed=["menu"])
    colored = logfmt.summary_line(["failed"], 1.0, failed=["menu"], color=True)

    assert plain == "Failed: stopped at menu (step 1 of 1) in 1.00s"
    assert "\033[1;31m" in colored
    assert logfmt.summary_line(["ok"], 0.5, color=True) == "\033[32mDone\033[0m: 1 step in 0.50s"


def test_the_footer_can_drop_its_label() -> None:
    """``RunReport.tally()`` is the tally without the ``Done``/``Failed`` word."""
    line = logfmt.summary_line(["ok", "failed"], 6.4, failed=["menu"], include_label=False)

    assert line == "stopped at menu (step 2 of 2) in 6.40s"


def test_free_text_is_cut_with_an_ellipsis() -> None:
    cut = logfmt.shorten('open_chat "A very long chat name"', 20)

    assert len(cut) == 20
    assert cut.endswith("…")
    assert len(logfmt.shorten("x" * 200)) == logfmt.SHORTEN_WIDTH
