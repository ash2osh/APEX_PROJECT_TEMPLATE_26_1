# Team APEX agent contract

This repository is the APEX 26.1+ / APEXlang team template. The template
repository follows its normal branch and pull-request process: its `main`
is protected, so a change goes through a branch and a pull request, and
`python3 scripts/pre_push_check.py` runs before the push (see
[docs/ci-checks.md](docs/ci-checks.md)). That rule is for the template
repository only; how a downstream repository handles its own `main` is its
owner's choice. A project
created from it gives each developer a separate Git repository; the team
shares its development Oracle database and APEX workspace, not Git history.
Never exchange downstream commits or assume a colleague's repository changes
are present locally. A Git branch does not isolate shared database or Builder
state.

## Conversation style

At the start of every conversation, before your first reply:

1. Read `AGENT_STYLE` (default `standard`; one of `standard`, `concise`, `teaching`,
   `asharif-style`) and `AGENT_STYLE_LEARNING` (default `on`) from the root `.env`.
2. Read `.agents/styles/<AGENT_STYLE>.md` and follow it for the whole conversation.
3. Read `.agents/styles/personal.md` if it exists and apply it over the style.
4. Open your first reply with one line: `Style: <name>`, plus ` + personal layer (N entries)`
   when `personal.md` has entries. If the value is invalid or a file is missing,
   fall back to `standard` and say so in that line.
5. **Session-start release picker:** When the user starts a session without naming a
   release folder, run `scripts/team.sh release list` (offline). If open `draft` release
   folders exist under `releases/`, ask which folder to work on as a numbered list:
   `1- <folder a>`, `2- <folder b>`, ..., `N- Create a new release folder`.

Precedence, highest first: this file, `.agents/rules/agent-safety.md` and the project rules; then
`personal.md`; then the style. A style or a personal entry never relaxes a gate (commits and
pushes, database writes, release applies, imports, claiming a check that did not run).

Learning, unless `AGENT_STYLE_LEARNING=off`: when the developer states a preference or corrects your
format, or makes the same choice three times, add one dated line to `personal.md` under the matching
heading and say `Recorded in personal.md: <entry>` in the same reply. Never record silently. Replace
an entry that the new one contradicts. Keep the file under about 40 lines. Never record credentials,
hosts, customer, employee or business data, project or schema names, or anything that loosens a
safety rule. Never commit or push `personal.md` on your own initiative. See
[.agents/styles/README.md](.agents/styles/README.md).

## Optional workflow packs

Read `.agent-skills.json` at task startup (missing means `none`; it records
`selection` and `primary`). Apply only an enabled repository workflow pack; with
`both`, the primary pack's process is the default. Direct user instructions and
project safety rules take precedence over any pack. Set up packs only when
requested (`scripts/team.sh skills setup <selection>`; `skills status` shows the
installation offline). Selection covers repository-managed copies, not global
skills or app plugins. The 14 template-authored domain/setup skills are
independent of the packs. Keep a pack's project guidance in `AGENTS.project.md`,
not in template-owned `AGENTS.md`/`CLAUDE.md`. See
[workflow skill setup](docs/workflow-skills.md).

## Configuration and application source

- Copy `.env.example` to root `.env`, set `DEVELOPER_NAME` to the developer's
  uppercase name, use SQLcl saved connection names, and after local validation keep
  this credential-free file in each developer's own downstream repository. Never put
  credentials in `.env` or tracked files. The table, code and APEX profiles default
  to one DEV connection; keys accept position-aligned comma lists, `--schema <NAME>`
  narrows a command, and `doctor` and `backup-db` default to all schemas. The
  optional `ORDS_*` profile (all three or none) enables the read-only ORDS export. Setup:
  [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md).
- Use numeric APEX application IDs in commands and descriptors. Store each
  app's APEXlang source and `deployments/{dev,staging,prod}.json` under
  `apps/<parsing-schema>/<app-id>/`. `apps/templates/deployments/` contains
  descriptor examples. Each descriptor names the target workspace, numeric
  app ID, and parsing schema explicitly.
- Keep APEXlang and SQL files in LF line endings. Review generated source and
  database mirror changes before committing.
- The shared database is the runtime source of truth. Do not add custom team
  metadata tables, mutexes, checkout rosters, or database-backed release
  ledgers.

Supported commands may use a SQLcl login different from the target schema;
owner-only commands retain their owner-login checks. See
[docs/login-acts-as-schema.md](docs/login-acts-as-schema.md).

## Team workflow

- **Builder-first:** Coordinate with teammates before editing a shared app in
  Builder. Run `scripts/team.sh export <app-id>`, review the APEXlang diff, and
  commit it. Export records the observed Builder state; do not import as part
  of this route.
