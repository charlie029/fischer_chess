#!/usr/bin/env python3
"""Play through Fischer Chess in a real browser and check that the UI does what it should.

Starts a throwaway copy of the app (its own port, a copy of the database, a random password),
drives it with Playwright scenarios from verify/scenarios.mjs, saves a screenshot per scenario
and prints PASS/FAIL. Your real fischer.db is never written to.

  python3 verify/verify.py                      # all scenarios
  python3 verify/verify.py -s three-miss        # one scenario
  python3 verify/verify.py --list               # what scenarios exist
  python3 verify/verify.py --headed --keep      # watch it, and keep the temp copy afterwards

See FEATURE_MAP.md for what each scenario covers and how to add one.
"""

import argparse
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
SCENARIOS = os.path.join(HERE, "scenarios.mjs")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def playwright_dir():
    """Where Playwright lives: $PLAYWRIGHT_PATH, a local node_modules, or the global npm install."""
    if os.environ.get("PLAYWRIGHT_PATH"):
        return os.environ["PLAYWRIGHT_PATH"]
    local = os.path.join(REPO, "node_modules", "playwright")
    if os.path.isdir(local):
        return local
    try:
        root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        root = ""
    for cand in (os.path.join(root, "playwright"), os.path.join(root, "@playwright", "cli", "node_modules", "playwright")):
        if os.path.isdir(cand):
            return cand
    sys.exit("Playwright not found. Install it with: npm i -g playwright && npx playwright install chromium")


def wait_up(url, proc, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            urllib.request.urlopen(url, timeout=2)
            return True
        except urllib.error.HTTPError:
            return True          # 302 to /login, 401: the server is answering
        except (urllib.error.URLError, OSError):
            time.sleep(0.3)
    return False


def seed(db_path, battle_user):
    """Test data in the throwaway copy only: a level-10 partner for the battle user, so it lives
    through 3 wrong moves (a level-1 partner faints on the 3rd, which hides what the page does)."""
    import sqlite3
    conn = sqlite3.connect(db_path)
    row = conn.execute("SELECT pa.user_id, pa.pokemon_id FROM partner_active pa JOIN users u ON u.id = pa.user_id "
                       "WHERE u.username = ?", (battle_user,)).fetchone()
    if row:
        conn.execute("INSERT INTO partner_xp (user_id, pokemon_id, xp) VALUES (?, ?, 315) "
                     "ON CONFLICT(user_id, pokemon_id) DO UPDATE SET xp = MAX(xp, 315)", row)
        conn.execute("UPDATE battles SET status = 'fled' WHERE user_id = ? AND status = 'active'", (row[0],))
        conn.commit()
    conn.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-s", "--scenario", action="append", help="run only this scenario (repeatable)")
    ap.add_argument("--list", action="store_true", help="list the scenarios and exit")
    ap.add_argument("--db", default=os.path.join(REPO, "fischer.db"), help="database to copy (default: fischer.db)")
    ap.add_argument("--puzzle-user", default="bobby", help="user for the Puzzles scenarios (default: bobby)")
    ap.add_argument("--battle-user", default="alex", help="user with a partner, for Battle scenarios (default: alex)")
    ap.add_argument("--out", help="screenshot folder (default: verify/out/<timestamp>)")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    ap.add_argument("--keep", action="store_true", help="keep the temp database and server log")
    args = ap.parse_args()

    node_env = dict(os.environ, PLAYWRIGHT_PATH=playwright_dir())
    if args.list:
        sys.exit(subprocess.run(["node", SCENARIOS, "--list"], env=node_env).returncode)
    if not os.path.exists(args.db):
        sys.exit(f"No database at {args.db}")

    work = tempfile.mkdtemp(prefix="fischer-verify-")
    db_copy = os.path.join(work, "fischer.db")
    shutil.copy2(args.db, db_copy)
    seed(db_copy, args.battle_user)
    out = args.out or os.path.join(HERE, "out", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(out, exist_ok=True)
    port, password = free_port(), secrets.token_urlsafe(12)
    parent_pin = "4321"   # throwaway server only; the Legendary Challenge scenario types it in
    base = f"http://127.0.0.1:{port}"
    log_path = os.path.join(work, "server.log")

    server_env = dict(os.environ, FISCHER_DB=db_copy, FISCHER_PORT=str(port), FISCHER_HOST="127.0.0.1",
                      FISCHER_PASSWORD=password, FISCHER_SECRET_KEY=secrets.token_hex(16), FLASK_DEBUG="false",
                      FISCHER_PARENT_PIN=parent_pin, FISCHER_LEGENDARY_CHANCE="0",   # no random legendary popups in other scenarios
                      FISCHER_THREAT_WORKER="0",       # threat questions are planted by the scenario that needs them
                      FISCHER_OEMBED="off")            # Watch & Learn: no YouTube lookups from the test server
    with open(log_path, "w") as log:
        server = subprocess.Popen([sys.executable, os.path.join(REPO, "app.py")], cwd=REPO,
                                  env=server_env, stdout=log, stderr=subprocess.STDOUT)
    try:
        if not wait_up(base + "/", server):
            print(open(log_path).read()[-2000:])
            sys.exit("The app did not start.")
        node_env.update(VERIFY_BASE=base, VERIFY_PASSWORD=password, VERIFY_OUT=out,
                        VERIFY_PUZZLE_USER=args.puzzle_user, VERIFY_BATTLE_USER=args.battle_user,
                        VERIFY_DB=db_copy, VERIFY_PIN=parent_pin,
                        VERIFY_HEADED="1" if args.headed else "",
                        VERIFY_ONLY=",".join(args.scenario or []))
        run = subprocess.run(["node", SCENARIOS], env=node_env, capture_output=True, text=True, timeout=600)
        sys.stderr.write(run.stderr)
        results = []
        for line in run.stdout.splitlines():
            if line.startswith("RESULT "):
                results.append(json.loads(line[7:]))
            else:
                print(line)
        if not results:
            sys.exit("No scenario ran (check the name with --list).")
        width = max(len(r["name"]) for r in results)
        for r in results:
            mark = "PASS" if r["ok"] else "FAIL"
            print(f"{mark}  {r['name']:<{width}}  {r['detail']}")
            for shot in r.get("shots", []):
                print(f"      screenshot: {shot}")
        failed = [r for r in results if not r["ok"]]
        print(f"\n{len(results) - len(failed)}/{len(results)} passed. Screenshots in {out}")
        return 1 if failed else 0
    finally:
        server.terminate()
        try:
            server.wait(5)
        except subprocess.TimeoutExpired:
            server.kill()
        if args.keep:
            print(f"Kept temp copy: {work}")
        else:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
