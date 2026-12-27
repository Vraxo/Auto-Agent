"""Runtime configuration.

Every tunable lives in one immutable :class:`Settings` object that is built
from environment variables, so behaviour can be changed without editing code:

===========================  =======================================
Environment variable         Meaning
===========================  =======================================
``TG_PASSCODE``              Telegram local passcode (default ``1212``)
``TG_DEBUG``                 ``1`` enables debug logging + artifacts
``TG_COLOR``                 ``1``/``0`` forces the run log's colour on or off
``TG_LAUNCH_TIMEOUT``        Seconds to wait for the app window
``TG_STEP_TIMEOUT``          Default timeout for a visual click step
``TG_UNLOCK_TIMEOUT``        Seconds to wait for lock screen / main UI
``TG_ACCOUNT``               Which account row to open (1 = first, default)
``TG_CLICK_DURATION``        Glide time per click in seconds (default 0 = jump)
``TG_CLICK_SETTLE``          Pause after a click in seconds (default 0)
``TG_CHAT``                  Chat to open by name (default: the workflow's chat)
``TG_CHAT`` (empty)          Skip the chat step, stop after the accounts
``TG_CHAT_CLICK``            ``open`` (the row's button) or ``row`` (default ``open``)
``TG_CHAT_BUTTON``           Label of the button inside the row (default ``open``)
``TG_CHAT_TIMEOUT``          Seconds to wait for the chat to appear
``TG_MATCH_THRESHOLD``       Template match score in ``[0, 1]``
``TG_POLL_INTERVAL``         Seconds between screenshots while waiting
``TG_DEBUG_DIR``             Where debug artifacts are written
===========================  =======================================

Read settings through :func:`get_settings`; the CLI uses :func:`configure` to
apply command-line overrides.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

DEFAULT_PASSCODE = "1212"

#: The chat this workflow exists to open. Override with ``--chat``/``TG_CHAT``,
#: or turn the step off with ``--no-chat`` (``TG_CHAT=`` with an empty value).
DEFAULT_CHAT = "Baraye Azadi App"

#: ``tg_launcher/core/config.py`` → the repository root (or ``site-packages`` once
#: installed), so the default artifacts stay next to the checkout, never inside the package.
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _env_bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(
    env: Mapping[str, str],
    key: str,
    default: float,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if minimum is not None and value < minimum:
        return default
    if maximum is not None and value > maximum:
        return default
    return value


def _env_int(
    env: Mapping[str, str],
    key: str,
    default: int,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if minimum is not None and value < minimum:
        return default
    if maximum is not None and value > maximum:
        return default
    return value


def _env_chat(env: Mapping[str, str]) -> str | None:
    """``TG_CHAT`` unset → the workflow's chat; set but empty → no chat at all."""
    raw = env.get("TG_CHAT")
    if raw is None:
        return DEFAULT_CHAT
    name = raw.strip()
    return name or None


def _env_rewards_chat(env: Mapping[str, str]) -> str | None:
    """``TG_REWARDS_CHAT`` unset → the reward bot; set but empty → never collect."""
    raw = env.get("TG_REWARDS_CHAT")
    if raw is None:
        return DEFAULT_CHAT
    return raw.strip() or None


def _env_text(env: Mapping[str, str], key: str, default: str | None) -> str | None:
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    return raw.strip()


def _env_choice(env: Mapping[str, str], key: str, default: str, choices: tuple[str, ...]) -> str:
    raw = env.get(key)
    if raw is None:
        return default
    value = raw.strip().lower()
    return value if value in choices else default


def _env_path(env: Mapping[str, str], key: str, default: Path) -> Path:
    raw = env.get(key)
    if raw is None or not raw.strip():
        return default
    return Path(raw).expanduser()


