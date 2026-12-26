from __future__ import annotations

from typing import Any, cast

import numpy as np
import pytest

from tg_launcher.core.runner import Context
from tg_launcher.core.vision import Detection, TemplateMatcher, TemplateSpec
from tg_launcher.desktop import steps as steps_module
from tg_launcher.desktop.steps import (
    ClickTarget,
    anchored_rect,
    build_click_step,
    centered_rect,
    click_action,
    detect,
    detect_action,
    fixed_rect,
    fractional_rect,
    inset_region,
    look,
    match_specs,
    max_size_rect,
    press_action,
    union_regions,
    wait_target,
    whole_frame,
)

FRAME = np.zeros((300, 400, 3), dtype=np.uint8)


@pytest.fixture
def clicked(monkeypatch):
    """Replace the real screen I/O with a recorder."""
    clicks: list[tuple[int, int]] = []

    def fake_click(ctx, cx, cy, duration=0.25, settle=0.12):
        clicks.append((cx, cy))
        ctx.last_click = (cx, cy)

    monkeypatch.setattr(steps_module, "click_at_client", fake_click)
    return clicks


@pytest.fixture
def detected(monkeypatch):
    """Feed a fixed frame to the detector instead of the screen."""
    state: dict[str, Any] = {"frame": FRAME, "timeouts": []}

    def fake_wait(
        hwnd,
        detector,
        timeout=None,
        poll=None,
        ensure_foreground=True,
        stable=True,
        stable_tol=None,
    ):
        state["timeouts"].append(timeout)
        frame = state["frame"]
        return detector(frame) if frame is not None else None

    monkeypatch.setattr(steps_module, "wait_for_visual", fake_wait)
    return state


def custom_target(detector, **kwargs) -> ClickTarget:
    return ClickTarget(name="probe", probes=(detect(whole_frame(), detector),), **kwargs)


def test_probe_coordinates_are_client_space(clicked, detected) -> None:
    target = ClickTarget(
        name="corner",
        probes=(detect(fixed_rect(100, 50, 300, 250), lambda roi: (10, 20)),),
    )
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is True
    assert clicked == [(110, 70)]


def test_detection_object_keeps_state_and_score(clicked, detected) -> None:
    target = custom_target(lambda roi: Detection(5, 6, 0.9, "closed"))
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is True
    assert "score=0.90" in result.detail
    assert clicked == [(5, 6)]


def test_skip_state_does_not_click(clicked, detected) -> None:
    target = custom_target(
        lambda roi: Detection(7, 8, 0.95, "open"),
        skip_states=frozenset({"open"}),
        skip_label="already open",
    )
    ctx = Context(hwnd=1)
    result = build_click_step(target)(ctx)
    assert result.ok is True
    assert "skipped click" in result.detail
    assert clicked == []
    assert ctx.last_click == (7, 8)


def test_a_click_step_reports_the_targets_sentence(clicked, detected) -> None:
    """The sentence is prose; ``detail`` keeps the numbers."""
    target = custom_target(lambda roi: Detection(134, 133, 0.56), sentence="Opened the main menu")
    result = build_click_step(target)(Context(hwnd=1))
    assert result.sentence == "Opened the main menu"
    assert "clicked (134,133), score=0.56" in result.detail


def test_a_sentence_can_be_computed_from_the_detection(clicked, detected) -> None:
    target = custom_target(
        lambda roi: Detection(3, 4, 1.0), sentence=lambda found: f"Clicked at {found.cx}"
    )
    assert build_click_step(target)(Context(hwnd=1)).sentence == "Clicked at 3"


def test_an_already_open_target_gets_its_own_sentence(clicked, detected) -> None:
    target = custom_target(
        lambda roi: Detection(7, 8, 0.95, "open"),
        skip_states=frozenset({"open"}),
        sentence="Opened the account switcher",
        skip_sentence="The account switcher was already open",
    )
    sentence = build_click_step(target)(Context(hwnd=1)).sentence
    assert sentence == "The account switcher was already open"


def test_a_target_without_a_sentence_says_nothing(clicked, detected) -> None:
    """Silence is allowed: the step still shows up at ``-v``."""
    result = build_click_step(custom_target(lambda roi: Detection(1, 2, 1.0)))(Context(hwnd=1))
    assert result.sentence == ""
    assert result.detail


