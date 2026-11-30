# Template Review Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the findings of the 2026-11-30 template review and make the three suggested improvements, in both templates.

**Architecture:** Shared code is fixed in `APEX_TEMPLATE_CORE` and synced into both templates; per-template files are edited in each template. The `release.py` split comes last, as moves only, on top of the fixed code.

**Tech Stack:** Python 3.10 standard library, `unittest`, Bash, PowerShell, SQLcl, GitHub Actions, `gh`.

**Spec:** the "Findings" table below (the review was delivered in chat; this table is its record).

## Findings

| Review item | Finding | Task |
| --- | --- | --- |
| 1 | `query` accepts `SELECT do_work FROM dual`, which runs a function | 2 |
| 2 | Ctrl-C during `release run` writes no resume record | 3 |
| 3 | Upgrade after post-clone cleanup exits 1 and asks to merge files that do not exist | 5 |
| 4 | A real `.env` can be committed to the public template repo | None: intended, downstream projects commit `.env` |
| 5 | CORE `main` has no branch protection | 1 |
| 6 | New template tests and workflows reappear in cleaned projects | 6 |
| 7 | A failed Graphify sync after an upgrade is silent | 7 |
| 8 | Stale TODO entries, README and `pyproject.toml` migration text, short `release` usage line | 8 |
| 9 | An invalid `objectType` gets no fix hint | 4 |
| 10 | `release.py` is 5,534 lines, `cmd_run` 711 | 12, 13 |
| 11 | `AGENTS.md` is 20 KB (26.2: 30 KB) in every conversation | 10 |
| 12 | `.claude/skills` pointer files have shorter descriptions | 9 |

## Measured on 2026-11-30 (local Oracle 26ai Free, temporary user, dropped afterwards)

- `SELECT zz_probe_fn FROM dual` and a synonym of it **ran the function** inside `SET TRANSACTION READ ONLY`.
- `SELECT pkg.f FROM dual pkg` and `SELECT owner.fn FROM dual owner` failed with `ORA-00904`: an alias-qualified name never calls a function.
- A function with an autonomous `COMMIT` was stopped by `ALTER SESSION DISABLE COMMIT IN PROCEDURE` (`ORA-00034`, 0 rows written).
- `all_objects` and `all_synonyms` find the function and its synonym. None of 19 common column names collided with a visible function.
- A SQLcl session killed mid-run had already sent `RELEASE_STEP_START:01`, `RELEASE_STEP_END:01` and `RELEASE_STEP_START:02` to the parent. So finished DDL can be recorded even when Ctrl-C lands inside the apply session. (The review said it could not; that was wrong.)

## Global Constraints

- Repositories: `/home/ash/projects/APEX_TEMPLATE_CORE` (CORE), `/home/ash/projects/APEX_PROJECT_TEMPLATE_26_1` (26.1), `/home/ash/projects/APEX_PROJECT_TEMPLATE_TEAM` (26.2).
- Branch `fix/review-2026-11-30` in each; never commit on `main`. Merge only when the user says to.
- CORE files (`files/…`) are never edited inside a template. Shared tests do not run from `CORE/files/`: during red/green work copy the edited file into the 26.1 branch (`cp ../APEX_TEMPLATE_CORE/files/<path> <path>`), run the test there, then `git checkout -- <path>` before the real `sync_core.py sync`.
- Python 3.10 syntax; no new runtime dependencies.
- Database work only on the local Docker `local-apex261` (port 1522, `DB_UNIQUE_NAME=FREE`), with a temporary user dropped afterwards; stop the container when done. Leave `local-26ai` alone.
- No safety gate in `AGENTS.md` is weakened or reworded in meaning.
- Before every push: `python3 scripts/pre_push_check.py --all` and `CI_TEST_JOBS=8 python3 scripts/ci_run_tests.py` in the template; CORE: `python3 sync_core.py refresh && python3 -m unittest discover -s tests && ruff check sync_core.py tests/ files/`.
- Move files to the trash with `gio trash`, never `rm`.

## Review Focus

