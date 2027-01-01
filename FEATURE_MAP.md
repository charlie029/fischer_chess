# Fischer Chess feature map

How to reach every feature, in the UI and in the code. It is written for agents (and people) who
need to find a feature, drive it in a browser, or check a change with `verify/verify.py`.
Code is named by function, not line number, so search for the name. **When you add or move a
feature, update this file in the same commit.**

## Getting in

| Step | UI | Notes |
|---|---|---|
| Site password | `/login`, field `input[name=password]`, Enter | Password is `FISCHER_PASSWORD` (default `fischer`). verify.py sets a random one. |
| Pick a player | `#user-select` → `#user-login-btn` ("Go") | `loginUser()`. The choice is saved in `localStorage.fischer_user`, so a reload skips this step. Clear it to switch users. |
| New player | `#user-create-btn` | Two `prompt()` dialogs: username, then Chess.com name. |
| Sign off | `#sign-off-btn` | `signOff()` |
| Tabs | `#tab-puzzles`, `#tab-battle` | `setTab()`. The `.puzzles-only` controls hide on the Battle tab. |

Players in the local `fischer.db`: **bobby** (105 queued puzzles, no partner) and **alex**
(no queued puzzles: 10 solved, 4 bookmarked, 11 battle puzzles; partner Pidgeotto). The public server has Lin, bobhill67 and ak47.

## Page state an agent can read

`templates/index.html` is one page with all its JavaScript inline. Its top-level variables can be
read with Playwright's `page.evaluate()`:

| Variable | Meaning |
|---|---|
| `puzzles`, `idx` | The queue and the slot on the board (`puzzles[idx]`). In a battle, `puzzles` holds just the one battle puzzle. |
| Queue start | `loadUserPuzzles()` opens on a random new (`active`) puzzle, not the first, so the player does not remember the game. |
| `game` | chess.js game for the board. `game.moves({verbose: true})` lists legal moves. |
| `current` | The puzzle being played. `current.waiting` is true while the opponent's setup move plays. |
| `attempts`, `solved` | Wrong tries on this puzzle, and whether it is solved. |
| `solvedGap` | After a solve or the 3rd miss: the slot that Next loads. |
| `battleState` | The battle from the server: `status`, `me.cur_hp`, `foe.attack`, `log`... |
| `activeProfile`, `activeTab` | Signed-in player, and `'puzzles'` or `'battle'`. |

A puzzle has `id`, `fen`, `solution_uci`, `acceptable_uci[]` and `status`. A battle puzzle also has
`battle: true`, `line[]` (the moves to find) and `step`.

## Puzzles tab

