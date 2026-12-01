---
name: graphify
description: Turn any folder of files into a navigable knowledge graph
---

# Workflow: graphify

Use a Graphify skill or MCP for queries and graph navigation when available.
For updates to `.apx` and database SQL relationships, use only the offline
local CLI command `graphify update .`. Do not use the Graphify skill or MCP to
update the graph, and do not call a provider API directly. This deterministic
update runs locally and does not require an LLM API key. Semantic indexing of changed
`app_context/**/*.md` files is optional and separate from code graph updates.

## Domain corpus

`.graphifyignore` is intentionally an allowlist. Index only:

- `apps/` — application declarations, pages, shared components, and supporting
  source, excluding static files, deployment descriptors, and workspace/`.apex`
  metadata.
- `database/` — synchronized database object source.
- `app_context/` — durable purpose, architecture, pattern, and gotcha context.

Do not re-include agent skills, project scripts, `migrations/`, general
documentation, `ai_generate/`, scratch data, generated graph output, or
embedded static/BLOB payloads. This graph describes the APEX application
domain, not maintenance of the repository template.

The graph is built from this repository only. The shared DEV database and
Builder are the runtime source of truth; export the app first when the graph
must reflect Builder state.

## Fresh setup and full rebuild

After installing the optional Graphify CLI, run:

```bash
python3 scripts/setup_graphify_apx.py
graphify extract . --force
```

The setup copies the tracked `scripts/graphify_apexlang_extractor.py` into the
isolated Graphify package, registers `.apx`, verifies the installed bytes, and
runs a smoke extraction. The full extraction indexes Markdown context as well
as deterministic APEXlang and SQL structure. Semantic indexing of context may
use a configured backend; it is optional and not needed for routine `.apx` or
SQL graph updates. Do not add `--code-only`: that would omit `app_context`.

## Incremental updates

- After changing `.apx` or database `.sql` source, run the local CLI command
  `graphify update .`. This refreshes AST relationships without an LLM call and
  preserves unchanged semantic context nodes. Do not update through a skill,
  MCP, or provider API.
- At the start of a conversation the refresh runs through
  `python3 scripts/graphify_refresh.py`, which also handles a refused smaller
  graph (see the graphify rules).
- After changing `app_context/**/*.md`, run `graphify extract .` only when
  optional semantic context indexing is wanted. Semantic hashes make this
  incremental; only changed semantic sources should be redispatched.
- After changing `.graphifyignore` or intentionally deleting substantial
  source, run `graphify extract . --force` and repeat the source-root checks.

## Upgrade gate

A Graphify upgrade replaces `site-packages` and silently removes the APEXlang
patches; nothing detects the reverted state at query time. Before any
`graphify update` or `graphify extract`, run the pre-flight — it changes
nothing and exits non-zero when the integration is not installed:

```bash
python3 scripts/setup_graphify_apx.py --verify
```

If it fails, run `python3 scripts/setup_graphify_apx.py` to reinstall. Graphify
has no supported APEXlang extension point, so setup validates the current
package anchors and fails closed if an upgrade is incompatible. Never repair
the installed copy by hand; update the tracked extractor/setup and their tests
so the fix persists for every template user.

## Database mirror dependency

An `.apx` reference to a table or package is linked to the real node from the
database mirror when that file exists. Unqualified names resolve in the app's
own schema first; qualified names resolve in the named schema. When a local
object is absent, a mirrored private synonym can resolve one hop by reading
its `FOR "SCHEMA"."OBJECT"` clause. Targets over database links and targets
not present in the mirror stay name-only stubs. `.sql` files under `database/`
get the same treatment for foreign keys. `APEX_*` dictionary views remain
name-only stubs; `DUAL` is ignored and produces no node or edge. Expression-style three-part package references without
parentheses are not detected.

A plain `graphify update .` re-reads only changed files, so a page keeps its old
stubs after the mirror gains the object. After the first
`scripts/team.sh backup-db`, or when database mirrors change, run
`python3 scripts/setup_graphify_apx.py` (it clears cached `.apx` and `.sql`
extractions and stops Graphify caching them) and then `graphify update . --force`.

The installed extractor runs a checkout's own
`scripts/graphify_apexlang_extractor.py` only when the setup script was run in
that checkout, so indexing some other repository never runs a script it brought
along. A Graphify release with native `.apx` support is left unpatched.

Two limits are inherent to Graphify rather than lost data: the graph is
undirected, so a mutual foreign-key pair (`A -> B` and `B -> A`) shows as one
edge, and several procedure calls into one package share one package node
because package files carry no per-procedure nodes.

## Verification and queries

Before every update or extraction, after the installation pre-flight, run:

```bash
python3 scripts/check_graphify_apx.py
```

After building the graph, require:

```bash
python3 scripts/check_graphify_apx.py --graph graphify-out/graph.json
```

Both checks must pass before reporting APEXlang file coverage. Graphify can
return zero after skipping files with parser errors; its exit status alone is
insufficient. The checker uses the active Graphify detector and its ignore rules,
with saved exclusions and Git-ignore settings from the default `graphify-out/`
directory. Custom output roots or new CLI corpus overrides require separate
coverage verification. It writes its scan cache only in a temporary directory,
and fails on unavailable or
incomplete scans, parser failures, unreadable graphs, or omitted APEXlang sources.
An empty eligible corpus is reported as zero files. These checks prove parsing
and file presence, not semantic completeness, matching content hashes, or runtime
validity. The parser accepts exported `$`, bind-alias and Unicode identifiers
without treating SQL or comment payloads as component declarations.

Verify that every nonempty graph `source_file` begins with `apps/`,
`database/`, or `app_context/`; `.apx` sources emit nonzero edges; and context
nodes exist. Then start with `graphify query`, using `graphify path` and
`graphify explain` for focused follow-up. Representative acceptance questions
must cover page-to-table dependencies, navigation-to-page targets, process
calls/writes, and a known application gotcha from `app_context`.