- **File-first:** Edit the exact APEXlang source; committing before publish is
  optional, since publish imports the files on disk. Before importing to shared DEV,
  tell the team which numeric app ID is being published and check for in-progress
  Builder edits (the drift guard cannot see unsaved ones). Run
  `scripts/team.sh publish <app-id> --env dev`. It refuses to overwrite newer Builder
  work or a teammate's import (export and reconcile, then retry), stamps
  `[DEVELOPER_NAME-YYYY-MM-DDrNNN]` onto the version in `application.apx` (commit it;
  `deploy` ships it unchanged), and advances the DEV baseline only when a re-export
  matches byte for byte. Use `--force` only when the user explicitly directs an
  override after review. When publish refuses, follow
  [docs/publish-rules.md](docs/publish-rules.md).
- **Release bundles (`releases/<slug>/`):** One folder per release with
  `release.json`, `01-ddl/`, `02-code/`, `03-ords/` and `04-verify/`.
  `scripts/team.sh release new|collect|check|run|status|adopt|order` creates, fills,
  previews, applies and orders them; the read-only `check` comes before any apply.
  `release` commands have **zero interactive `[y/N]` prompts**. `run` backs up,
  applies in phase order, verifies and records `state/<env>.json` (commit it); production needs a matching staging record
  (`--no-staging-proof` only on the developer's word). Two bundles installing one
  object are refused until linked with `supersedes`/`supersededBy`. Read
  [docs/release-workflow.md](docs/release-workflow.md) before running one.
- **Release target confirmation:** `release run <bundle> --env <dev|staging|prod>
  --confirm-target <db_unique_name>` requires explicit user authorization for that
  write and fails closed if live `DB_UNIQUE_NAME` does not match. For DEV, staging or
  disposable/test targets, an agent supplies `--confirm-target` only when the
  developer asked in this conversation to run that target write, reading
  `db_unique_name` from that same target in that run with a read-only query
  (`SELECT SYS_CONTEXT('USERENV','DB_UNIQUE_NAME') FROM DUAL` through
  `scripts/team.sh query`) — never guessing or copying from a log or earlier run. For
  production, an agent passes `--confirm-target` only with the exact name the
  developer typed for that run. Make a staging copy of production inert with
  `staging-neutralize` before any rehearsal write there; its `--apply` follows the
  same target-name rule.
- **Schema comparison:** `scripts/team.sh compare-schema --env staging --object
  CUSTOMERS` (or `--from dev --to prod --pattern 'HR_*'`) reports live catalog drift.
  Schemas are large; never compare a whole schema: name the
  objects the change touches (`--object`, repeated) or use a narrow pattern. For a
  readiness check, one read-only query over those objects (`all_objects`,
  `all_synonyms`, `dba_source`) is enough; check synonym and source before calling an
  object missing.
- **Daily change record:** For each day with code work, keep `ai_generate/YYYY-MM-DD/`
  with readable diffs against `database/<SCHEMA>/` and one `WALKTHROUGH.md`, and
  commit it with the work. See [docs/daily-change-record.md](docs/daily-change-record.md).
- **Promotion:** With a deployment descriptor in the application source, use
  `scripts/team.sh deploy <app_id> --env staging|prod` (or list app IDs in
  `release.json` `apps`). It writes to the target workspace and parsing schema, and
  each direct import needs the `[y/N]` confirmation typed at a terminal, or `-y` /
  `--confirm-target` under the target-name rule above. `--manual` prints a DBA runbook
  without connecting.
- **Other commands:** `doctor` (read-only identity check of `.env`), `verify-local`
  (offline; `--live` adds `doctor`), `backup-db` (table, code and ORDS mirrors) and
  `backup-ords`, which only exports ORDS metadata: no REST enabling, import,
  configuration or metadata change, grant, commit, OAuth client or secret. Read [docs/ords-export.md](docs/ords-export.md)
  before changing it.

## Optional Tooling

Browser MCPs are optional and selected per checkout with `scripts/team.sh mcp setup`. The choice is Chrome, Firefox, both, or none; `scripts/team.sh mcp status` shows it. Setup writes ignored local client configuration and starts no browser or MCP process. Codex loads project settings only for trusted checkouts. When Chrome's direct MCP is selected, never start or call the Chrome daemon for the same session. Follow `docs/browser-mcp.md` and the selected browser skill.

[Playwright acceptance testing](docs/playwright-testing.md) is optional for repeatable multi-user checks in DEV. Use the [Playwright skill](.agents/skills/playwright-browser-testing/SKILL.md) and follow project-owned browser rules.

`graphify` (a knowledge-graph indexer writing the ignored `graphify-out/`) is
optional; every script works without it, and the rules in
[`.agents/rules/graphify.md`](.agents/rules/graphify.md) and
[`.agents/workflows/graphify.md`](.agents/workflows/graphify.md) are gated on
`graphify-out/graph.json` existing. Setup: `uv tool install graphifyy --with
tree-sitter-sql`, `python3 scripts/setup_graphify_apx.py` (rerun after every
Graphify upgrade; `--verify` only checks), then `graphify extract . --force`. Update
it only with the offline `graphify update .`, never the skill, MCP or a provider API;
The corpus is a domain allowlist of `apps/`, `database/`
and `app_context/`, and the graph shows this repository's files, not shared Builder
state. When the graph exists, each new conversation starts a background
`python3 scripts/graphify_refresh.py` (guards in the graphify rules).

## Template update check

At the start of every new conversation, run `python3 scripts/check_template_update.py`
once in the background (read-only; it compares the lock's commit with its
`templateRef`). If it prints an update notice, include it once, in the first reply or
the next progress update, without delaying a reply for it; otherwise stay silent.
Never run the upgrade or commit on your own initiative; the developer decides.

## Project instructions

- After cloning into a new downstream project, follow the
  [post-clone cleanup](docs/GETTING_STARTED.md#post-clone-cleanup) instructions:
  establish `.template-lock.json`, then remove inherited template-maintenance
  tests, GitHub workflows/Dependabot and historical planning documents. This
  cleanup applies to downstream projects, not the original template repository,
  which retains its tests and CI. Preserve project-specific regression tests
  when cleaning an existing project. Keep `.env`, operational scripts, agent
  guidance, the manifest and upgrade lock.
- `AGENTS.md`, `CLAUDE.md`, `README.md`, and `.agents/rules/agent-safety.md`
  belong to the template; `scripts/team.sh upgrade-template` replaces them.
  Put project-specific agent instructions in `AGENTS.project.md`, project
  rules in `.agents/rules/project.md`, and the project overview in
  `PROJECT.md`. The upgrade never overwrites those files.
- Read `AGENTS.project.md` and `.agents/rules/project.md` after this file.
  When they conflict with this file, ask the user which applies.

## Rules for coding agents

- Before reporting a defect or changing behaviour in a review or test run,
  check [docs/known-limitations.md](docs/known-limitations.md). The behaviour
  listed there is deliberate: do not report or "fix" it again unless it no
  longer matches that page.
- Before writing PL/SQL for APEX automations, workflow activities, task
  actions, or background execution chains, read
  `.agents/skills/apex-background/SKILL.md`.
- Read the relevant `.apx`, APEXlang, SQL, release bundle, and deployment descriptor files
  before editing them. Preserve the app's numeric ID and explicit workspace
  mapping. Do not invent a live workspace, schema, connection, or release
  result.
- Treat export, release, publish, and deployment commands according to
  their database effects. Do not run `release run`, import, or deployment unless
  the user requested that operation. Export only when requested because it
  refreshes tracked source from shared Builder state.
- Coordinate shared DEV app imports with the human team. Never claim that
  team communication or a live database check happened unless it did.
- **Existing database objects:** before editing one (its source here, or on a
  database: alter, replace, compile, drop, grant, change data), stop, name all in
  one message, e.g. `XX_SAMPLE_PKG@dev, XX_TABLE@dev will be edited. Please
  notify the team.`, and wait for confirmation. Ask again for any other. List new
  ones too (`XX_NEW@dev will be created`), without waiting.
- Do not commit or push silently. Follow explicit instructions for commits;
  do not push unless asked.
- If SQLcl, the database, or a requested environment is unavailable, report
  the check as unknown or unavailable rather than passed.
- Before writing version-dependent SQL or PL/SQL, read the target's database version
  and `COMPATIBLE` through the identity-guarded read-only flow (`scripts/team.sh
  doctor`, or `team.ps1 doctor`, reports both for DEV). Do not infer staging or
  production from DEV; code for several targets uses only what all of them support.
  Use modern features where supported, preserving behaviour and interfaces, and do
  not rewrite working code only to modernize it. Check Oracle documentation or the
  `db` skill for feature requirements. If a target is unavailable or unknown, say so
  and ask once for the compatibility level before choosing such features; never
  guess, keep a version setting in `.env`, or change database compatibility.

See [README.md](README.md) for setup and command examples, and
[docs/release-workflow.md](docs/release-workflow.md) for the Release Bundle contract.
