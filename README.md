# Fischer Chess

A chess training web app for a family. It turns your own games into puzzles, trains you on them, and
adds a Pokémon-style game on top: a partner that levels up, a Pokédex, daily eggs, trading cards,
and a Puzzle Battle mode that uses the Lichess puzzle database. It also includes a command-line puzzle
generator.

For where each feature lives in the UI and the code, see [FEATURE_MAP.md](FEATURE_MAP.md). For how
to change and release the app, see [AGENTS.md](AGENTS.md).

## Features

**Puzzles from your games**
- Import games from Chess.com or Lichess, or load a local PGN. Importing also generates puzzles.
- Stockfish finds blunders (200 centipawn drop or more) and missed mates. Each becomes a puzzle.
- Each puzzle is classified by tactic (fork, pin, skewer, discovered attack, and others) and has
  acceptable alternative moves within 50 centipawns of the best.
- Board with drag-and-drop or tap-to-move, typed moves (SAN or UCI), hints, a Kotov candidate-move
  step, three-tier feedback (best, acceptable, wrong) and a live in-browser Stockfish after a solve.
- Puzzle queue with skip, bookmark ("Worth a 2nd Look") and a random starting puzzle.
- Stats, blunder-rate trends and a loss analysis page (`/analysis/<username>`) that sorts losses into
  categories.

**Puzzle Battle**
- Battle your partner against a foe by solving Lichess puzzles. Solves attack, wrong moves get you hit.
- Glicko battle rating, with each Lichess puzzle as the opponent.
- Filters for rating, tactic theme and weak spots.

**Pokémon game**
- A partner that gains XP from puzzles, levels up and evolves.
- Catch Pokémon when you solve puzzles, hatch a daily egg, trade cards with other players.
- Badges, a Pokédex with detail pop-ups, and Legendary Challenges (a short list of real-world tasks
  that a parent confirms with a PIN).
- A World Tour: masters from chess, science and art live at real places on a world map. Each gives two
  requests that normal training completes (puzzles, first-try solves, a tactic, Puzzle Battles). Requests pay
  partner food and Pokémon, and both together earn a passport seal. Five chess masters are hidden until you
  earn them.
- ChessTempo "long think" claims, also confirmed by the parent PIN.

## Setup

Requires Python 3. Stockfish is downloaded on first use, or pass your own with `--stockfish`.

```bash
pip install -r requirements.txt     # python-chess, flask, requests, zstandard
python3 app.py                      # http://127.0.0.1:5001
```

The app creates its SQLite database, `fischer.db`, on first run. Players have no passwords, but the
whole site is behind one shared site password.

### Lichess puzzles for Puzzle Battle

Battles need the Lichess puzzle database loaded into `fischer.db`. This streams the public file and
keeps a rated sample, spread evenly over rating bands.

```bash
python3 import_lichess_puzzles.py              # 20000 puzzles, ratings 600-2200
python3 import_lichess_puzzles.py --status     # how many are installed
```

Options: `--limit`, `--min-rating`, `--max-rating`, `--file <csv or csv.zst>`, `--replace`.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `FISCHER_PASSWORD` | `fischer` | Site password. Change it on any shared host. |
| `FISCHER_SECRET_KEY` | random per run | Flask session key. Set it so logins survive a restart. |
| `FISCHER_HOST` | `127.0.0.1` | Bind address. Set it to expose the app on a network. |
| `FISCHER_PORT` | `5001` | Port. |
| `FISCHER_DB` | `fischer.db` next to the code | Database path. |
| `FISCHER_PARENT_PIN` | empty | Parent PIN for ChessTempo and Legendary Challenge confirmations. Empty means approval is off. |
| `FISCHER_LEGENDARY_CHANCE` | `0.05` | Chance a battle starts a Legendary Challenge. |
| `FLASK_DEBUG` | `false` | Flask debug mode. |

## Command-line puzzle generator

`puzzles.py` turns a PGN file into a puzzle PGN that opens in Lichess or Chess.com.

```bash
python3 puzzles.py games.pgn -o puzzles.pgn
python3 puzzles.py games.pgn -p "YourName" -t 150 -d 22 -o my_puzzles.pgn
```

| Flag | Default | Description |
|---|---|---|
| `pgn` | required | Input PGN file |
| `-o` / `--output` | `puzzles.pgn` | Output file |
| `-t` / `--threshold` | 200 | Blunder threshold in centipawns |
| `-d` / `--depth` | 18 | Stockfish search depth |
| `-p` / `--player` | all | Only this player's blunders (case-insensitive match on the White/Black header) |
| `--stockfish` | auto | Path to a Stockfish binary |

Each puzzle is a standalone PGN game with extra headers (`PuzzleNumber`, `PuzzleReason`, `PuzzleMove`,
`PuzzleTurn`, `PuzzleAcceptable`, `PuzzleTactics`, `GameMoves`):

```
[FEN "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"]
[SetUp "1"]
[PuzzleReason "blunder (-312cp)"]
[PuzzleAcceptable "d2d4,b1c3"]
[PuzzleTactics "fork,check"]

4. Qxf7# { Played was Nf3 (blunder (-312cp)) }
```

Tactics detected: fork, pin, skewer, discovered attack, discovered check, back rank mate, smothered
mate, checkmate, check, capture, promotion, trapped piece, and positional for anything else.

## Project layout

| Path | Purpose |
|---|---|
| `app.py` | Flask server, all routes |
| `db.py` | SQLite schema and queries |
| `puzzles.py`, `tactics.py`, `stats.py` | Puzzle generation, tactic classification, player stats |
| `import_games.py`, `lichess_import.py`, `lichess_games.py` | Game import from Chess.com, Lichess and PGN |
| `import_lichess_puzzles.py`, `lichess_puzzles.py`, `puzzle_filters.py`, `core_tactics.py` | Lichess puzzle import, selection and filters |
| `battle.py`, `ratings.py` | Puzzle Battle and the Glicko rating |
| `pokedex.py`, `partner.py`, `badges.py`, `trading.py`, `legendary.py`, `chesstempo.py` | Pokémon game, trading, challenges |
| `loss_analysis.py` | Loss categories for `/analysis/<username>` |
| `templates/`, `static/` | Pages, scripts and sprites |
| `tests/` | Python tests |
| `verify/` | Browser checks (`verify.py`, `scenarios.mjs`) |
| `scripts/deploy.sh` | The only supported way to deploy to the server |

## Development

```bash
python3 -m pytest tests -q           # unit tests
python3 verify/verify.py             # browser scenarios on a throwaway copy of the database
```

Work on a branch, update `FEATURE_MAP.md` and `VERSION` with each feature, and open a pull request.
CI runs the tests and the browser scenarios. See [AGENTS.md](AGENTS.md) for the release steps.

## Tech stack

Python 3, Flask, SQLite, python-chess, Stockfish (native for the CLI, WASM in the browser),
chessboard.js and chess.js, and Chart.js for trends.
