---
trigger: always_on
description: Consult the domain-focused graphify knowledge graph for APEX application, database, and context questions.
---

## graphify

This project can use a domain-focused graphify knowledge graph at `graphify-out/`, if the
`graphify` CLI is installed (`uv tool install graphifyy --with tree-sitter-sql`
— note the distribution is `graphifyy` and the command is `graphify`; see
`AGENTS.md` "Optional Tooling"). It is not guaranteed to be present; if `graphify-out/`
does not exist, none of the rules below apply — fall back to normal
file reads and grep.

Setup on new machines / devices:
- Run `python3 scripts/setup_graphify_apx.py` to install the repository-owned APEXlang extractor into Graphify and verify it with a smoke extraction.
- Run `graphify extract . --force` for the initial full extraction. A semantic backend is optional for indexing `app_context/**/*.md`; it is not required for routine `.apx` or SQL graph updates.

Graph updates:
- For `.apx` and `database/*.sql` changes, use only the offline Graphify CLI command `graphify update .`. Do not use the Graphify skill or MCP to update the graph, or call a provider API directly.
- Routine code graph updates are deterministic, run locally, and do not require an LLM API key. Do not ask developers for a key to refresh `.apx` or SQL relationships.
- Semantic indexing of changed `app_context/**/*.md` files is optional and separate. Configure a semantic backend only when that context indexing is explicitly needed; if it is unavailable, report that limitation and continue with normal source reads.

Rules:
- At the start of every new conversation, when `graphify-out/graph.json` exists, start a background refresh and do not wait for it: `python3 scripts/setup_graphify_apx.py --verify && python3 scripts/check_graphify_apx.py && graphify update . --force` (run it with the client's background mechanism and keep its output out of the reply). `update . --force` is deterministic and has no semantic API cost; never use `extract` here. `--force` lets the refresh write a graph with fewer nodes than before, so count the nodes in `graphify-out/graph.json` before and after the refresh (`python3 -c "import json; print(len(json.load(open('graphify-out/graph.json'))['nodes']))"`) and report a drop as a warning. Skip it when a Graphify run is already active or `graphify` is not installed. If the pre-flight fails, say so in one line and use normal file reads; do not repair the installation by hand. The code-only update does not refresh changed semantic `app_context/` content; that requires an explicitly requested semantic extraction. Treat query answers as possibly stale even after a code update, and report only a failure or a node-count drop, never a plain success. If a project tracks `graphify-out/` in Git, the refresh dirties the tree: never commit it on your own initiative, and commit or stash it before running `scripts/team.sh upgrade-template`.
- For codebase or architecture questions, when `graphify-out/graph.json` exists, first run `graphify query "<question>"` (CLI) or `query_graph` (MCP). Use `graphify path "<A>" "<B>"` / `shortest_path` for relationships and `graphify explain "<concept>"` / `get_node` for focused concepts. These return a scoped subgraph, usually much smaller than `GRAPH_REPORT.md` or raw grep output.
- If graphify-out/wiki/index.md exists, navigate it instead of reading raw files
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context
- `.graphifyignore` is a domain allowlist. Graph sources must come only from `apps/`, `database/`, or `app_context/`; agent skills, project automation, `migrations/`, `ai_generate/`, deployment descriptors, `.apex` tooling metadata, workspace components, and static payloads stay excluded.
- `graphify-out/` is local, gitignored state and reflects only this repository's files, not shared DEV Builder or database state. Export first (`scripts/team.sh export <app-id>`) if the graph must describe current Builder state, and never claim it does otherwise.
- After modifying APEXlang or database source, run `graphify update .` to refresh deterministic AST relationships without semantic API cost. After database mirror changes, follow the next rule instead.
- Application-to-database and database-to-database links depend on the `database/` mirror. Unqualified names resolve within the file's schema, and qualified names resolve within the named schema. In either schema the extractor can follow a mirrored private synonym one hop by reading its `FOR "SCHEMA"."OBJECT"` clause. Unresolved references stay as stubs. Mirrored packages, views, triggers, functions, and ORDS handlers (`ORDS.DEFINE_HANDLER`) emit `reads_from`, `writes_to`, and `calls` edges. ORDS dependency extraction reads static string literals, including Oracle alternative quoting. Expression-style three-part package references without parentheses are not detected.
- A plain `graphify update .` re-reads only changed files. After the first `scripts/team.sh backup-db` or when database mirrors change, run `python3 scripts/setup_graphify_apx.py` (clears stale cached extractions) and then `graphify update . --force`, or unchanged pages keep their old stubs.
- After modifying `app_context/**/*.md`, use `graphify extract .` only when semantic context indexing is wanted; that optional indexing may use the configured backend and is separate from routine code graph updates.
- After changing `.graphifyignore` or deliberately deleting substantial source, run `graphify extract . --force`, then verify excluded paths are absent and all three retained domain roots remain queryable.
- Before `graphify update` or `graphify extract`, run `python3 scripts/setup_graphify_apx.py --verify`. It changes nothing and exits non-zero if a Graphify upgrade has silently reverted the APEXlang integration; reinstall with `python3 scripts/setup_graphify_apx.py` when it does.
- Also run `python3 scripts/check_graphify_apx.py` before extraction and `python3 scripts/check_graphify_apx.py --graph graphify-out/graph.json` afterward. Both must pass before reporting APEXlang file coverage: Graphify can exit zero after a per-file parser failure. The checker uses the active CLI detector with saved exclusions and Git-ignore settings from the default `graphify-out/` directory, fails on unavailable/incomplete scans, and changes no repository files. Custom output roots or new CLI corpus overrides require separate coverage verification. It checks parsing and file presence, not semantic completeness, content freshness, or live runtime state.