def test_actions_can_carry_a_sentence(clicked, detected) -> None:
    target = custom_target(
        lambda roi: Detection(3, 4, 1.0),
        action=click_action(duration=0.0, settle=0.0, sentence="Opened it"),
    )
    assert build_click_step(target)(Context(hwnd=1)).sentence == "Opened it"

    seen = detect_action("seen", sentence="Saw it")(Context(hwnd=1), Detection(1, 1, 1.0))
    assert seen.sentence == "Saw it"


def test_missing_anchor_fails_fast(clicked, detected) -> None:
    target = custom_target(lambda roi: Detection(1, 1), needs_anchor=True, anchor_error="no anchor")
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is False
    assert result.detail == "no anchor"
    assert detected["timeouts"] == []


def test_anchor_is_used_for_regions(clicked, detected) -> None:
    target = ClickTarget(
        name="anchored",
        probes=(detect(anchored_rect(10, 10, 60, 60), lambda roi: (0, 0)),),
        needs_anchor=True,
    )
    ctx = Context(hwnd=1, last_click=(200, 100))
    assert build_click_step(target)(ctx).ok is True
    assert clicked == [(210, 110)]


def test_failure_reports_message_and_calls_hook(clicked, detected) -> None:
    seen: list[object] = []
    target = ClickTarget(
        name="missing",
        probes=(detect(whole_frame(), lambda roi: None),),
        fail_message="nothing found",
        on_fail=lambda ctx, rect: seen.append(rect),
    )
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is False
    assert result.detail == "nothing found"
    assert seen == [(0, 0, 400, 300)]


def test_no_frame_means_no_detection(clicked) -> None:
    """A capture that returns None (window not ready) is a failed step, not a crash."""
    target = custom_target(lambda roi: Detection(1, 1))
    step = build_click_step(target)

    import tg_launcher.desktop.steps as module

    original = module.wait_for_visual
    try:
        module.wait_for_visual = lambda hwnd, detector, **kwargs: detector(FRAME) if False else None
        result = step(Context(hwnd=1))
    finally:
        module.wait_for_visual = original
    assert result.ok is False


def test_region_helpers(clicked, detected) -> None:
    assert max_size_rect(50, 60).rect(400, 300) == (0, 0, 50, 60)
    assert max_size_rect(500, 600).rect(400, 300) == (0, 0, 400, 300)
    assert whole_frame().rect(400, 300) == (0, 0, 400, 300)
    assert anchored_rect(-10, -10, 10, 10).rect(400, 300, (100, 100)) == (90, 90, 110, 110)


def test_timeout_override_is_forwarded(clicked, detected) -> None:
    target = custom_target(lambda roi: Detection(1, 1), timeout=9.0)
    step = build_click_step(target)
    step(Context(hwnd=1))
    step(Context(hwnd=1), timeout=1.5)
    assert detected["timeouts"] == [9.0, 1.5]


def test_timeout_falls_back_to_settings(clicked, detected) -> None:
    from tg_launcher.core.config import configure

    configure(step_timeout=4.0)
    target = custom_target(lambda roi: Detection(1, 1), timeout_multiplier=1.25)
    build_click_step(target)(Context(hwnd=1))
    assert detected["timeouts"] == [5.0]


def test_probe_below_minimum_size_is_skipped(clicked, detected) -> None:
    target = ClickTarget(
        name="tiny",
        probes=(detect(fixed_rect(0, 0, 4, 4), lambda roi: (0, 0), min_w=8, min_h=8),),
        fail_message="too small",
    )
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is False
    assert result.detail == "too small"


def test_dry_run_records_the_click(monkeypatch) -> None:
    """Click targets stay usable in dry-run: nothing is clicked, but flow continues."""
    from tg_launcher.desktop.interaction import click_at_client

    ctx = Context(hwnd=1, dry_run=True)
    click_at_client(ctx, 12, 34)
    assert ctx.last_click == (12, 34)


class StubMatcher:
    """Minimal TemplateMatcher stand-in returning canned scores."""

    def __init__(self, scores: dict[str, tuple[int, int, float]]) -> None:
        self.scores = scores
        self.seen_flips: list[bool] = []

    def match(self, roi, name, flip_y=False):  # pragma: no cover - delivered via match_gray
        self.seen_flips.append(flip_y)
        return self.scores.get(name)

    def match_gray(self, roi_gray, name, flip_y=False):
        self.seen_flips.append(flip_y)
        return self.scores.get(name)


