# Getting started

This guide takes you from nothing to a working setup: a connection that
passes its health check, your first export of an APEX app, your first change,
and your first release bundle. Plan on about 30 minutes, plus the time to
install anything you are missing.

Every command is shown for Bash (Linux, macOS, Git Bash on Windows). On
Windows you can run `pwsh -File scripts/team.ps1 <command>` instead of
`scripts/team.sh <command>`; the arguments are the same.

## 1. How it fits together

```text
 Your computer                          Shared by the whole team
┌────────────────────────────┐         ┌──────────────────────────────┐
│ your own Git repository    │         │ development Oracle database  │
│  apps/       APEX source   │ export  │  + APEX workspace (Builder)  │
│  database/   read-only copy│ ◄────── │                              │
│  releases/   release bundle│ publish │   the source of truth        │
│                            │ ──────► │                              │
└────────────────────────────┘         └──────────────────────────────┘
        the template's scripts reach the database through SQLcl
```

Four ideas are enough to start:

1. **The shared database is the truth.** Your Git repository holds a copy of
   the APEX apps (as APEXlang text files) so you can review changes, but the
   live app in the shared APEX workspace is what actually runs.
2. **One repository per developer.** Each developer has their own copy of this
   template. Repositories do not share commits, so Git does not protect the
   shared database. You coordinate with teammates in person or in chat.
3. **You always choose the direction.** `export` copies the live app *into*
   your files. `publish` copies your files *into* the live app. Nothing moves
   by itself.
4. **Passwords live in SQLcl, never in files.** This repository only stores
   the *name* of a saved SQLcl connection.

What each folder is for:

| Folder or file | What it holds | Who changes it |
| --- | --- | --- |
| `apps/<SCHEMA>/<app-id>/` | One APEX app as APEXlang (`.apx`) files | `export` writes it; you edit it and `publish` it |
| `database/<SCHEMA>/` | A read-only copy of your tables, views, code and synonyms (and, when configured, `ords/schema.sql`, the ORDS REST definition) | `backup-db` (and `backup-ords`) writes it; never edit by hand |
| `releases/<slug>/` | Lean 6-step release bundles (`release.json`, `01-ddl/`, `02-code/`, `03-ords/`, `04-verify/`) | you and `scripts/team.sh release` |
| `app_context/` | Notes about each app, for AI assistants | you |
| `.env` | Literal configuration and SQLcl saved connection names (no credentials) | you; review and keep it in your own Git repository |
| `scripts/`, operational `docs/`, `.agents/` | Command implementations and guidance | template upgrades |
| Inherited `tests/` and `.github/` | Original-template maintenance and CI | remove from a new downstream clone after recording the upgrade baseline |

## 2. What you need

Check each row. The command in the last column prints the version.

| You need | Version | Check with |
| --- | --- | --- |
| An Oracle database with **APEX 26.1 or newer** and a workspace | 26.1+ | see the check at the end of step 5 |
| **SQLcl** | 26.1 or newer | `sql -V` |
| **Git** | any recent | `git --version` |
| **Python** | 3.10 or newer | `python3 --version` (Windows: `py -3 --version`) |
| **Bash** | 4.4 or newer | `bash --version` |

Notes:

- **APEX:** `publish` and `deploy` accept APEX 26.1 and 26.2 only. A later release is refused with `ORA-20018` until it is qualified; see [Known limitations](known-limitations.md).
- **macOS** ships Bash 3.2, which is too old. Install a current one with
  `brew install bash` and run the scripts with it.
