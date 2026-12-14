# TODO

Status read 2026-12-14 from the code and git log (VERSION 1.9.1). Items marked [x] are already fixed.

## Needs a decision from the user
- [ ] Badge trading: 5 design decisions pending (1:1 swap or gifts; duplicate badges or trade the only copy; trade board vs direct proposals vs both; are high-tier/mystery badges untradeable; visible trade history). See TASK_BADGE_TRADING.md.
- [ ] World Tour rewards (masters.py, REWARD_TYPES and per-request rewards) are product proposals not yet approved.

## Half-built
- [ ] Bulk puzzle generation (no bulk code found in the repo).
- [ ] Positional tactic labels: tactics.py tags any move with no other tactic as the single label "positional"; finer labels not built.
- [ ] Crowded Europe map markers on the World Tour map (static/tour.js has no spreading or collision handling).
- [~] Undo/redo buttons: the review panel has Back/Forward (index.html back-btn, forward-btn); no undo/redo buttons in the solving board. Confirm what is wanted.
- [x] Anand and Ding avatars: static/masters/anand.png and ding.png exist.

## Unverified bug
- [ ] Puzzle level shows below 1700 after misses (no floor or cap found in ratings.py, battle.py or app.py; reproduce first).
- [ ] Repeating puzzles: commit 6605c7a fixed solved puzzles repeating in the queue; confirm no repeats remain.
- [ ] Local PGN import adds extra games (cannot tell from code; reproduce with a PGN upload).

## Ideas
- [ ] Chess player stats (player_stats/*.json exist; no further ideas recorded).
- [ ] Pokemon raising.
- [ ] Puzzle Battle.