1. A column named like a visible function (`SELECT status FROM t` where a function `STATUS` exists): refused, the message says to write `alias.column`, and `SELECT t.status FROM t` runs. (Task 2)
2. A synonym chain, or a synonym over a database link, that ends at a function: refused. (Task 2)
3. A quoted mixed-case function (`SELECT "doWork" FROM dual`): looked up with its case kept. (Task 2)
4. Ctrl-C while SQLcl is inside the apply session: files whose end marker arrived are recorded, the file in flight is not. (Task 3)
5. A project that removed only some template tests: new tests are still created, removed ones stay removed. (Task 6)

## Order and pull requests

1. Task 1 (setting, needs the user's yes) so CORE is gated before it changes.
2. PR A, CORE: Tasks 2, 3, 4.
3. PR B and PR C, one per template: sync CORE, then Tasks 5 to 11.
4. PR D (CORE) and PR E, F (templates): Tasks 12, 13.

---

### Task 1: Protect CORE `main` (item 5)

**Files:** none; a GitHub repository setting. **Ask the user before running it.**

- [ ] **Step 1: Apply protection matching the templates** (pull request required with 0 approvals, admins included, not strict)

```bash
gh api -X PUT repos/ash2osh/APEX_TEMPLATE_CORE/branches/main/protection --input - <<'JSON'
{"required_status_checks":{"strict":false,"contexts":["checks (ubuntu-latest, 3.10)","checks (ubuntu-latest, 3.x)","checks (windows-latest, 3.10)","checks (windows-latest, 3.x)"]},
 "enforce_admins":true,"required_pull_request_reviews":{"required_approving_review_count":0},"restrictions":null}
JSON
```

- [ ] **Step 2: Verify**

Run: `gh api repos/ash2osh/APEX_TEMPLATE_CORE/branches/main/protection -q '.required_status_checks.contexts'`
Expected: the four `checks (…)` names.

---

### Task 2: Refuse unqualified function names in `query` (item 1)

**Files:**
- Modify: `CORE/files/scripts/read_only_query.py` (`build_driver`, `run_query`)
- Test: `CORE/files/tests/test_read_only_query.py`

**Interfaces:**
- Produces: `_unqualified_names(tokens: Sequence[_Token]) -> list[str]` (sorted, unique) and `_function_name_lines(names: Sequence[str], marker: str) -> list[str]`. `build_driver`, `prepare_query` and `validate_query` keep their signatures, so `dev_test_runtime.py` gets the check through `build_driver`.

**Rules for `_unqualified_names`** (input: `_scan(prepared_query)` tokens): take `word` and `quoted_identifier` tokens that are not in `_collect_sources(tokens)` source offsets, not preceded by `.` or `:`, and not followed by `.` or `(`. A word is upper-cased; a quoted identifier keeps its value.

**Driver:** when names exist, insert after the identity frame and before `_DATA_BEGIN`: a statement printing `<marker>_F:<name>` per hit, then `SELECT CASE WHEN NOT EXISTS (<hits>) THEN 1 ELSE TO_NUMBER('QUERY_NAMES_A_FUNCTION') END FROM DUAL;`. `<hits>` is (chunk the name list at 999 per `IN`, literals through `_sql_literal`):

```sql
SELECT o.object_name AS n FROM all_objects o
 WHERE o.owner = SYS_CONTEXT('USERENV','CURRENT_SCHEMA') AND o.object_type = 'FUNCTION' AND o.object_name IN (:names)
UNION
SELECT c.n FROM (
  SELECT CONNECT_BY_ROOT synonym_name AS n, table_owner, table_name, db_link FROM all_synonyms
   START WITH owner IN (SYS_CONTEXT('USERENV','CURRENT_SCHEMA'), 'PUBLIC') AND synonym_name IN (:names)
  CONNECT BY NOCYCLE PRIOR table_owner = owner AND PRIOR table_name = synonym_name) c
 WHERE c.db_link IS NOT NULL OR EXISTS (SELECT 1 FROM all_objects f
   WHERE f.owner = c.table_owner AND f.object_name = c.table_name AND f.object_type = 'FUNCTION')
```

**Error:** `run_query` catches `SqlclError`; if its output has `<marker>_F:` lines it raises `QueryError(f"query names a database function: {', '.join(names)}; qualify a column with its relation alias (alias.column)")`, otherwise the existing message.

- [ ] **Step 1: Write the failing tests** in `ReadOnlyQueryGateTests` (`target` and `marker` as in `test_driver_establishes_target_and_read_only_transaction_before_query`):

```python
def test_driver_checks_unqualified_names_before_the_query(self) -> None:
    driver = build_driver(target, prepare_query('SELECT do_work, "doWork", t.status FROM orders t'), marker)
    lower = driver.casefold()
    self.assertLess(lower.index("invalid_query_target"), lower.index("query_names_a_function"))
    self.assertLess(lower.index("query_names_a_function"), lower.index("_data_begin"))
    self.assertIn("'DO_WORK'", driver)
    self.assertIn("'doWork'", driver)          # case kept
    self.assertNotIn("'STATUS'", driver)       # alias-qualified column
    self.assertNotIn("'ORDERS'", driver)       # relation name
    self.assertIn("connect by nocycle", lower)
    self.assertIn("db_link is not null", lower)

def test_no_function_check_without_unqualified_names(self) -> None:
    driver = build_driver(target, prepare_query("SELECT t.id, count(*) FROM orders t GROUP BY t.id"), marker)
    self.assertNotIn("QUERY_NAMES_A_FUNCTION", driver)
```

Also `test_run_query_reports_the_function_names`: a fake SQLcl (as in `test_fake_sqlcl_runs_only_after_read_only_target_guard…`) prints `<marker>_F:DO_WORK` and `ORA-01722`, exits 1; assert `QueryError` matches `names a database function: DO_WORK.*alias\.column`.

- [ ] **Step 2: Run** `python3 -m unittest discover -s tests -p test_read_only_query.py` — expected: the three tests fail.
- [ ] **Step 3: Implement** the two functions, the driver lines and the error mapping.
- [ ] **Step 4: Run** the same module, then `-p 'test_dev_test*.py'` — expected: OK.
- [ ] **Step 5: Verify live** on `local-apex261`: create a temporary user with a function `ZZ_PROBE_FN` and a synonym of it; run the generated drivers through `sql` after `CONNECT`. Expected: `SELECT zz_probe_fn FROM dual` and the synonym end with `_F:` lines and no `_SUCCESS`; `SELECT d.dummy FROM dual d` and `SELECT dummy FROM dual` reach `_SUCCESS`. Record the time the check adds (accept under 5 s). Drop the user, stop the container.
- [ ] **Step 6: Commit** `fix(query): refuse unqualified names that resolve to a function`

---

### Task 3: Keep the resume record when a run is interrupted (item 2)

**Files:**
- Modify: `CORE/files/scripts/sqlcl_session.py` (`_run_bridge`, `run_sqlcl`), `CORE/files/scripts/windows_job.py` (`run`, its `except BaseException`), `CORE/files/scripts/release.py` (`_run_marked_session`, `cmd_run`, `main`)
- Test: `CORE/files/tests/test_sqlcl_session.py`, `CORE/files/tests/test_release.py`

**Interfaces:**
- Produces: any `BaseException` leaving `_run_bridge` or `windows_job.run` carries `sqlcl_output: str` (what SQLcl printed so far). `run_sqlcl` writes it to `<run_dir>/sqlcl-output.log` and re-raises unchanged.
- `release._interrupt_on_signals()`: context manager that turns SIGTERM and SIGHUP into `KeyboardInterrupt` for `release run` (main thread only; leave a `SIG_IGN` signal ignored). `sqlcl_session`'s forwarding handler already calls it.

**Behaviour:** `_run_marked_session` reads the log on a `BaseException` too, updates `finished`, prints the per-file lines and re-raises. `cmd_run` catches `BaseException`: error text `interrupted (Ctrl-C or a termination signal)` for `KeyboardInterrupt`; the partial record is written as today (DEV and staging only). `release.main` prints `release interrupted; see the report` and returns `130`.

- [ ] **Step 1: Write the failing tests.** In `test_release.py`:

```python
def test_interrupt_after_ddl_writes_the_resume_record(self) -> None:
    bundle = self._make_two_ddl_bundle("ctrlc-rel")
    real = release._run_driver
    def stop_at_verify(runner, target, run_dir, driver_name, *a, **k):
        if driver_name == "release-verify.sql":
            raise KeyboardInterrupt
        return real(runner, target, run_dir, driver_name, *a, **k)
    with mock.patch.object(release, "_run_driver", stop_at_verify):
        code, _, err = self._stage("ctrlc-rel")
    self.assertEqual(code, 130, err)
    partial = json.loads((bundle / "state" / "staging.partial.json").read_text(encoding="utf-8"))
    self.assertEqual(list(partial["steps"]), ["01-ddl/001-add-col.sql", "01-ddl/002-add-note.sql"])
    self.assertIn("interrupted", partial["error"])
    self.assertFalse((bundle / "state" / "staging.json").exists())
```

`test_interrupt_inside_apply_records_only_finished_files`: the patched `_run_driver` for `release-apply.sql` writes `run_dir / "sqlcl-output.log"` with the start and end markers of `001` plus the start marker of `002`, then raises `KeyboardInterrupt`; assert partial steps equal `["01-ddl/001-add-col.sql"]`.

In `test_sqlcl_session.py`, `test_interrupt_preserves_partial_output` (skip on Windows): a child Python runs `run_sqlcl` against a fake `sql` (`tests/fake_sqlcl.py`) that prints `RELEASE_STEP_END:x`, touches a ready file and sleeps 30 s; send the child SIGINT once the ready file exists; assert the log contains `RELEASE_STEP_END:x`.

- [ ] **Step 2: Run both modules** — expected: the new tests fail (no state file; empty or missing log).
- [ ] **Step 3: Implement** in the order `sqlcl_session`/`windows_job`, then `release`.
- [ ] **Step 4: Run** `test_release.py`, `test_sqlcl_session.py`, `test_release_supersede_order.py` — expected: OK.
- [ ] **Step 5: Document:** in each template's `docs/release-workflow.md` "Failed runs and `--resume`" (done in Task 11's branch): an interrupted DEV or staging run records the finished `01-ddl` files too; `kill -9` still records nothing.
- [ ] **Step 6: Commit** `fix(release): keep the resume record when a run is interrupted`

