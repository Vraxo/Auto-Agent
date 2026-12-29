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
python -m tg_launcher                 # unlock, pick the account, open the chat, collect
python automate.py                    # identical, for existing shortcuts
tg-launcher --dry-run                 # report what would be clicked, click nothing
tg-launcher --doctor                  # environment diagnostics
tg-launcher --list-apps               # which recipes exist
tg-launcher --app telegram --list-steps   # show a recipe's steps
tg-launcher --chat "Another Chat"      # open a different chat instead
tg-launcher --no-chat                  # stop after the account picker
tg-launcher --list-chats                  # what the chat locator can see right now
tg-launcher -v --debug                # verbose logs + screenshots of failed matches
```

| Option | Meaning |
|---|---|
| `--app NAME` | which recipe to run (default `telegram`; see `--list-apps`) |
| `--list-apps` | list the registered recipes and exit |
| `--dry-run` | detect UI elements and report, without moving the mouse or typing |
| `--doctor` | check Python, dependencies, templates, Telegram, DPI, settings |
| `--list-steps` | print the steps of the recipe and exit |
| `--debug` | debug logging **and** PNGs of frames that failed to match |
| `--no-color` | never colour the run log (`NO_COLOR`/`TG_COLOR` also work) |
| `-v/--verbose`, `-q/--quiet` | log level |
| `--account N` | which account row to open, counting from the top (default `1`) |
| `--chat NAME` | after the account picker, open this chat (default `Baraye Azadi App`) |
| `--no-chat` | stop after the account picker; do not open a chat |
| `--chat-click open\|row` | click the row's `Open` button (default) or the row itself |
| `--chat-button LABEL` | label of the button inside the row (default `open`) |
| `--chat-timeout SECONDS` | how long to wait for the chat to appear (default `6`) |
| `--no-rewards` | open the bot's chat but collect nothing from its page |
| `--reward-timeout SECONDS` | how long a bot page gets to show the rewards it is scrolled to (default `20`) |
| `--list-chats` | print the chat titles the locator sees, click nothing |
| `--click-duration SECONDS` | glide the cursor for this long before each click (default `0`: a jump) |
| `--click-settle SECONDS` | pause after each click (default `0`) |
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
| `TG_COLOR` | auto | `1`/`0` forces the run log's colour on or off |
| `TG_LAUNCH_TIMEOUT` | `12` | seconds to wait for the app window |
| `TG_STEP_TIMEOUT` | `4` | default timeout for a visual click step |
| `TG_UNLOCK_TIMEOUT` | `6` | seconds to wait for lock screen / main UI |
| `TG_ACCOUNT` | `1` | which account row to open, counting from the top |
| `TG_CHAT` | `Baraye Azadi App` | chat to open by name after the accounts; an empty value skips that step |
| `TG_CHAT_CLICK` | `open` | `open` presses the row's button, `row` clicks the row |
| `TG_CHAT_BUTTON` | `open` | label of that button |
| `TG_CHAT_TIMEOUT` | `6` | seconds to wait for the chat to show up |
| `TG_REWARDS_CHAT` | `Baraye Azadi App` | the bot whose page the run collects from (empty: never collect) |
| `TG_REWARD_TIMEOUT` | `20` | seconds a bot page gets to show the rewards it is scrolled to |
| `TG_CLICK_DURATION` | `0` | cursor glide per click in seconds; `0` jumps straight there |
| `TG_CLICK_SETTLE` | `0` | pause after each click in seconds |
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
puts the cursor on it and clicks (one jump, no animation) → records the click as
the anchor for anchored probes.

### Composing actions

Steps are cheap to build, so a recipe is written by combining pieces instead of
writing control flow:

```python
from tg_launcher.launch.actions import click_step, sequence, when, with_retries, press_keys
from tg_launcher.desktop.steps import wait_target, fractional_rect, centered_rect
from tg_launcher.unlock.unlock import PasscodeScreen, unlock_step

MY_SCREEN = PasscodeScreen(detector=my_lock_detector, uia_checks=MY_CONTROLS)

