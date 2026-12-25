# Lean 6-step release bundle workflow

Schema, stored-code, ORDS, verification, and APEX app releases use focused release folders under `releases/<slug>/`. There is no migration ledger, no attempt-resolution state machine, no capsule archive, and **zero interactive `[y/N]` stdin prompts** in `release` commands — every step is deterministic and agent-runnable, guarded by `--confirm-target <db_unique_name>`, `baseSha256` optimistic locking for patches, target object backups, and before/after invalid-object delta checks.

## Bundle layout

```text
releases/<slug>/
├── release.json
├── 01-ddl/       # Ordered DDL / data SQL scripts (optional)
├── 02-code/      # Packages, views, triggers, procedures, functions, types
├── 03-ords/      # ORDS module scripts (optional)
├── 04-verify/    # Read-only verification / smoke SQL scripts (optional)
└── state/        # Written by `release run`: dev.json, staging.json, prod.json (commit them);
                  # a failed DEV/staging run adds <env>.partial.json for --resume
```

- `slug`: lowercase identifier matching `^[a-z0-9][a-z0-9._-]*$`.
- **`release.json` (`schemaVersion: 1`):**
  - `slug`: bundle folder name.
  - `status`: `"draft"` (mutable), `"staged"` (set by a successful `--env staging` run whose state matches every file and app) or `"deployed"` (locked after a successful `--env prod` run). `release collect` on a staged bundle sets it back to `"draft"`; a hand edit cannot change the JSON, so `list`, `check`, `run` and `status` compute the effective status from fingerprints and show `staged (stale: N changed)`.
  - `stagedAt`, `stagedTarget`, `stagedCommit`: written by a successful staging run.
  - `createdAt`: ISO-8601 UTC timestamp.
  - `deployedAt`, `deployedTarget`, `deployedCommit`: written automatically when `release run --env prod` succeeds; `deployedWithoutStagingProof: true` is added when `--no-staging-proof` was used.
  - `schemas`: optional/inferred ordered list of touched schema names.
  - `ddl`: ordered list of `{ "schema": "<SCHEMA>", "file": "01-ddl/001-add-column.sql", "objects"?: [...] }` entries. Optional `objects` lists `{"objectType": "...", "objectName": "..."}` or `"TYPE:NAME"` strings to back up; when omitted, `release` automatically extracts candidate existing object references (`ALTER TABLE`, `DROP ...`, `CREATE [OR REPLACE] ...`, `GRANT ... ON`) from the SQL file.
  - `code`: ordered list of `{ "schema", "file", "objectType", "objectName", "mode", "baseSha256"? }` entries:
    - `mode: "new"`: object must not already exist on target (unless `--allow-existing` is passed).
    - `mode: "replace"`: full overwrite (creates or replaces on target).
    - `mode: "patch"`: requires `baseSha256` (64-char hex SHA-256 of normalized target `ALL_SOURCE` text). `release check` and `release run` **refuse** if live target source changed since capture and write a unified diff to `scratch/release-diffs/`.
  - `ords`: optional ordered list of `{ "schema", "file", "objects"?: [...] }` entries under `03-ords/`.
  - `verify`: optional ordered list of `{ "schema", "file" }` entries under `04-verify/` (read-only smoke SQL).
  - `apps`: optional list of numeric APEX app IDs deployed in Step 5 via `scripts/deploy.sh` (`--env staging` and `--env prod`; a `--env dev` run applies the SQL and skips the apps, which reach DEV through `scripts/team.sh publish <app_id> --env dev`).
  - `needs`: optional list of what must already exist on the target (see [What must already exist](#what-must-already-exist-needs)).
  - `environments`: optional list from `"dev"`, `"staging"` and `"prod"`: where the bundle may run. Missing means all three. See [Where a bundle may run](#where-a-bundle-may-run-environments).
  - `features`: optional list of short texts naming what the folder holds. `release list` prints them; a folder without them gets a warning, never a refusal.
  - `acceptsChanges`: optional `true` / `false` (default `true`). With `false`, `release list` shows the folder under "Closed, do not add code" and `release collect` refuses to add to it. It can still be checked and run.
  - `forbiddenPatterns`: optional list of uppercase glob/prefix patterns (such as `"HR_WF_*"`) refused in bundle filenames or SQL.
- Duplicate `file` references across `ddl`, `code`, `ords`, and `verify` are refused.

### What a bundle file may contain

SQL and PL/SQL, plus these SQLcl commands: `PROMPT`, `REM`, `SHOW ERRORS`, `WHENEVER SQLERROR|OSERROR EXIT FAILURE` (or `SQL.SQLCODE`, with optional `ROLLBACK`) and one option per `SET` command (`DEFINE OFF`, `SCAN OFF`, `SQLBLANKLINES ON`, `SERVEROUTPUT`, `ECHO`, `FEEDBACK`, `VERIFY`, `TIMING`, `TIME`, `TERMOUT`, `HEADING`, `TRIMSPOOL`, `TRIMOUT`, `TAB`, `PAGESIZE`, `LINESIZE`, `LONG`, `LONGCHUNKSIZE`, `SQLFORMAT`, `ENCODING`). The target is verified for one session, so everything else is refused before any session opens, including `CONNECT`, `HOST`/`!`/`$`, `@`/`START`, `SCRIPT`, `EXIT`, `SPOOL`, `EXEC`, `ALIAS` and `WHENEVER ... CONTINUE`. Also refused: a comment or quoted text left open, and a statement whose first word is glued to what follows it (write `SELECT (1)`, not `SELECT(1)`), and the runner's own progress markers (`RELEASE_STEP_START:` and the like). A line that begins like a SQLcl `CONNECT` or is a `SCRIPT` command is refused even inside a string or comment, so reword it. A view whose query declares a function (`WITH FUNCTION`) is also refused; create it with `EXECUTE IMMEDIATE` from a block. Apply and `04-verify` sessions run SQLcl restricted (`-R 3`: no host commands, spooling or nested scripts), and the database and user are checked again after every file.

**`@file`, `@@file` and `START file`** are allowed when the project's `.env` holds `SQLCL_RESTRICTED=0`:

- The command puts the text of the included file in place of the line before anything is checked or run. The checks above, the record of what was applied, the review of a changed file and the production commit all cover the included text, and changing an included file makes its step run again.
- The name is looked up next to the file that includes it, then in the bundle folder; `.sql` may be left out. The file must be a regular file inside the bundle. `..`, an absolute path, a URL, arguments (`@file a b`), a file that includes itself, and a last statement without `;` or `/` are refused.
- List only the outer file in `release.json`. In production the included files are read from the release commit, like the listed ones.

The setting removes a protection. With it, apply and verify sessions run SQLcl without `-R 3`, so the text checks above are the only thing that keeps `HOST`, `SPOOL` and other SQLcl commands out of a release; without it, SQLcl itself refuses them as well. Leave it at `1` if your bundles do not use `@file`. `release check` prints a warning while it is off. Only the `.env` file counts: a variable of the same name in the shell is ignored.

`04-verify` is read-only: `SELECT`, `WITH` and PL/SQL blocks without `COMMIT` or `ROLLBACK`. Dynamic SQL there must be a query written as a literal that starts with `SELECT` or `WITH`; `DBMS_SQL.EXECUTE`, `EXEC_DDL_STATEMENT` and `DBMS_TRANSACTION.COMMIT`/`ROLLBACK` are refused, also written with quoted names. This guards against mistakes and is not a sandbox: a procedure the script calls, or text passed to `DBMS_SQL.PARSE`, can still change data or objects.

### What must already exist (`needs`)

List what the bundle depends on but does not install. `release check` and `release run` test every entry on the target in a read-only session, after the identity check and before the backup and any DDL. All missing items are reported together and the run is refused, so nothing is dropped first. `--resume` tests them again.

```json
"needs": [
  {"type": "object", "schema": "APP", "objectType": "TABLE", "name": "ORDERS"},
  {"type": "column", "schema": "APP", "table": "ORDERS", "column": "PAYMENT_METHOD"},
  {"type": "routine", "schema": "APP", "package": "ORDER_PKG", "name": "CAPTURE"},
  {"type": "query", "schema": "APP", "sql": "SELECT 1 FROM order_types t WHERE t.code = 'WEB'", "message": "order type WEB is missing"}
]
```

- `object`, `column` and `routine` names are uppercase. A `routine` must be public in the package specification.
- A `query` is one read-only `SELECT` or `WITH` that must return at least one row; `message` is what the refusal says. It follows the rules of `scripts/team.sh query` and may not name a database function; a table alias counts too, so do not use an alias such as `v` (with APEX, `V` is a public function). `SELECT COUNT(*)` always returns a row, so put the condition in `WHERE`. It runs in `schema`, so unqualified table names resolve there; `schema` may be left out when the bundle has exactly one.
- Each entry is tested with the login configured for its schema. When `.env` has none, the bundle's own login tests it, so an object that login cannot see counts as missing.
- An object or column that the bundle installs itself is refused: `needs` is only for what must exist before the run. An object or column that the bundle drops or renames is refused too: it exists on the first run only, so a rerun or `--resume` could never pass.
- A bundle that drops an object of any type and has no `needs` gets a warning. Any release that drops an object must have `needs`.

### Where a bundle may run (`environments`)

`"environments": ["dev"]` makes a DEV-only bundle. `check` and `run` refuse a bundle on an environment that is not listed, and `release order --env <env>` leaves it out. A bundle that lists `prod` must list `staging` too, because production needs the staging record; `--no-staging-proof` does not change this rule.

Two bundles that share no environment may hold different versions of one object, for example a test double with `["dev"]` and the real package with `["staging", "prod"]`. They never meet, so they need no `supersedes` link and `check` does not compare them.

## The 6 steps

### Step 1 — Create or select a release folder

List the folders offline (no `.env` or SQLcl needed). Open folders, closed folders ("Closed, do not add code": `acceptsChanges` is `false`, or every step is superseded) and deployed ones are separate groups, each folder with its features and environments. A folder whose `release.json` cannot be read is named with the reason, and the others are still listed:

```bash
scripts/team.sh release list
```

**The developer chooses the folder.** Before any change under `releases/` or to any release code, an agent must show the numbered list with the features and wait for the developer's number. This applies during the whole session, not only at its start.

- The best match comes first, marked "(recommended)". An existing folder is the default; `N- Create a new release folder` comes last.
- A clear task or an approved plan is not an answer.
- Ask again only when the work moves to a feature the folder does not list.
- Update `features` in the same commit when something new is added.

Create a folder only when the developer chose a new one:

```bash
scripts/team.sh release new 2026-11-24-order-fixes \
  --feature "Order notes" --environments dev,staging,prod --developer-chose-new
```

`--feature` can be repeated. Without `--developer-chose-new` the command creates nothing, prints the open folders with their features and exits with status 1.

### Step 2 — Collect code and author guarded DDL

Export live stored code (or views/triggers via `DBMS_METADATA.GET_DDL`) from DEV into `02-code/` and register it in `release.json` in 1 SQLcl session. `--object` can be repeated; name the objects in the order they must be created:

```bash
# New object
scripts/team.sh release collect 2026-11-24-order-fixes \
  --from dev --schema APP_CODE --object "PACKAGE:ORDER_UTIL_PKG" --mode new

# Patch against staging/prod (queries target read-only to capture baseSha256)
scripts/team.sh release collect 2026-11-24-order-fixes \
  --from dev --target-env prod --schema APP_CODE \
  --object "PACKAGE BODY:ORDER_UTIL_PKG" --mode patch
```

`release collect` writes schema-qualified default filenames (`02-code/<schema>_<object_name>_<type>.sql`), refuses overwriting a file already used by a different `(schema, objectType, objectName)` entry in `release.json`, and automatically strips `ALTER SESSION SET PLSQL_CODE_TYPE = INTERPRETED;` lines so Oracle Autonomous Database (ADB) non-ADMIN logins never fail with `ORA-01031`. Both `release check` and `release run` refuse any SQL file that still contains that statement.

Add hand-authored DDL or reference updates under `01-ddl/` and list them under `"ddl"` in `release.json`. The runner commits after each `01-ddl` file finishes, so a later failure does not roll back that file's DML, and a failed run can be resumed (see [Failed runs and `--resume`](#failed-runs-and---resume)). Keep one change per file so a failure leaves whole files done or not done. Prefer idempotent/guarded PL/SQL blocks where appropriate so re-runs or target drift fail cleanly with clear errors:

```sql
DECLARE
  v_count NUMBER;
BEGIN
  SELECT COUNT(*) INTO v_count
  FROM user_tab_columns
  WHERE table_name = 'ORDERS' AND column_name = 'NOTES';
  IF v_count = 0 THEN
    EXECUTE IMMEDIATE 'ALTER TABLE orders ADD (notes VARCHAR2(200))';
  END IF;
END;
/
```

Add optional ORDS scripts to `03-ords/`, read-only smoke queries to `04-verify/`, and numeric APEX app IDs to `"apps"` in `release.json`.

### Preflight (`release check`)

Run a read-only preflight before any database write (1 SQLcl session per schema):

```bash
scripts/team.sh release check 2026-11-24-order-fixes --env dev
scripts/team.sh release check 2026-11-24-order-fixes --env prod --format json
```

`release check`:
- Validates `release.json` structure, Git tag ref-format (`release/<slug>`), duplicate file references (including case-folded collisions), symlink/reparse-point bans, `forbiddenPatterns`, nested SQLcl script directives (`@`, `@@`, `START <file>` outside comments/strings; allowed with `SQLCL_RESTRICTED=0`), foreign explicit `CREATE <OWNER>.<OBJECT>` prefixes, and `PLSQL_CODE_TYPE` bans, and refuses already-`deployed` bundles.
- Refuses unterminated PL/SQL before any database session starts: a `02-code/` package, package body, procedure, function, trigger, type or type body must close with a line containing only `/` (after it, only plain SQL ending in `;`, such as a `GRANT` or the `ALTER TRIGGER ... DISABLE;` that `collect` keeps), and any file whose last statement is a `BEGIN`/`DECLARE`/`CREATE` PL/SQL block ending in `END;` without a following `/` is refused. All steps run in one SQLcl script, so a missing `/` would otherwise absorb the next step and store the object with compilation errors before the step markers are checked. Files written by `release collect` already end with `/`.
- Refuses a `01-ddl/` file whose last SQL statement is not ended by `;` (or by a `/` line). The runner adds `COMMIT;` after every `01-ddl` file, which would otherwise join that statement. Trailing `PROMPT`, `REM` and SQL*Plus `SET` lines are ignored.
- Refuses an app ID that has two `apps/*/<app_id>/` source folders (one left behind after the app moved schema), naming both. Remove the stale folder and rerun; a single folder is the only supported layout.
- Verifies target identity (`DB_UNIQUE_NAME`, `CON_NAME`, `USER`) per schema, honoring optional `.env` `MIGRATION_*` / `STAGING_MIGRATION_*` / `PROD_MIGRATION_*` override triples when set.
- Checks `ALL_OBJECTS` for `mode: "new"` entries (refuses if object already exists unless `--allow-existing`).
- Fetches live `ALL_SOURCE` normalized SHA-256 for `mode: "patch"` entries and refuses on mismatch, saving a unified diff under `scratch/release-diffs/`.
- When `apps` is non-empty, a `--env dev` run skips them (printed and listed in the report as `Apps skipped on DEV`; use `scripts/team.sh publish <app_id> --env dev` for DEV); for `staging` / `prod` it verifies `scripts/deploy.sh`, `scripts/publish_app.sh`, and `apps/*/<app_id>/deployments/<env>.json` exist for `staging` / `prod`, and runs `scripts/publish_app.sh <app_id> --env <env> --describe` offline to validate the strict deployment descriptor and `--for-import` source rules before any SQL runs.
- Reports `ordsBackingObjects` (whether declared PL/SQL/table `objects` exist for backup) separately from `ordsMetadataCoverage` (`"unbacked"` whenever `03-ords/` steps exist, because Step 3 does not export ORDS module/handler metadata), and keeps `ordsBackupCoverage` in sync (`"unbacked"` when `03-ords/` steps exist).
- Refuses an environment missing from `environments`, and tests every `needs` entry read-only, reporting all missing items together.
- With `--env prod` in a Git repository, `check` warns about uncommitted or untracked files that `release run` would refuse.
- Prints the ordered execution plan.

### Steps 3–6 — Execute (`release run`)

`release run` executes **with zero interactive prompts** (`--confirm-target <db_unique_name>` is always required and checked case-insensitively against live `DB_UNIQUE_NAME` before any write, under an exclusive per-bundle checkout lock `scratch/.release-<slug>.lock`; for `--env prod`, it also verifies before any backup or SQL runs that `release/<slug>` does not already exist, that every file under `releases/<slug>/` and each referenced `apps/*/<app_id>/` directory is tracked cleanly in Git at `HEAD` with no modified, untracked, or Git-ignored paths, and extracts and executes strictly the bundle SQL and app source trees pinned at that `HEAD` commit via `--app-source-dir`):

```bash
scripts/team.sh release run 2026-11-24-order-fixes \
  --env staging --confirm-target STAGE_DB_U1
scripts/team.sh release run 2026-11-24-order-fixes \
  --env prod --confirm-target PROD_DB_U1
```

Execution sequence:
- **Step 3 — Backup target objects:** unless `--skip-backup` is passed, exports `DBMS_METADATA.GET_DDL` / executable `ALL_SOURCE` DDL (`format`: `"ddl"` or `"source-ddl"`) for existing touched objects (`02-code/`, explicit `objects` on `01-ddl/` and `03-ords/`, and auto-extracted `01-ddl/` references, failing closed if any DDL names an unconfigured schema) into a unique directory `scratch/backups/<slug>-<env>-<YYYYMMDDTHHMMSSZ>-<pid>-<8hex>/`, verifying the backup session's live `DB_UNIQUE_NAME`, `CON_NAME`, `USER`, and `CURRENT_SCHEMA` match preflight before writing any backup files, and recording `expectedObjects`, `objects`, `ordsBackingObjects`, `ordsMetadataCoverage`, `ordsBackupCoverage`, and `unbackedOrdsSteps` in `backup-manifest.json`. Fails closed before apply if any existing object returns empty DDL/source, or if any `03-ords/` step exists without `--allow-unbacked-ords` (including when `--skip-backup` is passed).
- **Step 4 — Apply & invalid-object delta:** records `ALL_OBJECTS WHERE status <> 'VALID'` for every touched schema before any DDL runs, in a read-only session of its own (SQLcl was seen dropping DBMS_OUTPUT printed before a package-body compile in the same session). Every apply, post-apply, and `04-verify/` session begins with an in-session PL/SQL target guard (`DB_UNIQUE_NAME`, `CON_NAME`, `USER`, `CURRENT_SCHEMA`, raising `-20901` on mismatch), each SQL step keeps `WHENEVER SQLERROR EXIT FAILURE ROLLBACK`, every `mode: "new"` step (unless `--allow-existing`) runs an in-session pre-check raising `-20904` if the object appeared before apply, and every `mode: "patch"` step runs an in-session PL/SQL live-source guard immediately before its SQL executes (raising `-20902` if the target object changed between preflight and apply). Executes **all `01-ddl/` across all schemas before any `02-code/`, and all `02-code/` before any `03-ords/`**. Within each phase (`01-ddl/` -> `02-code/` -> `03-ords/`), steps execute in exact `release.json` order (1 session for single-schema bundles; consecutive same-schema batches keeping one SQLcl session open per login across schema switches for multi-schema, see [sqlcl-sessions.md](sqlcl-sessions.md)) and require explicit `RELEASE_STEP_END` / `RELEASE_BATCH_APPLIED` markers. After all apply phases finish, `ALL_ERRORS` (`ERROR` fails, non-`ERROR` warnings are reported) and `ALL_OBJECTS` (asserting every `02-code/` object exists and is `VALID`, with zero new invalids) are checked per schema; objects this run made invalid (for example the callers of a replaced package spec) are first recompiled once with `REUSE SETTINGS` and then checked again, while objects already invalid before the run are left alone; the other schemas of that environment's profile in `.env` are checked the same way, because a changed package can break a caller in a schema the bundle never names; runs `04-verify/` smoke scripts if present.
- **Step 5 — Optional APEX app deploy:** for each numeric app ID in `"apps"` (`staging` and `prod` only), invokes `scripts/deploy.sh <app_id> --env <env> --yes --confirm-target <db_unique_name>` non-interactively (passing `--app-source-dir` to the commit-pinned materialized app tree on `--env prod`).
- **Step 6 — Report & prod lock:** writes a markdown report to a unique file `scratch/release-reports/<slug>-<env>-<YYYYMMDDTHHMMSSZ>-<pid>-<8hex>.md` (or `--report <path>`), including `ordsBackingObjects`, `ordsMetadataCoverage`, `ordsBackupCoverage`, `unbackedOrdsSteps` (if any), compiler warnings, and failure details when an error occurs after preflight starts (`Outcome: FAILED`, error, backup path, completed phases, and timings). When `--env prod` succeeds, re-verifies that on-disk `release.json` still matches the preflight baseline and that tag `release/<slug>` does not exist, creates Git tag `release/<slug>` at the verified `HEAD` release commit, and updates `release.json` to `"status": "deployed"` with `deployedAt`, `deployedTarget`, and `deployedCommit`. The locked `release.json` is written to disk but not committed, and the tag points at the release commit (which still holds the draft manifest): commit `releases/<slug>/release.json` afterwards and push the tag with your branch (`git push origin release/<slug>`). The run prints this reminder.

## Per-environment state (`state/<env>.json`)

Each successful `release run` writes `releases/<slug>/state/<env>.json` for the environment it ran on (`dev.json`, `staging.json`, `prod.json`). A failed run never changes it; it may write a separate failed-run record (below). The runner never commits; it prints the files to commit, and production refuses uncommitted bundle files, so a staging record cannot be skipped by accident. The repository belongs to one developer, so these files describe that developer's runs. Release state lives in each developer's own Git repository, so a teammate's staging run does not satisfy your production gate: `--env prod` checks the `staging.json` in your repository only.

```json
{ "schemaVersion": 1, "slug": "2026-11-24-order-fixes", "env": "staging",
  "lastRun": { "at": "…", "commit": "a46b8c97…", "mode": "delta", "applied": 1, "skipped": 130, "drifted": [],
               "identities": { "APP_CODE": { "dbUniqueName": "STAGE_DB_U1", "conName": "STAGEPDB", "user": "APP_LOGIN",
                                             "invalidBefore": 30, "invalidAfter": 30, "newInvalid": 0 } },
               "timings": { "preflight": 46.6, "backup": 212.0, "apply": 942.5, "verify": 26.9, "apps": 195.8 },
               "appsDeployed": [130], "report": "scratch/release-reports/….md" },
  "steps": { "02-code/orders_pkg_package_body.sql": { "sha256": "b41d…", "liveSha256": "c903…", "at": "…", "commit": "a46b8c97…" } },
  "apps": { "130": { "sourceSha256": "e01f…", "at": "…" } } }
```

- **Fingerprints:** `sha256` of each bundle file with line endings normalised to LF, keyed by its path (a renamed file is a new step). Apps: sha256 over the sorted paths and bytes of `apps/*/<app_id>/`. `04-verify/` is never recorded and always runs.
- **Delta (DEV, staging):** a step runs only when its fingerprint differs from the one recorded for that environment. `--full` runs every step (use it after restoring staging from production). On DEV and staging it also leaves out the record of a failed run, because a restored database never saw that run; the run prints a `NOTE`, since on a database that was not restored an object the failed run broke then counts as invalid before this one. On staging an app is imported only when its source changed. Production always runs every step and imports every app.
- **Drift:** after each run the live source of every applied code object is recorded as `liveSha256`. When a later run would skip that object but its live source changed (someone edited it on that target), it is applied again and listed under `drifted`. A `patch` step re-applied on staging accepts live source equal to `baseSha256` or to its recorded `liveSha256`; production keeps the strict `baseSha256` guard.
- **Database names:** each record names the `DB_UNIQUE_NAME` and `CON_NAME` it was written on, per schema (PDBs of one CDB share `DB_UNIQUE_NAME`). A DEV or staging run against a different live database or PDB is refused, for example `releases/<slug>/state/dev.json was recorded on database FREE (CON_NAME=DEVPDB) (schema APP_CODE); this target is FREE (CON_NAME=STGPDB).` Rerun with `--full` (it replaces the record) or move the state file aside. `--full` bypasses this check and production never applies it. A record written before `CON_NAME` was recorded is matched on `DB_UNIQUE_NAME` alone, with a `NOTE`, and the next successful run adds `CON_NAME`; a record written without any name keeps working the same way. A step whose file is unchanged but whose schema or section changed in `release.json` is refused until `--full`. `release status` shows the database of each environment's record.
- **Production gate:** `release run --env prod` refuses unless the bundle is `staged`, every file and app fingerprint equals `state/staging.json`, and the execution plan (each step's file, schema and section, in run order) equals the `executionPlan` staging recorded, naming what differs. Reordering steps in `release.json` after staging therefore needs a new staging run. Staging records the plan when the run applied every step, or when the plan keeps the recorded steps in their order and only adds steps at the end of a section (`01-ddl`, `02-code`, `03-ords`): that is the order staging received them in. After any other change of the order, production asks for `release run --env staging --full`. A staging record without a plan (older than this rule, or written by `adopt`) gets it from the next staging run, which reads the order from `release.json` at the commits the record names. When Git cannot show that order, the run prints a `NOTE` and production asks for `release run --env staging --full`. The app fingerprint leaves out `apex-team-export.json` and `deployments/default.json`, the two Git-ignored files `export` writes, and production accepts them in the app folder; any other untracked or ignored file there is refused. `--no-staging-proof` overrides the staging proof (for projects without staging); the report and `release.json` record it.
- **Failed runs and `--resume`:** see the next section.
- **`release status <bundle>`:** offline table, one row per step and app, columns DEV / STAGING / PROD (`ok` current version applied, `old` an older version, `-` never). `--live --env <env>` adds a read-only drift check; `--format json` for agents.

## A patch that is already live

A `patch` step needs the live source its `baseSha256` was taken from. On the DEV database where the edit was made, the new version is already there, so `check` and `run` refuse with `baseSha256 mismatch` and add `dev already holds this bundle's version, so nothing is left to install`. Record it with `scripts/team.sh release adopt <slug> --env dev`; there is nothing to apply.

## Making a staging copy inert

`scripts/team.sh staging-neutralize --check` lists what a copy restored from production would still do: scheduler jobs, running jobs, active APEX automations and outbound network grants. `--apply --confirm-target <db_unique_name>` disables them and first writes the undo file for `--restore`.

- **A job that is already running goes on** until its run ends: disabling a job does not stop it, and the command does not stop it for you. It is named with `STILL RUNNING` and the `DBMS_SCHEDULER.STOP_JOB` statement a DBA can run on the copy, and the command exits 1 until no run is left.
- **Network grants with a start or end date** are removed and restored with the same dates. The report shows them in UTC.
- **`GRANT APEX_ADMINISTRATOR_ROLE`:** the login behind `STAGING_DBA_SQLCL_CONNECTION` needs this role to change automations. Without it the automation fails with `g_security_group_id must be set`, and the command prints the grant.
- **Not restored:** the `private_target` flag of a network grant, which older database releases do not have. Set it again by hand if you use it.

## Adopting a bundle that ran before release state

`release adopt <bundle> --env dev|staging` gives a bundle that ran before `state/<env>.json` existed a record, so the next run applies only what is really missing. It reads the database once per schema (read-only, same identity guard as `check`) and never applies anything. `release.json` is not changed; the next normal run sets `staged`.

- **Code steps** (packages, views, triggers) are recorded when the live source equals the bundle file after both are reduced to the text Oracle keeps (no `ALTER SESSION` header, `CREATE OR REPLACE` prefix or terminating `/`; no GRANT lines).
- **DDL and ORDS steps** need `--report <path>` to a successful run report for this bundle and environment. A step is recorded only when the report's identity matches the live schema, the file at the report's commit (`--commit`, a commit, branch or tag; default the report's `Commit`) equals today's file, and every object the step names exists. A name parsed from DDL counts as present when it exists under any type that statement could mean (a `GRANT` names several). A name the step drops, also inside `EXECUTE IMMEDIATE`, must be absent live unless the step creates it again. Objects listed explicitly in `release.json` must exist with their own type. A step that names no object (seed `INSERT`/`MERGE`) is recorded on the report alone (`objectCheck: none`).
- **Apps** (staging only) need the report too, and the app folder must equal its state at that commit. Git-ignored local files in the folder (exports, local deployment files) do not count; untracked files do.
- Anything else is printed as `not proven: <file> (<reason>)` and applied by the next run.

```bash
scripts/team.sh release adopt prod-v1 --env staging --report scratch/release-reports/prod-v1-staging-….md --commit <sha> --dry-run
scripts/team.sh release adopt prod-v1 --env staging --report scratch/release-reports/prod-v1-staging-….md --commit <sha>
scripts/team.sh release run prod-v1 --env staging --confirm-target <db_unique_name>   # applies only the not-proven steps
```

Refused: `--env prod`, an existing `state/<env>.json` (unless `--replace`), a failed or other-bundle or other-environment report. `--dry-run` writes nothing. Commit `state/<env>.json` after a real adopt.

## One object in several bundles: supersedes, after and `release order`

A `02-code` file replaces the whole object, so two bundles that install the same package body with different content overwrite each other: whichever runs last wins. `check` and `run` compare every bundle under `releases/` offline, before any database session:

- **Two open bundles, different content:** refused, listing every file. Close the older copy with a link on both code entries, or remove one copy. Identical content is a NOTE.

  ```jsonc
  // releases/2026-12-01-new/release.json, code entry for the newer copy
  "supersedes": [{"bundle": "2026-11-20-old", "file": "02-code/pkg_body.sql"}]
  // releases/2026-11-20-old/release.json, code entry for the older copy
  "supersededBy": {"bundle": "2026-12-01-new", "file": "02-code/pkg_body.sql"}
  ```

  A superseded step is never applied from its bundle on any environment, is not drift-checked, does not count against the staging proof, and keeps its earlier state record. The bundle's other steps compile against whatever version is live.
- **A superseding bundle that may not run on the target:** refused, naming both files. `check` and `run` follow the whole chain of `supersededBy` links; when any bundle in it does not list the target in `environments`, or the chain is broken or circular, skipping the step would leave the environment without the object. The older copy is not applied silently either. Add the environment to the newer bundle, or remove the links so this bundle installs its own copy.
- **A copy that differs from the latest deployed copy** (by `deployedAt`) is refused unless its code entry names that copy in `supersedes`. A deployed bundle needs no `supersededBy`. This stops an older draft snapshot from overwriting what production received. `collect` prints the exact line when the object was deployed before.
- **Order:** `"after": ["<slug>", ...]` in `release.json` makes `run` refuse until each named bundle has `state/<env>.json` on that environment (or is deployed). `supersedes` does not gate a run: a superseded step never applies, so the order cannot overwrite the newer copy, and an abandoned draft never has to run. When `after` names a closed bundle (every step superseded), the run waits for the bundles that replaced it instead, because the closed one applies nothing.
- **`release order [--env <env>] [--write]`** lists the bundles in dependency order (`after` and `supersedes`, then `releases/ORDER.txt` position, then slug). A bundle whose every step is superseded shows as `closed`. With `--env`, a bundle that may not run there is left out and named below the list. `--write` rewrites `releases/ORDER.txt`; once that file exists, `check` refuses a bundle missing from it or listed before a dependency.
- **A `release.json` that cannot be parsed** is refused, and one that fails validation is refused when it lists one of the checked bundle's objects; fix it so the comparison can run.

## Failed runs and `--resume`

A run can fail halfway: `01-ddl/001-create.sql` creates a table, `01-ddl/002-add-note.sql` fails. Running the bundle again would hit `ORA-00955` on file 1, because the table already exists.

- **What a failed DEV or staging run records.** The runner prints `RELEASE_STEP_END:<file>` after each file and commits after each `01-ddl` file, so it knows which `01-ddl` files finished and are saved. It writes them to `releases/<slug>/state/<env>.partial.json`: each file's fingerprint, the time, the commit, the Oracle error lines (no local paths), the target `DB_UNIQUE_NAME` and `CON_NAME`, and the invalid-object baseline read before the first write (`beforeInvalids`). `state/<env>.json` is not touched, so it still describes successful runs only. The record is written even when no file finished, because the first file may have changed the database before its failing statement. A run that stops before its first apply session writes nothing and leaves an earlier record as it was.
- **What a failed production run records.** Production has nothing to resume, but the next run must know which objects were invalid before the failed one, or it would accept what that run broke. The record is `scratch/release-failed/<slug>-prod.json` (Git-ignored, removed by the next successful run). Keep it until the bundle has succeeded, and rerun from the same checkout. `--full` does not drop it: production runs every step anyway.
- **Resume restarts the failed file.** The file the run stopped in runs again from its first statement, so a statement that already ran in it runs again (a `CREATE` before the failing `ALTER` hits `ORA-00955`). Keep one change per `01-ddl` file, or make that file rerunnable. `check` and `run` name the first unfinished `01-ddl` file in the plan, with a note that it runs again in full.
- **Resume.** Fix the failing file, then `release run <slug> --env <env> --confirm-target <db_unique_name> --resume`. It skips the `01-ddl` files that finished, as long as their text is unchanged; an edited file runs again. `02-code` and `03-ords` files always run again (they replace objects, and a finished code file may still be invalid). The new-invalid-object check compares against the partial record's `beforeInvalids`, not a fresh read, and runs for every schema the bundle touches even when no SQL is left to apply, so an object the failed run left invalid still fails the resumed run. Names are compared exactly; a record without `beforeInvalidsNames` (written by an older version, which stored them in upper case) is compared without letter case. `release check --resume` shows the same plan first. `needs` are tested again on every resume.
- **Without `--resume`** every step runs again, as before; `check` and `run` print a `NOTE` naming the partial record. When such a run stops before it finishes a `01-ddl` file (for example because `001` already created its table), the record keeps the files the run before it finished, so `--resume` still works.
- **Moving steps between a failed run and `--resume`** leaves the order unproven: the resumed run prints a `NOTE`, and production then asks for `release run --env staging --full`.
- **After a successful run** the partial record is removed and its steps are written to `state/<env>.json`. Commit the removal if the partial record was committed (commit it when a teammate may finish the run).
- **Old records.** The plan shows the age of the partial record. A record older than 7 days gets a `WARNING`: confirm the target still holds the finished files before using `--resume`.
- **Refused:** `--resume` with no partial record, `--resume --full`, `--resume --env prod`, `--resume` when the partial record names another database or PDB, or has no `CON_NAME` or `beforeInvalids` (a record from before these were added: rerun with `--full`) (see Per-environment state). Production always runs the whole bundle; a failed production run prints which files finished in its output and report.
- **Interrupted runs.** Ctrl-C, SIGTERM or SIGHUP during a DEV or staging run records the finished `01-ddl` files too, including those of the interrupted SQLcl session, writes the report and exits 130. `kill -9` or a power cut records nothing: check the target before running again. A file whose own output holds a database or client error is not recorded as finished.

### Run output

`release run` narrates every phase so anyone reading the console can follow it: the target identity, the plan (`apply` / `skip` / `resume` / `drift`), then for each SQLcl session a `start` line per file before it runs and a `done`, `FAILED` or `not run` line per file when the session ends (SQLcl returns its output at the end of a session, so the result lines follow the session). `04-verify` scripts and app deploys print the same before and after lines.

```text
[Step 4/6] Apply: 01-ddl, then 02-code, then 03-ords (each 01-ddl file is committed when it finishes)
    SQLcl session as TPLSTG: 3 file(s)
      [1/3] start    01-ddl/001-create.sql  [TPLSTG, DDL]
      [2/3] start    01-ddl/002-add-note.sql  [TPLSTG, DDL]
      [3/3] start    02-code/resume_live_p.sql  [TPLSTG, new PROCEDURE RESUME_LIVE_P]
      [1/3] done     01-ddl/001-create.sql
      [2/3] FAILED   01-ddl/002-add-note.sql
      [3/3] not run  02-code/resume_live_p.sql
```

## Upgrading existing downstream projects

Existing downstream projects created from pre-Lean-Release template locks (with retired migration/rollout paths in `.template-lock.json`) cannot run their older local `scripts/upgrade_template.py` directly once `APEX_PROJECT_TEMPLATE_26_1` `main` has retired those paths, because the old upgrader validates `.template-lock.json` against the incoming manifest.

To upgrade a pre-Lean 26.1 downstream project cleanly in one pass, run the fixed `scripts/upgrade_template.py` from a separate checkout of `APEX_PROJECT_TEMPLATE_26_1`:

```bash
git clone https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git ../apex-template-26.1
python3 ../apex-template-26.1/scripts/upgrade_template.py \
  --project-root . --ref main --dry-run
python3 ../apex-template-26.1/scripts/upgrade_template.py \
  --project-root . --ref main
```

(Pass `--source https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git` if `.template-lock.json` still recorded the legacy upstream URL.) Once upgraded, the downstream project has the fixed local `scripts/upgrade_template.py`, so subsequent upgrades can use `scripts/team.sh upgrade-template` directly.