- **Windows** needs Git for Windows (it provides Bash). A Python from python.org
  or winget provides `python.exe` and `py`, not `python3`, so check it with
  `py -3 --version`; `team.ps1` finds either one. PowerShell 7 or
  Windows PowerShell 5.1 can run the `team.ps1` wrapper. Windows PowerShell 5.1
  refuses to run scripts until `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`,
  and migration files must be saved as UTF-8 without a BOM and with LF line
  endings; see the Windows notes in the [README](../README.md#quickstart) and
  [Troubleshooting](TROUBLESHOOTING.md). A clone can fail with `Filename too long`, because Git for Windows does not use
  long paths by default even when Windows has them enabled, and some test fixture paths are about 150 characters below the
  checkout. Clone into a short folder (for example `C:\src`), or clone with `git clone -c core.longpaths=true <url>`, which
  sets it for that repository only.
- Optional: `uv` and Graphify for the [knowledge graph](../README.md#optional-knowledge-graph),
  and an AI coding assistant such as Claude Code or Codex.

### Windows machines

Required:

- **Git for Windows.** It provides Git Bash, which runs the migration, comparison
  and deployment helpers. `team.ps1` looks for `bash.exe` beside `git.exe` and in
  the usual install folders. To name another copy, set `TEAM_BASH` to its full path.
- **Python 3.10 or newer**, from python.org or winget. `team.ps1` finds `python3`,
  `python` or `py -3`, in that order.
- **SQLcl 26.1 or newer** on `PATH`, for database operations. Live `compare-env`
  and `baseline` commands need SQLcl 26.3.0.0 or newer. SQLcl needs a Java
  runtime; see the installation section of
  [Oracle's SQLcl documentation](https://docs.oracle.com/en/database/oracle/sql-developer-command-line/)
  for the version your release requires.
- **Windows PowerShell 5.1** (built into Windows) or **PowerShell 7.3 or newer**,
  to run `scripts/team.ps1`. For the script execution policy, see the
  [Windows notes](../README.md#quickstart).

Optional:

- **PowerShell 7.3 or newer** (`pwsh`) is recommended. Under Windows PowerShell 5.1,
  `team.ps1` refuses an empty argument, a double quote, or a value with a space that
  ends in a backslash. See the [Windows notes](../README.md#quickstart).
- **Docker Desktop or Podman**, only to run a local practice database in section 3.
  The template's scripts never call Docker.
- **ShellCheck and Ruff**, only for maintainers who run `scripts/pre_push_check.py`.
  A missing ShellCheck prints a note. A missing Ruff fails the check.

Not needed:

- **WSL.** The template's scripts never use it. The `bash.exe` launcher in
  `C:\Windows\System32` (and in `WindowsApps`) belongs to WSL. `team.ps1`, the Python
  helpers and the pre-push check skip it and use Git Bash. Docker Desktop may use
  WSL 2 as its own engine; that is Docker's choice.

## 3. No APEX database yet? Run one on your computer

If your team already has a shared development database, skip to step 4.

To practice locally, the open-source
[United Codes `uc-local-apex-dev`](https://github.com/United-Codes/uc-local-apex-dev)
project runs Oracle Database 26ai Free, APEX and ORDS in containers. It needs
Docker or Podman (with the `compose` command), SQLcl on your `PATH`, `unzip`,
and `curl` or `wget`, plus roughly 4 GB of memory, 3 CPUs and 35 GB of disk.

```bash
git clone https://github.com/United-Codes/uc-local-apex-dev.git
cd uc-local-apex-dev
./install.sh                 # takes 20 to 40 minutes
./local-26ai.sh create-user  # creates a schema and an APEX workspace; follow the prompts
```

It opens APEX at `http://localhost:8181/ords/apex` and registers a SQLcl saved
connection for each user it creates. A saved connection names a host and port.
When the container that listens there is stopped, the connection fails with
ORA-12541 (no listener), even though the saved login is correct. Start that
container, or use a connection whose port is serving.

Run `./local-26ai.sh --help` for the other helpers, such as `upgrade-apex` (if
you need 26.1 or newer) and
`unexpire-accounts` (if a login says the account is locked). Their
[documentation](https://www.united-codes.com/products/uc-local-apex-dev/docs/)
is the authority for that setup; this template only needs a schema, a
workspace, and a saved connection.

This gives you a schema and a workspace, **not an APEX application**. Before
step 8, create or import an app in App Builder and note its numeric ID;
`export` can only export an app that already exists.

- The project's documentation recommends WSL2 on Windows. On one Windows 11 machine,
  its `install.sh`, `local-26ai.sh` and `create-user` also ran from Git Bash (Git for
  Windows 2.54) without WSL. Two caveats:
  - If `ORACLE_HOME` names a missing folder, SQLcl prints `ORACLE_HOME ... does not
    exist` first. The installer misreads that line as an existing APEX install and
    skips the APEX install. Run it with `env -u ORACLE_HOME ./install.sh`.
  - `create-user` printed `Error creating connections directory` and did not save the
    connection, although it reported `saved sqlcl connection`. Check with
    `connmgr list`; if it is missing, save it with `conn -save <name> -savepwd`.
- Its compose file fixes the project name, the container names (`local-26ai`,
  `local-26ai-ords`), the volume (`oradata-26ai`) and the host ports (1521, 8181,
  8443). A second copy on the same machine reuses the first one's containers and
  database. To run a separate one, stop and remove the first stack, or change those
  names and ports in a copy.

## 4. Create your project

Get your own copy of this template. Pick one:

**A. On GitHub:** open the template repository and click **Use this template**,
then clone your new repository. (A repository owner turns this button on once
under *Settings → General → Template repository*.)

**B. From the command line:**

```bash
git clone https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git my-apex-project
cd my-apex-project
git remote rename origin template     # keep the template as a separate remote
git remote add origin <your-new-repository-url>
```

On Windows, if the clone fails with `Filename too long`, use `git clone -c core.longpaths=true <url> my-apex-project` instead; it sets long paths for this repository only.

Either way, the files `AGENTS.project.md`, `PROJECT.md` and
`.agents/rules/project.md` are yours. Put your project's own notes there,
because template upgrades replace `README.md` and `AGENTS.md` but never touch
those three.

### Post-clone cleanup

Do this in your new downstream project before its first push. The original
`APEX_PROJECT_TEMPLATE_26_1` repository retains its tests, workflows and
Dependabot for template development. The cleanup below is for a fresh clone;
in an established project, preserve any project-specific tests or CI first.

Record the installed template baseline while the checkout is clean:

```bash
scripts/team.sh upgrade-template --dry-run
scripts/team.sh upgrade-template
```

These upgrade commands do not connect to Oracle. Review any `.template-new`
files and resolve them before continuing. Keep the generated
`.template-lock.json`: it lets future upgrades preserve intentional deletion
of installed template files. Review and commit the upgrade result in your own
repository before cleaning it.

Then perform the cleanup from file-level provenance, not broad directory sweeps:
never delete a file simply because it lives under `tests/`, `.github/` or
`docs/superpowers/`. Review each file against `template-manifest.json` and
`.template-lock.json`:

```bash
# Workflows: list what this repository ships, then remove only the inherited template-maintenance workflows.
# A project's own workflow, for example a deployment workflow, must be listed and kept before anything is removed.
# Never remove by glob.
git ls-files .github
git rm --ignore-unmatch .github/workflows/template-checks.yml .github/dependabot.yml
# Tests: the lock records each test the upgrade installed from the template. A project's own regression tests
# are not in the lock. List the recorded tests, then remove by name only the inherited ones you reviewed.
python3 -c 'import json; print("\n".join(sorted(p for p in json.load(open(".template-lock.json"))["files"] if p.startswith("tests/"))))'
# Example, one reviewed path at a time: git rm --ignore-unmatch -- tests/test_name.py
# Planning documents: docs/superpowers/ holds the template's historical plans (templateOnly in the manifest, so
# upgrade-template does not install them). Remove only those by name after review; keep plans your project wrote.
# Daily change records: a clone inherits the template's dated folders under ai_generate/ (each has a WALKTHROUGH.md,
# and some have other files). Review each folder that `git ls-files ai_generate` lists, then remove it by name, one
# command per folder, for example:
git rm -r --ignore-unmatch ai_generate/2026-11-14
# Keep ai_generate/.gitkeep and any folder the project wrote itself. Never remove by glob.
# The shared-core stamp belongs to the template repository's shared-core check. A project created from the
# template inherits it, but it is not part of a downstream project; upgrade-template never ships it.
git rm --ignore-unmatch .core-stamp.json
git status --short
```

Explicitly preserve:
- Project-specific regression and unit tests in `tests/`, including any file the project added or depends on
- Project-written plans, specs and other documents under `docs/`
- `PROJECT.md`, `AGENTS.project.md`, `.agents/rules/project.md` and `TODO.md`
- Operational configuration (`.env`), application source (`apps/`), migrations (`migrations/`), and migration receipts and recovery evidence
- Daily change records the project wrote under `ai_generate/`, and `ai_generate/.gitkeep`

Keep `scripts/`, operational documentation, `.agents/`, `.claude/`,
`template-manifest.json` and `.template-lock.json`; remove `.core-stamp.json`
as shown above. Configure the credential-free root `.env` in step 6 and keep it
in your own Git repository after validation. Review the cleanup, commit it, and
then push to your downstream remote.

After this cleanup, `scripts/team.sh template-status` reports removed tests and
`.github/` files as `removed-by-cleanup`. That state is informational, not drift:
the status stays `current` when nothing else differs.

An upgrade keeps previously installed files deleted (`KEEP-DELETED`); those the
cleanup removed do not make it exit with 1. When every installed file under `tests/`
or `.github/` has been removed, new template files there are skipped too
(`SKIP-CLEANED`); while any of them remains, new ones are created, so review them.
An upgrade runs your project's current script, so a new rule applies from the
upgrade after the one that brings it.
Do not delete your project's own regression tests as part of repeated cleanup.

### Existing projects: picking up the 2026-11-19 fixes

A project that finished its cleanup earlier gets these changes with
`scripts/team.sh upgrade-template` (run `--dry-run` first and review it). Afterwards:

- Remove an inherited `.core-stamp.json` (`git rm --ignore-unmatch .core-stamp.json`).
  `pre_push_check` skips the shared-core check once `.template-lock.json` exists, but the
  file is not part of a downstream project.
- `scripts/team.sh template-status` now reports the tests and `.github/` files you removed
  as `removed-by-cleanup`. That is informational; the status is no longer `attention` because of them.
- A lock that does not record the installed commit, or lists no files, is refused when it is
  read. Restore it from Git (`git checkout -- .template-lock.json`); do not delete it, because a
  missing lock makes the next upgrade re-create everything you removed.
- `--source` and a lock `upstream` that embed credentials are refused. Use a Git credential
  helper or an SSH key instead, and remove the credential from `.template-lock.json`.

### Recover an existing 26.1 upgrade lock

If your 26.1 project's `.template-lock.json` still records
`https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_TEAM.git`
(since renamed `APEX_PROJECT_TEMPLATE_TEAM_26_2`; GitHub redirects the old URL), the upgrade may
refuse that repository's newer manifest contract. The lock's upstream takes
precedence over the local manifest; an explicit `--source` takes precedence over
both. With a clean working tree, review a dry-run and then apply the same source:

```bash
scripts/team.sh upgrade-template --source https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git --ref main --dry-run
scripts/team.sh upgrade-template --source https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git --ref main
```

Dry-run changes no files. Apply records the chosen source in the lock, preserves
local changes and emits `.template-new` files for conflicts. Resolve those
conflicts and review and commit the upgrade and lock together. Retain the old
lock until the upgrade writes its replacement. Deliberate custom forks keep
their recorded source unless explicitly overridden. See
[lock recovery](../README.md#recover-an-older-template-lock) for conflict and
version-selection details.

### Upgrade a pre-Lean 26.1 downstream project past retired paths

If your 26.1 downstream project has an older `.template-lock.json` that still
lists retired migration/rollout paths and `APEX_PROJECT_TEMPLATE_26_1` `main`
already ships Lean Release, running the old local `scripts/team.sh upgrade-template`
will refuse those retired paths. Run the fixed `scripts/upgrade_template.py` from
a separate checkout of `APEX_PROJECT_TEMPLATE_26_1` instead:

```bash
git clone https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git ../apex-template-26.1
python3 ../apex-template-26.1/scripts/upgrade_template.py \
  --project-root . --ref main --dry-run
python3 ../apex-template-26.1/scripts/upgrade_template.py \
  --project-root . --ref main
```

Once applied, your downstream project has the updated `scripts/upgrade_template.py`
and subsequent upgrades can use `scripts/team.sh upgrade-template` directly.

## 5. Save your SQLcl connection

SQLcl keeps the password in its own secure store. Save one connection for your
development schema:

```bash
sql /nolog
```

```text
SQL> connect -save my-dev -savepwd DEMO@localhost:1521/freepdb1
Password? ********
SQL> exit
```

Replace `my-dev` with any name, `DEMO` with your schema, and the address with
your database's host, port and service. If you used `./local-26ai.sh
create-user` in step 3, the connection already exists. List your saved
connections with:

```bash
sql /nolog
SQL> connmgr list
```

While you are connected, check the APEX version (step 2 asks for 26.1 or newer):

```text
SQL> connect -name my-dev
SQL> select version_no from apex_release;
```

## 6. Configure `.env`

```bash
cp .env.example .env
```

On Windows PowerShell use `Copy-Item .env.example .env`. Open `.env` and change
only what differs for you. Comment lines start with `#`; values are literal, so
do not add spaces or trailing comments.

| Setting | Meaning | Example |
| --- | --- | --- |
| `DEVELOPER_NAME` | Your name in capitals. It is stamped into the app version every time you publish, so teammates can tell whose import it was. | `ALICE` |
| `DB_ENVIRONMENT` | What kind of database this is: `development` for a shared dev database (the others are `test`, `staging` and `production`, in lowercase; anything else is refused with `DB_ENVIRONMENT must be development, test, staging, or production`). | `development` |
| `APEX_APP_ID` | The numeric IDs of your APEX apps, separated by commas. | `100,200` |
| `*_SCHEMA` | The schema that owns your tables, your code, and your APEX apps. | `DEMO` |
| `*_SQLCL_CONNECTION` | The saved connection from step 5. | `my-dev` |
| `*_EXPECTED_USER` | The database user that connection logs in as; scripts verify it. Supported commands can use a login different from `*_SCHEMA`; see [running as a login that acts as another schema](login-acts-as-schema.md). | `DEMO` |

The example uses the same schema, connection and user for tables, code and APEX,
which is right for most projects. If you work with an AI assistant, you can ask
it to run `/init` and it will ask these questions for you.

To keep `.env` short for one DEV connection, set `DEV_SCHEMA`, `DEV_SQLCL_CONNECTION` and `DEV_EXPECTED_USER` together (all three or none) and leave out the `TABLES_*`, `CODE_*` and `APEX_*` profile keys. Every profile that has none of its own keys takes these three values, and `TABLES_PREFIXES` and `CODE_PREFIXES` default to `*`. The expected user is never defaulted. A profile that sets some of its own keys keeps its own checks, and the staging, production, migration and ORDS profiles are unchanged.

To see which schema, connection and login each operation will use, run
`scripts/team.sh targets`. It reads `.env` only and never connects.

## 7. Check the connection

Both checks below are read-only. Run the offline one first:

```bash
scripts/team.sh targets
```

It prints one row per operation (`read` for code metadata, `migration` for
`migrate`), with the schema, saved connection and login taken from your `.env`,
so a wrong name shows before anything connects. A `REFUSED` row names the setting
that stops that operation; the notes under the table explain a split owner.

Then check the DEV database connection. `doctor` connects and checks the login it
gets:

```bash
scripts/team.sh doctor
```

You should see:

```text
SQLcl target: session_user=DEMO, current_schema=DEMO, db_name=FREEPDB1, db_unique_name=FREE, service=freepdb1
...
SQLcl connection and database identity checks passed.
APEX_DOCTOR_VERIFIED:DEMO
Doctor checks passed for the configured DEV connection.
```

`doctor` only reads. If it fails, [TROUBLESHOOTING.md](TROUBLESHOOTING.md) lists
each message and what to do.

You have no application folder yet, so `scripts/team.sh verify-local` would now
report each configured application as `FAIL` (`configured application 100
directory not found under apps/`) and exit 2. That is expected until your first
export: run `verify-local` at the end of step 8, not here.

## 8. Export your first app

```bash
scripts/team.sh export 100
```

Use one of your own app IDs. You should see lines like:

```text
Exporting Workspace DEMO - application 100:Employee Self Service
File apps/DEMO/employee-self-service/application.apx created
```

The folder is renamed to the app ID when the export finishes:

```text
apps/DEMO/100/
├── application.apx        the app itself
├── page-groups.apx
├── pages/                 one .apx file per page, e.g. p00001-dashboard.apx
├── shared-components/     authorizations, lists, LOVs, and so on
├── workspace-components/
├── .apex/apexlang.json    export metadata (commit it with the rest)
├── deployments/           environment settings (next step); starts with default.json (git-ignored; do not commit)
└── apex-team-export.json  records when the export was taken (used by publish)
```

### Tell the template where the app deploys

Publishing needs a small descriptor for each app that names the workspace, the app ID, and
the parsing schema. For each app folder, copy the example and edit the three values
(for another app, set its own `"id"`):

```bash
cp apps/templates/deployments/dev.json apps/DEMO/100/deployments/dev.json
```

```json
{
  "workspace": { "name": "DEMO" },
  "app": {
    "id": 100,
    "databaseSession": { "parsingSchema": "DEMO" }
  }
}
```

The same folder can hold `staging.json` and `prod.json` later.

### Check the app and the configuration

Now that the app folder exists, check it. This check is offline and changes nothing:

```bash
scripts/team.sh verify-local
```

Every line should say `PASS`. A line that says `ATTENTION` or `FAIL` names the file
or setting to fix; the command exits 0 only when every line passes.

`verify-local` expects an app folder for every ID in `APEX_APP_ID`. The example `.env`
lists `100,200`, so if you exported only app 100 you will still see
`configured application 200 directory not found`. Export each ID you use
(`scripts/team.sh export <app_id>`), or remove the IDs you do not use from `APEX_APP_ID`.
[TROUBLESHOOTING.md](TROUBLESHOOTING.md#local-readiness) lists the fix for each line.

Commit the exports and descriptors together:

```bash
git add apps/
git commit -m "Export app 100"
```

After validation, review your root `.env` and version it in your own downstream
Git repository. Keep only literal configuration and saved SQLcl connection
names in it; credentials stay in SQLcl's secure store. The root `.env` is
available to Git, while nested `.env` files and `.env.*` variants are ignored.
Template upgrades preserve your `.env`, including when it is tracked.

## 9. Make a change

There are two ways to change an app. Use whichever suits the task.

### A. Builder first

1. Tell your team you are editing app 100 in Builder.
2. Make and save the change in APEX Builder.
3. Bring it into Git:

```bash
scripts/team.sh export 100
git status --short --untracked-files=all -- apps/DEMO/100/
git diff apps/DEMO/100/
git add apps/ && git commit -m "Change the dashboard title"
```

Review the APEXlang changes before you commit them; `git status` also lists new
files. Export captures the current Builder state and never imports the app back into
Builder. It refuses to write over a local source folder that has uncommitted or
untracked changes, so commit or stash your own edits first. It exports into
`scratch/`, checks the SQLcl result and that Builder did not change while the export
ran, and only then replaces the local source. The `deployments/*.json` descriptors you
wrote are kept.

### B. Files first

1. Edit a file. For example, in `apps/DEMO/100/pages/p00001-dashboard.apx`
   change `title: Employee Self Service` to `title: Employee Self Service Portal`.
2. **Tell your team which app you are publishing**, and check that nobody has
   unsaved work in Builder on it. Git cannot see Builder.
3. Publish to DEV. `scripts/team.sh publish` targets DEV only (promotions to staging or production use `deploy`). You do not need to commit first: publish imports the files as
   they are on disk, and the shared DEV database is the source of truth.

```bash
scripts/team.sh publish 100 --env dev
```

Publish refuses, with an explanation, if the live app changed since your last
export. That is the safety net: run `export`, review, and try again. Every refusal,
what it means, and what to do is in [publish-rules](publish-rules.md), which also
explains the publish tag. On success
it stamps your name and the date onto the app version, imports, re-exports the
app to prove it matches your files, and ends with:

```text
Published APEX App 100 to DEV (DEMO / DEMO).
Commit the stamped version in apps/DEMO/100/application.apx: Release 1.0 [ALICE-2026-09-30r001]
```

4. Commit what you published, your edit and the stamp, so your repository
   records what DEV runs. Do it before your next `export` of this app, which
   refuses to write over uncommitted files:

```bash
git add apps/DEMO/100/
git commit -m "Change the dashboard title (published r001)"
```

## 10. Make your first database change

Database and stored-code changes live in focused release bundles under
`releases/<slug>/`:

```bash
scripts/team.sh release new 2026-11-24-add-notes \
  --feature "Order notes" --environments dev,staging,prod --developer-chose-new
```

This creates:

```text
releases/2026-11-24-add-notes/
├── release.json
├── 01-ddl/
├── 02-code/
├── 03-ords/
└── 04-verify/
```

Add `01-ddl/001-add-notes-column.sql` (preferring an idempotent guard where
appropriate):

```sql
DECLARE
  v_count NUMBER;
BEGIN
  SELECT COUNT(*) INTO v_count
  FROM user_tab_columns
  WHERE table_name = 'HR_USERS' AND column_name = 'NOTES';
  IF v_count = 0 THEN
    EXECUTE IMMEDIATE 'ALTER TABLE HR_USERS ADD (NOTES VARCHAR2(200))';
  END IF;
END;
/
```

Register `{"schema": "DEMO", "file": "01-ddl/001-add-notes-column.sql"}` under
`"ddl"` in `release.json` (and use `scripts/team.sh release collect` for
stored packages, views, or triggers). Check first, then execute with the live
`DB_UNIQUE_NAME`:

```bash
scripts/team.sh release check 2026-11-24-add-notes --env dev
scripts/team.sh release run   2026-11-24-add-notes --env dev --confirm-target <DB_UNIQUE_NAME>
```

`release check` is read-only. `release run` backs up existing touched objects to
`scratch/backups/`, runs the bundle in 1 SQLcl session per schema, checks
before/after invalid objects, runs any `04-verify/` scripts, and writes a
markdown summary to `scratch/release-reports/`. See
[release-workflow.md](release-workflow.md).

## 11. Everyday cheat sheet

| I want to… | Run |
| --- | --- |
| check my setup | `scripts/team.sh doctor` |
| check my files without a database | `scripts/team.sh verify-local` |
| see which schema, connection and login each operation uses | `scripts/team.sh targets` (offline) |
| copy a live app into Git | `scripts/team.sh export <app-id>` |
| push my edited files to the live app | `scripts/team.sh publish <app-id> --env dev` |
| refresh the read-only database copy | `scripts/team.sh backup-db` |
| export a schema's ORDS (REST) definition (optional, see [ords-export.md](ords-export.md)) | `scripts/team.sh backup-ords` |
| list open draft and deployed release bundles | `scripts/team.sh release list` (offline) |
| create a new release bundle | `scripts/team.sh release new <slug> --feature "<text>" --environments <list> --developer-chose-new` (offline) |
| collect a live package/view/trigger into a bundle | `scripts/team.sh release collect <bundle> --from dev --schema <OWNER> --object <TYPE:NAME> --mode <new\|replace\|patch>` |
| plan or run the DEV fixture suite | `scripts/team.sh dev-test --env dev --schema <OWNER> --plan` or `--run`; see [dev-test.md](dev-test.md) for retained-fixture and project-suite rules |
| preflight a release bundle | `scripts/team.sh release check <bundle> --env dev` |
| execute a release bundle | `scripts/team.sh release run <bundle> --env dev --confirm-target <DB_UNIQUE_NAME>` |
| list the everyday commands | `scripts/team.sh` (no command); `--help` lists every command |
| see how two environments differ | `scripts/team.sh compare-schema --from dev --to staging --object <NAME>` |
| release an app standalone to staging or production | `scripts/team.sh deploy <app-id> --env staging` |
| get the latest template scripts | `scripts/team.sh upgrade-template --dry-run` |
| see local template-file changes | `scripts/team.sh template-status` |
| look something up in the database, read-only | `scripts/team.sh query --env dev --connection code "SELECT ..."` |

## Next steps

- [EXAMPLES.md](EXAMPLES.md): step-by-step recipes for common tasks, including
  several schemas, releases, and working with an AI assistant.
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md): what each error means and how to fix it.
- [../README.md](../README.md): the full feature list, the skills list, and the
  command reference.
- [publish-rules.md](publish-rules.md) and [release-workflow.md](release-workflow.md):
  every rule in detail.

## Optional workflow packs

`/init` offers Superpowers, Matt Pocock's skills, both, or neither (default).
Change the choice later with `scripts/team.sh skills setup <selection>` or
`team.ps1 skills setup <selection>`; inspect it with `skills status`.
See [workflow skill setup](workflow-skills.md) for pinned versions, the primary
workflow when using both, global-plugin limits and existing-project upgrades.