steps = [
    unlock_step("unlock", MY_SCREEN),  # generic: screen + I/O
    click_step(MY_MENU_TARGET, retries=1),
    wait_target("main-ui", look(whole_frame(), MY_MAIN_UI)),  # waits, never clicks
    press_keys("{Esc}", name="close-drawer"),
    sequence(
        "open-settings",  # a unit, retried as one
        click_step(SETTINGS_TARGET),
        with_retries(click_step(ADVANCED_TARGET), retries=2),
    ),
    when(click_step(LANGUAGE_TARGET), lambda ctx: ctx.launched),
]
```

| Helper | What it does |
|---|---|
| `to_step(name, fn)` | wrap any callable as a step (escape hatch) |
| `click_step(target)` / `wait_step(target)` | run a `ClickTarget`; `wait_target(...)` builds one that only reports |
| `sequence(name, *steps)` | group steps, stop at the first failure |
| `optional(step)` / `required(step)` / `with_retries(step, n)` | adjust one step |
| `when(step, predicate)` | skip unless the predicate holds |
| `guard(name, predicate, message)` | fail early when a precondition is broken |
| `press_keys(keys)` / `wait_seconds(n)` | keyboard and pauses (dry-run aware) |

A step can also fail *fatally* (`StepResult(fatal=True)`), which stops the run even
for an optional step. The unlock step uses that: if it sees neither the passcode
screen nor the main UI within its timeout, it reports failure and the recipe stops
rather than clicking a button on a window nobody has identified yet. The same goes
for a wrong passcode.

Screens are described, not coded: `PasscodeScreen` says what the passcode screen
looks like (`detector`), which UI Automation controls it has (`uia_checks`), what
"ready" looks like (`main_ui_detector`) and how to dump a UIA tree when neither
matches (`on_unknown`); `UnlockIO` supplies grab/focus/keys/UIA so the logic can
be exercised with fakes. Regions can be described as fractions of the window
(`fractional_rect`, `centered_rect`, `inset_region`, `union_regions`), so layouts
survive resizing. Detection thresholds live in `LockScreenStyle` (defaults in
`DEFAULT_LOCK_SCREEN_STYLE`), so another app's accent colour is a parameter.

Adding an app means adding a folder for its recipe (`build_workflow()`) with one
entry in the registry (`tg_launcher/app/recipes.py`) — the CLI picks it up (`--app`,
`--list-apps`) with no changes to itself.

### Module map

`tg_launcher/` is organised **by feature**: every folder is one feature (or `core/`),
so adding an app means adding a folder and dropping one means deleting a folder —
nothing has to be picked out of a layer shared with everything else.

| Folder | What lives there |
|---|---|
| `core/` | the shared, OS-free engine: `config`, `geometry`, `logfmt`, `runner` (steps/report), `vision` (template matching), `detectors` (frame heuristics) |
| `desktop/` | Windows desktop automation: `capture`, `stream` (a window watched as frames), `windows`, `mouse`, `dpi`, `process`, `locator`, `uia`, `debug`, `interaction`, and `steps` (declarative click targets) |
| `unlock/` | the generic passcode-screen unlock: `unlock` (logic, OS-free) and `lockscreen` (the Windows `UnlockIO`) |
| `chats/` | open a chat by title: `chats` (title matching over UIA snapshots) and `steps` (the step that presses its button) |
| `launch/` | bring an app to the foreground and act on it: `workflow` plus the composable `actions` |
| `rewards/` | collect what a bot hands out: `tree` (the list as the page describes it), `page` (the vision model, for pages that do not), and `steps` (read the list, press the button, check it took, and whether a run opened the right chat) |
| `telegram/` | the Telegram recipe: `recipe` (the recipe itself), `steps` (regions/targets), `unlock` (the passcode screen) and `assets/` (the two templates) |
| `app/` | the entry point: `cli`, `doctor` and the `recipes` registry |

Dependencies only point one way — `core` ← `desktop` ← `unlock`/`chats`/`rewards` ←
`launch` ← `telegram` ← `app` — so a feature can be read on its own. Windows-only imports are
lazy or confined to `desktop/`, `unlock/lockscreen` and `telegram/recipe`, which is
why the whole orchestration can be exercised on Linux (see *Testing*).

### Clicks are instant

The cursor is put on the target and clicked in one step, so a click costs the
0.02 s the app needs to accept the button press and nothing more. Earlier versions
*glided* the cursor (an eased 8–60 position animation, 0.2–0.25 s per click, plus a
0.12–0.22 s settle) because a teleport was thought to be a bot signal and caused
misfires during development. If a target ever stops responding to an instant
click, the glide is one flag away — `--click-duration 0.25 --click-settle 0.12` —
and the visual stability gate (two agreeing frames before acting) still protects
against clicking mid-animation either way.

### Opening a chat by name

The workflow ends by opening **`Baraye Azadi App`**: one step after the account
picker that finds the row whose **title** matches, then clicks the **`Open` button
inside that row** — not the row, which would only select it. `--chat NAME` (or
`TG_CHAT`) opens a different chat, `--no-chat` stops at the account picker. Matching ignores case, padding, invisible
joiners and the Arabic/Persian spelling of the same letters, and a row label that
carries the preview and the date still matches the title alone. Two chats that
start with the same words are told apart by preferring the exact title, and a row
without a button of its own never borrows a neighbour's.

The lookup reads Telegram's **UI Automation tree**, not pixels: the app publishes
the exact title it drew, so themes, fonts and DPI do not matter, and the button
comes with its own rectangle — no template assets to recapture. The step polls
until the chat appears (`--chat-timeout`), and the click jumps instantly like every
other click in this workflow.

A row's action pill is drawn for the row **under the pointer**, and Telegram draws it
without publishing it as a control. So the step does not ask the tree where the pill
is: it hovers the pill's place (flush right, mid-height), re-reads the tree once, and
then **looks at the row's pixels**. A pill is a solid block of a colour the row's
background is not, wider than it is tall, about a third of the row's height — that
shape is found where the app drew it, whatever the theme, font or DPI. The click goes
to the middle of the block that was seen, and `-v` says which rung fired:

```
19:42:35.010 DEBUG the row draws a 69x24 pill at client (441, 942)
19:42:35.026 INFO  Opened the chat "Baraye Azadi App"
19:42:35.026 DEBUG Step 5/5 open_chat "Baraye Azadi App": ok in 0.47s - clicked the 69x24 pill found on screen (fill 0.81) at client (441, 942)
```

Three rungs, tried in that order, and only the last one is geometry:

1. **The pill on screen.** The name still comes from the tree — the app publishes the
   title it drew, exactly — but the point to click is the middle of the block the
   screenshot shows. This is the rung that normally fires.
2. **A published control.** If the app does publish the pill's button after the hover,
   its own rectangle is used; that is also the control `--chat-button` looks for.
3. **A computed point.** Nothing published *and* nothing visible in the pixels: the
   point is flush right, mid-height, and the log owns up to it —
   `nothing published, nothing seen on screen` — so a guess never reads like
   something that was seen.

Vision has blind spots: a pale accent on a light theme, or a row selected *in* the
accent colour, defeats the block test — which is why rungs 2 and 3 exist rather than
a hard failure. It only refuses when the row publishes **other** buttons: clicking
where `Open` would be could press one of those, so the failure names them.

```
ERROR Step 5/5 open_chat "Baraye Azadi App": failed in 1.25s - chat "Baraye Azadi App" is there,
but its row has no "open" button - the row offers "Mute", "Pin" (pass the label you want with
--chat-button, or click the row itself with --chat-click row)
```

The lookup also accepts a pill that is published *over* the row (a sibling of the
list rather than a child of the row): a control with the right label whose rectangle
lies inside the row counts, and a neighbour's pill, lying outside it, never does.
`--list-chats` prints what the locator sees, which is the first thing to run if a
name does not match.

With `--no-chat` the run stops after `first_account`; `-v` adds the note `no chat
requested: stopping after the account picker`, so a shortened run is never mistaken
for a chat that failed to open.

### Collecting the bot's reward

Collecting is not a mode: it is the end of the run. `python -m tg_launcher` unlocks,
picks the account, opens the bot's chat and then takes the reward its page is still
offering — one workflow, one command.

```powershell
python -m tg_launcher                       # ... and collect the reward
python -m tg_launcher --chat "PishikVPN Bot"  # another chat: stops at the chat
python -m tg_launcher --no-rewards          # open the chat, collect nothing
```

Which chat is "the bot" is `TG_REWARDS_CHAT` (default `Baraye Azadi App`). The run
collects only when it opened *that* chat, because the page it is looking at is a
conversation otherwise; set the variable to another title to point it elsewhere, or
to nothing to keep the run to opening the chat. `--chat` with any other name stops
there too, and `-v` says why. `--no-rewards` is the per-run switch for the same
thing.

The page inside Telegram is a web view — no accessibility tree to read — so it is
recognised by its shapes, the way a person recognises it. Two of those shapes carry
the whole model, and neither needs a colour table:

1. **the status icons** — one small mark per card, down the right-hand side, the
   same tile repeated. They give the cards' rows and, from their spacing, each
   card's height: that is how "the first card" is known without reading a word of
   Persian. A page that has not rendered yet has no such column, which is why the
   loading screen reads as "nothing here yet" rather than as a card list.
2. **the button** — the solid pill a card draws while it still has something to
   press. Measured against the card's own background, a filled block scores high
   and a word or a status glyph does not, so "is there a block?" *is* the
   claimed-or-not question.

**The page is asked before it is interpreted.** A Chromium-based web view can publish
its accessibility tree — a role, a name and a rectangle for every element it draws — and
Windows hands that over for free. So the first thing the step does is ask each window,
and when the answer looks like a list (rows of one kind, one width, an even pitch, three
at least) it works from what the page said: no scrolling, no shapes, and a check after
the press that is better evidence than any frame ("that row lost its button"). The same
gate the icon column has to pass is applied to the tree, so a chat that publishes a few
buttons is turned down instead of pressed; a page that stays silent costs one cheap walk
and nothing else. `-v` says which happened: `the page described 4 reward rows in "…"`,
or `the page's tree is not shaped like a list of rewards`.