def default_start_menu_programs(env: Mapping[str, str] | None = None) -> Path:
    """Per-user Start Menu Programs folder (``%APPDATA%`` based)."""
    env = os.environ if env is None else env
    return Path(env.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


def all_users_start_menu_programs(env: Mapping[str, str] | None = None) -> Path:
    """Machine-wide Start Menu Programs folder (``%ProgramData%`` based)."""
    env = os.environ if env is None else env
    return Path(env.get("ProgramData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"


@dataclass(frozen=True)
class Settings:
    """Resolved configuration for one run."""

    # Secret: kept out of repr/log output on purpose.
    passcode: str = field(default=DEFAULT_PASSCODE, repr=False)

    debug: bool = False
    debug_dir: Path = _REPO_ROOT / "debug"
    #: Colour the run log; enabled by the CLI only when a terminal is watching.
    color: bool = False

    launch_timeout: float = 12.0
    step_timeout: float = 4.0
    unlock_timeout: float = 6.0
    unlock_timeout_after_launch: float = 6.0
    unlock_timeout_warm: float = 2.5

    #: Which account row to open, counting from the top (1 = first).
    account_index: int = 1

    #: Chat to open by name after the account picker; ``None`` stops there.
    chat: str | None = DEFAULT_CHAT
    #: Label of the button inside the chat row ("Open" in Telegram's list).
    chat_button: str = "open"
    #: What to click once the row is found: that button, or the row itself.
    chat_click: str = "open"
    #: Seconds to wait for the chat to show up in the list.
    chat_timeout: float = 6.0
    #: The bot whose page hands out the rewards, by chat title. The run collects
    #: only when it opens this chat; ``None`` keeps the run to opening the chat.
    rewards_chat: str | None = DEFAULT_CHAT
    #: Seconds a bot page gets to show the rewards it is scrolled to.
    reward_timeout: float = 20.0

    #: Cursor glide per click, in seconds; 0 jumps straight to the target.
    click_duration: float = 0.0
    #: Pause after a click, in seconds (the next step waits for its own target).
    click_settle: float = 0.0

    match_threshold: float = 0.55
    min_template_std: float = 3.0
    poll_interval: float = 0.05
    stable_tolerance: float = 4.0

    start_menu_programs: Path = field(default_factory=default_start_menu_programs)
    all_users_start_menu_programs: Path = field(default_factory=all_users_start_menu_programs)

    @property
    def using_default_passcode(self) -> bool:
        return self.passcode == DEFAULT_PASSCODE

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        return cls(
            passcode=env.get("TG_PASSCODE") or DEFAULT_PASSCODE,
            debug=_env_bool(env, "TG_DEBUG", False),
            debug_dir=_env_path(env, "TG_DEBUG_DIR", _REPO_ROOT / "debug"),
            launch_timeout=_env_float(env, "TG_LAUNCH_TIMEOUT", 12.0, minimum=0.1),
            step_timeout=_env_float(env, "TG_STEP_TIMEOUT", 4.0, minimum=0.1),
            unlock_timeout=_env_float(env, "TG_UNLOCK_TIMEOUT", 6.0, minimum=0.1),
            account_index=_env_int(env, "TG_ACCOUNT", 1, minimum=1, maximum=99),
            chat=_env_chat(env),
            chat_button=_env_text(env, "TG_CHAT_BUTTON", "open") or "open",
            chat_click=_env_choice(env, "TG_CHAT_CLICK", "open", ("open", "row")),
            chat_timeout=_env_float(env, "TG_CHAT_TIMEOUT", 6.0, minimum=0.1, maximum=120.0),
            rewards_chat=_env_rewards_chat(env),
            reward_timeout=_env_float(env, "TG_REWARD_TIMEOUT", 20.0, minimum=0.1, maximum=300.0),
            click_duration=_env_float(env, "TG_CLICK_DURATION", 0.0, minimum=0.0, maximum=5.0),
            click_settle=_env_float(env, "TG_CLICK_SETTLE", 0.0, minimum=0.0, maximum=5.0),
            match_threshold=_env_float(env, "TG_MATCH_THRESHOLD", 0.55, minimum=0.0, maximum=1.0),
            poll_interval=_env_float(env, "TG_POLL_INTERVAL", 0.05, minimum=0.01),
            start_menu_programs=default_start_menu_programs(env),
            all_users_start_menu_programs=all_users_start_menu_programs(env),
        )

    def with_overrides(self, **overrides: Any) -> Settings:
        """Return a copy with the given fields replaced (``None`` ignored)."""
        clean = {k: v for k, v in overrides.items() if v is not None}
        return replace(self, **clean)

    def with_chat(self, name: str | None) -> Settings:
        """Open ``name`` after the accounts, or nothing at all for ``None``.

        Settings ignore ``None`` overrides, so turning the chat step *off* needs
        its own method rather than ``with_overrides(chat=None)``.
        """
        return replace(self, chat=name)

    def with_rewards_chat(self, name: str | None) -> Settings:
        """Collect from ``name``'s page, or from no page at all for ``None``."""
        return replace(self, rewards_chat=name)


_settings: Settings = Settings.from_env()


def get_settings() -> Settings:
    """The settings currently in effect."""
    return _settings


def set_settings(settings: Settings) -> Settings:
    """Replace the settings currently in effect."""
    global _settings
    _settings = settings
    return _settings


def configure(**overrides: Any) -> Settings:
    """Apply overrides on top of the environment-derived settings."""
    return set_settings(get_settings().with_overrides(**overrides))


def configure_rewards_chat(name: str | None) -> Settings:
    """Collect from ``name``'s page, or stop collecting for ``None``."""
    return set_settings(get_settings().with_rewards_chat(name))


def configure_chat(name: str | None) -> Settings:
    """Choose the chat to open after the accounts (``None`` = stop there)."""
    return set_settings(get_settings().with_chat(name))


def reset_settings() -> Settings:
    """Re-read environment variables (mainly useful for tests)."""
    return set_settings(Settings.from_env())
