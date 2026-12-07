# Working on Fischer Chess

- **Find features with `FEATURE_MAP.md`.** It lists every page, control id, page variable and the
  function behind each feature. Update it in the same commit when you add or move a feature.
- **Check UI changes in a browser before calling them done.** Run `python3 verify/verify.py`. It
  plays the real page on a throwaway copy of the database and saves screenshots. Look at the
  screenshots too: a passing check can still show a wrong message. For a new behavior, add a
  scenario to `verify/scenarios.mjs`, and confirm it fails on the old code.
- **Run the Python tests** with `python3 -m pytest tests -q`.
- **Leave the real database alone.** Never write to `fischer.db` by hand. The public server's
  database belongs to the kids playing on it: back it up before any change there.
- Keep the version number in `VERSION`: patch for fixes, minor for features.
- **CI must be green before a deploy.** `.github/workflows/ci.yml` runs the tests, a syntax check of
  the page script and `verify/verify.py` on a stand-in database (`verify/make_fixture_db.py`).
- **Tag every release that goes to the public server** with an annotated tag on the deployed
  commit (for example `v1.3.1`), then push that tag. The tag records exactly what is live.

## Releasing (follow in this order; no step may be skipped or reordered)

Why: a rule that only says "please" gets forgotten, so each step is a gate that fails, not advice.
Anything you catch yourself reminding someone of twice should become a check in CI or in
`scripts/deploy.sh`.

1. **Build on a branch.** One concern per commit. Update `FEATURE_MAP.md` and `VERSION` in the same
   commit as the feature, and add or update a scenario in `verify/scenarios.mjs`. Confirm a new
   scenario fails on the old code.
2. **Check locally**: `python3 -m pytest tests -q` and `python3 verify/verify.py`. Read the
   screenshots, not just PASS. For touch or layout changes, also run the app on a copy of the
   database bound to `127.0.0.1` and try it in a browser.
3. **Push the branch and open a PR.** CI (`.github/workflows/ci.yml`) must be green.
4. **Merge the PR into `main`.** Never deploy from an unmerged branch, a working folder, or a
   hand-copied set of files.
5. **Deploy only with `scripts/deploy.sh <commit-on-main> --dry-run`, then without `--dry-run`.** The
   script refuses unless the commit is on `origin/main`, CI is green for that exact commit and the
   server is reachable. It backs up the database and the server's code first, copies exactly that
   commit's files, restarts the service, checks `/login` and `VERSION`, and rolls back on failure.
   Only run it after the owner has said "deploy".
6. **Push the `vX.Y.Z` tag** the script created (it does not push). A person approves this push.
7. **Check on the real device** (iPad Safari for anything touch or layout related). Browser touch
   emulation is not the same. If it is wrong, roll back from the backup the script printed.

Never edit files on the server by hand, and never write to the server's `fischer.db` outside the
app and the script's backup.