def test_match_specs_picks_best_score() -> None:
    stub = StubMatcher({"a.png": (5, 5, 0.60), "b.png": (8, 9, 0.95)})
    roi = np.zeros((50, 50), dtype=np.uint8)
    result = match_specs(
        cast(TemplateMatcher, stub),
        roi,
        (TemplateSpec("a.png", state="closed"), TemplateSpec("b.png", flip_y=True, state="open")),
        left=100,
        top=200,
    )
    assert result is not None
    assert (result.cx, result.cy) == (108, 209)
    assert result.score == pytest.approx(0.95)
    assert result.state == "open"
    assert stub.seen_flips == [False, True]


def test_match_specs_without_matches() -> None:
    matcher = cast(TemplateMatcher, StubMatcher({}))
    assert match_specs(matcher, np.zeros((10, 10)), (TemplateSpec("a.png"),)) is None


def test_look_probe_uses_matcher(clicked, detected) -> None:
    matcher = cast(TemplateMatcher, StubMatcher({"t.png": (3, 4, 0.99)}))
    target = ClickTarget(
        name="tpl", probes=(look(whole_frame(), TemplateSpec("t.png"), matcher=matcher),)
    )
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is True
    assert clicked == [(3, 4)]


def test_fractional_and_centered_regions() -> None:
    assert fractional_rect(0, 0, 0.5, 0.5).rect(400, 300) == (0, 0, 200, 150)
    assert fractional_rect(0.25, 0.25, 0.75, 0.75).rect(400, 300) == (100, 75, 300, 225)
    assert centered_rect(0.5, 0.5).rect(400, 300) == (100, 75, 300, 225)
    assert centered_rect(0.2, 0.2).rect(400, 300) == (160, 120, 240, 180)


def test_inset_and_union_regions() -> None:
    inner = inset_region(fixed_rect(10, 10, 110, 110), 5)
    assert inner.rect(400, 300) == (15, 15, 105, 105)
    assert inset_region(fixed_rect(10, 10, 110, 110), 5, 10).rect(400, 300) == (15, 20, 105, 100)

    both = union_regions(fixed_rect(0, 0, 10, 10), fixed_rect(20, 5, 30, 15))
    assert both.rect(400, 300) == (0, 0, 30, 15)

    with pytest.raises(ValueError):
        union_regions()


def test_wait_target_detects_without_clicking(clicked, detected) -> None:
    target = wait_target(
        "panel",
        detect(whole_frame(), lambda roi: Detection(11, 22, 0.8)),
        success_label="panel visible",
    )
    ctx = Context(hwnd=1)
    result = build_click_step(target)(ctx)
    assert result.ok is True
    assert "panel visible" in result.detail
    assert clicked == []
    # A detection is recorded for later inspection.
    assert ctx.results["detection:panel"].cx == 11


def test_click_action_is_used_when_configured(clicked, detected) -> None:
    target = ClickTarget(
        name="act",
        probes=(detect(whole_frame(), lambda roi: Detection(3, 4)),),
        action=click_action(duration=0.0, settle=0.0),
    )
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is True
    assert clicked == [(3, 4)]


def test_detect_action_reports_the_element(detected) -> None:
    seen: list[tuple[int, int]] = []
    report = detect_action("seen")

    def action(ctx, found):
        seen.append((found.cx, found.cy))
        return report(ctx, found)

    target = ClickTarget(
        name="d",
        probes=(detect(whole_frame(), lambda roi: Detection(7, 8, 0.75)),),
        action=action,
    )
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is True
    assert seen == [(7, 8)]
    assert "seen at (7,8)" in result.detail


def test_press_action_types_into_the_app(detected, monkeypatch) -> None:
    typed: list[str] = []
    monkeypatch.setattr(
        steps_module, "type_text", lambda ctx, text, interval=0.01: typed.append(text)
    )
    target = ClickTarget(
        name="search",
        probes=(detect(whole_frame(), lambda roi: Detection(5, 5)),),
        action=press_action("hello"),
    )
    result = build_click_step(target)(Context(hwnd=1))
    assert result.ok is True
    assert typed == ["hello"]


def test_build_step_alias() -> None:
    from tg_launcher.desktop.steps import build_step

    assert build_step is build_click_step
