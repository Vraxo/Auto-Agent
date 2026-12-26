"""Tests for the run log: durations, one plain line per event, colour, footer."""

from __future__ import annotations

import pytest

from tg_launcher.core import logfmt


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0.0, "0.00 s"),
        (0.734, "0.73 s"),
        (1.0, "1.00 s"),
        (9.999, "10.00 s"),
        (12.44, "12.4 s"),
        (59.9, "59.9 s"),
        (60.0, "1 m 00 s"),
        (65.0, "1 m 05 s"),
        (125.0, "2 m 05 s"),
    ],
)
def test_durations_use_one_unit_per_magnitude(seconds: float, expected: str) -> None:
    assert logfmt.format_duration(seconds) == expected


def test_negative_durations_are_clamped() -> None:
    assert logfmt.format_duration(-3) == "0.00 s"


def test_a_step_line_is_one_plain_sentence() -> None:
    line = logfmt.step_line(3, 5, "chevron", "ok", 0.483, "switcher already open")

    assert line == "3/5 chevron ok 0.48 s — switcher already open"


def test_step_lines_are_not_padded_into_a_table() -> None:
    line = logfmt.step_line(1, 2, "menu", "ok", 0.1)

    # Single spaces only: fields stay fields for awk/cut, and no trailing space.
    assert line == "1/2 menu ok 0.10 s"
    assert "  " not in line
    assert line == line.rstrip()


def test_a_long_name_does_not_drag_the_line_out_of_shape() -> None:
    line = logfmt.step_line(1, 1, "x" * 40, "ok", 0.1, "done")

    assert line == f"1/1 {'x' * 40} ok 0.10 s — done"


def test_a_failing_step_is_never_reduced_to_an_ellipsis() -> None:
    """The one line that matters has to name the step that failed."""
    name = 'open_chat "Baraye Azadi App"'
    line = logfmt.step_line(5, 5, name, "failed", 6.02, "not found")

    assert name in line
    assert "…" not in line


def test_step_line_says_when_a_step_was_retried() -> None:
    line = logfmt.step_line(2, 3, "menu", "ok", 0.2, "clicked", attempts=3)

    assert line == "2/3 menu ok 0.20 s (3 attempts) — clicked"


def test_retries_are_reported_even_without_a_detail() -> None:
    line = logfmt.step_line(2, 3, "menu", "ok", 0.2, attempts=2)

    assert line == "2/3 menu ok 0.20 s (2 attempts)"


def test_failed_and_skipped_keep_their_words_without_colour() -> None:
    failed = logfmt.step_line(4, 5, "menu", "failed", 6.02, color=False)

    assert "failed" in failed
    assert "\033[" not in failed


def test_colour_only_wraps_the_status_word() -> None:
    line = logfmt.step_line(1, 1, "menu", "ok", 0.1, "clicked (1,2)", color=True)

    assert "\033[32m" in line and logfmt.RESET in line
    # Only the status word is styled; the name and the detail stay plain text.
    assert line.startswith("1/1 menu \033[32mok\033[0m 0.10 s")
    assert line.endswith("clicked (1,2)")


def test_unknown_status_is_never_coloured() -> None:
    assert logfmt.paint("weird", "weird", color=True) == "weird"


def test_notes_say_they_are_not_steps() -> None:
    line = logfmt.note_line("chat", '"Baraye Azadi App" matched row "Bot, …"')

    assert line == '-- chat "Baraye Azadi App" matched row "Bot, …"'


def test_a_note_without_text_keeps_no_trailing_space() -> None:
    assert logfmt.note_line("run") == "-- run"


def test_header_names_the_run() -> None:
    assert (
        logfmt.header_line("1.6.0", "telegram", 5)
        == "-- run tg-launcher 1.6.0 · telegram · 5 steps"
    )
    assert logfmt.header_line("1.6.0", "telegram", 1).endswith("· 1 step")
    assert "dry run" in logfmt.header_line("1.6.0", "telegram", 2, dry_run=True)


def test_window_line_shows_the_client_size_and_state() -> None:
    line = logfmt.window_line("Telegram", (1254, 1347), "launched")

    assert line == f"-- window Telegram · client 1254{logfmt.TIMES}1347 · launched"


def test_window_line_without_a_client_leaves_the_size_out() -> None:
    assert "client" not in logfmt.window_line("Telegram", None)


def test_summary_is_a_tally() -> None:
    line = logfmt.summary_line(["ok", "ok", "ok"], 1.472)

    assert line == "-- done 3/3 ok · 1.47 s"


def test_summary_counts_from_the_recipe_not_from_what_ran() -> None:
    """A run that stopped early must not look like the whole recipe."""
    line = logfmt.summary_line(["ok", "failed"], 6.4, failed=["first_account"], total=5)

    assert "1/5 ok" in line
    assert "1 failed at first_account" in line


def test_summary_mentions_skipped_steps() -> None:
    line = logfmt.summary_line(["ok", "skipped"], 2.0, skipped=["unlock"])

    assert line == "-- done 1/2 ok · 1 skipped · 2.00 s"


def test_failed_summary_is_labelled_and_coloured() -> None:
    plain = logfmt.summary_line(["failed"], 1.0, failed=["menu"])
    colored = logfmt.summary_line(["failed"], 1.0, failed=["menu"], color=True)

    assert plain.startswith("-- failed ")
    assert "\033[1;31m" in colored


def test_the_footer_can_drop_its_label() -> None:
    """``RunReport.tally()`` is the tally without the ``done``/``failed`` word."""
    line = logfmt.summary_line(["ok", "failed"], 6.4, failed=["menu"], include_label=False)

    assert line == "1/2 ok · 1 failed at menu · 6.40 s"


def test_free_text_is_cut_with_an_ellipsis() -> None:
    cut = logfmt.shorten('open_chat "A very long chat name"', 20)

    assert len(cut) == 20
    assert cut.endswith("…")
    assert len(logfmt.shorten("x" * 200)) == logfmt.SHORTEN_WIDTH
