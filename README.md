# tg-launcher

Open **Telegram Desktop** and walk to the account switcher by *looking at the screen*.

No Telegram API, no bot token, no credentials, no Telethon session — just Windows
UI automation, template matching and a handful of well-tested heuristics.

```
launch/focus ──▶ unlock (PIN, if locked) ──▶ ☰ menu ──▶ chevron ──▶ first account
```

The recipe is small on purpose, but everything around it is production-shaped:
typed settings, retries, dry runs, structured reports, debug screenshots,
diagnostics, 115 tests, lint and types in CI.

---

## Requirements

| | |
|---|---|
| OS | Windows 10/11 (uses `pywin32` + UI Automation) |
| Python | 3.10 or newer |
| App | Telegram Desktop installed for the current user or all users |

## Install

```powershell
git clone https://github.com/Vraxo/Auto-Agent.git
cd Auto-Agent
python -m venv .venv
.venv\Scripts\activate
pip install -e ".[dev]"      # or: pip install -r requirements.txt
```

Set your Telegram local passcode (never commit it):

```powershell
setx TG_PASSCODE 1234        # takes effect in new shells
```

## Usage

```powershell
python -m tg_launcher                 # do the thing
python automate.py                    # identical, for existing shortcuts
tg-launcher --dry-run                 # report what would be clicked, click nothing
tg-launcher --doctor                  # environment diagnostics
tg-launcher --list-steps              # show the recipe
tg-launcher -v --debug                # verbose logs + screenshots of failed matches
```

| Option | Meaning |
|---|---|
| `--app {telegram}` | which recipe to run (default `telegram`) |
| `--dry-run` | detect UI elements and report, without moving the mouse or typing |
| `--doctor` | check Python, dependencies, templates, Telegram, DPI, settings |
| `--list-steps` | print the steps of the recipe and exit |
| `--debug` | debug logging **and** PNGs of frames that failed to match |
| `-v/--verbose`, `-q/--quiet` | log level |
| `--passcode PIN` | Telegram passcode (prefer `TG_PASSCODE`; the flag is visible in the process list) |
| `--launch-timeout`, `--step-timeout`, `--unlock-timeout` | per-phase timeouts in seconds |
| `--debug-dir PATH` | where debug artifacts go (default `./debug`) |

Exit codes: `0` success, `1` workflow failed / environment problem, `2` bad usage,
`3` not Windows, `130` interrupted.

### Configuration

Everything is environment-driven, so nothing has to be edited in source:

| Variable | Default | Meaning |
|---|---|---|
| `TG_PASSCODE` | `1212` | Telegram local passcode |
| `TG_DEBUG` | `0` | `1` enables debug logging + artifacts |
| `TG_LAUNCH_TIMEOUT` | `12` | seconds to wait for the app window |
| `TG_STEP_TIMEOUT` | `4` | default timeout for a visual click step |
| `TG_UNLOCK_TIMEOUT` | `6` | seconds to wait for lock screen / main UI |
| `TG_MATCH_THRESHOLD` | `0.55` | template score in `[0, 1]` |
| `TG_POLL_INTERVAL` | `0.05` | seconds between screenshots while waiting |
| `TG_DEBUG_DIR` | `./debug` | where debug artifacts are written |

Unknown or out-of-range values fall back to the default instead of crashing.
The passcode is kept out of `repr()`/logs.

## How it works

Each click step is declarative — a *target* is a list of *probes*, and a probe is a
region plus what to look for inside it:

```python
MENU_TARGET = ClickTarget(
    name="menu",
    probes=(
        look(MENU_REGION, MENU_BUTTON, matcher=MATCHER),  # glyph in the top-left
        look(DRAWER_REGION, CHEVRON, CHEVRON_UP, matcher=MATCHER),  # drawer already open
    ),
    skip_states=frozenset({"open"}),  # "already open" → don't click
)
```

The runner then, for every step: waits for the window to be in the foreground →
captures the client area → matches templates at 12 scales → requires the detection
to repeat on two consecutive frames (so animated UI is never clicked mid-flight) →
glides the cursor and clicks → records the click as the anchor for anchored probes.

### Module map

