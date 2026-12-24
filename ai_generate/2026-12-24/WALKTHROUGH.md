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

**Second look before the merge:** two independent reviewers read the three pull requests. What they found and could be
reproduced is fixed as well:

| Area | Problem | Now |
| --- | --- | --- |
| Production gate | A staging record without a step order took any new order as the one staging ran | The order comes from `release.json` at the commits staging ran; unknown stays unproven |
| `release run` | A first file that failed partway left no record, so the next run accepted what it broke | A failed run always leaves a record |
| `release run --resume` | A failed resume forgot the starting point of schemas without a step | It is kept |
| `release run --full` | It dropped the record of a failed run, also on production | Production keeps it; DEV and staging say so |
| `query` | An error message could quote text from a result row | Only SQLcl's own error block is quoted |
| `deploy --env prod` | Ignored files, an unreadable Git checkout and `--app-source-dir` on the project folder passed | Refused |
| `staging-neutralize` | A full disk could empty the undo file while it was rewritten | The new file is written beside the old one first |
| Backup, compare | A 4-byte character just before byte 4,000 shifted the repaired line | Counted in the units of a CLOB |
| `compare-schema` | An object whose definition could not be read was called missing or extra | Left out; the read error is reported |
| Pre-push check | The last line said all checks passed although a test was not run | It counts the tests that were not run |

**Third look:** two more reviewers read the result. Two of the faults they found came from the fixes above. All that could
be reproduced is fixed:

| Area | Problem | Now |
| --- | --- | --- |
| `release run --resume` | A retry without `--resume` that finished no file emptied the list of finished files | The list is kept; a run that stops before its first apply session writes nothing |
| `compare-schema` | An index missing on the target was not reported when another table had one of that name | Only objects that were asked for count as not read |
| Production gate | Steps moved between a failed run and `--resume` could count as proven | They stay unproven, also after the next staging run |
| Production gate | The order read from Git named steps `adopt` had left out, and failed on file names without their folder | Read with the same rules as the bundle |
| `release run --resume` | A failed run on another database could take over the starting point of the first one | The record keeps the database it was read on |
| `query` | A row starting with "Unknown connection", or a literal of the query, could be quoted | Neither is |
| `deploy --env prod` | Git-ignored files inside a submodule passed; the variables of a Git hook confused the check | Checked inside submodules; the variables are ignored |
| Publish on Windows | A name the console cannot show failed the check after a good import | The name is shown escaped |
| Pre-push check | A removed test helper without an underscore made the check fail | Known from the lock file |

**Behaviour changed on purpose**

1. `deploy --env prod` refuses an app folder with uncommitted or Git-ignored files, or one Git cannot check.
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
