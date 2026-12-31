# Changelog

All notable changes to this project are documented here. The format loosely
follows [Keep a Changelog](https://keepachangelog.com/), and the project aims at
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

* **The page is asked to describe itself before it is interpreted.** A Chromium-based
  web view can publish its accessibility tree — role, name and rectangle for every
  element — and Windows hands it over for free. `rewards/tree.py` reads it, applies the
  same gate the icon column has to pass (rows of one kind, one width, an even pitch,
  three at least) and, when it passes, claims without scrolling at all and checks the
  press against the page's own account of the row. A tree that is not a list is turned
  down rather than pressed, and a page that publishes nothing is read from its pixels
  exactly as before. `-v` says which happened.
* **The screen is watched, not photographed.** `desktop/stream.py` grabs a window's
  client area on its own thread, keeps the last few seconds in a ring buffer, and
  answers "has it stopped moving?", "did the click change anything?" and "what did it
  look like just before?" from frames. The rewards hunt settles on two frames that
  agree instead of sleeping, and never reads a frame grabbed before the wheel turned.
* **The run ends by collecting the bot's reward.** Opening the bot's chat is no
  longer the last thing a run does: once the page is up, the run scrolls to the
  rewards and takes the one still on offer, in the same single command. Which chat is
  the bot is `TG_REWARDS_CHAT` (default `Baraye Azadi App`); a run that opened any
  other chat stops at the chat, and `-v` says why. Setting the variable to nothing,
  or passing `--no-rewards`, turns collecting off for that run. The page inside Telegram is a web view, so there is
  no accessibility tree to read: it is
  recognised by its shapes instead. A column of the *same* status tile repeated at an
  even pitch gives the cards' rows and their height — that is how the page's first
  card is known without reading a word of its Persian title — and a solid pill against
  the card's own background is the button a card offers while it still has something
  to press. The step wheels back to the top, then one nudge at a time, looking after
  each, until the first card is on screen whole; presses its button; and looks again
  to check the card stopped offering one. `Claimed the daily reward` and
  `The daily reward was already claimed` are the sentences, and a click that changed
  nothing is a failure that names the button it pressed rather than a claim it cannot
  back up. Only the daily reward is pressed: the list's other cards draw buttons that
  claim nothing — an invite card's opens a sheet and stays where it is — which is what
  the 11:14 run below turned up. A dry run scrolls (the rewards are below the fold) but
  never clicks. It is a step of the Telegram workflow, so `--list-steps` shows it and
  `--dry-run` reports it; `--reward-timeout`/`TG_REWARD_TIMEOUT` bounds how long the
  page gets to render. Reusable pieces: `rewards/page.py` (the page
  model), `core/detectors.components` (now public, shared with the chat pill) and
  `desktop.interaction.scroll_at_client` (the wheel, at a point).

### Fixed

* **A bigger wheel step pressed the second card.** The latest live run scrolled the page
  — and then clicked the second reward, not the daily one. The ladder of ways to move
  the page had grown a rung that turned the wheel a whole notch, which is about a card's
  height, so the first card could leave the frame between two looks and the second card
  land exactly where it had been: the frame then reads as a list whose first card simply
  is the second one, and the step presses it. That rung is gone; no step may move the
  page by more than half a card (a quarter notch, one arrow, two arrows), and a page
  that needs more — one that rounds a fraction of a notch away — is scrolled with the
  keyboard instead, which is both a smaller step and one a page cannot take away. The
  press also says how many cards the model saw (`the 75x40 button on card 1 of 4`), so
  "it pressed the second one" can be told from "it only found one card" in the log
  alone.
* **`--debug` keeps the frame the step decided on.** `desktop.debug.save_image` writes
  the frame a step acted on with what it found outlined — card bands in red, buttons in
  green — and the rewards step calls it right before it presses. A run that pressed the
  wrong card, or pressed nothing, then leaves the picture behind instead of a
  description of it.

* **A page that would not scroll said it had no cards.** The 12:33 run on an account
  whose mini app opens on its dashboard ended in `skipped … the page never showed a
  list of rewards in 2 windows (scrolled 119 times in 20s; nothing card-shaped on
  screen)` — but nothing below the fold had ever been looked at: the wheel was turned
  at a single point of the window, and if a web view takes the wheel for itself there
  (a chart, a donut gauge, a canvas) every one of those 119 turns was dropped on the
  floor. The wheel is now turned at one of four points in turn, and a point that
  changes nothing is left behind; the pointer is also given `WHEEL_SETTLE` (30 ms) to
  land, because a wheel sent in the same breath as the move can arrive before the
  window under the pointer knows it is hovered. The 14:05 run on the same page still
  reported nothing card-shaped, so the page is now asked to move in a fixed order, a
  whole round of each before the next: the wheel at four points a quarter notch at a
  time, the same wheel at a whole notch (some web views round a fraction away instead
  of scrolling by it), one arrow key, then two. Every rung is small enough that a card
  cannot cross the frame unseen between two looks. The keyboard is the channel a served
  page cannot take away — it goes to the focused document, not to whatever is under the
  pointer — and injected key presses are already proven on these windows: they are what
  opens Telegram's own menu. The failure now says which of the three problems it hit
  instead of blaming the cards: `the page would not scroll down (… the wheel changed
  nothing at any of the 4 points it was turned at, and neither did the arrow keys …)`,
  `the page never showed a list of rewards` or `the page could not be read`. A grab that
  comes back with no pixels counts as no look at all, so a covered or minimised window
  is no longer read as a page without cards. Giving up is also quick now instead of
  burning the whole reward timeout on a page that is not answering.

* **The step pressed a card that was never a reward, and the run ended with a click it
  could not confirm.** At 11:14 a live run found no button on the daily card — it was
  already taken — so it took the next card that offered one, which on this page is
  *دعوت از دوستان* ("invite friends"). That button opens a share sheet and stays exactly
  where it was, so the check after the press found the same card offering the same
  83x40 button and reported `clicked … but that card still offers a button`, which skipped
  the step. Only the daily reward is pressed now — it is the page's first card, and that
  is the thing this step is for. The other cards' buttons are *read*, not pressed, and
  said so in the answer (`1 other card offers a button, and only the daily reward is
  pressed`) along with the window and card count, in the normal log:

  ```
  INFO the daily reward offers no button in "Baraye Azadi App"; 4 cards on screen, 1 of them offering one, none pressed
  ```
* **A press the page ignored was reported as a dead click.** A button drawn before its
  handler is wired, and a press that lands while the list is still sliding, both look
  exactly like a click that missed — and the step pressed once, read, and gave up. The
  daily reward's button is now pressed again (up to three times, a look apart), each
  attempt aimed at where the card says it is *now* rather than where it was first read,
  and only then is the click called dead — with the number of presses in the failure
  (`clicked … 3 times, but the daily reward still offers a 75x40 button`). The
  accessibility path does the same, re-aiming at the row the page names.
* **A page with no button in its accessibility tree was called already claimed without
  being looked at.** The tree reader answers "which row has a button?" well, and "has
  *any* row, anywhere, got one?" not at all: it publishes the rows the page has *drawn*
  — a row below the fold has no button in it yet — and only the kinds of control it can
  name. A live run therefore said `Every reward was already claimed` 6.7 s in, having
  never scrolled the page. A tree with no button is now a question, not an answer: the
  page goes back to the pixel reader, which scrolls to the list and looks at it, and
  *that* is where the answer comes from — the detail names both readers
  (`… the first of them offered no button in the 3.0s it was watched; the page described
  5 rows`). The tree is still the fast path when it can see a
  button: no scrolling, and the press checked against the page's own account of the row.
  The three-second wait a described page used to get went with it — a tree with nothing
  to press is no longer given time to change its mind, because it is not the reader that
  decides.
* **A frame could claim to be newer than the picture it showed.** A frame was
  timestamped when its grab *finished*, so a grab already in flight when the wheel
  turned — showing the page from before the scroll — carried a time after it, which is
  precisely the frame `since` exists to keep out. The timestamp is now taken when the
  grab begins, which makes "a frame from at or after this moment" true by construction
  rather than by luck: a grab that started before the action cannot describe it. The
  tests that hunt for that race used to fail intermittently on a busy machine (one run in
  ten here, and on CI's slower runners) because it was a window of milliseconds; now
  there is no window.
* **The tests' own timing was the flakiest thing in the suite.** Four stream tests
  failed on the CI's two-core runners and on Windows while passing on a fast machine:
  they grabbed frames with no interval at all (a busy loop that starves the thread
  asserting on it), they assumed a buffer window of two frames while asking for one
  twenty wide, and they compared the frame a wait returned *by identity* with the newest
  one — which another frame can land between. The grabbing test stream now ticks at
  2 ms, the buffer test asks for the window it actually measures (and waits for the
  grabs it expects instead of spinning), and "the newest frame" is checked as what it
  means — a frame it really took, fresh at the end of the wait. Run again and again, on
  one core as well as on all of them, the file now passes every time.
* **`mypy` checks `tests/` too, and four test files did not pass it.** The CI's lint job
  runs `mypy` with no argument, so the module list comes from the config — which
  includes the tests, while the habit here was `mypy tg_launcher`. The fake window
  manager indexed an optional, a fake page built a colour as a variable-length tuple, a
  stream test declared a colour as `int | None` through a key nothing read, and a test
  subclassed a variable rather than the class. All four are written the way the type
  checker wants them, and `np.argmax` is now called as a function, which every numpy
  stub version accepts.
* **A page that was still drawing was taken for a page with nothing left to claim.**
  The rewards step asked once whether any card offered a button, and a web view draws
  its cards' rows before it draws their buttons — so a live run answered
  `Every reward was already claimed` 3.5 s in, while the page was still filling in.
  Now a page whose cards offer nothing is *watched* instead of read once: while frames
  keep changing it is still loading and keeps the time it needs (pixels for the
  shapes-based reader, the cards' own rectangles for the accessibility reader), and it
  is only believed once it has been still for three seconds — up to eight in total, or
  as long as `--reward-timeout` allows when that is shorter. A button that appears late is pressed like any other, and
  the detail line says how long the page was actually given (`… none of them offered a
  button in the 5.1s it was watched`), so a wrong answer is visible without `-v`. A page
  that shows a button on the first look is not watched at all: unchanged behaviour and
  unchanged timing.
* **A window that was not usable *yet* was reported as unreachable, and the run gave
  up before its first step.** `reveal_window` looked once: show, sleep 150 ms, ask
  `is_usable`. A window that has just been restored — or one the shell is still
  composing — is visible and unusable for a moment, and the live run hit exactly that
  (`could not reveal Telegram window (cloaked, not foreground)` at 0.3 s). The reveal
  now retries inside a budget (1.5 s, or 0.5 s where something is waiting on it) until
  the window is usable, and the message no longer blames the foreground check that had
  not been attempted yet.
* **A cloaked window says who cloaked it, and gets one second chance.** The DWM cloak
  flags are now read as words: `cloaked by the shell: another virtual desktop, or hidden
  by Windows` versus `cloaked by the app itself` — the first cannot be fixed from this
  process, the second usually clears by itself. Before giving up, the run re-activates
  the app (single-instance apps surface their window, which is what fixes the tray
  case), waits for a window that is *usable* rather than merely present, and then
  either carries on or fails with what to do: `switch to the desktop it is on, or
  restore it from the tray, then run again`.
* **The reward hunt scrolled past the page's first card, so the run claimed the
  second.** The list was approached two whole wheel notches at a time with no wait for
  the page to stop, which is enough travel to carry card 1 out of the frame and leave
  card 2 exactly where it had been — a frame indistinguishable from a list that starts
  at card 2, so the step pressed the card that had moved into the spot. The hunt now
  turns the wheel a quarter notch at a time and waits for the page to stop between
  looks (a browser scales its scrolling by the wheel delta, so a quarter notch is a
  fraction of a card: a card can enter the frame between two looks but not cross it
  unseen), and a click that lands is read a second and a third time before it is called
  dead.
* **A claim that redrew its card was reported as a failed click.** The check after the
  press asked "does a button still sit where I clicked?", which a reflowed list answers
  with somebody else's button — the live run pressed the daily card and was told
  `still offers a 140x40 button` because the card below had slid into its place. The
  check now looks for the pressed card itself (same band on the page, same button), and
  when the page has moved under the click it says what it can see — the card redrew, or
  the list moved, so the click could not be confirmed — instead of calling a working
  click skipped.
* **The reward page opening in its own window left the run clicking at a chat.** Telegram
  gives a bot's mini-app a window of its own; the page is in that window, the chat stays
  in the one it was opened from. The step only ever knew about the chat window, and
  because the capture is of a *screen region* and every pointer action raises its own
  window, the page ended up hidden behind the chat and unreadable — the run then scrolled
  a chat for twenty seconds and gave up. It now finds the app's other windows (same
  process, actually readable: visible, restored, not cloaked, 160 px or more), tries them
  roomiest first with a raise before each read, and does the scrolling, the click and the
  check in whichever window showed the cards; the chat window is the last resort and the
  old behaviour when no other window exists. A page window that is still opening gets a
  moment before the chat window is judged, and a failure says how many windows it looked
  in (`… in 2 windows …`) instead of implying there was one.

### Changed

* **Reading a page is eleven times faster.** `find_cards` took 330 ms on the real page —
  the same one it now reads in about 30 ms. Most of that was work done twice over:
  connected components were a Python flood fill over the whole frame (now OpenCV's
  labelling when it is installed, with the flood fill kept as the reference and the
  fallback, so a numpy-only install still works); the icon strip is cropped before the
  mask is taken, because only that strip can hold an icon; and the card's background
  colour was found with `np.unique(axis=0)`, which sorts 2-D rows, instead of counting
  one flat array of packed pixels. Answers are unchanged — the real screenshots read the
  same cards — and the vision tests cover both component paths.
* **The wheel takes a fraction of a notch.** `mouse.scroll` and
  `scroll_at_client` used to take whole notches; they now take a float and send
  `round(notches * WHEEL_DELTA)`, because a browser scrolls by the delta it is handed
  and that is the only way to move a page by less than a notch. Whole notches send
  exactly what they always did.
* **The run log is a normal application log.** Every line is
  `15:30:38.172 INFO Step 1/5 unlock: ok in 0.73s - already unlocked` on the console:
  local time with milliseconds, the level, then one plain sentence — no columns, no
  padding, no unicode separators, single spaces throughout, so a run greps, pipes and
  pastes like any other log. A redirected run (`> run.log`, `| tee`) gets the date as
  well (`2026-12-26 15:30:38.172 INFO …`), decided per stream, because a file read
  tomorrow cannot rely on "today" while someone watching a run knows the day. A step
  reads `Step 3/5 <name>: <status> in <duration> - <detail>`, and free-form events are
  ordinary messages (`Chat "…" matched row "…"`, `Stopped: unlock - …`). Durations lost
  their inner space (`0.73s`, `1m05s`) so they stay a single field. The old table's
  banner, window line and footer are gone (`Starting …`, `Found window …`,
  `Done: 4/5 ok in 1.33s` / `Failed: …`), names are no longer truncated at 22
  characters, and failures no longer switch format when they move to stderr.
* **A step logs what it did, not what the code did.** The happy path is one
  sentence per working step — `Opened the main menu`, `Opened the account switcher`,
  `Selected account 1 of 3`, `Opened the chat "…"`, `Already unlocked` — with no step
  counter, no duration, no pixel coordinates and no match score in them. Those are
  evidence, so `StepResult` now carries both: the sentence (`INFO`) and the numbers
  (`DEBUG`, printed by `-v` as `Step 2/5 menu: ok in 0.16s - clicked (134,133),
  score=0.56`). A step that fails keeps the machine form — position, duration and
  reason — and the footer became prose too (`Done: 5 steps in 2.0s`,
  `Failed: stopped at chevron (step 3 of 5) in 3.0s`). The window line, the launched
  path, the chat row that matched and the "no chat requested" note moved to `-v`.
* **A step's log level now matches its outcome.** `ok` stays `INFO`, a step that
  was skipped because an optional step did not do its job is `WARNING`, and a step
  that failed is `ERROR` — so `--quiet`, or any level filter, keeps the line that
  says *why* the run broke, with its detail and the fix in it
  (`Step 5/5 open_chat "…": failed in 0.34s - its row has no "open" button (use
  --chat-click row …)`), instead of only the footer's tally.

* **The package is organised by feature.** `tg_launcher/` used to be one flat
  folder of 28 modules mixing pure logic, Windows I/O, recipes and the CLI; it is
  now `core/` (the shared, OS-free engine), `desktop/` (Windows automation),
  `unlock/`, `chats/`, `launch/`, `telegram/` (one folder per feature, templates
  included) and `app/` (CLI, doctor, registry). Import paths follow the folders —
  `tg_launcher.telegram` is now `tg_launcher.telegram.recipe`,
  `tg_launcher.capture` is `tg_launcher.desktop.capture`, `tg_launcher.workflow` is
  `tg_launcher.launch.workflow`, and so on — so code that imported those modules
  directly needs the new path. Nothing else moved: the commands
  (`python -m tg_launcher`, `tg-launcher`, `automate.py`),
  `from tg_launcher import launch_telegram`, the settings and the build are
  unchanged. `tests/` mirrors the new folders.

### Removed

* **The passcode warning on every run.**
  `WARNING: using the built-in default Telegram passcode; set TG_PASSCODE if yours
  differs` no longer appears in the run path; `--doctor` still reports which
  passcode is in use.

### Fixed

* **A chat row's action pill is clicked even though the app never publishes it.**
  Telegram draws the pill for the row under the pointer, and publishes no control for
  it: the step used to fail with "its row has no `open` button" while the pill sat in
  plain sight. It now hovers the pill's place (flush right, mid-height — no click, and
  a dry run leaves the pointer alone), re-reads the tree, and then clicks where the
  pill is drawn. A pill published *over* the row (as a sibling of the list) is found
  by geometry too: the label must match **and** the rectangle must lie inside the row,
  so a neighbour's pill is never borrowed. The step still refuses when the row
  publishes *other* buttons — clicking there could press mute or archive — and says
  which ones it saw (`the row offers "Mute", "Pin" (pass the label you want with
  --chat-button, or click the row itself with --chat-click row)`). An unreadable tree
  says so and points at `--debug` too.

* **The pill is recognised in the screenshot, not assumed from geometry.** The row is
  cropped out of the window and searched for the pill's shape: a solid block of a
  colour the row's background is not, wider than it is tall, about a third of the row's
  height (`find_row_pill` in `core/detectors.py`, pure NumPy — same idea as the
  lock-screen detector, no template assets). The click goes to the middle of the block
  that was seen, so the step no longer has to trust "flush right, mid-height" while the
  app draws the pill somewhere else. The title still comes from the accessibility tree,
  which publishes it exactly. The order is now **pill on screen → published control →
  computed point**, and `-v` names the rung that fired:
  `the row draws a 69x24 pill at client (441, 942)` for the probe, then
  `clicked the 69x24 pill found on screen (fill 0.81) at client (441, 942)`. When the
  pixels show nothing and nothing is published, the old computed point is still used,
  and the log says so — `clicked the place the pill should be (nothing published,
  nothing seen on screen)` — so a guess never reads like something that was seen.

## [1.6.0]

### Changed

* **Opening `Baraye Azadi App` is now the last step of the default recipe.** The
  chat step used to require `--chat NAME`; a plain `python -m tg_launcher` now
  ends by finding that row and pressing its `Open` button. It is the same step as
  before — title matching over the accessibility tree, the button inside the row,
  never the row — only its default changed.

### Changed

* **The run log is a numbered table.** Steps were `[menu] ok (127 ms) — …`, which
  could not tell a finished run from one that stopped early, mixed units, and gave
  the window line and the summary the same shape as a step. Now every line names
  its position (`3/5`), columns are fixed (names padded from the recipe, durations
  right-aligned as `0.73 s` / `12.4 s` / `1 m 05 s`), and the footer counts from
  the recipe: `done    5/5 ok · 1.69 s` or
  `failed  4/5 ok · 1 failed at open_chat "Baraye Azadi App" · 7.90 s`.
  `RunReport.summary()` follows the same wording; `RunReport.tally()` is the same
  line without its label, which is what a failure footer uses so the log level
  does not repeat it.

### Added

* `--no-chat` stops after the account picker (and says so), for a run that only
  needs the account switch. `TG_CHAT=` with an empty value does the same.
* Colour for the status word only (green `ok`, red `failed`, dim `skipped`), on
  when stdout is a terminal and the terminal understands ANSI. `--no-color`,
  `NO_COLOR` and `TG_COLOR=1|0` decide it; `--quiet` still prints a failed
  footer because it goes to stderr at error level.
* `Settings.with_chat()` / `configure_chat()`: turning the step off needs an
  explicit method, because settings have always ignored `None` overrides.

## [1.5.1]

### Added

* **A four-step run now explains itself.** Without a chat name the recipe logs
  `no chat requested: stopping after the account picker (add --chat NAME or
  TG_CHAT to open one)` before it starts. The previous behaviour was correct but
  silent, so a run that stopped after `first_account` looked like the chat step
  had failed rather than never having been asked for.

## [1.5.0]

### Added

* **Open a chat by name: `--chat NAME` / `TG_CHAT`.** The recipe gains one step
  after the account picker that finds the row whose title matches `NAME` and
  clicks the **`Open` button inside that row** — never the row itself, which would
  only select it. Additive: without a chat name the workflow stops at the account
  picker exactly as before.
* Chat lookup reads the window's **UI Automation tree** instead of pixels
  (`uia.snapshot`, `chats.find_chat_row`), so the exact title the app published is
  matched regardless of theme, font or DPI, and the button arrives with its own
  rectangle — no new template assets to recapture. Matching ignores case, padding
  and invisible joiners, unifies Arabic/Persian spellings (`ي`/`ی`, `ك`/`ک`), and
  accepts a row label that carries the preview and the date as long as it contains
  the title. The exact title wins over a longer one (`پارسا` ≠ `پارسا ۲`), and a row
  without its own button never borrows a neighbour's.
* `--chat-click open|row` (click the row deliberately), `--chat-button LABEL` (the
  button is not labelled `Open`), `--chat-timeout SECONDS`, and `--list-chats`,
  which prints the titles the locator can see — plus `TG_CHAT_*` equivalents and a
  `chat` line in `--doctor`.
* `--chat ""` clears a chat inherited from the environment.

### Fixed

* A chat step that cannot see the window's accessibility tree now says so, instead
  of reporting the chat as "not found".

## [1.4.0]

### Changed

* **Clicks are instant.** `smooth_move` interpolated 8–60 cursor positions with a
  sleep between each (0.2–0.25 s per click) and every click was followed by a
  0.12–0.22 s settle — around 1.5 s of pure waiting in the four-step recipe.
  `duration=0` is now the default and `SetCursorPos` puts the cursor on the target
  in one step, so a click costs only the 0.02 s the app needs to accept the press.
  Per-target timings no longer override the setting.

### Added

* `TG_CLICK_DURATION` / `TG_CLICK_SETTLE` and `--click-duration` /
  `--click-settle`: set either to bring the glide back for a target that prefers
  the approach. The visual stability gate (two agreeing frames before acting)
  keeps protecting against mid-animation clicks either way.
* `--doctor` reports the click timing with the other settings.

## [1.3.1]

### Fixed

* **Still one account off: the middle account was opened.** The row finder made
  two more mistakes, both of which silently removed the *first* row from the
  candidate list:
  1. it looked for a "subtle full-width band" to find the divider under the panel
     header — which is exactly what Telegram's highlight around the **currently
     active account** looks like, so the active row was taken for the header and
     everything down to it was skipped;
  2. it merged neighbouring bands when the background between them was smaller
     than a generous tolerance, so two accounts could become one row whose centre
     lands on the second account.
  The divider heuristic is gone. Rows are bands separated by background inside the
  avatar strip, and a band counts as a row only when it holds a **wide, mostly
  filled block** — an avatar, or the selected row's highlight. Two accounts can no
  longer merge, and a highlighted first row is just the first row.
* The account region now starts *below* the chevron glyph (22 px under the click
  point) instead of above it, so the panel header can never pose as a row.

### Added

* `--debug` writes `debug/<timestamp>_account_rows.png`: the account region with
  every detected row numbered, so it is obvious at a glance whether row 1 was
  found. The coordinates are also logged at debug level.

## [1.3.0]

### Fixed

* **The second account was opened instead of the first.** The account detector
  looked for a single avatar-shaped blob; an avatar that is a *photo* (many light
  and dark patches, so the morphological opening split it into fragments) or
  otherwise not one solid blob was rejected, its row disappeared from the
  candidate list, and the **next** row — account 2 — was clicked. Rows are now
  found as bands of foreground separated by the panel background, so a row is
  identified by its extent (avatar + name + phone) rather than by one blob's
  geometry.
* The account search region now starts a little above the chevron and reaches
  past it, so the first row's avatar can no longer be clipped out of the region.

### Added

* `--account N` / `TG_ACCOUNT` — which account row to open, counting from the top
  (default `1`). The step reports what it did: `clicked account 1 of 3 at
  (64,195)`. Asking for a row that is not in the list fails the step instead of
  silently clicking a neighbour.
* `detectors.find_account_rows()` and `find_account_in_roi(roi, index)`;
  `telegram_steps.account_target(index)` builds the matching target (the existing
  `ACCOUNT_TARGET` and `find_first_account_in_roi` remain as aliases).

## [1.2.1]

### Fixed

* **An unrecognized window is no longer reported as success.** `unlock` used to
  log `neither passcode screen nor main UI recognized` with status `ok` and let
  the recipe click the menu button on whatever was on screen. It now fails, and
  because the failure is fatal the run stops after the unlock step:
  `neither the passcode screen nor the main UI was recognized in 6s — stopping
  instead of clicking blind (run with --debug for a screenshot of the window)`.
* **A wrong passcode stops the run too** (it is a fatal failure now), instead of
  continuing to click through a window that is still locked.
* `--debug` now saves a screenshot of the unrecognized window
  (`debug/<timestamp>_unlock-unknown.png`) and logs its UI Automation tree, so the
  next report shows what the detectors were looking at.

### Added

* `StepResult(fatal=True)` — a failure that aborts the workflow even for an
  optional step, for outcomes that make the rest of the recipe meaningless.
* `--doctor` gained a **window state** check: while Telegram is open it says
  whether the window currently looks like the passcode screen, the main UI, or
  neither (with the frame size and mean brightness), and saves the frame in debug
  mode. That is the fastest way to answer "why did the unlock give up?".

## [1.2.0]

A generality pass: the app-specific actions became reusable, composable pieces.
Default behaviour is unchanged — Telegram's recipe still unlocks, opens the drawer
and picks the first account — but its parts are now parameters and combinators.

### Added

* **Generic unlock action** (`unlock`): `PasscodeScreen` describes an app's
  passcode screen (visual detector, UI Automation checks, main-UI detector, debug
  hook) and `UnlockIO` supplies grab/focus/keys/UIA/sleep, so the flow runs
  against any app and any test double. `unlock_step(...)` builds the workflow
  step with the same timeouts, dry-run behaviour and messages as before.
* **`actions`**: app-agnostic step constructors — `click_step`, `wait_step`,
  `sequence`, `optional`, `required`, `with_retries`, `when`, `guard`,
  `press_keys`, `wait_seconds`, `to_step`.
* **Target actions**: `ClickTarget.action` decides what happens on detection —
  `click_action`, `detect_action` (report only) or `press_action` (type keys) —
  and `wait_target(...)` builds a detect-only target.
* **Region combinators**: `fractional_rect`, `centered_rect`, `inset_region`,
  `union_regions`, plus `union_rect`/`intersect_rect`/`expand_rect`/
  `translate_rect`/`rect_size` in `geometry`.
* **`LockScreenStyle`**: the lock-screen thresholds (accent colour, pixel counts,
  aspect ratio, link search) are parameters; `DEFAULT_LOCK_SCREEN_STYLE` keeps the
  previous values.
* **Recipe registry** (`recipes`) with `--app` and `--list-apps`; `--list-steps`
  now describes the selected app, and `--doctor` reports the registry.

### Changed

* `lockscreen` is now only Windows glue (UIA queries, typed keys, `windows_io()`);
  the unlock logic moved to `unlock` and Telegram's screen description to
  `telegram_unlock`.
* `telegram.py` builds its recipe from `actions`/`UNLOCK_STEP` instead of ad-hoc
  closures; `workflow.click`/`workflow.unlock` delegate to `actions` (kept for
  compatibility).

## [1.1.0]

A hardening and testability pass: the behaviour is the same, but the code is now
typed, tested, observable, and documented.

### Added

* **CLI** (`tg-launcher` / `python -m tg_launcher`) with `--dry-run`, `--doctor`,
  `--list-steps`, `--debug`, `--passcode`, per-phase timeouts, `--debug-dir`,
  verbosity flags and meaningful exit codes. `automate.py` is now a thin,
  still-compatible wrapper around it.
* **Diagnostics** (`--doctor`): platform, Python, dependency versions, template
  assets, Telegram launcher/process/window, DPI awareness, and a warning when the
  built-in default passcode is in use.
* **Dry-run mode** that detects and reports UI elements without moving the mouse
  or typing the PIN.
* **Debug artifacts**: screenshots of failed matches (with the searched region
  outlined) and of the account-row ROI, written to a configurable directory.
* **Typed settings object** (`config.Settings`) built from `TG_*` environment
  variables, with validation, redacted passcode, and runtime overrides.
* **Structured run reports** (`RunReport`, `StepOutcome`) with per-step status,
  timings, attempt counts and a summary line.
* **Per-step retries** for flaky visual steps; the menu and chevron steps use one.
* **Test suite** (100+ tests) plus fake `pywin32`/`uiautomation` modules so the real
  workflow — launch → unlock → three clicks — runs end-to-end without Windows.
* **Tooling**: `pyproject.toml` (hatchling, dependencies, console script),
  `requirements.txt`, ruff, mypy, pytest/coverage config, pre-commit hooks,
  GitHub Actions CI (Linux + Windows, Python 3.10/3.12), `.editorconfig`, `py.typed`.
* **README** and this changelog.

### Changed

* `steps`, `vision`, `detectors`, `runner`, `geometry`, `locator`, `process` and
  `config` are now free of Windows imports, so they can be imported and tested
  anywhere. Windows I/O lives in `capture`/`mouse`/`windows`/`interaction`/`debug`.
* The lock-screen and account-row heuristics moved to `detectors` (pure functions);
  `lockscreen` and `vision` re-export them for compatibility.
* The unlock step moved to `telegram_unlock`, so `telegram_steps` is pure detection.
* `Workflow` gained `execute()` (returns a report) while `run()` still returns bool.
* Print-based output replaced by the `logging` module, configured by the CLI only
  (informational output on stdout, warnings/errors on stderr).
* Start Menu lookup now searches the machine-wide Programs folder as well as the
  per-user one, ranks exact matches first, and expands environment variables in
  install-path candidates.
* Template matching caches grayscale templates per scale, converts each ROI once,
  tries the most likely scales first and stops early on a very good match.
* Process discovery caches `tasklist` output for 0.5 s (the window finder polls it).
* `capture` creates the `mss` grabber lazily, serializes grabs, and has `close_capture()`
  for a clean shutdown.

### Fixed

* **Clicks near animated elements**: the stability gate never accepted the first
  sighting, but a refactor made it click on the first frame; it now really requires
  two consecutive stable detections (regression covered by tests).
* **False positives from flat templates**: a uniform region and uniform template
  score a perfect 1.0 with normalized cross-correlation, producing phantom clicks.
  Templates with negligible variance are now rejected at load time.
* `ensure_app_ready` no longer calls `sys.exit()` from library code; it returns
  `None` and the CLI maps that to exit code 1.
* A failed `os.startfile` (missing shortcut, non-Windows host) is reported instead of
  aborting the run.
* `focus_window`'s minimize/restore fallback no longer masks `pywintypes.error`.
* `anchored_rect` raises a clear error if used without a previous click instead of
  a `TypeError` on `None`.
* The account-row detector no longer hard-codes a 160 px horizontal cutoff; it
  scales with the search region so different drawer widths still work.
* `find_first_account_in_roi` no longer slices empty components or divides by zero
  on degenerate blobs.
* Settings and `TemplateMatcher` no longer read env/`0.55` in two places.

### Removed

* Committed `__pycache__` bytecode from the repository (it is generated output).
* The unused `actions.pyc` leftover and duplicated template-matching code inside
  `telegram_steps._find_template_in_client`.
