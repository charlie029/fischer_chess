#!/usr/bin/env bash
# Deploy a released commit to the Lightsail server. This is the ONLY supported way to deploy:
# it makes the safe order the only order (see "Releasing" in AGENTS.md).
#
#   scripts/deploy.sh <commit-or-tag>              # checks, then shows what would change and asks
#   scripts/deploy.sh <commit-or-tag> --dry-run    # checks and shows what would change, touches nothing
#   scripts/deploy.sh <commit-or-tag> --yes        # no prompt (only after the owner said "deploy")
#
# It refuses to run unless:
#   1. the commit is on origin/main (the PR is merged),
#   2. GitHub Actions CI finished green for that exact commit,
#   3. the server answers over ssh and sudo works without a password.
# Then it backs up the database and the server's code, copies exactly that commit's files,
# restarts the service, checks it came back on the new VERSION, and rolls back if not.
# Finally it creates the annotated release tag locally. Pushing the tag is left to a person.
set -euo pipefail

HOST="${FISCHER_DEPLOY_HOST:-fischer-lightsail}"
DIR="${FISCHER_DEPLOY_DIR:-fischer-chess}"           # relative to the server user's home
SERVICE="${FISCHER_DEPLOY_SERVICE:-fischer-chess}"
GH_REPO="${FISCHER_GH_REPO:-charlie029/fischer_chess}"
PORT="${FISCHER_DEPLOY_PORT:-5001}"

die() { echo "REFUSED: $*" >&2; exit 1; }
say() { echo "==> $*"; }

ref="${1:-}"; [ -n "$ref" ] || die "usage: scripts/deploy.sh <commit-or-tag> [--dry-run|--yes]"
shift || true
dry=0; yes=0
for a in "$@"; do
  case "$a" in
    --dry-run) dry=1 ;;
    --yes) yes=1 ;;
    *) die "unknown option $a" ;;
  esac
done

cd "$(git rev-parse --show-toplevel)"
sha="$(git rev-parse --verify "$ref^{commit}" 2>/dev/null)" || die "$ref is not a commit in this repository"
short="${sha:0:7}"

# --- Gate 1: merged to main ----------------------------------------------------------------
say "Gate 1: is $short on origin/main?"
git fetch -q origin main || die "could not fetch origin/main"
git merge-base --is-ancestor "$sha" origin/main || die "$short is not on origin/main. Open the PR, let CI pass and merge it first."

# --- Gate 2: CI green for exactly this commit -----------------------------------------------
say "Gate 2: did CI pass for $short?"
ci="$(curl -fsS --max-time 20 "https://api.github.com/repos/$GH_REPO/actions/runs?head_sha=$sha" 2>/dev/null \
  | python3 -c '
import sys, json
runs = json.load(sys.stdin).get("workflow_runs", [])
ci = [r for r in runs if r.get("name") == "CI"]
if not ci:
    print("none")
else:
    r = max(ci, key=lambda r: r["created_at"])
    print(r["status"] + "/" + str(r["conclusion"]) + " " + r["html_url"])
')" || die "could not read CI status from GitHub (failing closed)"
case "$ci" in
  "completed/success "*) echo "    CI green: ${ci#completed/success }" ;;
  none) die "no CI run found for $short. Push it (a branch or main) and wait for CI." ;;
  *) die "CI is not green for $short: $ci" ;;
esac

# --- Gate 3: server reachable, sudo works ---------------------------------------------------
say "Gate 3: can I reach $HOST and restart $SERVICE?"
ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "sudo -n true && test -d '$DIR'" || die "cannot ssh to $HOST, or sudo needs a password, or ~/$DIR is missing"

new_ver="$(git show "$sha:VERSION" | tr -d '[:space:]')"
old_ver="$(ssh "$HOST" "cat '$DIR/VERSION' 2>/dev/null" | tr -d '[:space:]' || true)"
say "Deploying $short: server ${old_ver:-unknown} -> $new_ver"
[ "$new_ver" != "$old_ver" ] || echo "    (VERSION is unchanged: is this the commit you meant?)"

