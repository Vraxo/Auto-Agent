"""A window's screen as a stream, not a series of one-off screenshots.

Every decision made from a single grab is a guess about what happened between the
grabs: a page still travelling when it was read, a click whose effect was checked
too early, a scroll that moved further than the step expected. Watching instead
answers those questions from frames — the page stopped because two frames agree,
the click did something because the frame changed, the list moved because it can
be seen moving — and it answers them *after* the fact, from the last few seconds,
without the caller having to sleep and hope.

Grabbing is cheap: a client area of a page-sized window takes a few milliseconds,
while interpreting one measured 30 ms even after the detector was made eleven
times faster. So the stream grabs on its own thread at a modest rate and keeps a
short ring buffer, and the expensive part — understanding a frame — stays on the
caller's side, done once per decision instead of once per frame.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

log = logging.getLogger(__name__)

#: Seconds between grabs. Fast enough to see a page come to rest, slow enough to
#: leave the machine's cores to the run itself.
INTERVAL = 0.04
#: Seconds of screen to keep, so "what did it look like just before the click?"
#: can still be answered.
KEEP = 4.0
#: Mean pixel change that counts as "the screen moved" rather than flickered. A
#: scroll shifts most of a page by most of its pixels; a spinner or a caret does
#: not come near this.
MOVED = 2.0


@dataclass(frozen=True)
class Frame:
    """One grabbed picture of a window's client area."""

    hwnd: int
    image: np.ndarray
    #: ``time.monotonic()`` when the grab *began*, so frames can be asked for by
    #: time ("everything since this click"). Taken before the pixels are read on
    #: purpose: a grab that was already in flight when the wheel turned shows the
    #: screen from before it, and a frame stamped after its own pixels would claim
    #: to be newer than what it shows — exactly the mistake ``since`` exists to
    #: prevent.
    at: float


def moved(before: np.ndarray, after: np.ndarray, threshold: float = MOVED) -> bool:
    """Whether two frames show a screen that moved, rather than one that flickered.

    Two frames that differ across most of their pixels have moved. Comparing them
    costs a fraction of a millisecond on a page-sized frame, so it can be asked of
    every pair in the buffer without thinking about it.
    """
    if before.shape != after.shape:
        return True
    if not before.size:  # nothing to compare: a window that showed no frame
        return False
    delta = np.abs(before.astype(np.int16) - after.astype(np.int16))
    return float(delta.mean()) > threshold


def _default_grab(hwnd: int) -> np.ndarray | None:
    """Grab a client area, resolving the capture module now rather than at import.

    Kept lazy on purpose: this module has to import on any platform (and in tests
    that never touch a window), while ``capture`` reaches for ``win32gui``.
    """
    from tg_launcher.desktop import capture

    return capture.grab_client_rgb(hwnd)


