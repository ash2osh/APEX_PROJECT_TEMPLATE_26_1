# Template maintenance to-do (26.1)

Open items of the template itself. This file is template-only: projects do not receive it.
A project's own work belongs in its `TODO.md`.

## Parked 2026-11-30: live Playwright acceptance run

- `tools/playwright_acceptance.py` has offline tests only. It has never signed in to a real APEX app. Two ways to run it:
  - Local Docker: the local ORDS 26.3.0 does not route the APEX 26.1.5 sign-in POST. The sign-in page's `<base href="/ords/">` sends the form to `/ords/wwv_flow.accept`, which returns 404, and `/ords/r/apex/workspace-sign-in/wwv_flow.accept` returns 405. Rebuild the stack with an ORDS version that matches APEX, then run the two-user sign-in acceptance.
  - Real DEV: set `APEX_DEV_ORIGINS` to the DEV origin and use two test accounts (never real credentials in tracked files).

## Parked 2026-12-24: suggestions from the review

- **One command for the post-clone cleanup.** The guide has people review and remove inherited tests by name. The upgrade lock already knows which files are untouched, so a dry-run-first command could do it.
- **Mirror more object types.** `backup-db` names the types it leaves out (types, type bodies, materialized views, separate indexes) but still does not write them to `database/`.
- **Faster releases that keep switching schemas.** Each change of schema opens a new SQLcl session; a bundle of 200 alternating steps took about six minutes.

## Verification not done

- The PowerShell backup change in `scripts/backup_db.ps1` was verified on PowerShell 7.7 on Linux only, not on Windows PowerShell 5.1.
- The full `scripts/windows_check.ps1` run has not been done on Windows PowerShell 5.1 (CI runs its fast steps there); see `docs/windows-verification.md`.
- The 2026-12-24 fixes were run live on Linux with Oracle 23.26.3 and APEX 26.1.5. Not run: Windows by hand, two publishes at the same instant, a full disk, a restore from `scratch/backups/`.
