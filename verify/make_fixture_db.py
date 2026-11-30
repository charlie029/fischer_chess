#!/usr/bin/env python3
"""Build a stand-in database for verify.py, so the browser checks run without anyone's real data.

  python3 verify/make_fixture_db.py /tmp/fixture.db
  python3 verify/verify.py --db /tmp/fixture.db

It holds two made-up players and puzzles from verify/fixture_lichess_puzzles.csv, a small sample
of the public Lichess puzzle database (CC0):
  bobby  30 queued puzzles, no partner          (the Puzzles checks)
  alex   a Pidgeotto partner, no puzzles needed  (the Battle checks; verify.py levels it up)
The 60 puzzles rated 1700+ are the battle pool, since battles never go below 1700.
"""

import csv
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

PIDGEOTTO = 17


def build(path):
    if os.path.exists(path):
        os.remove(path)
    os.environ["FISCHER_DB"] = path
    import db
    import lichess_puzzles
    import partner
    db.DB_PATH = path
    db.init_db()
    with open(os.path.join(HERE, "fixture_lichess_puzzles.csv"), newline="") as f:
        rows = list(csv.DictReader(f))
    conn = db.get_db()
    conn.executemany("INSERT INTO lichess_puzzles (id, fen, moves, rating, popularity, themes, game_url, openings) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     [(r["id"], r["fen"], r["moves"], int(r["rating"]), int(r["popularity"] or 0), r["themes"],
                       r["game_url"] or None, r["openings"] or None) for r in rows])
    conn.commit()
    conn.close()

    bobby = db.create_user("bobby")["id"]
    alex = db.create_user("alex")["id"]
    queued = 0
    for r in rows:   # the easier puzzles become bobby's own puzzle queue
        if int(r["rating"]) >= 1700 or queued >= 30:
            continue
        p = lichess_puzzles.build_puzzle(r["fen"], r["moves"], r["themes"])
        if not p or len(p["line"]) != 1:
            continue   # the Puzzles tab plays one-move puzzles
        db.save_puzzle(bobby, None, p["fen"], p["best_move_uci"], p["best_move_san"], "", "fixture", 300,
                       p["move_number"], p["turn"], p["tactics"], p["acceptable_uci"])
        queued += 1

    conn = db.get_db()
    conn.execute("INSERT INTO pokedex_catches (user_id, pokemon_id, caught_by) VALUES (?, ?, ?)",
                 (alex, PIDGEOTTO, alex))
    partner.set_partner(conn, alex, PIDGEOTTO)
    conn.commit()
    battle_pool = conn.execute("SELECT COUNT(*) FROM lichess_puzzles WHERE rating >= 1700").fetchone()[0]
    conn.close()
    print(f"{path}: bobby has {queued} puzzles, alex has a Pidgeotto partner, {battle_pool} battle puzzles")
    if queued < 10 or battle_pool < 20:
        sys.exit("Fixture too small: check verify/fixture_lichess_puzzles.csv")


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "out", "fixture.db"))