---

### Task 4: Say how to fix an invalid code `objectType` (item 9)

**Files:** Modify `CORE/files/scripts/release.py` (the `'code[{idx}].objectType' is invalid` raise in `_load_and_validate_manifest`). Test: `CORE/files/tests/test_release.py`.

**Message:** `release.json 'code[<idx>].objectType' is invalid: '<value>'. A code entry is one of <sorted SUPPORTED_OBJECT_TYPES values, comma separated>. Put GRANT statements after the closing '/' of the object's code file, or in a 01-ddl file listed under "ddl".`

- [ ] **Step 1: Test** `test_invalid_code_object_type_says_what_to_do`: set `code[0].objectType` to `GRANT`; assert `ReleaseError` matches `invalid: 'GRANT'.*PACKAGE BODY.*after the closing '/'.*01-ddl`.
- [ ] **Step 2: Run** — fails. **Step 3: Change the message. Step 4: Run** `test_release.py` and `test_release_supersede_order.py` — OK.
- [ ] **Step 5: Commit** `fix(release): explain how to fix an unsupported code objectType`; push branch, open PR A, wait for green.

---

### Task 5: A clean exit for upgrades after cleanup (item 3)

Tasks 5 to 11 run on each template branch, after `sync_core.py sync` of merged PR A.

