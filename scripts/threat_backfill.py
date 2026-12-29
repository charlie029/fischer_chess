#!/usr/bin/env python3
"""Find the Threat: check every queued own-game puzzle once with Stockfish (see threats.py).

Run once after deploying v2.1; afterwards the app's background worker checks new imports.

  python3 scripts/threat_backfill.py              # every unchecked puzzle
  python3 scripts/threat_backfill.py --user Lin --limit 50
  python3 scripts/threat_backfill.py --status     # counts by kind, nothing checked
"""
import argparse
import os
import sys
import time

# Also runs as `python3 - < scripts/threat_backfill.py` from the app folder (deploy.sh doesn't ship scripts/).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if "__file__" in globals() else os.getcwd())

import chess.engine  # noqa: E402

import db  # noqa: E402
import threats  # noqa: E402


def status(conn):
    rows = conn.execute("SELECT kind, COUNT(*), SUM(asked), SUM(answered_at IS NOT NULL), SUM(correct) "
                        "FROM puzzle_threats GROUP BY kind").fetchall()
    for k, n, asked, done, right in rows:
        print(f"{k:7} {n:5}  asked {asked or 0:5}  answered {done or 0:5}  correct {right or 0:5}")
    for r in conn.execute("SELECT reason, COUNT(*) FROM puzzle_threats WHERE kind = 'skip' GROUP BY reason"):
        print(f"   skip: {r[0]} {r[1]}")
    print(f"unchecked {len(threats.pending_ids(conn, 10 ** 9))}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", help="only this player's puzzles")
    ap.add_argument("--limit", type=int, default=10 ** 9)
    ap.add_argument("--secs", type=float, default=threats.LOOK_SECS, help="engine time per look")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args(argv)
    db.init_db()
    conn = db.get_db()
    try:
        if args.status:
            status(conn)
            return 0
        uid = None
        if args.user:
            u = conn.execute("SELECT id FROM users WHERE username = ?", (args.user,)).fetchone()
            if not u:
                sys.exit(f"No player called {args.user}.")
            uid = u[0]
        path = threats.engine_path()
        if not path:
            sys.exit("Stockfish not found. Install it or set FISCHER_STOCKFISH.")
        todo = len(threats.pending_ids(conn, args.limit, uid))
        print(f"Checking {todo} puzzles with {path} ...")
        t0, done, total = time.time(), 0, {}
        with chess.engine.SimpleEngine.popen_uci(path) as eng:
            while done < todo:
                got = threats.run_pending(conn, eng, min(25, todo - done), uid, secs=args.secs)
                if not got:
                    break
                for k, v in got.items():
                    total[k] = total.get(k, 0) + v
                done += sum(got.values())
                print(f"  {done}/{todo}  {total}  {time.time() - t0:.0f}s", flush=True)
        status(conn)
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
