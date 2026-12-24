# Walkthrough 2026-12-24

## 1. Fixes from the full review and an end-to-end run

**Request / decision:** the maintainer asked for a full review of the 26.1 and 26.2 templates, for all findings to be
fixed, and for an extensive end-to-end run on local databases with real cases.

**Before (observation):** the review found 9 issues. The end-to-end run (three throwaway pluggable databases standing in
for DEV, staging and production) found 19 more problems, and fixing those uncovered a few others.

**What changed:** most fixes are in the shared core (see `.core-stamp.json`); the template's own scripts are in
[review-fixes.patch](review-fixes.patch). The 26.2 template received the same fixes.

| Area | Problem | Now |
| --- | --- | --- |
| Production app check | The two Git-ignored files `export` writes blocked a production release | They are left out of the app fingerprint |
| `release run` | DDL that broke code in another schema was reported as clean | The other schemas of the profile are checked too |
| `release run` | Repeating a refused run accepted the object the first run broke | A failed run records its baseline in every environment |
| `release run` | One more step after staging blocked production | Steps added at the end of a section are accepted |
| `release run` | A closed bundle satisfied `after` | The run waits for the bundle that replaced it |
| Publish, deploy | An app with an active automation failed when the target had it disabled | A differing schedule status is a `NOTICE` |
| `deploy --env prod` | Uncommitted app edits were sent without a word | Refused; staging and `--manual` warn |
| Collect, backup, compare | Lines over 4,000 bytes, views ending in `--`, object types | Exact text, a valid file, no false difference |
| `staging-neutralize` | Undo lost when the session died; dated grants and running jobs left active | Undo first, dates kept, running jobs named |
| `dev-test` | Neither built-in scenario could pass (three faults behind each other) | Both pass; the text report gives the reason of a failure |
| `needs`, `release list`, `query`, `compare-env` | Missed renames and drops, a crash on a non-UTF-8 file, vague messages, 14,000 identical lines | Covered, named, explained, counted |

**Behaviour changed on purpose**

1. `deploy --env prod` refuses an app folder with uncommitted files.
2. A schedule status that differs after an import no longer fails publish or deploy.
3. `staging-neutralize --apply` exits 1 while a job is still running, and does not stop it.
4. After the upgrade, an app bundle that was staged with the two local export files in its fingerprint shows as stale
   once; its next staging run imports the app again.

**Commands and results:** see the pull request for the test totals. Every fix has a test that failed first. App deployment, promotion and drift were run live on APEX 26.1.5.

**Not verified:** Windows by hand (CI only), a live APEX 26.2 database, two publishes at the same instant, a full disk,
restoring from `scratch/backups/`.

**Open:** names with a space in `01-ddl/` and carriage returns inside literals are listed in
[known limitations](../../docs/known-limitations.md). A bundle of 200 steps that alternates between schemas took about six
minutes, because each change of schema starts a new batch.