**Files:** Modify `scripts/upgrade_template.py`, `scripts/template_drift.py`. Test: `tests/test_upgrade_template.py`.

**Interfaces:**
- Produces: `upgrade_template.CLEANUP_PREFIXES = ("tests/", ".github/")`, imported by `template_drift` (its own constant goes).

**Behaviour:** a `KEEP-DELETED` path under `CLEANUP_PREFIXES` is informational: stderr `<n> file(s) removed by the post-clone cleanup stay removed.`, no exit 1. Conflicts print `Review <c> conflict(s): merge each .template-new into its file and delete it.` and other kept files print `<k> file(s) kept as they are (KEEP-DELETED or KEEP-REMOVED); review them.`; either gives exit 1, and each line appears only when its count is above 0.

- [ ] **Step 1: Tests.** `test_cleanup_deletions_do_not_fail_the_upgrade`: template manifest owns `tests/**`; install `tests/test_a.py`; adopt; delete it and commit; release v2; assert `returncode == 0`, `KEEP-DELETED tests/test_a.py` in stdout, `removed by the post-clone cleanup` in stderr, `.template-new` not in stderr. `test_deleted_script_still_needs_review`: same for `scripts/tool.sh`; assert `returncode == 1`, `kept as they are` in stderr, `merge each` not in stderr.
- [ ] **Step 2: Run** `python3 -m unittest discover -s tests -p test_upgrade_template.py` — new tests fail.
- [ ] **Step 3: Implement. Step 4: Run** that module and `test_template_drift.py` — OK.
- [ ] **Step 5: Commit** `fix(upgrade): treat post-clone cleanup deletions as informational`