**But a tree cannot say "there is nothing left to claim".** It answers "which row has a
button?" and cannot answer "has any row, anywhere, got one?" — it publishes the rows the
page has *drawn*, so a row below the fold has no button in it yet, and only the kinds of
control the app names show up at all. So the tree is used for the one thing it is good
at: finding a button without scrolling. When it names rows and no button, the step does
not answer from it — the page goes back to the pixel reader, which scrolls to the list
and looks at it, and only that answer becomes `The daily reward was already claimed`. The
detail gives both readers their say:

```
4 cards on screen and the first of them offered no button in the 3.0s it was watched;
the page described 5 rows
```

so an answer that looks wrong says which two readers agreed on it. It also means a page
that describes itself no longer gets three seconds to produce a button it never had: the
wait belongs to the reader that decides, and that is the pixels.

The step scrolls the way a person would: back to the top first (a card is only "the
first" from up there), then a quarter turn of the wheel at a time, waiting for the page
to stop moving between looks, until the top card is on screen whole. The small step is
the point. A browser scales its scrolling by the wheel delta it is given, so a quarter
notch moves the page a fraction of a card: a card can enter the frame between two looks
but cannot cross it unseen, which is what makes "the first card I can see" the page's
first card. Whole notches, two at a time, were enough to carry the first card out of
frame and leave the second exactly where the first had been — a frame that looks
exactly like a list which simply starts at card two. What the frame shows is the only
input — no page height, no pixel counts. The page is asked to move in a fixed order
and each way of asking is only given up on once a whole round of it has changed
nothing: the wheel at one point at a time (a web view can take the wheel for itself
over a chart, a donut gauge or a canvas, and then every turn at that point does nothing
at all, which looks exactly like a page that will not scroll), then one arrow key, then
two (a page can swallow the wheel outright and still move for the focused document —
and keys are what this project already uses to open Telegram's own menu, so they are
known to land on these windows). **No step moves the page by more than half a card,
ever.** A whole wheel notch is about a card's height, and asking for one — the obvious
way to hurry a page that ignores fractions of a notch — pressed the *second* card in a
live run: the first card left the frame between two looks and the second landed exactly
where it had been. Asking again at a small step is slower, but it cannot lie about
which card came first. The pointer is given a moment to land before the wheel turns, too — a wheel can
otherwise arrive before the window under the pointer has been told about it, and a web
view that is not yet hovered drops it. Then it presses the first card that still
draws a button, and looks again to see whether the card stopped drawing it.

**The page may live in a window of its own.** Telegram gives a bot's mini-app its own
window, and the page is *there* while the window it was opened from keeps showing the
chat. That has to be handled, not ignored: a capture is of a screen region, so a
window hidden behind another cannot be read at all, and every pointer action raises
its own window — which is exactly how the page ends up hidden and unreadable while the
run waits for cards that are on screen somewhere behind. So the app's other windows are
looked at first (roomiest first, each raised before it is read), the chat window last,
and everything — the scroll, the click, the check afterwards — happens in whichever
window the cards were found in. A window that is still opening gets a moment: the chat
is opened first and the page follows it. `-v` logs the windows it considered.

```
19:42:35.010 DEBUG the reward list is in view after 1 scrolls (4 cards)
19:42:35.030 DEBUG clicked the 75x40 button on card 1 at client (66, 128) (press 1 of 3)
19:42:35.240 INFO  Claimed the daily reward
19:42:35.240 DEBUG Step 6/6 claim_rewards: ok in 1.00s - clicked the 75x40 button on card 1 at client (66, 128); the card no longer offers a button
```

The daily reward is the page's first card, so that is the one pressed
(`Claimed the daily reward`), and only that one. The list's other cards draw buttons
that are not claims — *دعوت از دوستان* ("invite friends") opens a share sheet and
leaves its button exactly where it was — so pressing "the next card that offers
something" ends the run with a click that cannot be confirmed. Those cards are read,
never pressed, and the answer says so:

```
INFO the daily reward offers no button in "Baraye Azadi App"; 4 cards on screen, 1 of them offering one, none pressed
```

That line is in the normal log and not only under `-v`, and it names the window on
purpose: a page living in a window of its own and a chat that happens to look tidy are
answered by the same sentence otherwise, and there would be nothing to go on.

**A press is not called dead until it has been tried again.** A button drawn before its
handler is wired, and a press landing while the list is still sliding, both look exactly
like a click that missed. So the button is pressed up to three times, a look apart, each
attempt aimed where the card says it is *now*; only then does the step fail, and the
failure counts the presses (`clicked … 3 times, but the daily reward still offers a
75x40 button`).

**A page that is still loading is watched, not written off.** "The cards are there and
none of them has a button" has two very different causes — every reward really is taken,
or the page has drawn its rows and not yet its buttons — and a single look cannot tell
them apart. So the step gives the page time: as long as the frames keep changing it is
still drawing and keeps going (up to 8 s, or less if `--reward-timeout` says so), and
it is only believed once it has been still for three seconds. A button that appears
late is pressed exactly like one that was there all along, and a page that never offers
anything is reported with the time it was given —
`the page described 4 rewards and none of them offered a button in the 3.0s it was
watched` — so an answer that looks wrong says why it was reached. Nothing changes when
a button is on screen the first time: no waiting, no extra reads.

**The page is watched, not photographed.** A decision taken from one screenshot is a
guess about what happened between screenshots, so while the list is being hunted the
window is grabbed on its own thread (`desktop/stream.py`), the last few seconds kept in a
ring buffer, and every question answered from frames: "has it stopped moving?" is two
frames that agree, not a sleep that hopes the animation is over, and a frame grabbed
*before* a wheel was turned is never read as a page that did not move. Grabbing is cheap
(a few milliseconds a frame); understanding a frame is the expensive part, which is why
the stream only grabs and the analysis happens once per decision. Measured on the real
page, that analysis is now about 30 ms — it was 330 ms — so the run reads the page
instead of waiting on it (0.5 s for a full claim, in the smoke run below).

What a click did not change is not reported as success: if the same card, in its own
place, still offers the same-sized button when the page is read a second and a third
time, the step fails and says which button it pressed and what it still sees. Reading
it more than once is what keeps a card that is still redrawing from being mistaken for
one that ignored the click. A page that comes back *different* is not a failed click
either: a claimed card usually redraws and the cards below slide up, so a button
sitting where the pressed one was belongs to another card. When the step can tell that
much but cannot pin the pressed card down, it says so — `the card redrew afterwards, so
the click could not be confirmed` — instead of calling a click that worked skipped. The step is optional, though: a page that is slow or laid out differently ends
the run as `Skipped claim_rewards (…)` rather than undoing a run that already opened
the bot, and what follows the parenthesis says which of three problems it hit: `the
page never showed a list of rewards` (it scrolled, and no card was ever card-shaped),
`the page would not scroll down` (neither the wheel at any of its four points nor the
arrow keys moved it, so nothing below the fold could be looked at) or `the page could
not be read` (the window never returned a frame at all). A dry run scrolls — the rewards are
below the fold, so it has to — but it never clicks, and says which button it would
have pressed.

### What a run looks like

```
19:23:06.079 INFO Starting tg-launcher 1.6.0 (telegram, 5 steps)
19:23:06.079 INFO Telegram is open
19:23:07.334 INFO Already unlocked
19:23:07.489 INFO Opened the main menu
19:23:07.793 INFO Opened the account switcher
19:23:07.922 INFO Selected account 1 of 3
19:23:08.110 INFO Opened the chat "Baraye Azadi App"
19:23:08.121 INFO Done: 5 steps in 2.0s
```

One line per thing that happened, and none of the numbers that only the program
cares about: no step counter, no duration, no pixel coordinates, no match score.
Those are evidence, not news, so they appear where they are worth reading —
with `-v`, on their own line next to the sentence they belong to:

```
19:23:07.489 INFO  Opened the main menu
19:23:07.489 DEBUG Step 2/5 menu: ok in 0.16s - clicked (134,133), score=0.56
```

and in the line of a step that fails, which keeps its numbers, its place in the
recipe and the reason it broke:

```
19:23:09.000 ERROR Step 3/5 chevron: failed in 0.30s - could not find the account switcher chevron
19:23:09.001 ERROR Failed: stopped at chevron (step 3 of 5) in 3.0s
```

The footer says how far a run got, so a run that stopped early cannot look finished,
and it names what it stopped at. The level carries the outcome, so the line that
explains a broken run is never the one that gets filtered away: `ok` is `INFO`,
`skipped` is `WARNING` (a best-effort step that did not do its job) and `failed` is
`ERROR`. Warnings and errors go to stderr, so `--quiet` shows exactly the lines worth
reading:

```
19:23:09.000 WARNING Step 1/5 unlock: skipped in 1.15s - could not bring the window forward to unlock it
19:23:09.000 ERROR Step 3/5 chevron: failed in 0.30s - could not find the account switcher chevron
19:23:09.001 ERROR Failed: stopped at chevron (step 3 of 5) in 3.0s
```

The console shows the time alone, because you are watching the run right now;
redirect it (`> run.log`) and every line gains the date —
`2026-12-26 19:23:06.079 INFO …` — since a file read tomorrow cannot rely on
"today". Colour marks the status word and the `Done`/`Failed` label only — green
`Done`, yellow `skipped`, red `failed` — and only when a terminal is watching; it is
decoration, never information, so `--no-color` (or `NO_COLOR`, or `TG_COLOR=0`)
turns it off.

### Detection notes

Account rows are found as *bands* separated by the panel background inside the
switcher's left strip, and a band counts as a row only when it holds a **wide,
mostly filled block**: an avatar, or the highlight around the account you are
currently in. That is what keeps a photo avatar, a light avatar and the selected
row from shifting the list — and it is why the header (a small glyph, an "Edit"
label) is not a row. The region starts below the chevron. Rows are numbered from
the top, which is what `--account` refers to; asking for a row that is not there
fails the step instead of clicking a neighbour. Anything below the accounts (such
as an "Add account" row) may still count as a row, but never before them.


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
* **Reward cards** — a card list is a column of the *same* status tile repeated at an
  even pitch, so a word, a spinner or a loading screen never reads as a list; a card's
  button is a solid block against the card's own background, so a glyph or a label
  never reads as a button. Both tests are relative to what surrounds them, which is
  what makes a light theme read exactly like a dark one.
* **Windows of their own** — an app's other windows are found by walking its process's
  top-level windows and keeping the ones that can actually be read (visible, restored,
  not cloaked, big enough), roomiest first. A window that cannot be read is never a
  candidate, because a capture of a covered window silently returns whatever is in
  front of it.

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
| "could not find the menu button" | templates predate a Telegram redesign, or the window is too small | recapture `tg_launcher/telegram/assets/menu_button.png`, keep the window ≥ 900×700 |
| "could not find the account switcher chevron" | the drawer did not open, or the chevron glyph changed | open the drawer by hand and rerun, or recapture `chevron_button.png` |
| "passcode typed but the lock screen is still visible" | wrong passcode | set `TG_PASSCODE` |
| a chat is not found | run `--list-chats` (or `--list-steps`) to see the titles the accessibility tree exposes; `--debug` dumps the tree when the step fails | widen the match with a distinctive fragment of the title, or pass `--chat-button` if the button is not labelled `Open` |
| the chat row "has no \"open\" button" | the row publishes buttons, but not that one — the message names them | pass the real label with `--chat-button "…"`, or click the row itself with `--chat-click row`. A row that publishes *no* buttons is not an error: the step clicks the pill where the app draws it |
| the wrong account opens | the account list is read top to bottom; the click lands on the row, not on a stored "account 1" | pick the row explicitly with `--account N` (the step log says `Selected account 1 of 3`, with the coordinates under `-v`). With `--debug` you also get `debug/*_account_rows.png` — the region with every detected row numbered — and `*account_roi*.png` when the step fails |
| "neither the passcode screen nor the main UI was recognized" | the window shows something the detectors do not know: an update dialog, a light theme, a redesigned layout, or a stale template | leave Telegram open and run `tg-launcher --doctor`: the *window state* line says whether the window looks like the passcode screen, the main UI, or neither; rerun with `--debug` to save the frame (`debug/*unlock-unknown.png`) and log its UIA tree, then recapture the templates or adjust `LockScreenStyle` |
| "its window is out of reach (cloaked by the shell: another virtual desktop …)" | the window lives on another virtual desktop, so Windows refuses to show, focus **or** screenshot it — a *cloaked* window is not merely behind another one | switch to the desktop Telegram is on (or drag it over) and rerun; the run asks the app to surface itself first, which is enough when the window is only in the tray |
| "could not bring it to the foreground" | the window is behind another and refuses the foreground call | rerun; the step briefly taps Alt and retries three times. If it persists, another app is stealing focus |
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
desktop, then feeds synthetic Telegram frames to the **real** workflow
(`tests/fake_page.py` draws a bot's reward page, in a dark and a light palette).
`tests/` mirrors the feature folders, so a feature's tests sit next to the code they
cover:

* `tests/telegram/test_workflow_integration.py` — launches/focuses the window,
  unlocks with the PIN, clicks the menu, the chevron and the account row, and
  asserts the cursor landed inside each element (including the client→screen
  conversion).
* `tests/core/test_detectors.py`, `tests/telegram/test_targets.py` — the lock-screen
  and account-row heuristics against synthesized frames, plus the real template assets.
* `tests/core/test_vision.py` — matching, scaling, flipping, caching and the
  uniform-template guard.
* `tests/core/test_runner.py`, `tests/desktop/test_step_builders.py` — retries,
  optional steps, anchors, skip states, clamping, timeouts, failure hooks, region
  combinators and target actions.
* `tests/rewards/test_page.py` — the page model: which rows are cards (and which
  marks merely look like one), which card offers a button, and that a light theme
  reads the same as a dark one.
* `tests/rewards/test_steps.py` — the claim step against a page that answers the
  wheel: it scrolls, presses the right button, notices a claim the page refused, and
  leaves a page with nothing left alone.
* `tests/desktop/test_stream.py` — the frame stream itself: the buffer's window,
  stillness as two frames that agree, the change a click makes, and a frame grabbed
  before the wheel never being read as a page that did not move. The fake grabber ticks
  at a fixed short interval rather than as fast as it can, so no test races the clock it
  is testing.
* `tests/launch/test_actions.py`, `tests/unlock/test_unlock.py`,
  `tests/app/test_recipes.py` — the composition layer: sequences, conditionals,
  retries, typed keys, and the whole unlock flow against a fake `UnlockIO` — no
  desktop, screenshots or cursor needed.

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
* It cannot follow an app onto another **virtual desktop**: Windows cloaks such a
  window, and a cloaked window cannot be shown, focused or screenshotted from another
  process. The run asks the app to surface itself once (which covers the tray case),
  then says which desktop the window is on instead of pretending to have found it.
* Chat lookup needs the app's accessibility tree; an app that publishes no control
  names cannot be searched this way (run `--list-chats` to check). The default
  chat name is Telegram-specific; use `--chat`/`TG_CHAT` for anything else.

## Security

* The passcode is read from the environment (or a flag) and is never logged or written.
* Nothing leaves the machine: no network calls, no Telegram API, no telemetry.
* Debug screenshots can contain chat names; `debug/` is git-ignored — review before sharing.
