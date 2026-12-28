#!/usr/bin/env python3
"""Load a rated sample of the Lichess puzzle database into Fischer Chess for battles.

The database (CC0) is https://database.lichess.org/lichess_db_puzzle.csv.zst (about 300 MB).
By default this streams it and stops as soon as the sample is full, so only part of the file
is downloaded. Or pass --file with a copy you already have (.csv or .csv.zst).

  python3 import_lichess_puzzles.py                   # 20000 puzzles, ratings 600-2800
  python3 import_lichess_puzzles.py --min-rating 2200 --limit 7500     # add the 2200+ bands
  python3 import_lichess_puzzles.py --theme equality --min-plays 50 --min-rating 1700 --limit 100000
  python3 import_lichess_puzzles.py --replace         # start over (also adds opening and game links)
  python3 import_lichess_puzzles.py --limit 8000 --max-rating 2000
  python3 import_lichess_puzzles.py --file lichess_db_puzzle.csv.zst
  python3 import_lichess_puzzles.py --status          # how many are installed

Needs the zstandard package for .zst files (pip install zstandard).
"""

import argparse
import csv
import io
import sys

import db
import lichess_puzzles

URL = "https://database.lichess.org/lichess_db_puzzle.csv.zst"
BUCKET = 100   # an even number of puzzles per 100-point rating band


def open_source(path):
    """Return a text stream of the CSV, from a local file or a streaming download."""
    if path:
        raw = open(path, "rb")
    else:
        import requests
        resp = requests.get(URL, stream=True, timeout=60)
        resp.raise_for_status()
        raw = resp.raw
    if (path or URL).endswith(".zst"):
        try:
            import zstandard
        except ImportError:
            sys.exit("Reading .zst needs the zstandard package: pip install zstandard")
        raw = zstandard.ZstdDecompressor().stream_reader(raw)
    return io.TextIOWrapper(raw, encoding="utf-8", newline="")


def select(rows, min_rating, max_rating, limit, min_popularity=80, min_plays=500, max_dev=100, theme=None):
    """Pick well-tested puzzles, spread evenly over rating bands. Stops when every band is full.
    theme keeps only puzzles with that Lichess theme (a targeted pass for a rare theme)."""
    bands = list(range(min_rating - min_rating % BUCKET, max_rating, BUCKET))
    cap = max(1, limit // max(1, len(bands)))
    taken = {b: 0 for b in bands}
    out = []
    for r in rows:
        try:
            rating, pop = int(r["Rating"]), int(r["Popularity"])
            plays, dev = int(r["NbPlays"]), int(r["RatingDeviation"])
        except (KeyError, ValueError):
            continue
        if not min_rating <= rating < max_rating or pop < min_popularity or plays < min_plays \
                or dev > max_dev or not r.get("Themes"):
            continue
        if theme and theme not in r["Themes"].split():
            continue
        b = rating - rating % BUCKET
        if taken.get(b, cap) >= cap:
            continue
        if lichess_puzzles.build_puzzle(r["FEN"], r["Moves"], r["Themes"]) is None:
            continue
        taken[b] += 1
        out.append((r["PuzzleId"], r["FEN"], r["Moves"], rating, pop, r["Themes"],
                    r.get("GameUrl") or None, r.get("OpeningTags") or None, dev))
        if all(v >= cap for v in taken.values()):
            break
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--file", help="local lichess_db_puzzle.csv or .csv.zst (default: download)")
    ap.add_argument("--limit", type=int, default=20000, help="how many puzzles to keep (default 20000)")
    ap.add_argument("--min-rating", type=int, default=600)
    ap.add_argument("--max-rating", type=int, default=2800)
    ap.add_argument("--theme", help="keep only puzzles with this Lichess theme, e.g. equality")
    ap.add_argument("--min-plays", type=int, default=500,
                    help="fewest Lichess plays a puzzle needs (default 500; rare themes need lower, e.g. 50)")
    ap.add_argument("--replace", action="store_true", help="clear the installed puzzles first")
    ap.add_argument("--status", action="store_true", help="show how many puzzles are installed and exit")
    args = ap.parse_args(argv)

    db.init_db()
    conn = db.get_db()
    try:
        if args.status:
            n = lichess_puzzles.count(conn)
            lo, hi = conn.execute("SELECT MIN(rating), MAX(rating) FROM lichess_puzzles").fetchone()
            print(f"{n} battle puzzles installed" + (f" (ratings {lo}-{hi})" if n else ""))
            return 0
        if args.min_rating >= args.max_rating or args.limit < 1:
            sys.exit("Need min-rating < max-rating and limit >= 1.")
        print("Reading puzzles..." if args.file else f"Streaming {URL} ...")
        rows = csv.DictReader(open_source(args.file))
        if args.min_plays < 1:
            sys.exit("Need min-plays >= 1.")
        picked = select(rows, args.min_rating, args.max_rating, args.limit,
                        min_plays=args.min_plays, theme=args.theme)
        if not picked:
            sys.exit("No puzzles matched. Check the file and the rating range.")
        if args.replace:
            conn.execute("DELETE FROM lichess_puzzles")
        # INSERT OR REPLACE so an older install gains game links and opening tags.
        conn.executemany("INSERT OR REPLACE INTO lichess_puzzles "
                         "(id, fen, moves, rating, popularity, themes, game_url, openings, rating_dev) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", picked)
        conn.commit()
        print(f"Installed {len(picked)} puzzles. Total now: {lichess_puzzles.count(conn)}.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
