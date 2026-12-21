#!/usr/bin/env python3
"""Play as Your Opponent: per-player counts of reviews and how they ended.

Usage: python3 scripts/review_report.py [--db fischer.db]
Read-only. Shows offered, declined, started, correct, gave_up and later, split by wrong_move
(offered while solving) and candidate (the child tapped "Test this move" after solving).
"""
import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import reviews  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fischer.db"))
    args = ap.parse_args()
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = reviews.report(conn)
    if not rows:
        print("No reviews recorded yet.")
        return
    print("player\tsource\toutcome\tcount\twrong_tries")
    for r in rows:
        print(f"{r['player']}\t{r['source']}\t{r['outcome']}\t{r['n']}\t{r['wrong_tries'] or 0}")


if __name__ == "__main__":
    main()
