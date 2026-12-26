"""Reusable building blocks for declarative visual UI steps.

Instead of hand-writing one function per click, describe a target:

    ClickTarget(
        name="menu",
        probes=(look(max_size_rect(320, 240), MENU_BUTTON, matcher=MATCHER), ...),
        ...
    )

and let :func:`build_click_step` produce the runner-compatible step. Regions,
template matching, stability-aware waiting, "already open" skipping, failure
diagnostics and anchor recording are all handled here.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from tg_launcher.core.config import get_settings
from tg_launcher.core.geometry import Rect, clamp_rect, union_rect
from tg_launcher.core.runner import Context, StepResult
from tg_launcher.core.vision import Detection, TemplateMatcher, TemplateSpec
from tg_launcher.desktop.interaction import click_at_client, type_text, wait_for_visual

log = logging.getLogger(__name__)

# A region function receives (client_w, client_h, anchor) and returns an
# unclamped client-space rect (left, top, right, bottom).
RegionFn = Callable[[int, int, "tuple[int, int] | None"], Rect]
DetectorFn = Callable[[np.ndarray], "Detection | tuple[int, int] | None"]
HookFn = Callable[[Context, "Rect | None"], None]
#: What to do once an element is found: click it, just report it, type into it...
ActionFn = Callable[[Context, Detection], StepResult]
#: The sentence a successful step logs: fixed, or built from what was detected.
Sentence = str | Callable[[Detection], str]


@dataclass(frozen=True)
class Region:
    """A client-space search area, resolved against the current frame size."""

    fn: RegionFn

    def rect(self, width: int, height: int, anchor: tuple[int, int] | None = None) -> Rect:
        return self.fn(width, height, anchor)


def fixed_rect(left: int, top: int, right: int, bottom: int) -> Region:
    """A region at fixed client coordinates."""
    return Region(lambda w, h, a: (left, top, right, bottom))


def whole_frame() -> Region:
    """The entire client area."""
    return Region(lambda w, h, a: (0, 0, w, h))


def max_size_rect(max_w: int, max_h: int) -> Region:
    """Top-left anchored rect: ``(0, 0, min(w, max_w), min(h, max_h))``."""
    return Region(lambda w, h, a: (0, 0, min(w, max_w), min(h, max_h)))


def anchored_rect(dx0: int, dy0: int, dx1: int, dy1: int) -> Region:
    """Rect offset from ``ctx.last_click``: ``(ax+dx0, ay+dy0, ax+dx1, ay+dy1)``."""

    def resolve(
        width: int, height: int, anchor: tuple[int, int] | None
    ) -> tuple[int, int, int, int]:
        if anchor is None:
            raise ValueError("anchored region used without a previous click")
        ax, ay = anchor
        return (ax + dx0, ay + dy0, ax + dx1, ay + dy1)

    return Region(resolve)


def fractional_rect(x0: float, y0: float, x1: float, y1: float) -> Region:
    """Region given as fractions (0..1) of the client area.

    ``fractional_rect(0, 0, 0.5, 0.5)`` is the top-left quarter and stays
    correct at any window size.
    """
    return Region(lambda w, h, a: (round(w * x0), round(h * y0), round(w * x1), round(h * y1)))


def centered_rect(width: float, height: float) -> Region:
    """Region of ``width`` x ``height`` fractions of the frame, centred on it."""

    def resolve(w: int, h: int, a: tuple[int, int] | None) -> Rect:
        half_w, half_h = round(w * width / 2), round(h * height / 2)
        cx, cy = w // 2, h // 2
        return (cx - half_w, cy - half_h, cx + half_w, cy + half_h)

    return Region(resolve)


def inset_region(region: Region, dx: int, dy: int | None = None) -> Region:
    """Shrink a region on every side (negative values grow it)."""
    dy = dx if dy is None else dy

    def resolve(w: int, h: int, a: tuple[int, int] | None) -> Rect:
        left, top, right, bottom = region.rect(w, h, a)
        return (left + dx, top + dy, right - dx, bottom - dy)

    return Region(resolve)


def union_regions(*regions: Region) -> Region:
    """Bounding box of several regions, resolved against the same frame.

    The bounding box may cover area none of the inputs covered; use separate
    probes when that matters.
    """
    if not regions:
        raise ValueError("union_regions needs at least one region")

    def resolve(w: int, h: int, a: tuple[int, int] | None) -> Rect:
        return union_rect(*(region.rect(w, h, a) for region in regions))

    return Region(resolve)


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
    """Return the highest-scoring match across ``specs``, in client space."""
    roi_gray = roi if roi.ndim == 2 else None
    best: Detection | None = None
    for spec in specs:
        if roi_gray is not None:
            found = matcher.match_gray(roi_gray, spec.name, flip_y=spec.flip_y)
        else:
            found = matcher.match(roi, spec.name, flip_y=spec.flip_y)
        if found is None:
            continue
        rx, ry, score = found
        if best is None or score > best.score:
            best = Detection(left + rx, top + ry, score, spec.state)

    if best is not None and get_settings().debug:
        log.debug(
            "match at (%d,%d) score=%.2f state=%s",
            best.cx,
            best.cy,
            best.score,
            best.state,
        )
    return best


def _run_probe(
    probe: Probe, arr: np.ndarray, anchor: tuple[int, int] | None
) -> tuple[Detection | None, Rect]:
    """Run one probe against a frame; also returns the clamped rect searched."""
    h, w = arr.shape[:2]
    left, top, right, bottom = clamp_rect(probe.region.rect(w, h, anchor), w, h)
    rect: Rect = (left, top, right, bottom)
    if right - left < probe.min_w or bottom - top < probe.min_h:
        return None, rect

    roi = arr[top:bottom, left:right]
    if probe.custom is not None:
        found = probe.custom(roi)
        if found is None:
            return None, rect
        if isinstance(found, Detection):
            return Detection(left + found.cx, top + found.cy, found.score, found.state), rect
        x, y = found[0], found[1]
        return Detection(left + x, top + y), rect

    if probe.matcher is None or not probe.specs:
        return None, rect
    return match_specs(probe.matcher, roi, probe.specs, left=left, top=top), rect


def look(
    region: Region,
    *specs: TemplateSpec,
    matcher: TemplateMatcher,
    min_w: int = 8,
    min_h: int = 8,
) -> Probe:
    """Probe that looks for template variants inside ``region``."""
    return Probe(region=region, specs=tuple(specs), matcher=matcher, min_w=min_w, min_h=min_h)


def detect(
    region: Region,
    detector: DetectorFn,
    *,
    min_w: int = 8,
    min_h: int = 8,
) -> Probe:
    """Probe that runs a custom detector inside ``region``."""
    return Probe(region=region, custom=detector, min_w=min_w, min_h=min_h)


@dataclass(frozen=True)
class ClickTarget:
    """Declarative description of a 'wait for element, then click' step."""

    name: str
    probes: tuple[Probe, ...]
    #: Explicit timeout; when None, ``settings.step_timeout * timeout_multiplier``.
    timeout: float | None = None
    timeout_multiplier: float = 1.0
    #: Cursor glide before the click; ``None`` follows ``settings.click_duration``
    #: (instant by default).
    click_duration: float | None = None
    #: Pause after the click; ``None`` follows ``settings.click_settle``.
    settle: float | None = None
    needs_anchor: bool = False
    anchor_error: str = "no anchor from previous click"
    skip_states: frozenset[str] = frozenset()
    skip_label: str = ""
    #: The log sentence for a successful step, e.g. ``Opened the account switcher``.
    #: A callable sees the detection, so it can count rows or name the element.
    sentence: Sentence = ""
    #: The sentence when the target turned out to be open already.
    skip_sentence: str = ""
    fail_message: str = "target not detected"
    #: What to do when the target is found. ``None`` means "click it" using
    #: ``click_duration``/``settle``; see :func:`click_action`,
    #: :func:`detect_action` and :func:`press_action` for other behaviours.
    action: ActionFn | None = None
    success_message: Callable[[Detection], str] = field(
        default=lambda d: f"clicked ({d.cx},{d.cy}), score={d.score:.2f}"
    )
    on_fail: HookFn | None = None


def click_action(
    duration: float | None = None,
    settle: float | None = None,
    *,
    sentence: str = "",
) -> ActionFn:
    """Action that moves to the element and clicks it (instant unless told to glide)."""

    def act(ctx: Context, found: Detection) -> StepResult:
        click_at_client(ctx, found.cx, found.cy, duration=duration, settle=settle)
        return StepResult(
            True,
            f"clicked ({found.cx},{found.cy}), score={found.score:.2f}",
            sentence=sentence,
        )

    return act


def detect_action(label: str = "detected", *, sentence: str = "") -> ActionFn:
    """Action that only reports the element (no click, no keyboard)."""

    def act(ctx: Context, found: Detection) -> StepResult:
        return StepResult(
            True,
            f"{label} at ({found.cx},{found.cy}), score={found.score:.2f}",
            sentence=sentence,
        )

    return act


def press_action(keys: str, label: str | None = None, *, sentence: str = "") -> ActionFn:
    """Action that types ``keys`` once the element is found."""

    def act(ctx: Context, found: Detection) -> StepResult:
        type_text(ctx, keys)
        return StepResult(
            True,
            label or f"typed {keys!r} at ({found.cx},{found.cy})",
            sentence=sentence,
        )

    return act


def wait_target(
    name: str,
    *probes: Probe,
    timeout: float | None = None,
    timeout_multiplier: float = 1.0,
    needs_anchor: bool = False,
    anchor_error: str = "no anchor from previous click",
    fail_message: str = "target not detected",
    success_label: str = "detected",
    sentence: str = "",
    on_fail: HookFn | None = None,
) -> ClickTarget:
    """A target that waits for an element and reports it without clicking."""
    return ClickTarget(
        name=name,
        probes=tuple(probes),
        timeout=timeout,
        timeout_multiplier=timeout_multiplier,
        needs_anchor=needs_anchor,
        anchor_error=anchor_error,
        fail_message=fail_message,
        action=detect_action(success_label, sentence=sentence),
        on_fail=on_fail,
    )


def _sentence(target: ClickTarget, found: Detection) -> str:
    """The target's log sentence, computed when it needs the detection."""
    return target.sentence(found) if callable(target.sentence) else target.sentence


