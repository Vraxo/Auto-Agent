"""Command-line interface: ``tg-launcher`` / ``python -m tg_launcher``."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tg_launcher import __version__
from tg_launcher.app import recipes
from tg_launcher.core.config import configure, configure_chat, get_settings

log = logging.getLogger("tg_launcher")

EXIT_OK = 0
EXIT_WORKFLOW_FAILED = 1
EXIT_USAGE = 2
EXIT_UNSUPPORTED = 3


LOGGER_NAME = "tg_launcher"

_installed_handlers: list[logging.Handler] = []


#: ``15:16:24.115 INFO message`` — the shape of every line of a run.
LOG_FORMAT = "%(asctime)s %(levelname)s %(message)s"

#: Watching a run you know what day it is; a file read tomorrow does not.
TIME_ONLY = "%H:%M:%S"
WITH_DATE = "%Y-%m-%d %H:%M:%S"


class _RunFormatter(logging.Formatter):
    """Standard log line: local time with milliseconds, level, message."""

    default_msec_format = "%s.%03d"

    def __init__(self, *, dated: bool = True) -> None:
        super().__init__(LOG_FORMAT)
        self.default_time_format = WITH_DATE if dated else TIME_ONLY


def _watching_terminal(stream: object) -> bool:
    """True when ``stream`` is an interactive terminal."""
    isatty = getattr(stream, "isatty", None)
    return bool(callable(isatty) and isatty())


def _formatter_for(stream: object) -> _RunFormatter:
    """Time only on a terminal; the date is added once the run goes to a file."""
    return _RunFormatter(dated=not _watching_terminal(stream))


class _BelowWarning(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno < logging.WARNING


def _color_requested() -> bool | None:
    """What ``TG_COLOR`` asks for, or ``None`` when it does not say."""
    raw = os.environ.get("TG_COLOR")
    if raw is None or not raw.strip():
        return None
    value = raw.strip().lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    return None  # nonsense falls back to "is a terminal watching?"


def use_color(stream: object, *, no_color: bool = False, windows: bool | None = None) -> bool:
    """Decide whether the run log should be coloured.

    Precedence: ``--no-color`` → ``NO_COLOR`` → ``TG_COLOR`` → "is anyone
    watching a terminal?". On Windows the terminal must also be one that
    understands ANSI escapes, which is opt-in per console — hence ``windows``,
    which lets tests say which platform they mean instead of patching
    ``os.name`` (that would turn every ``Path`` into a ``PosixPath``).
    """
    if no_color or os.environ.get("NO_COLOR") is not None:
        return False
    requested = _color_requested()
    if requested is not None:
        return requested
    if not _watching_terminal(stream):
        return False
    if not (os.name == "nt" if windows is None else windows):
        return True
    return any(os.environ.get(name) for name in ("WT_SESSION", "TERM", "ANSICON"))


def configure_logging(verbose: bool = False, quiet: bool = False) -> None:
    """Send informational output to stdout and warnings/errors to stderr.

    Every line gets the same shape — ``15:16:24.115 INFO message`` on a terminal,
    ``2026-12-26 15:16:24.115 INFO message`` once the output is redirected — so a
    run reads, greps and pastes like any other log, and a failure does not switch
    to a different format when it moves to stderr.

    Only the package's own logger is configured, so embedding the launcher in a
    larger program does not hijack that program's logging setup.
    """
    level = logging.WARNING if quiet else (logging.DEBUG if verbose else logging.INFO)
    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)

    for handler in _installed_handlers:
        logger.removeHandler(handler)
    _installed_handlers.clear()

    info_stream = logging.StreamHandler(sys.stdout)
    info_stream.setLevel(level)
    info_stream.addFilter(_BelowWarning())

    error_stream = logging.StreamHandler(sys.stderr)
    error_stream.setLevel(logging.WARNING)

    for handler in (info_stream, error_stream):
        # Decided per stream: `> run.log` keeps the date even when the console did
        # not have one, and stderr can be redirected somewhere else than stdout.
        handler.setFormatter(_formatter_for(handler.stream))
        logger.addHandler(handler)
        _installed_handlers.append(handler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tg-launcher",
        description=(
            "Open Telegram and walk to the account switcher by looking at the "
            "screen — no Telegram API, no credentials, no bot token."
        ),
        epilog=(
            "Environment: TG_PASSCODE, TG_DEBUG, TG_LAUNCH_TIMEOUT, TG_STEP_TIMEOUT, "
            "TG_UNLOCK_TIMEOUT, TG_ACCOUNT, TG_CHAT, TG_CHAT_CLICK, TG_CHAT_BUTTON, "
            "TG_CHAT_TIMEOUT, TG_REWARD_TIMEOUT, TG_CLICK_DURATION, TG_CLICK_SETTLE, "
            "TG_MATCH_THRESHOLD, TG_POLL_INTERVAL, TG_DEBUG_DIR, TG_COLOR."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument(
        "--app",
        choices=recipes.names(),
        default=recipes.names()[0],
        help=f"which recipe to run (default: {recipes.names()[0]})",
    )
    parser.add_argument(
        "--list-apps",
        action="store_true",
        help="list the available recipes and exit",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="detect UI elements and report what would be clicked, without clicking",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="print environment diagnostics and exit",
    )
    parser.add_argument(
        "--list-steps",
        action="store_true",
        help="print the steps of the selected recipe and exit",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="verbose logging plus screenshots of failed matches (TG_DEBUG=1)",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="never colour the run log (NO_COLOR and TG_COLOR also work)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="also log the evidence behind each step (coordinates, scores, timings)",
    )
    parser.add_argument("-q", "--quiet", action="store_true", help="only warnings and errors")
    parser.add_argument(
        "--passcode",
        metavar="PIN",
        help="Telegram local passcode (prefer the TG_PASSCODE environment variable)",
    )
    parser.add_argument(
        "--account",
        type=int,
        metavar="N",
        help="which account row to open, counting from the top (default: 1)",
    )
    parser.add_argument(
        "--chat",
        metavar="NAME",
        help="after the account picker, open this chat instead of the default one (TG_CHAT)",
    )
    parser.add_argument(
        "--no-chat",
        action="store_true",
        help="stop after the account picker instead of opening the chat",
    )
    parser.add_argument(
        "--chat-click",
        choices=("open", "row"),
        help='click the row\'s "Open" button (default) or the row itself',
    )
    parser.add_argument(
        "--chat-button",
        metavar="LABEL",
        help='label of the button inside the row (default: "open")',
    )
    parser.add_argument(
        "--chat-timeout",
        type=float,
        metavar="SECONDS",
        help="how long to wait for the chat to appear (default: 6)",
    )
    parser.add_argument(
        "--reward-timeout",
        type=float,
        metavar="SECONDS",
        help="how long a bot page gets to show the rewards it is scrolled to (default: 20)",
    )
    parser.add_argument(
        "--list-chats",
        action="store_true",
        help="print the chat titles the locator can see in the open Telegram window and exit",
    )
    parser.add_argument(
        "--click-duration",
        type=float,
        metavar="SECONDS",
        help="glide the cursor for this long before each click (default: 0, a jump)",
    )
    parser.add_argument(
        "--click-settle",
        type=float,
        metavar="SECONDS",
        help="pause after each click (default: 0)",
    )
    parser.add_argument(
        "--launch-timeout",
        type=float,
        metavar="SECONDS",
        help="how long to wait for the app window (default: 12)",
    )
    parser.add_argument(
        "--step-timeout",
        type=float,
        metavar="SECONDS",
        help="default timeout for a visual click step",
    )
    parser.add_argument(
        "--unlock-timeout",
        type=float,
        metavar="SECONDS",
        help="how long to wait for the lock screen or main UI",
    )
    parser.add_argument(
        "--debug-dir",
        metavar="PATH",
        help="where to write debug screenshots (default: ./debug)",
    )
    return parser


def _print_doctor() -> int:
    from tg_launcher.app.doctor import exit_code, run_checks

    checks = run_checks()
    for check in checks:
        print(check.render())
    errors = sum(1 for check in checks if check.status == "error")
    warnings = sum(1 for check in checks if check.status == "warn")
    print(f"\n{len(checks)} checks, {errors} failed, {warnings} warnings")
    return exit_code(checks)


def _print_apps() -> int:
    for recipe in recipes.RECIPES:
        print(f"  {recipe.name:<12} {recipe.description}")
    return EXIT_OK


def _print_steps(app: str) -> int:
    try:
        workflow = recipes.build(app)
    except ImportError as exc:  # the recipe needs the Windows-only modules
        log.error("cannot list steps here: %s", exc)
        return EXIT_UNSUPPORTED
    print(f"{app}: {len(workflow.steps)} steps")
    for index, step in enumerate(workflow.steps, start=1):
        requirement = "required" if step.required else "optional"
        retries = f", {step.retries} retries" if step.retries else ""
        print(f"  {index}. {step.name} ({requirement}{retries})")
    return EXIT_OK


def _print_chats(app: str) -> int:
    """Show what the chat locator sees, without clicking anything."""
    from tg_launcher.chats.steps import list_chats
    from tg_launcher.launch.workflow import ensure_app_ready

    try:
        workflow = recipes.build(app)
    except ImportError as exc:
        log.error("cannot look at chats here: %s", exc)
        return EXIT_UNSUPPORTED

    ctx = ensure_app_ready(workflow.app)
    if ctx is None:
        log.error("could not bring %s into view", workflow.app.launcher_name)
        return EXIT_WORKFLOW_FAILED

    titles = list_chats(ctx.hwnd)
    if not titles:
        log.warning(
            "no chat titles found; open a chat list in the app, or run with --debug "
            "to dump the accessibility tree"
        )
        return EXIT_WORKFLOW_FAILED
    print(f"{len(titles)} chat(s) visible:")
    for title in titles:
        print(f"  {title}")
    return EXIT_OK


def _apply_overrides(args: argparse.Namespace) -> None:
    overrides: dict[str, Any] = {}
    # ``--chat ""`` is a way to clear a chat inherited from the environment.
    clear_chat = False
    if args.passcode is not None:
        overrides["passcode"] = args.passcode
        log.warning(
            "--passcode is visible in the process list; prefer the TG_PASSCODE environment variable"
        )
    if args.account is not None:
        overrides["account_index"] = max(1, args.account)
    if args.chat is not None:
        name = args.chat.strip()
        if name:
            overrides["chat"] = name
        else:
            clear_chat = True
    if args.no_chat:
        clear_chat = True
    if args.chat_click is not None:
        overrides["chat_click"] = args.chat_click
    if args.chat_button is not None:
        overrides["chat_button"] = args.chat_button.strip() or "open"
    if args.chat_timeout is not None:
        overrides["chat_timeout"] = max(0.1, args.chat_timeout)
    if args.reward_timeout is not None:
        overrides["reward_timeout"] = max(0.1, args.reward_timeout)
    if args.click_duration is not None:
        overrides["click_duration"] = max(0.0, args.click_duration)
    if args.click_settle is not None:
        overrides["click_settle"] = max(0.0, args.click_settle)
    if args.launch_timeout is not None:
        overrides["launch_timeout"] = max(0.1, args.launch_timeout)
    if args.step_timeout is not None:
        overrides["step_timeout"] = max(0.1, args.step_timeout)
    if args.unlock_timeout is not None:
        overrides["unlock_timeout"] = max(0.1, args.unlock_timeout)
        overrides["unlock_timeout_after_launch"] = max(0.1, args.unlock_timeout)
    if args.debug_dir is not None:
        overrides["debug_dir"] = Path(args.debug_dir).expanduser()
    if args.debug:
        overrides["debug"] = True
    configure(**overrides)
    if clear_chat:
        configure_chat(None)


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point; returns a process exit code."""
    args = build_parser().parse_args(argv)
    configure_logging(verbose=args.verbose or args.debug, quiet=args.quiet)
    _apply_overrides(args)
    if use_color(sys.stdout, no_color=args.no_color):
        configure(color=True)

    if args.doctor:
        return _print_doctor()
    if args.list_apps:
        return _print_apps()
    if args.list_steps:
        return _print_steps(args.app)

    # A missing flag is a usage mistake on any platform, so it is reported before
    # the platform gate turns the run into "this is not Windows".
    if args.app == "rewards" and not get_settings().chat:
        log.error(
            "the rewards workflow opens a chat before it can collect anything: "
            "pass --chat NAME (or set TG_CHAT)"
        )
        return EXIT_USAGE

    if sys.platform != "win32":
        log.error(
            "tg-launcher drives the Windows UI and only runs on Windows "
            "(detected %s). Use --doctor for diagnostics.",
            sys.platform,
        )
        return EXIT_UNSUPPORTED

    if args.list_chats:
        return _print_chats(args.app)

    try:
        workflow = recipes.build(args.app)
        report = workflow.execute(dry_run=args.dry_run)
    except KeyboardInterrupt:
        log.error("interrupted")
        return 130
    except Exception as exc:  # missing optional dependency, unexpected UI state, ...
        log.debug("workflow crashed", exc_info=True)
        log.error("the workflow crashed: %s (run --doctor)", exc)
        return EXIT_WORKFLOW_FAILED
    finally:
        from tg_launcher.desktop.capture import close_capture

        close_capture()

    if not report.outcomes:
        log.error("the workflow never started; run --doctor for details")
        return EXIT_WORKFLOW_FAILED
    return EXIT_OK if report.ok else EXIT_WORKFLOW_FAILED