---

### Task 6: Do not bring back cleaned tests and workflows (item 6)

**Files:** Modify `scripts/upgrade_template.py` (`plan_upgrade`), `README.md` (the `KEEP-DELETED` paragraph), `docs/GETTING_STARTED.md` (the paragraph under "An upgrade keeps previously installed files deleted"). Test: `tests/test_upgrade_template.py`.

**Behaviour:** a prefix in `CLEANUP_PREFIXES` is *cleaned* when the lock lists at least one file under it and none of those exists in the project. A new template file under a cleaned prefix gets kind `SKIP-CLEANED`: printed, not written, recorded in the new lock (so later upgrades show it as `KEEP-DELETED`). A first upgrade with no lock creates everything, as today. Both docs say this takes effect from the upgrade after the one that delivers it, because the project's old script runs that one.

- [ ] **Step 1: Tests.** `test_new_files_under_a_cleaned_folder_are_skipped`: all locked `tests/` files deleted, v2 adds `tests/test_new.py` and `.github/workflows/new.yml` with `.github/` cleaned too; assert both `SKIP-CLEANED`, neither file exists, both are lock keys, `returncode == 0`. `test_partial_cleanup_still_creates_new_tests`: two locked tests, delete one; assert `CREATE tests/test_new.py` and the deleted one stays absent.
- [ ] **Step 2: Run** — fail. **Step 3: Implement. Step 4: Run** — OK. Edit the two doc paragraphs.
- [ ] **Step 5: Commit** `feat(upgrade): skip new files under folders the project cleaned`

---

### Task 7: Report a failed Graphify sync (item 7)

**Files:** Modify `scripts/upgrade_template.py` (`_post_upgrade_sync`). Test: `tests/test_upgrade_template.py`.

**Message** (stderr, upgrade exit code unchanged): `notice: setup_graphify_apx.py failed (exit <n>): <last non-empty stderr line>; run python3 scripts/setup_graphify_apx.py`

- [ ] **Step 1: Test** `test_failed_graphify_sync_is_reported`: call `_post_upgrade_sync` on a temporary project holding `graphify-out/` and a `scripts/setup_graphify_apx.py` that writes `boom` to stderr and exits 3; assert stderr contains `exit 3`, `boom`.
- [ ] **Step 2: Run** — fails. **Step 3: Implement. Step 4: Run** — OK.
- [ ] **Step 5: Commit** `fix(upgrade): report a failed Graphify sync`

---

### Task 8: Remove stale text (item 8)

**Files (each template):** `TODO.md`, create `docs/superpowers/maintenance-todo.md`, `README.md`, `pyproject.toml`, `scripts/team.sh`, `scripts/team.ps1`, `tests/test_team_cli.py`, `tests/test_windows_support.py`, `tests/test_documentation_contract.py`.

- `TODO.md` becomes the project scaffold only: its title, the feedback-guide paragraph and an empty "Tracked feedback" section.
- `docs/superpowers/maintenance-todo.md` (template-only) receives the items that still apply: the parked Playwright live run, and `backup_db.ps1` / full `windows_check.ps1` not verified on Windows PowerShell 5.1. In 26.1 drop the entries about removed files (`feature_release.py`, `release_cleanup.py`, `live_verify.py`, `baseline …`, `reconcile-migration`). In 26.2, check each section against the code and move only what still applies.
- `README.md` upgrade section: delete the sentence beginning "The upgrade never moves existing migration folders"; "`.env`, apps and migrations are kept" becomes "`.env`, apps and release bundles are kept".
- `pyproject.toml` description: `Lightweight APEX team template with explicit deployments and release bundles`.
- Usage line: `release <list|new|collect|check|run|status|adopt|order> [arguments]` in both wrappers and both asserting tests.

