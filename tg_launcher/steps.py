"""Reusable building blocks for declarative visual UI steps.

Instead of hand-writing one function per click, describe a target:

    ClickTarget(
        name="menu",
        probes=(look(max_size_rect(320, 240), MENU_BUTTON, matcher=MATCHER), ...),
        ...
    )

and let `build_click_step` produce the runner-compatible step. Regions,
template matching, stability-aware waiting, "already open" skipping and anchor
recording are all handled here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

import numpy as np

from .config import DEBUG_UIA
from .runner import Context, StepResult, clamp_rect, click_at_client, wait_for_visual
from .vision import Detection, TemplateMatcher, TemplateSpec

# A region function receives (client_w, client_h, anchor) and returns an
# unclamped client-space rect (left, top, right, bottom).
RegionFn = Callable[[int, int, "tuple[int, int] | None"], "tuple[int, int, int, int]"]
DetectorFn = Callable[[np.ndarray], "Detection | tuple[int, int] | None"]
HookFn = Callable[[Context, "tuple[int, int, int, int] | None"], None]


@dataclass(frozen=True)
class Region:
    """A client-space search area, resolved against the current frame size."""

    fn: RegionFn

    def rect(
        self, width: int, height: int, anchor: tuple[int, int] | None = None
    ) -> tuple[int, int, int, int]:
        return self.fn(width, height, anchor)


def fixed_rect(left: int, top: int, right: int, bottom: int) -> Region:
    return Region(lambda w, h, a: (left, top, right, bottom))


def max_size_rect(max_w: int, max_h: int) -> Region:
    """Top-left anchored rect: (0, 0, min(w, max_w), min(h, max_h))."""
    return Region(lambda w, h, a: (0, 0, min(w, max_w), min(h, max_h)))


def anchored_rect(dx0: int, dy0: int, dx1: int, dy1: int) -> Region:
    """Rect offset from ctx.last_click: (ax+dx0, ay+dy0, ax+dx1, ay+dy1)."""
    return Region(lambda w, h, a: (a[0] + dx0, a[1] + dy0, a[0] + dx1, a[1] + dy1))


@dataclass(frozen=True)
class Probe:
    """One search region plus what to look for inside it."""

    region: Region
    specs: tuple[TemplateSpec, ...] = ()
    matcher: TemplateMatcher | None = None
    custom: DetectorFn | None = None
    min_w: int = 8
    min_h: int = 8


def match_specs(
    matcher: TemplateMatcher,
    roi: np.ndarray,
    specs: tuple[TemplateSpec, ...],
    left: int = 0,
    top: int = 0,
) -> Detection | None:
    """Return the highest-scoring match across `specs`, in client space."""
    best: Detection | None = None
    for spec in specs:
        found = matcher.match(roi, spec.name, flip_y=spec.flip_y)
        if found is None:
            continue
        rx, ry, score = found
        if best is None or score > best.score:
            best = Detection(left + rx, top + ry, score, spec.state)

    if best is not None and DEBUG_UIA:
        print(
            f"  [debug] match at ({best.cx},{best.cy}) "
            f"score={best.score:.2f} state={best.state}"
        )
    return best


def _run_probe(probe: Probe, arr: np.ndarray, anchor, rect_hint: list) -> Detection | None:
    h, w = arr.shape[:2]
    rect = probe.region.rect(w, h, anchor)
    left, top, right, bottom = clamp_rect(rect, w, h)
    rect_hint[0] = (left, top, right, bottom)
    if right - left < probe.min_w or bottom - top < probe.min_h:
        return None

    roi = arr[top:bottom, left:right]
    if probe.custom is not None:
        found = probe.custom(roi)
        if found is None:
            return None
        if isinstance(found, Detection):
            return Detection(left + found.cx, top + found.cy, found.score, found.state)
        return Detection(left + found[0], top + found[1])

    if probe.matcher is None or not probe.specs:
        return None
    return match_specs(probe.matcher, roi, probe.specs, left=left, top=top)


def look(
    region: Region,
    *specs: TemplateSpec,
    matcher: TemplateMatcher,
    min_w: int = 8,
    min_h: int = 8,
) -> Probe:
    """Probe that looks for template variants inside `region`."""
    return Probe(
        region=region, specs=tuple(specs), matcher=matcher, min_w=min_w, min_h=min_h
    )


def detect(
    region: Region,
    detector: DetectorFn,
    *,
    min_w: int = 8,
    min_h: int = 8,
) -> Probe:
    """Probe that runs a custom detector inside `region`."""
    return Probe(region=region, custom=detector, min_w=min_w, min_h=min_h)


@dataclass(frozen=True)
class ClickTarget:
    """Declarative description of a 'wait for element, then click' step."""

    name: str
    probes: tuple[Probe, ...]
    timeout: float = 4.0
    click_duration: float = 0.25
    settle: float = 0.12
    needs_anchor: bool = False
    anchor_error: str = "no anchor from previous click"
    skip_states: frozenset[str] = frozenset()
    skip_label: str = ""
    fail_message: str = "target not detected"
    success_message: Callable[[Detection], str] = (
        lambda d: f"clicked ({d.cx},{d.cy}), score={d.score:.2f}"
    )
    on_fail: HookFn | None = None


def build_click_step(target: ClickTarget) -> Callable[..., StepResult]:
    """Turn a ClickTarget into a runner Step callable: fn(ctx, timeout=None)."""

    def step(ctx: Context, timeout: float | None = None) -> StepResult:
        anchor = ctx.last_click
        if target.needs_anchor and anchor is None:
            return StepResult(False, target.anchor_error)

        t = target.timeout if timeout is None else timeout
        rect_hint: list = [None]

        def detect_fn(arr: np.ndarray) -> Detection | None:
            for probe in target.probes:
                found = _run_probe(probe, arr, anchor, rect_hint)
                if found is not None:
                    return found
            return None

        found = wait_for_visual(ctx.hwnd, detect_fn, timeout=t, stable=True)
        if found is None:
            if target.on_fail is not None:
                target.on_fail(ctx, rect_hint[0])
            return StepResult(False, target.fail_message)

        if found.state in target.skip_states:
            ctx.last_click = (found.cx, found.cy)
            label = target.skip_label or "already open"
            return StepResult(
                True,
                f"{label} at ({found.cx},{found.cy}), "
                f"score={found.score:.2f} — skipped click",
            )

        click_at_client(
            ctx, found.cx, found.cy, duration=target.click_duration, settle=target.settle
        )
        return StepResult(True, target.success_message(found))

    step.__name__ = f"step_{target.name}"
    return step