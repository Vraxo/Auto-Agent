"""Tests for the frame stream: a window watched, instead of photographed.

The fake grabber hands out scripted frames, so the stream can be tested for what
it is — a ring buffer, a still detector and a change detector — without a window,
without racing the thread that does the grabbing, and without a sleep long enough to
make the suite slow.
"""

from __future__ import annotations

import time

import numpy as np

from tg_launcher.desktop import stream as frames


def _frame(colour: int = 0, size=(40, 60)) -> np.ndarray:
    frame = np.zeros((size[0], size[1], 3), dtype=np.uint8)
    frame[:] = colour
    return frame


def _scripted(*images, repeat_last: bool = True):
    """A grabber that hands out the scripted frames, then repeats the last one."""
    queue = list(images)

    def grab(hwnd: int) -> np.ndarray | None:
        return queue.pop(0) if queue else images[-1] if repeat_last else None

    return grab


def _a_stream(**kwargs) -> frames.FrameStream:
    # A short interval rather than none: the grabbing thread has to yield the
    # interpreter, or on a two-core runner it starves the test that is watching it
    # and the frame the test waits for arrives after its deadline.
    kwargs.setdefault("interval", 0.002)
    return frames.FrameStream(4242, **kwargs)


def test_two_frames_that_differ_across_the_page_have_moved() -> None:
    assert frames.moved(_frame(0), _frame(200))
    assert not frames.moved(_frame(0), _frame(0))
    # A caret or a spinner touches a few pixels; a scroll moves the page.
    flicker = _frame(0)
    flicker[10:12, 10:12] = 200
    assert not frames.moved(_frame(0), flicker)
    # A window that showed nothing has not moved, however often it is asked.
    assert not frames.moved(np.zeros((0, 0, 3), np.uint8), np.zeros((0, 0, 3), np.uint8))
    assert frames.moved(_frame(), _frame(size=(41, 60)))


def test_it_keeps_the_frames_it_has_seen() -> None:
    grab = _scripted(_frame(0), _frame(10), _frame(20))
    with _a_stream(grab=grab) as stream:
        assert _wait(stream, lambda: stream.grabs >= 3)
        newest = stream.latest()
        assert newest is not None and newest.hwnd == 4242
        assert int(newest.image.mean()) >= 0
        assert stream.frames()


def test_without_a_stream_the_buffer_keeps_only_the_last_minute_of_screen() -> None:
    """Twenty milliseconds of screen at one grab per fifty is two frames, no more."""
    grab = _scripted(_frame(0), _frame(1), _frame(2), _frame(3), _frame(4))
    with _a_stream(grab=grab, interval=0.05, keep=0.02) as stream:
        assert _wait(stream, lambda: stream.grabs >= 5)
        # keep/interval is under one frame, floored at two.
        assert len(stream.frames()) == 2


def test_a_window_that_shows_nothing_is_not_an_error() -> None:
    def covered(hwnd: int) -> np.ndarray | None:
        return None

    with _a_stream(grab=covered) as stream:
        assert _wait(stream, lambda: stream.misses >= 3)
        assert stream.latest() is None
        assert stream.age() is None


def test_a_grab_that_raises_does_not_take_the_stream_down() -> None:
    calls = {"n": 0}

    def flaky(hwnd: int) -> np.ndarray | None:
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("the window went away")
        return _frame(7)

    with _a_stream(grab=flaky) as stream:
        assert _wait(stream, lambda: stream.latest() is not None), "it never recovered"


def test_it_waits_for_the_page_to_stop_moving() -> None:
    """Two frames that agree are the only proof a scroll has finished."""
    grab = _scripted(_frame(0), _frame(120), _frame(240), _frame(240), _frame(240))
    with _a_stream(grab=grab) as stream:
        still = stream.wait_until_still(limit=1.0)
        assert still is not None
        # It waited for the settle, not for the first frame it saw.
        assert int(still.image.mean()) == 240


def test_waiting_for_stillness_gives_up_with_the_newest_frame() -> None:
    """A page that never stops moving is reported, not waited on forever."""
    pattern = {"n": 0}

    def always_moving(hwnd: int) -> np.ndarray:
        pattern["n"] += 1
        return _frame((pattern["n"] * 37) % 255)

    with _a_stream(grab=always_moving) as stream:
        started = time.monotonic()
        newest = stream.wait_until_still(limit=0.05)
        spent = time.monotonic() - started

    # It waited out the limit instead of calling the first pair still.
    assert spent >= 0.05
    # What it returned is a frame it actually took ...
    assert newest is not None
    assert any(frame is newest for frame in stream.frames())
    # ... from the end of the wait, not from the start of it.
    age = stream.age()
    assert age is not None and age < 0.2


def test_it_notices_the_screen_change_a_click_made() -> None:
    state = {"clicked": False}

    def grab(hwnd: int) -> np.ndarray:
        return _frame(180 if state["clicked"] else 20)

    with _a_stream(grab=grab) as stream:
        before = _wait(stream, lambda: stream.latest())
        assert before is not None
        state["clicked"] = True
        changed = stream.wait_for_change(before, timeout=1.0)
        assert changed is not None
        assert int(changed.image.mean()) == 180


def test_a_click_that_changed_nothing_returns_nothing() -> None:
    """The honest answer to "did that work?" is sometimes "no, and I waited"."""
    with _a_stream(grab=_scripted(_frame(20))) as stream:
        before = _wait(stream, lambda: stream.latest())
        assert before is not None
        assert stream.wait_for_change(before, timeout=0.05) is None


def test_frames_can_be_asked_for_by_time() -> None:
    grab = _scripted(_frame(0), _frame(30), _frame(60))
    with _a_stream(grab=grab) as stream:
        first = _wait(stream, lambda: stream.latest())
        assert first is not None
        assert _wait(stream, lambda: len(stream.frames()) >= 3)
        newer = stream.since(first.at)
        assert newer and newer[0].at >= first.at


def test_a_frame_from_before_the_wheel_is_not_read_as_a_still_page() -> None:
    """The frame to read is one grabbed after the action, never one from before it.

    This is the bug the stream exists to remove: a look taken before the wheel's
    frame arrived shows the page from before the scroll, and "it did not move"
    concluded from it is simply wrong.
    """
    state = {"colour": 20}

    def grab(hwnd: int) -> np.ndarray:
        return _frame(state["colour"])

    with _a_stream(grab=grab) as stream:
        assert _wait(stream, lambda: stream.latest()) is not None
        state["colour"] = 160
        since = time.monotonic()
        still = stream.wait_until_still(since=since, limit=1.0)
        assert still is not None
        assert still.at >= since
        assert int(still.image.mean()) == 160


def test_waiting_for_stillness_without_a_new_frame_says_so() -> None:
    """A window that stopped painting cannot vouch for the page: no frame, no answer."""
    with _a_stream(grab=_scripted(_frame(30))) as stream:
        assert _wait(stream, lambda: stream.latest()) is not None
        later = time.monotonic() + 0.5  # a moment no frame has reached yet
        assert stream.wait_until_still(since=later, limit=0.05) is None


def test_the_thread_stops_when_the_block_ends() -> None:
    with _a_stream(grab=_scripted(_frame(1))) as stream:
        assert _wait(stream, lambda: stream.grabs >= 1)
    grabs = stream.grabs
    assert stream.latest() is not None  # the buffer survives
    assert stream._thread is None
    # Nothing is still grabbing behind the test's back.
    assert stream.grabs == grabs


def _wait(stream: frames.FrameStream, condition, timeout: float = 2.0):
    """Spin the stream's own thread forward until ``condition`` holds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.002)
    return condition()