- [ ] **Step 1: Tests.** Change the two usage assertions to the new string. Add `test_todo_scaffold_names_no_missing_files`: every `(scripts|tests|tools|docs)/….(py|sh|ps1|sql|md)` path named in `TODO.md` exists.
- [ ] **Step 2: Run** `test_team_cli.py`, `test_windows_support.py`, `test_documentation_contract.py` — fail.
- [ ] **Step 3: Edit** the files. **Step 4: Run** the three modules and `test_upgrade_template.py`, `test_template_manifest.py` — OK.
- [ ] **Step 5: Commit** `docs: remove retired-feature text and complete the release usage line`

---

### Task 9: Same skill descriptions for Claude (item 12)

**Files (each template):** `.claude/skills/{building-apex-template-components,firefox-devtools-mcp,safeguarding-apexlang-text-messages}/SKILL.md`; test in `tests/test_documentation_contract.py`.

- [ ] **Step 1: Test** `test_claude_skill_descriptions_match_the_canonical_ones`: for every folder in `.agents/skills`, the frontmatter `description:` line equals the one in `.claude/skills`.
- [ ] **Step 2: Run** — fails for the three skills. **Step 3: Copy each description line** from `.agents`. **Step 4: Run** the module and `test_chrome_devtools_docs.py` — OK.
- [ ] **Step 5: Commit** `fix(skills): give Claude the full skill descriptions`

---

### Task 10: Trim `AGENTS.md` (item 11)

**Files (each template):** `AGENTS.md`, `docs/release-workflow.md`, `README.md` or the topic's existing guide; test in `tests/test_documentation_contract.py`.

- Size ceilings: 26.1 `15000` bytes (now 19,972); 26.2 `23000` bytes (now 30,047).
- Shorten the "Release bundles" and "Other commands" bullets (and in 26.2 whatever else is longest in "Team workflow") to at most 900 characters each: what the command does, its gate, a link. Before deleting a sentence, find it in the linked guide; if it is not there, move it there.
- Kept word for word in meaning: `release run` needs explicit user authorization; the whole `--confirm-target` rule (asked in this conversation, name read from the same target in the same run, production name typed by the developer); no whole-schema compare; `--force` only on the user's direction; `--no-staging-proof` only on the developer's word.

- [ ] **Step 1: Test** `test_agent_contract_stays_short_and_keeps_its_gates`: `len(AGENTS bytes) <= CEILING`, and each of these appears: `explicit user authorization`, `--confirm-target`, `never guessing or copying`, `exact name the developer typed`, `never compare a whole schema`, `--no-staging-proof`, `Use `--force` only when`.
- [ ] **Step 2: Run** — fails on size. **Step 3: Edit.**
- [ ] **Step 4: Run** `test_documentation_contract.py`, `test_ords_contracts.py`, `test_agent_styles.py`, `test_apex_background_skill.py`, `test_playwright_testing.py`, `test_template_manifest.py` — OK.
- [ ] **Step 5: Read the diff** of `AGENTS.md` once more for a lost rule; list moved sentences and their new place in the PR body.
- [ ] **Step 6: Commit** `docs(agents): move command detail into the guides`

---

### Task 11: Record the `query` limit and ship the templates

**Files (each template):** `docs/known-limitations.md`, `docs/release-workflow.md` (Task 3, step 5).

Add one row:

| Table | Behaviour | Why it is kept | What to do |
| --- | --- | --- | --- |
| Checks and their reach | `query` checks unqualified names only: functions called by a selected view or virtual column still run, and a column named like a visible function must be written `alias.column`. | The query text cannot show what a view runs. | Query views whose definitions you know. |

- [ ] **Step 1: Edit both documents.**
- [ ] **Step 2: Full checks** (Global Constraints) in each template. Expected: all pass.
- [ ] **Step 3: Commit** `docs: record the query check's limits`; push, open PR B (26.1) and PR C (26.2), each with the CORE sync commit first; wait for green. Include this plan file in PR B.

---

### Task 12: Split `release.py` into modules (item 10, moves only)

Start after PR A, B and C are merged. No behaviour or message changes in this task.

**Files:**
- Create in `CORE/files/scripts/`, and register with `python3 sync_core.py add …`:

Line ranges are those at 26.1 `f3651a4`, before Tasks 3 and 4 shift them: use the function names at each end as the boundaries.