def _save_failure_frame(ctx: Context, target_name: str, rect: Rect | None) -> None:
    """Persist the frame that failed to match when debug artifacts are on."""
    if not get_settings().debug:
        return
    # Imported lazily: the debug helpers depend on Windows-only capture code.
    from tg_launcher.desktop.debug import save_frame

    save_frame(ctx, f"fail_{target_name}", rect)


def build_click_step(target: ClickTarget) -> Callable[..., StepResult]:
    """Turn a :class:`ClickTarget` into a runner ``Step`` callable: ``fn(ctx, timeout=None)``."""

    def step(ctx: Context, timeout: float | None = None) -> StepResult:
        anchor = ctx.last_click
        if target.needs_anchor and anchor is None:
            return StepResult(False, target.anchor_error)

        if timeout is not None:
            effective_timeout: float | None = timeout
        elif target.timeout is not None:
            effective_timeout = target.timeout
        else:
            effective_timeout = get_settings().step_timeout * target.timeout_multiplier
        searched: list[Rect] = []

        def detect_fn(arr: np.ndarray) -> Detection | None:
            for probe in target.probes:
                found, rect = _run_probe(probe, arr, anchor)
                searched.append(rect)
                if found is not None:
                    return found
            return None

        found = wait_for_visual(ctx.hwnd, detect_fn, timeout=effective_timeout, stable=True)
        if found is None:
            last_rect = searched[-1] if searched else None
            _save_failure_frame(ctx, target.name, last_rect)
            if target.on_fail is not None:
                target.on_fail(ctx, last_rect)
            return StepResult(False, target.fail_message)

        if found.state in target.skip_states:
            # Remember where the element is so anchored probes still work.
            ctx.last_click = (found.cx, found.cy)
            label = target.skip_label or "already open"
            return StepResult(
                True,
                f"{label} at ({found.cx},{found.cy}), score={found.score:.2f}, skipped click",
                sentence=target.skip_sentence,
            )

        ctx.record(f"detection:{target.name}", found)
        if target.action is not None:
            return target.action(ctx, found)

        click_at_client(
            ctx,
            found.cx,
            found.cy,
            duration=target.click_duration,
            settle=target.settle,
        )
        return StepResult(True, target.success_message(found), sentence=_sentence(target, found))

    step.__name__ = f"step_{target.name}"
    step.__qualname__ = f"step_{target.name}"
    return step


#: Alias: a click target is just one kind of visual step.
build_step = build_click_step

__all__ = [
    "ActionFn",
    "ClickTarget",
    "Probe",
    "Region",
    "Sentence",
    "anchored_rect",
    "build_click_step",
    "build_step",
    "centered_rect",
    "click_action",
    "detect",
    "detect_action",
    "fixed_rect",
    "fractional_rect",
    "inset_region",
    "look",
    "match_specs",
    "max_size_rect",
    "press_action",
    "union_regions",
    "wait_target",
    "whole_frame",
]
