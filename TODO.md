# Project TODO

Keep project work and inherited-template feedback here. Follow
[the template feedback guide](docs/template-feedback.md) for confirmed issues
in inherited template files. This file belongs to the project and survives
template upgrades.

## Tracked feedback

<!-- Add one record per item. Keep evidence sanitized and useful to reproduce. -->

## Verification not done (parked 2026-11-12)

- `team.ps1` on native Windows: the `-y` and `--confirm-target` flags, `reconcile-migration` and the `archive-migrations` options (`--preserve-unresolved`, `--skip-refused`, `--all`) are covered by the CI PowerShell parse step and offline tests only. Run them on a Windows 11 machine against the disposable Docker schemas before relying on them there.
- Offline-only coverage: `_refuse_body_outside_release` (`scripts/feature_release.py`) and the superseded-cleanup rule (`_superseded_reconciliations` in `scripts/release_cleanup.py`) have unit tests but no scenario in `tests/test_live_feature_release.py`.
- `baseline export-grants` is not covered by `tests/test_live_baseline.py`: its system-privilege part needs a DBA login, which the disposable connections do not have.

## Open after the 2026-11-19 review fixes

- Virtual-column expressions: captured from `ALL_TAB_COLS.DATA_DEFAULT_VC` on Oracle 23ai and newer (verified live 2026-11-20); on an older database the expression is not captured and a missing virtual column is still refused as a reviewed migration.
- INVISIBLE columns: the catalog shows them as `HIDDEN_COLUMN = 'YES'` and `USER_GENERATED = 'YES'` (system-generated hidden columns have `USER_GENERATED = 'NO'`), verified 2026-11-19 on Oracle 23ai Free. The baseline generator now adds a missing one with `INVISIBLE` and refuses a visibility difference. Older Oracle releases were not available to check.
- The PowerShell backup change (`scripts/backup_db.ps1`) was verified on PowerShell 7.7 on Linux only, not on Windows PowerShell 5.1.
- SQLcl session cost, measured 2026-11-19 on the local Docker Oracle 23ai Free containers: about 2.1 s for one session (connect, one statement, exit). A flow that opens 13 sessions therefore costs about 27 s of session overhead on this setup; consolidating sessions was not attempted.
- `scripts/windows_check.ps1` exists to run on a Windows machine. It has not yet been run on Windows PowerShell 5.1; see docs/windows-verification.md.
- `scripts/live_verify.py` exists as the documented live check. See docs/live-verification.md; run it against a disposable database after generator changes. Run 2026-11-20 against Oracle 23ai Free (23.26.3) in a Docker scratch container: 32 checks and the cleanup check passed (33 of 33).

## Parked 2026-11-30: live Playwright acceptance run

- `tools/playwright_acceptance.py` (merged in #121) has offline tests only. It has never signed in to a real APEX app. Two ways to run it:
  - Local Docker: the local ORDS 26.3.0 does not route the APEX 26.1.5 sign-in POST. The sign-in page's `<base href="/ords/">` sends the form to `/ords/wwv_flow.accept`, which returns 404, and `/ords/r/apex/workspace-sign-in/wwv_flow.accept` returns 405. Rebuild the stack with an ORDS version that matches APEX 26.1.5, then run the two-user sign-in acceptance.
  - Real DEV: set `APEX_DEV_ORIGINS` to the DEV origin and use two test accounts (never real credentials in tracked files).