| Module | Takes (line ranges) |
| --- | --- |
| `release_base.py` | constants, errors, dataclasses, JSON and path helpers (1–475) |
| `release_source.py` | source normalization, hashes, adopt text parsing (476–579) |
| `release_manifest.py` | env, manifest loading, SQL scanning (580–1063) |
| `release_session.py` | identity, SQL drivers' runner, marked sessions (1064–1424, 4484–4576) |
| `release_git.py` | Git reads, production pinning, tag (1425–1815) |
| `release_gate.py` | cross-bundle gate and order (1816–2411) |
| `release_commands.py` | list, status, new, collect (2412–2602, 3016–3221) |
| `release_adopt.py` | adopt (2603–3015) |
| `release_preflight.py` | preflight and check (3222–3877) |
| `release_drivers.py` | SQL rendering (3878–4338) |
| `release_record.py` | lock, app deploy, live hashes, run state (4339–4483, 4577–4650) |
| `release_run.py` | `cmd_run` (4651–5363) |

- `release.py` keeps `build_parser`, `main` and explicit re-exports of every name the tests or other scripts use.
- Test: `CORE/files/tests/test_release_modules.py`

**Interfaces:** a module imports only from rows above it; where a move would need an import from a lower row, move that helper up instead. Every `release.<name>` that exists today stays importable. Tests that patch a name patch it in the module that now calls it.

- [ ] **Step 1: Capture the baseline:** the sorted top-level names of `release.py`, and `ast.dump` of every function body, into the scratchpad.
- [ ] **Step 2: Write** `test_release_modules.py`: `test_release_reexports_the_names_tests_use` (parse each `tests/test_*.py` with `ast`; every attribute read on the name `release` imported from `scripts` exists on `scripts.release`) and `test_release_modules_stay_small` (`release.py` ≤ 350 lines; each `release_*.py` ≤ 900).
- [ ] **Step 3: Run** — the size test fails.
- [ ] **Step 4: Move one module per commit**, in table order, running `test_release*.py` and `test_login_differs_from_schema.py`, `test_sql_driver_contracts.py` after each.
- [ ] **Step 5: Prove it is moves only:** every function's `ast.dump` equals the baseline. Expected: no differences, none missing.
- [ ] **Step 6: Full suite in a synced 26.1 branch** — same test count as before plus the new ones, OK. Commit `refactor(release): split release.py into modules`.

---

### Task 13: Break up `cmd_run` (item 10)

**Files:** `CORE/files/scripts/release_run.py`; tests: the existing `test_release*.py` (no expectation changes) and `test_release_modules.py`.

**Interfaces:**
- Produces: `@dataclass class RunContext` holding what `cmd_run` keeps in locals today (arguments, `PreflightResult`, `finished_steps`, `completed_phases`, `timings`, report fields); `_phase_preflight(ctx)`, `_phase_backup(ctx)`, `_phase_apply(ctx)`, `_phase_verify(ctx)`, `_phase_apps(ctx)`, `_phase_record(ctx)`, each `-> None`; `_write_partial_record(ctx, error: str)`, `_write_run_report(ctx)`.

- [ ] **Step 1: Test** `test_cmd_run_is_a_short_sequence_of_phases`: `cmd_run` spans ≤ 150 lines and no function in `release_run.py` exceeds 200. Run — fails.
- [ ] **Step 2: Extract one phase per commit**, in run order, running `test_release*.py` after each. Output lines, report text and state files stay byte-identical (the existing tests assert them).
- [ ] **Step 3: Live check** on `local-apex261` with a temporary user: a two-file DDL bundle run on `--env dev`, one run failing in file 2 then `--resume`, one interrupted with Ctrl-C then `--resume`. Expected: the same step lines as `docs/release-workflow.md` shows, and a clean final state file. Drop the user, stop the container.
- [ ] **Step 4: Full checks**, commit `refactor(release): split cmd_run into phases`, open PR D (CORE), then sync PRs E and F.

---

## Not in this plan

- Item 4: `.env` stays trackable because downstream projects commit it. No ignore rule, guard or note.
- Upgrading `natrec_team` and `eprom_team` (their prompts were delivered separately; run them after PR B, or add the new behaviour to them).
- Native Windows runs beyond CI.
- Splitting the `dev_test_*` or other large modules.
