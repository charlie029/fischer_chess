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