class FrameStream:
    """Grabs one window's client area in the background and keeps the last seconds.

    Use it as a context manager; the thread stops with the block::

        with FrameStream(hwnd) as stream:
            stream.wait_until_still(limit=1.0)
            click()
            changed = stream.wait_for_change(timeout=2.0)

    A grab that fails (the window is covered, hidden or gone) is not an error: the
    stream simply has no new frame, and ``latest()`` keeps returning the last one
    it saw. Callers decide what an old frame means — ``age()`` says how old it is.
    """

    def __init__(
        self,
        hwnd: int,
        *,
        interval: float = INTERVAL,
        keep: float = KEEP,
        threshold: float = MOVED,
        grab: Callable[[int], np.ndarray | None] | None = None,
    ) -> None:
        self.hwnd = hwnd
        self.interval = interval
        self.threshold = threshold
        self._grab = grab or _default_grab
        self._frames: deque[Frame] = deque(maxlen=max(2, int(keep / max(interval, 1e-3))))
        self._condition = threading.Condition()
        self._thread: threading.Thread | None = None
        self._running = threading.Event()
        self._grabs = 0
        self._misses = 0

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> FrameStream:
        """Begin grabbing; safe to call twice."""
        with self._condition:
            if self._thread is not None:
                return self
            self._running.set()
            self._thread = threading.Thread(
                target=self._run, name=f"frame-stream-{self.hwnd}", daemon=True
            )
            self._thread.start()
        return self

    def stop(self) -> None:
        """Stop grabbing and wait for the thread to finish."""
        with self._condition:
            thread, self._thread = self._thread, None
            self._running.clear()
            self._condition.notify_all()
        if thread is not None:
            thread.join(timeout=2.0)

    def __enter__(self) -> FrameStream:
        return self.start()

    def __exit__(self, *_exc: object) -> None:
        self.stop()

    def _run(self) -> None:
        while self._running.is_set():
            started = time.monotonic()
            try:
                image = self._grab(self.hwnd)
            except Exception as exc:  # a stream must never take a run down
                log.debug("frame grab failed in window %s: %s", self.hwnd, exc)
                image = None
            with self._condition:
                if image is None:
                    self._misses += 1
                else:
                    if image.size:
                        self._frames.append(Frame(self.hwnd, image, started))
                    self._grabs += 1
                self._condition.notify_all()
            spent = time.monotonic() - started
            time.sleep(max(0.0, self.interval - spent))

    # -- frames ------------------------------------------------------------

    @property
    def grabs(self) -> int:
        """How many frames it has actually seen (a grab that failed is not one)."""
        return self._grabs

    @property
    def misses(self) -> int:
        """How many grabs came back empty — a covered window, a closed one."""
        return self._misses

    def latest(self) -> Frame | None:
        """The newest frame, or ``None`` if the stream has not seen one yet."""
        with self._condition:
            return self._frames[-1] if self._frames else None

    def since(self, moment: float) -> list[Frame]:
        """Every frame grabbed at or after ``moment`` (``time.monotonic()``)."""
        with self._condition:
            return [frame for frame in self._frames if frame.at >= moment]

    def frames(self) -> list[Frame]:
        """The whole buffer, oldest first."""
        with self._condition:
            return list(self._frames)

    def age(self) -> float | None:
        """Seconds since the newest frame, or ``None`` if there is none."""
        newest = self.latest()
        return None if newest is None else time.monotonic() - newest.at

    # -- waiting -----------------------------------------------------------

    def _reference(self, after: Frame | np.ndarray | None) -> Frame | None:
        """Read a bare image as "the screen looked like this" at an unknown time."""
        if after is None or isinstance(after, Frame):
            return after
        return Frame(self.hwnd, after, 0.0)

    def _next(
        self, after: Frame | None, deadline: float, since: float | None = None
    ) -> Frame | None:
        """Wait for a frame newer than ``after``; ``None`` if none arrives in time.

        ``since`` is the moment the caller acted (a wheel turned, a button
        pressed): a frame grabbed before it shows the screen from before the act,
        and reading it would answer a question about the past. Waiting for a frame
        *at or after* that moment is what stops the caller from concluding "nothing
        happened" from a picture taken too early.
        """
        with self._condition:
            while True:
                fresh = self._fresh(after, since)
                if fresh is not None:
                    return fresh
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    # No frame this fresh exists: an honest "I did not see it",
                    # never a picture from before the caller acted.
                    return None
                self._condition.wait(min(remaining, self.interval * 2))

    def _fresh(self, after: Frame | None, since: float | None) -> Frame | None:
        """The newest frame that is both newer than ``after`` and not older than ``since``."""
        for frame in reversed(self._frames):
            if since is not None and frame.at < since:
                return None
            if after is None or frame.at > after.at:
                return frame
        return None

    def wait_until_still(
        self,
        after: Frame | np.ndarray | None = None,
        *,
        since: float | None = None,
        limit: float = 0.9,
        threshold: float | None = None,
    ) -> Frame | None:
        """Wait until two frames in a row agree, then return the newest.

        This is what a scroll needs: the frame to read is the one the page came to
        rest at, and "at rest" is not a sleep long enough for most animations — it
        is two frames that stopped differing. ``since`` is when the wheel was
        turned, so a frame from before the scroll is never mistaken for a page
        that did not move. A page that never stops moving is returned as it is
        when the time is up; a stream with nothing fresh to offer returns ``None``.
        """
        limit = max(0.0, limit)
        threshold = self.threshold if threshold is None else threshold
        deadline = time.monotonic() + limit
        previous = self._reference(after)
        if previous is None:
            previous = self.latest()
        newest: Frame | None = None
        while True:
            fresh = self._next(previous, deadline, since)
            if fresh is None:
                return newest
            newest = fresh
            if previous is not None and not moved(previous.image, fresh.image, threshold):
                return fresh
            if time.monotonic() >= deadline:
                return fresh
            previous = fresh

    def wait_for_change(
        self,
        after: Frame | np.ndarray | None = None,
        *,
        since: float | None = None,
        timeout: float = 2.0,
        threshold: float | None = None,
    ) -> Frame | None:
        """Wait for the screen to change from ``after`` and return the new frame.

        The other half of a click: instead of sleeping and reading once, watch
        until something happens — and know the difference between "it changed"
        and "nothing happened for two seconds", which is the only honest way to
        call a press dead.
        """
        timeout = max(0.0, timeout)
        threshold = self.threshold if threshold is None else threshold
        deadline = time.monotonic() + timeout
        previous = self._reference(after)
        if previous is None:
            return self._next(None, deadline, since)
        while True:
            fresh = self._next(previous, deadline, since)
            if fresh is None:
                return None
            if moved(previous.image, fresh.image, threshold):
                return fresh
            previous = fresh


__all__ = ["INTERVAL", "KEEP", "MOVED", "Frame", "FrameStream", "moved"]