# --- What would change -------------------------------------------------------------------------
stage="$(mktemp -d)"; trap 'rm -rf "$stage"' EXIT
git archive "$sha" | tar -x -C "$stage"
# Only application files go to the server. Never the database, backups, tests or tooling.
RSYNC_FILTER=(--include='/*.py' --include='/VERSION' --include='/requirements.txt'
              --include='/templates/' --include='/templates/***' --include='/static/' --include='/static/***' --exclude='*')
say "Files that would change on the server:"
rsync -rnci "${RSYNC_FILTER[@]}" -e ssh "$stage/" "$HOST:$DIR/" | grep -v '^\.d' || echo "    (nothing)"

if [ "$dry" = 1 ]; then say "Dry run: nothing was changed."; exit 0; fi
if [ "$yes" != 1 ]; then
  read -r -p "Type 'deploy' to continue: " ans; [ "$ans" = "deploy" ] || die "not confirmed"
fi

# --- Backup ----------------------------------------------------------------------------------
stamp="$(date +%Y%m%d-%H%M%S)"
bk="backups/deploy-$stamp-pre-$new_ver"
say "Backing up to ~/$DIR/$bk"
ssh "$HOST" "set -e; cd '$DIR'; mkdir -p '$bk'
  python3 - <<'PY'
import sqlite3
src = sqlite3.connect('fischer.db'); dst = sqlite3.connect('$bk/fischer.db')
src.backup(dst); dst.close(); src.close()
PY
  tar czf '$bk/code.tgz' *.py templates VERSION requirements.txt 2>/dev/null || tar czf '$bk/code.tgz' *.py templates VERSION
  test -s '$bk/fischer.db' && test -s '$bk/code.tgz'"

rollback() {
  echo "ROLLING BACK to the backup in ~/$DIR/$bk" >&2
  ssh "$HOST" "set -e; cd '$DIR'; tar xzf '$bk/code.tgz'; sudo -n systemctl restart '$SERVICE'" \
    && echo "Rolled back. The database was not modified by this script (backup copy: ~/$DIR/$bk/fischer.db)." >&2 \
    || echo "ROLLBACK FAILED. Restore by hand from ~/$DIR/$bk" >&2
}

# --- Copy, restart, check --------------------------------------------------------------------
say "Copying files"
rsync -rc "${RSYNC_FILTER[@]}" -e ssh "$stage/" "$HOST:$DIR/" || { rollback; die "copy failed"; }
say "Restarting $SERVICE"
ssh "$HOST" "sudo -n systemctl restart '$SERVICE'" || { rollback; die "restart failed"; }

ok=0
for _ in $(seq 1 20); do
  sleep 1.5
  code="$(ssh "$HOST" "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/login" 2>/dev/null || true)"
  active="$(ssh "$HOST" "systemctl is-active '$SERVICE'" 2>/dev/null || true)"
  [ "$code" = "200" ] && [ "$active" = "active" ] && { ok=1; break; }
done
[ "$ok" = 1 ] || { rollback; die "the app did not come back healthy (login answered '${code:-none}', service '${active:-?}')"; }
live_ver="$(ssh "$HOST" "cat '$DIR/VERSION'" | tr -d '[:space:]')"
[ "$live_ver" = "$new_ver" ] || { rollback; die "server VERSION is $live_ver, expected $new_ver"; }
say "Healthy: $SERVICE is active, /login is 200, VERSION $live_ver"

# --- Tag -------------------------------------------------------------------------------------
tag="v$new_ver"
if git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
  [ "$(git rev-parse "$tag^{commit}")" = "$sha" ] || echo "WARNING: tag $tag already exists on a different commit. Not moved." >&2
else
  git tag -a "$tag" "$sha" -m "Fischer Chess $new_ver, deployed $(date -u +%Y-%m-%dT%H:%MZ)"
  say "Created tag $tag on $short"
fi
echo
echo "Done. Next, a person should: git push origin $tag"
echo "Rollback copy of the previous code and database: ~/$DIR/$bk"
