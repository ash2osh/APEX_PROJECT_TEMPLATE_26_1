# 2026-12-04: port of the 2026-12-03 26.2 review fixes to 26.1

The 26.2 review (`APEX_PROJECT_TEMPLATE_TEAM_26_2` `docs/superpowers/reviews/2026-12-03-full-project-review.md`)
fixed findings 1-3, 9 and 11 in shared core, which 26.1 received with the core sync (#129). This change checks
the template-owned findings against 26.1's own scripts. No database objects changed.

| Finding | 26.1 | Change |
| --- | --- | --- |
| 4 File-mode APEXlang upgrade arguments | n/a: 26.1 has no `upgrade_apexlang.py` | none |
| 5 Selected-page publish lock | n/a: 26.1 has no `partial_publish.py` | none |
| 6 Baseline write failure after a verified import | Evidence was kept, but the wrappers said the import was "not verified" | `publish_app.sh` / `.ps1` now print `publish: target import verified.` and `publish: local baseline was NOT recorded; diagnostics retained at <path>` |
| 7 Placeholder ownership transfer deleted the file | Same bug | `upgrade_template.py` skips placeholder paths when planning deletions; `apply_actions` refuses a plan that deletes a placeholder |
| 8 Interrupted refresh reported a rollback | Same bug | `upgrade_template.py` says the upgrade was installed when only the post-upgrade refresh was interrupted |
| 10 Graph certified deleted sources | `check_graphify_apx.py --graph` passed graphs with nodes for deleted `.apx` files | It now fails on `.apx` nodes inside the repository that are no longer eligible |

Tests (each new test fails without its fix): `test_publish_lifecycle_gate` (Bash and PowerShell baseline failure),
`test_upgrade_template` (3 tests), the new `test_check_graphify_stale`. `test_publish_lifecycle_gate.py` also gained
`encoding="utf-8"` on every text call, which the portability ratchet requires for a touched file.

Real-data check: the new graph check run against the 26.2 checkout's October graph reported 214 stale `.apx`
nodes for the deleted `apps/DEMO` sample, which the old check passed as OK.

Patch: `review-port.patch`.