| Feature | How to reach it | Code |
|---|---|---|
| Board, drag a move | `#board` (chessboard.js, pieces are `#board img`). Mouse: drag | `onDrop()` → `attemptMove()` → `judgeMove()` |
| Board, tap a move | Touch screens (iPad/phone, `TOUCH_BOARD`): tap a piece (`.tap-sel`, legal moves `.tap-dot`/`.tap-cap`), tap the target. Tap the piece again to deselect. Mouse users can click too | click handler on `#board` → `tapSelect()` / `tapMove()` → `attemptMove()` |
| Promotion picker | A pawn reaching the last rank (tap or drag) opens `#promo-picker` with Q/N/R/B | `isPromotion()`, `showPromoPicker()` |
| Profile page order | Pokédex, Trade Cards, Puzzle Battle stats, then Stats and the rest (`templates/player.html`) | |
| Pokémon details pop-up | Click a card in the profile Pokédex (`.dex-card`): `<dialog id="dex-dialog">` shows the current form (name, sprite), type, battle move, rarity, copies caught (date, puzzle or trade source), partner level/XP/tactic strengths, evolution line | `openDex()` → `GET /api/db/users/<u>/pokedex/<id>` → `pokedex.get_detail()` |
| Evolved cards | A caught Pokémon whose partner level evolved it shows its current form on the Pokédex card (sprite, name, small "from <species>" caption) and in the pop-up header. Display only: number, X / 151 count, trading and catch odds use the caught species | `pokedex.get_pokedex()` adds `form_id`, `form_name`, `form_image`, `evolved`; `renderPokedex()` in `templates/player.html` |
| Legendary Challenge (start) | At battle start the foe is sometimes a legendary the player has not caught (about 5%, `FISCHER_LEGENDARY_CHANCE`, the same for every partner). One challenge at a time. The battle is normal. The main page shows only a banner (`showLegendAppear()`), the gold ⚡ on the Battle tab and a one-line link `#legend-card` to the profile checklist. 3-day clock | `battle.start_battle()` → `legendary.roll_appearance()` / `maybe_start()`; page: `setLegend()`, `renderLegendCard()` |
| Legendary Challenge (checklist) | Profile page, section `#legendary` (top, `/player/<name>#legendary`): 5 tasks (chess.com rapid game, 3 ChessTempo puzzles in a row, 3 endgames in a row, train 4 openings: "I did it" claims; flawless battle win: automatic, `battle.on_attempt()` when a won battle took no hits) | `legendary.claim_task()`, `legendary.on_battle_won()`, `POST .../legendary/tasks/<task>/claim`; page: `renderLegend()` |
| Legendary Challenge (parent) | Same section: Confirm / Decline per claimed task, or "Confirm all waiting", with the parent PIN typed in the section (`FISCHER_PARENT_PIN`, same as ChessTempo claims) | `legendary.resolve_task()` / `confirm_all()`, `POST .../legendary/tasks/<task>/<confirm\|decline>`, `.../legendary/confirm-all` |
| Legendary Challenge (catch) | On the profile page. All five confirmed: the clock stops and `#lg-throw` unlocks. Catch chance 35%, 65%, then 100% on the 3rd try. A catch plays the Poké Ball animation (`showCatchBall()`), a miss `showBrokeFree()` (both in `static/catch-anim.js` + `.css`). Time runs out first: it flies away, no penalty | `legendary.throw_ball()`, `POST .../legendary/throw`, tables `legendary_quests` / `legendary_tasks` |
| Type a move | `#chat-input` (SAN `Nf3` or UCI `g1f3`) + `#chat-send` | `handleChatMove()` → `judgeMove()` |
| Result text | `#feedback` under the board; log in `#chat-messages` | `showFeedback()`, `chatMsg()` |
| Wrong move | Any non-solution move | `judgeMove()`: logs via `postAttempt()`, explains via `explainWrong()` |
| **3rd wrong move** | 3 wrong moves on one puzzle | `judgeMove()`, the `attempts === 3` branch: saves to Worth a 2nd Look, moves the puzzle to the end of the queue, **stays on the board** |
| Solve | Best or acceptable move | `judgeMove()` → `recordSolve()` → `markSolvedInQueue()` |
| Find food on a standard puzzle | A solved personal puzzle can also turn up a food (12% first try, 6% after a miss; 85% small, 15% medium; its tactic is the puzzle's core tactic, else general). One roll per puzzle, made with the catch roll. Shares the daily food limit (`DAILY_FOOD_CAP`) with battle drops, and only for a player who has a team. A popup says what was found and it lands in the food bag | `partner.find_food()`, `FOOD_FIND_ODDS`, called from `db.update_puzzle_status()`; page: `showFoodFound()` |
| Catch a Pokémon | Comes with a solve (common 20, uncommon 7.5, rare 2.5, legendary 0.5 %; half of that after a retry, rare and legendary doubled with Kotov) | Server: `pokedex.catch_for_puzzle()`. Page: `showCatchNotification()` |
| Prev / Next / jump | `#prev-btn`, `#next-btn`, `#counter-input` | `canGoNext()`, `canGoPrev()`, `loadPuzzle()` |
| **Play as Your Opponent** | (v2.1: its card, `#opp-card`, sits at the top of Move Input like the threat question, and typed moves work while playing the opponent.) Every wrong move (personal and Puzzle Battle puzzles; a battle line only on its first move; not the 3rd miss) gets the offer (any move that is not the answer; the browser engine only works out the best reply). If so, `#opp-card` offers "Test it" / "Not now"; the tried move stays on the board. "Test it": the player plays the other side (`#opp-card` buttons `data-opp`: back, later, done). A reply is right if it keeps the opponent within 50 cp (or a quarter of what the move cost, if larger) of the engine's best reply, or mates; wrong ones are taken back, 3 wrong goes back to the puzzle. "Later" saves to Worth a 2nd Look. Practice only: opponent moves never reach `judgeMove()`, so no attempts, ratings, streaks, HP, XP or catches (in a battle the wrong move itself still costs HP as before). `explainWrong` is gone, plain "Try again" when nothing is offered | `oppMaybeOffer()`, `dangerFromEval()`, `oppAttempt()`, `oppJudge()`, `oppClose()`, `oppReset()`; log in `reviews.py` (table `opponent_reviews`, `POST /api/db/puzzles/<id>/review`, `PUT /api/db/reviews/<id>`); report: `python3 scripts/review_report.py` |
| **Find the Threat (v2.1)** | (Layout: on the Puzzles tab the partner's stage sits at the top of Move Input; the question and the review card are speech bubbles under it, then the partner's status bar, food bag and chat log. Dock and Follow are gone.) Before an own-game puzzle (queue puzzles with a saved game, never Puzzle Battle) the Move Input panel asks "<Opponent> just played <move>. What is <opponent> threatening?", on every eligible puzzle so its presence gives nothing away: the player taps No immediate threat or moves the opponent's pieces on a practice copy of the position (drag, tap or typed) or taps No immediate threat. Graded on the server: a right answer says "✓ Correct! That's the threat: Qxf7#" (or "There's no immediate threat."); a wrong one says "✗ Not quite. Try again." and asks again, revealing nothing, up to `MAX_TRIES` (3), after which it shows "✗ Not quite. The threat was Qxf7#" with the threat squares flashing. The first try is the record (`answer`, `correct`; `tries` counts them). The board then snaps back for normal solving; the result line clears on the first real move. Hint, Candidates and Engine are off during the question. It never counts as an attempt, never touches the think timer, ratings, streaks, HP or rewards, and is never asked twice; a pending question survives navigation and reload. The opponent's last move is highlighted on these puzzles. Answers are worked out ahead of time: pass the player's turn, Stockfish finds the opponent's best move; threat if it gains >= `THREAT_CP` (or mates), quiet if <= `QUIET_CP`, otherwise unclear. Unclear and already-decided positions are still asked but not graded: any answer ends it with "✓ Good look! Now find your move."; positions in check, with en passant or one legal move are never asked. `ASK_THREAT`/`ASK_QUIET` set how often. | `threats.py` (`classify`, `check_puzzle`, `state`, `answer`, table `puzzle_threats`), routes `GET/POST /api/db/puzzles/<id>/threat`, background `_threat_worker` in app.py (off with `FISCHER_THREAT_WORKER=0`), `scripts/threat_backfill.py` (first pass; not shipped by deploy.sh, so run it on the server with `python3 - < scripts/threat_backfill.py`); page: `threatLoad`, `threatAttempt`, `threatSubmit`, `threatFinish` in index.html; verify scenario `threat-check` |
| **Watch & Learn (v2.3)** | One optional chess video per training day on the World Tour's Daily treasure page (`#tr-lesson`, under the three keys). The first approved, unwatched lesson in the player's queue is picked on the day's first visit and kept for the day; a missed day keeps it first in line. It plays inside the card (youtube-nocookie embed, starts and stops on the clip), with Open on YouTube as a backup. I'm done waits for a parent (Confirm / Return with note, PIN) and a confirmed lesson goes into watched history; it is never a key, XP, Pokémon or keepsake, except on the weekly **video days** a parent picks in the targets (`video_days`, 0 = Monday), where a confirmed lesson earns that day's ChessTempo key (`via = 'video'`) and the ChessTempo categories are hidden; with no lesson that day ChessTempo works as usual. Parents > Videos: paste links (one per line; title and channel from YouTube oEmbed, a link with no title waits as a draft), Today/Up next/Paused/Drafts/Watched/Unavailable/Archived, reorder, edit name, question, topic and mm:ss clip, pause, archive, review again, offer to another player, withdraw today, Load starter list (`static/lessons/starter.csv`), Import/Export CSV. Imports never overwrite existing lessons, edits, order or history. | `lessons.py` (tables `lessons`, `lesson_queue`, `lesson_days`; `parse_url`, `add_links`, `ensure_day`, `mark_done`, `confirm`, `import_csv`), `treasure.video_day()` and its branch in `treasure.refresh()`, routes `/api/db/users/<u>/treasure/lesson/*` (child) and `/api/db/users/<u>/lessons/*` (parent PIN); page: `lessonCard`, `videosBox`, `bindLessons` in `static/treasure.js`; `FISCHER_OEMBED=off` turns lookups off; verify scenario `watch-learn` |
| Candidates after solving | The written "Opponent answers" and "Show on board" lines are gone. Every candidate that is not the best or an acceptable move gets `Test this move` (`oppTestCandidate()`), the same opponent screens, ending with "Back to the list". No offer limit | `renderCandidates()`, `reviewCandidates()` |
| Worth a 2nd Look in battles | The 3rd miss in a battle and the ★ button save the battle puzzle to Worth a 2nd Look: flag `puzzles.second_look` (status stays `battle`), so it shows in the personal queue as bookmarked, pays no Pokémon, badges or XP, and never fights; solving or archiving it clears the flag | `db.update_puzzle_status()` battle branch, `db.get_queue_puzzles()`, `battle.on_attempt()` guard |
| **Team (v2.0)** | `#team-strip` under the player's name: three cards (Fischer Chess, Chess.com, ChessTempo, each with its own icon), each with sprite, level, XP bar and today's key status; empty slots say "Choose a teammate". `#tm-manage` opens Manage team: change or clear a slot (a Pokémon already on the team swaps places; the Fischer partner cannot move into an empty slot; not during a battle), the food bag (pick a food, pick who eats it, the page says who receives it before you confirm), the attacks the team can make (names only, nothing unlocks), keepsakes. The Fischer slot is the existing partner (`partner_active`); the other two are `team_slots`. A Pokémon's growth belongs to it, not the slot. Every filled card shows Feed this partner while the bag has food (no key needed): it opens Manage team with that teammate chosen | `team.py` (`assign`, `clear`, `members`, `state`), `partner.feed(conn, uid, food_id, pokemon_id)`, routes `GET /api/db/users/<u>/team`, `PUT/DELETE .../team/<slot>`, `POST .../team/feed`; page: `static/team.js` (`teamRefresh`, `renderTeamStrip`, `openTeamModal`) |
| **Daily treasure (v2.0)** | World Tour page opens on "Daily treasure" (`?view=route` or `Your tour` for the old view). Pins for the three requests (Fischer Chess: 3 different correct puzzles, battle puzzles fill in only when personal puzzles run out; Chess.com: one finished rapid/classical game, found automatically in imported games or reported with one button ("I played a game today", no link) and confirmed by a parent; ChessTempo: any 2 of tactics/endgames/openings, reported together and confirmed by a parent) join a path to an X at the current stop (Seattle until the partner moves). 0 keys: faint X; 1: path lights; 2: locked chest; 3: chest unlocks and the team gathers; opened: collected. Statuses: In progress, Waiting for parent, Confirmed, Needs review. One key per platform and one chest per day; a late approval unlocks that day's chest ("Ready to open"). Parents (PIN) approve several reports at once, send one back, replace an unavailable platform's key with extra distinct puzzles, and set targets for the next training day. The chest holds a cosmetic only (city background, partner aura or attack trail); never a Pokémon, egg, XP or catch boost. City backgrounds are animated skyline artwork, one per open stop, Attack trails (`static/trails.js`, v2.2.0) draw behind the player's own partner's attack only (solo hits and its part of a team attack, via `btaFx(..., {trail: true})`), never the opponent's or other teammates'; each trail swatch is a still picture with a one-line description from `treasure.py` TRAILS. drawn in `static/skylines.js` (+ `static/skyline.css`): equipped, it spans the top of the main page (`#city-banner`) and shows in the keepsake list and chest; still with reduced motion | `treasure.py` (`state`, `refresh`, `submit_claim`, `approve_claims`, `return_claim`, `substitute`, `set_config`, `open_chest`, `equip`), tables `treasure_*`, routes `.../treasure`, `/treasure/location`, `/treasure/claims`, `/treasure/claims/approve`, `/treasure/claims/<id>/return`, `/treasure/substitute`, `/treasure/config`, `/treasure/open`, `/treasure/equip`; page: `static/treasure.js` + `static/treasure.css`, hooks in `static/tour.js` (`TourMap`, `TreasureUI`) |
| **Team battle (v2.0)** | Every teammate is drawn in the arena (`#bt-me-img` lead, `#bt-mate1-img`, `#bt-mate2-img`); one shared HP bar and one damage event per solve (the lead's rules). **Team Power** (`.tm-power`, three pips): each solved puzzle fills one; a miss never touches it. When it is full, the next solve is a team attack with every teammate and the meter starts again; there is nothing to choose (no Save, Pair or Trio). With one teammate there is no meter. The attack's name comes from the lineup's types (`combos.py`). It changes only the picture and the ComboDex, never damage. No attack of mine plays by itself, single or team: after every solve a `▶ Watch attack` / `▶ Watch <team attack>` button (`#tm-watch-btn`) appears and stays until the next solve. A single attack replays the usual move of its type in the arena; a team attack plays in the arena too (no pop-up): every teammate fires the move of its own type (`btaFx`), choreographed as a volley, all at once, a rain from above, a crossfire, an orbit or a relay (named attacks always use the same one, a plain Team Strike picks at random), then a finisher on the opponent built from the teammates' types (wave, snow, falling rocks, embers, leaves, rings, ghosts, bubbles...) and the attack's own picture. With reduced motion the battle panel shows a still card with the attack's name instead. The trainer's hits back and the finishing blow still play by themselves. The bars show the result at once. The ATK/rating line, the log line, the teammate list and the "take your time" tip are hidden (screen readers still get them) | `battle.py` (`_fire_team`, `_next_attack`), `combos.py`, `GET .../combodex`; page: `teamBattleBind`, `teamNoteHit`, `teamWatchLast` in `static/team.js`; animations `teamComboFx`, `teamFinisher`, `teamComboStill` in `static/teamfx.js`; `playBattleHit` and `btaFx(..., {quiet})` in `templates/index.html` |
| Hint, Candidates (Kotov) | `#hint-btn`, `#cand-btn` | Kotov is scored server-side in `db._insert_attempt()` |
| Skip, bookmark | `#archive-btn`, `#bookmark-btn` | `setPuzzleStatus()` |
| Engine | `#engine-btn` (Stockfish in the browser, unlocked after a solve) | `startAnalysis()` |
| Stats, Trends | removed from the toolbar in v2.1.1 (modal code kept, unreachable) | `/api/db/users/<u>/stats`, `/trends` |
| Import | `#import-chesscom-btn` (modal `#chesscom-modal`), `#import-local-btn` | Import also generates puzzles |
| Header | `#streak-display`, `#egg-widget`, `#partner-card` | Daily egg: `pokedex.hatch_daily_egg()` |

## Puzzle Battle tab

| Feature | How to reach it | Code |
|---|---|---|
| Panel | `#battle-panel`: record `#battle-record`, fighter `#bt-fighter` | `renderBattlePanel()`, `renderFighter()` |
| Battle stats | On the profile page: section `#battle` (`/player/<name>#battle`), body `#battle-stats`. The Battle tab only has a link, `#bt-stats-link` | `loadBattleStats()` in `templates/player.html` → `battle.battle_stats()` |
| Filters | `#bt-f-min` (Lowest Elo, floor 1700), `#bt-f-max`, selects `#bt-f-<key>`, `#bt-f-weak`, `#bt-f-reset` | `renderFilters()`, `readFilters()`. Server: `puzzle_filters.clean()` |
| Start | `#bt-start` (needs a partner and installed Lichess puzzles) | `battle.start_battle()` |
| Battle rating | Glicko-1, each Lichess puzzle is the opponent (ChessTempo standard mode). Shown in the arena, `#battle-record` and Battle stats; chat says the change after each rated puzzle | `ratings.py`: `rate()`, `summary()`, `target()` (rating − 100); tables `player_ratings`, `rating_history`. Page: `fmtRating()`, `ratingChat()` |
| Current puzzle | The battle remembers the puzzle on the board (`state.current`): leaving and coming back gives it again; 🎯 Next only moves on after a try | `battle.battle_puzzle()`, `lichess_puzzles.serve_existing()`. Page: `loadBattlePuzzle(next)` |
| Give up | `#bt-flee` ("Give up"): ends the battle as a loss; an untried puzzle counts as a rating miss (unless hinted) | `battle.give_up()`. Page: `fleeBattle()` |
| Battle arena | `#battle-hud` → `#bt-arena`: foe `#bt-foe-img` (front sprite, top right), partner `#bt-me-img` (back sprite, bottom left), name boxes with HP (`#bt-foe-hptext`, `#bt-me-hptext`); below it the log, `#bt-puzzle` (new or next puzzle), `#bt-flee` | `renderBattleHud()`, `loadBattlePuzzle()`. Sprites: `static/pokedex/anim/<id>.gif` and `anim/back/<id>.gif` (still PNG with reduced motion or if a GIF fails) |
| Hit animation | Every solve or wrong move: the attacker lunges, its type's move flies to the target (Thunderbolt, Flamethrower, Water Gun, Razor Leaf, Ice Beam, Hyper Beam, Psybeam, Shadow Ball, Sludge, Rock Throw, Mach Punch, Pin Missile, Dragon Rage; bigger on a crit), star burst, damage number (`.bta-dmg`), HP bar slides; a crit adds "Critical hit!" and a shake; a Pokémon at 0 HP sinks away (`.bta-faint`) before the battle closes | `playBattleHit()` (called from `updateBattle()`) → `btaFx()`; the battle panel is lifted above a dimmed page while it plays (`btaSpotlight()`); Pokémon types in `BTA_TYPES` |
| Attack / get hit | Solve = attack; wrong move = the foe hits back | Server: `battle.on_attempt()`. Page: `updateBattle()` |
| 3rd wrong move | Stays on the puzzle; message points to 🎯 Next battle puzzle | `judgeMove()`, the `attempts === 3 && p.battle` branch |
| Win / lose | Foe or partner at 0 HP | `updateBattle()`: the faint plays in the arena first, then win → `showFoodDrop()`; loss → fainted popup and the message under the board says so |
| Partner | `#partner-choose`, `#partner-strength` on the Puzzles header | `partner.py` |

## Other pages

| Page | URL | Template |
|---|---|---|
| Player profile: Pokédex, badges, trades | `/player/<username>` (`#user-profile-link`) | `player.html` |
| Loss analysis | `/analysis/<username>` | `analysis.html` |
| World Tour: masters on a world map, requests, passport (`#user-tour-link` on the main page) | `/tour/<username>` | `tour.html`, `static/tour.js`, `static/tour.css` |

### World Tour (`masters.py`)

38 stops at real places on a world map (`masters.MASTERS`: 15 open from the start, 5 hidden chess masters, 18 opened by Puzzle Battle rating). 30 are people, 8 are places of interest (Giza, Taj Mahal, Machu Picchu, Great Wall, Sydney Opera House, Eiffel Tower, Colosseum, Christ the Redeemer). Each has a story and a "Did you know?" line (`masters.ABOUT`). It adds no new
training: every request is counted from rows puzzles and battles already write, and only training at or after
the player accepted the request counts.

| What | How | Code |
|---|---|---|
| Requests | Two per master (`masters.MASTERS`). The roster uses five kinds: `filter` (distinct Lichess puzzles solved with no hint, matching a battle-page filter: `min_elo`, `phase`, `endgame`, `source`, `goal`, `opening`, `core`; own-game puzzles never count), `fast` (first-try solves under N seconds), `streak` (best run of first-try solves in a row since accepting, so a mistake never takes progress away) and `import` (games imported since accepting, from `games.created_at`; no analysis needed, and games imported before accepting do not count). `report` (a real-world request: tournament, chess.com tournament, Python program, gym training; `masters.REPORTS`. The player taps "I did it", a parent confirms with the PIN like homework, through `masters.claim_homework()` / `resolve_homework()`, claim day `once`. It pays $1 instead of the master's Pokémon prize: row in `tour_cash`, shown to the parent as "Pay $1", marked paid with `POST .../tour/cash/<id>/paid` and the PIN, `masters.resolve_cash()`. The app never moves money. Four exist: `anand:1` chess.com tournament and `hou:1` chess tournament for everyone, `hillary:1` gym training for `BOBBY` and `lovelace:1` Python program for `ALEX` (username lists at the top of `masters.py`, any case). Other players see the request's `alt` in that slot, with the master's normal prize). `homework` (math or French, "Finish this week's math homework": the player taps "This week's homework is done", one report a week per request, and it counts only after a parent confirms with the PIN, `FISCHER_PARENT_PIN`; table `tour_homework`, routes `POST .../tour/requests/<key>/homework` and `.../tour/homework/<id>/confirm|decline`, `masters.claim_homework()` / `resolve_homework()`). The older kinds (`puzzles`, `firsttry`, `tactic`, `battles`, `flawless`, `days`, `deep`, `mix`) still count but no master uses them. Only training after accepting counts. A player holds at most `MAX_ACTIVE` (3). The limit is re-checked inside the INSERT, so two taps at once cannot pass it, and requests that training already finished are settled before the count; accept and drop | `masters.count()`, `_solved_puzzles()`, `accept()`, `abandon()`, `label()`, tables `tour_requests` / `tour_player` |
| Rewards | One prize per master, paid with the seal by the second request; the first pays nothing. The prize type cycles through the roster (`masters._PRIZES`): a themed Pokémon the player lacks if possible (`catch`), a pack of partner foods (`foods`), a rare Pokémon (`rare`) or two themed Pokémon (`double`). Paid once: the `completed_at IS NULL` guard in the UPDATE is the latch | `masters._settle()`, `_reward_spec()`, `_grant()` |
| Seal | Both requests done: the passport seal, once (`tour_stamps` primary key) | `masters._settle()` |
| Hidden masters | Shown as "?" with a hint until unlocked: Rozman 3 seals, Nakamura 3 flawless battle wins, Ding 10 deep-think solves, Kasparov 8 seals, Carlsen the seals of Kasparov, Ding and Nakamura plus a legendary catch (training counted from `tour_player.started_at`). The server hides a locked master's name and portrait | the `hidden` field of `masters.MASTERS`, `masters._unlock_progress()` |
| Rating-gated stops | 18 stops stay hidden ("?" with a hint and a progress bar) until the player's best Puzzle Battle rating reaches a tier: 1900 (Morphy, Euwe, Polgár, Lasker, Alekhine), 2000 (Einstein, Gandhi, Mozart, Earhart, Lovelace), 2100 (the 8 places). The best rating ever counts (`player_ratings` and `rating_history`), so a stop never hides again | `masters.RATING_TIERS`, `_best_rating()`, hidden kind `rating` in `_unlock_progress()` |
| State | Opening it starts the tour and settles whatever is due | `masters.state()`, `GET /api/db/users/<name>/tour`; `POST .../tour/requests/<key>/accept`, `.../abandon`, `.../tour/seen` |
| Map | Natural Earth land (Web Mercator) as one SVG: drag, wheel and pinch zoom, tap a portrait for its panel, `#tour-home` shows the world. Pokédex sprites decorate | `static/tour.js`, `static/tour/world.json` built by `scripts/make_tour_region.py` |
| Portraits | Posterized Wikimedia Commons photos; licenses and authors in `static/masters/CREDITS.json`, shown by `#tour-credits-btn` | `scripts/make_master_avatars.py` |
| Partner on the map | The player's active partner Pokémon (animated sprite) stands beside a stop, bobs, and hops along an arc to any stop the player picks. It starts where it last stood (`localStorage` `tour-partner-at-<user>`), else at the latest seal, an active request, or Fischer. No partner: a hint to pick one. Honors reduced motion | `masters.state()["partner"]`, `drawPartner()`, `movePartnerTo()` in `static/tour.js`, `.pp-*` in `static/tour.css` |
| Toast | On the main page, `tourCheck()` after a solve or a battle win shows progress, a finished request or a new seal | `templates/index.html` |
| Passport | `#tour-passport-btn`: seals and empty pages | `passportModal()` |

To add a master, add an entry to `MASTERS` (name, place, lat, lon, two requests, food, Pokémon pool, and a story in `ABOUT`), a portrait in
`CROP` of `scripts/make_master_avatars.py`, and its credit in `CREDITS.json`. Tests: `tests/test_masters.py`;
browser scenario `world-tour`.

## Where the game numbers live

| Rule | File and name |
|---|---|
| Catch odds per solve, retry halving, Kotov boost | `pokedex.py`: `SOLVE_ODDS`, `RETRY_FACTOR`, `KOTOV_BOOST` |
| Food found on a standard puzzle | `partner.py`: `FOOD_FIND_ODDS`, `FOOD_FIND_SIZES` |
| Daily egg odds (never legendary; day 7 is a guaranteed rare) | `pokedex.py`: `egg_odds()` |
| Partner and foe HP/attack, damage, food drops | `battle.py`: `BASE`, `FOE_*`, `DROP_*`, `on_attempt()` |
| Battle puzzle difficulty | `ratings.py`: `TARGET_OFFSET`, `START_RATING`/`START_RD`; clamped by `lichess_puzzles.pick_puzzle()` (`MIN/MAX_RATING`) and the `puzzle_filters.ELO_FLOOR` |
| Lowest Elo floor | `puzzle_filters.py`: `ELO_FLOOR`. Also hardcoded in `index.html` (`#bt-f-min` `min=`, `renderFilters()` fallback) |
| Levels and evolution | `partner.py`: `xp_for_level()`, `EVOLVE_AT`. A partner with nothing left to evolve into at one of those levels (Mew, a Charizard, a Charmeleon at Lv 10) gets a Star, then a Crown: `MISSED_EVOLUTION_BADGES`, `cosmetic_badge()` |

## Checking a change in the browser

```bash
python3 verify/verify.py            # all scenarios; screenshots in verify/out/<time>/
python3 verify/verify.py --list
python3 verify/verify.py -s three-miss --headed
VERIFY_FRAMES=1 python3 verify/verify.py -s battle-arena   # also streams animation frames
```

It runs a throwaway copy of the app (free port, copy of `fischer.db`, random password), so your
data is never touched. In that copy only, the battle player's partner is raised to level 10 so it
survives 3 wrong moves. Scenarios live in `verify/scenarios.mjs`. To add one, call
`scenario(name, description, async page => { ... })`, check real page state with `check()`, and
return `{detail, shots: [await shot(page, name)]}`. **Make sure a new check fails on the old code**
before you trust it to pass on the new code.

Scenarios `tap-move` (iPad touch: select, deselect, move, promotion picker), `battle-fx` (all 14 attack effects and the spotlight) `profile-dex` (profile order, battle stats, details pop-up) and `legendary-flow` (banner and link on the main page, then checklist, claims, parent PIN and throw until caught on the profile page; the quest is planted in the throwaway database because the appearance is random) cover the newest features.
