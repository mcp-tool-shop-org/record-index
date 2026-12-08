# record-index: how it works

Mapped at 2026-12-08 from commit 71298ed by Atlas 1.28.0.

## What this is

7 parts, mostly Python (28 files), CSS (2), TypeScript (2), Astro (1) and JavaScript (1). Work enters through 5 doors; CI and Release each reach 3 parts, and CI is followed because a pull request goes through it. It publishes to PyPI. It deploys a site to GitHub Pages. People import record_index.

## What changed since 2026-12-05 (22d6fa8)

- fuzz now imports record_index.
- tests now imports fuzz.
- CI's pull request trigger now also names `CONTRIBUTING.md`, `fuzz/**` and `uv.lock`.
- CI's push trigger now also names `CONTRIBUTING.md`, `fuzz/**` and `uv.lock`.
- CI now also checks fuzz/ and record_index/.
- And 5 more changes to doors.
- docs/experiments is now written by fuzz/fuzz_record_index.py.
- docs/experiments/E01-kickoff.md is now written by fuzz/fuzz_record_index.py.
- docs/experiments/E01-ruling.md is now written by fuzz/fuzz_record_index.py.
- And 1 more new writer or reader of a place.
- fuzz is a new part, drawn from `fuzz/**`.
- 6 files added and 17 changed content, across 5 parts.

## What comes in

1. **CI.** On a pull request touching 9 paths; on a push touching 9 paths; or by hand. Runs tests/; checks fuzz/ and record_index/.
2. **Release.** When a tag matching `v*` is pushed; or by hand. Runs record_index/__init__.py and tests/; checks record_index/ and fuzz/.
3. **pages.** On a push to main touching 2 paths; or by hand. Runs site/astro.config.mjs and site/src/.
4. **OpenSSF Scorecard.** On a `branch_protection_rule` event; on a schedule (`7 17 * * 5`), Friday at 17:07 UTC; or by hand. Runs no file this map can see.
5. **record_index** (the package people import). Loads record_index/__init__.py.

## What happens through CI

1. The workflow runs tests/ in tests; it checks fuzz/ in fuzz and record_index/ in record_index.
2. It writes to docs/experiments/ and docs/profile.json, which are not tracked.
3. It uploads coverage to Codecov.

## Who reads the results

CI writes only to docs/experiments/ and docs/profile.json, which are not tracked.

## The other doors

**Release** runs record_index/__init__.py and tests/, checks record_index/ and fuzz/, writes to docs/experiments/ and docs/profile.json, which are not tracked, publishes to PyPI, creates a GitHub release, and uploads release-assets/* and files named at run time to the release.

**pages** runs site/astro.config.mjs and site/src/, and deploys the site.

**OpenSSF Scorecard** runs no file this map can see and uploads a SARIF report to code scanning.

**record_index** (the package people import) loads record_index/__init__.py.

## What breaks what

- **record_index** is imported by 1 part (fuzz), and by 1 more only from tests; it sits on the path of 3 doors.
- **fuzz** is imported only from tests, by 1 part (tests), and sits on the path of 2 doors.
- **tests** is imported by no other part and sits on the path of 2 doors.

## What tends to change together

No two source files changed together often enough to name.

Window: 180 days; a pair counts from 3 shared commits, since the window holds fewer than 30 qualifying commits.

## What no test touches

Every code part is imported by at least one test.

## Written but never read

No place this map can see is written, so none goes unread.

## Helpers that look duplicated

No two parts export a helper that looks alike.

## Generated, never hand-edited

Nothing in this repository writes to a tracked place this map can see.

## Hand-authored

People write .github/, the repository root and site/. The data in docs/ is written by no code this map names; 1 write with a path built at run time may land here.

## Where to start

record_index/__init__.py → record_index/conventions.py

Read those in order to follow one import of record_index end to end. This path follows record_index (the package people import) from its entry, since CI runs only tests and checks.

## What this map cannot see

- 1 import could not be resolved: `tests/test_packaging.py` imports a path built at run time.
- 1 write and 1 read use paths built at run time and are not named here.
- 4 writes go to places this repository does not track, so they are not listed as generated.
- 7 writes and 3 reads go to a path their caller passes, not to this repository.
- Statistics confidence is low: fewer than 30 qualifying commits in the window, and fewer than 25 source files reach 10 revisions.

Regenerate with `npx --yes @dogfood-lab/atlas map`.