| Layer | Modules | Runs on |
|---|---|---|
| Pure logic | `geometry`, `vision`, `detectors`, `runner`, `steps`, `locator`, `process`, `config` | any OS — unit-tested in CI |
| Windows I/O | `capture`, `mouse`, `windows`, `dpi`, `lockscreen`, `interaction`, `debug` | Windows |
| Recipes | `telegram_steps` (detectors/targets), `telegram_unlock`, `telegram`, `workflow` | mixed |
| UX | `cli`, `doctor`, `__main__` | any OS |

Windows-only imports are lazy or confined to the I/O layer, which is why the
whole orchestration can be exercised on Linux (see *Testing*).

### Detection notes

* **Scale tolerance** — templates are matched at 12 scales from 0.5× to 2×, so a
  100 %/125 %/150 % display scaling does not break matching. Template padding is
  trimmed first, so a glyph captured on one theme still matches on another.
* **Uniform templates are rejected** — a flat template scores a perfect 1.0 on any
  flat region; the matcher refuses templates below a minimum standard deviation.
* **Stability gate** — a detection must repeat on two consecutive frames at almost
  the same position before anything is clicked.
* **Window sanity** — captures are refused for windows that are hidden, minimized,
  cloaked (other virtual desktop) or hung, and the tool re-reveals tray windows.
* **DPI awareness** — the process becomes per-monitor DPI aware before any
  measurement, otherwise logical and physical pixels disagree and clicks land off-target.
* **Lock screen** — recognized by a visual heuristic (accent "Submit" button with
  the passcode underline above and "Log out" below) *and* by UI Automation, whichever
  answers first.

## Debugging

```powershell
tg-launcher --doctor
tg-launcher --dry-run --debug
```

`--debug` writes `debug/<timestamp>_fail_<step>.png` (with the searched region
outlined) and `debug/<timestamp>_account_roi_roi.png`, which usually explains a
failure immediately: wrong theme, drawer still animating, or a changed Telegram layout.

Frequent causes and fixes:

| Symptom | Likely cause | Fix |
|---|---|---|
| "neither menu button nor open drawer detected" | templates predate a Telegram redesign, or the window is too small | recapture `tg_launcher/assets/menu_button.png`, keep the window ≥ 900×700 |
| "PIN entered but lock screen still visible" | wrong passcode | set `TG_PASSCODE` |
| "could not bring it to the foreground" | window is hung or on another virtual desktop | move it to the current desktop / restart Telegram |
| clicks land a few pixels off | process not DPI aware | run `tg-launcher --doctor` and report the DPI line |

## Development

```powershell
pip install -e ".[dev]"
pytest --cov            # fast, deterministic — no Windows required
ruff format .           # formatting
ruff check .            # lint
mypy                    # types
pre-commit install      # optional: run all of the above on commit
```

### Testing without Windows

The test suite installs fake `pywin32` and `uiautomation` modules
(`tests/fake_win32.py`, `tests/fake_uiautomation.py`) that describe a small fake
desktop, then feeds synthetic Telegram frames to the **real** workflow:

* `test_workflow_integration.py` — launches/focuses the window, unlocks with the
  PIN, clicks the menu, the chevron and the account row, and asserts the cursor
  landed inside each element (including the client→screen conversion).
* `test_detectors.py`, `test_telegram_steps.py` — the lock-screen and
  account-row heuristics against synthesized frames, plus the real template assets.
* `test_vision.py` — matching, scaling, flipping, caching and the uniform-template guard.
* `test_runner.py`, `test_steps.py` — retries, optional steps, anchors, skip states,
  clamping, timeouts and failure hooks.

Windows-only modules are excluded from coverage accounting (`pyproject.toml`):
their behaviour is verified on a real desktop, and structurally by the fakes.

CI (`.github/workflows/ci.yml`) runs ruff, mypy and the test suite on Linux **and**
Windows, on Python 3.10 and 3.12.

## Limitations

* One window on the primary monitor; multi-monitor setups with negative coordinates
  are untested.
* Visual heuristics track Telegram Desktop's layout — a major redesign means
  recapturing the two template assets.
* The tool types into the foreground window, so do not use the mouse/keyboard while
  it runs.

## Security

* The passcode is read from the environment (or a flag) and is never logged or written.
* Nothing leaves the machine: no network calls, no Telegram API, no telemetry.
* Debug screenshots can contain chat names; `debug/` is git-ignored — review before sharing.
