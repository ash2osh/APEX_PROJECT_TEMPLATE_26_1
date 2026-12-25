# Persistent SQLcl sessions

Starting SQLcl is slow: against a remote database about 6.5 s, mostly SQLcl's own connect-time settings
replay. Two commands generate many small SQLcl scripts, so they keep SQLcl running for the whole command:

| Command | What it keeps | Part of this page |
| --- | --- | --- |
| `release run` | One SQLcl per login for the apply phase, when the steps keep switching schemas | [Releases that switch schemas](#releases-that-switch-schemas) |
| `compare-schema` | A pool of SQLcl processes for its catalog captures | [The session pool](#the-session-pool) |

Every other command starts SQLcl for each script it runs.

## Releases that switch schemas

`release run` applies consecutive steps of one schema in one SQLcl session. When the steps alternate between
schemas, each login keeps one SQLcl open and takes its turns in it, in the order of the release. A release of
200 alternating steps on a local database took 49 s instead of 7 minutes.

Nothing about the result changes. Before a session is used again, the command checks that NLS and PL/SQL
compiler settings, roles, contexts and edition are as they were at login, and clears package state. It starts a
new session when a check fails, when the connection was lost, or when the step before it did something a check
cannot see (`ALTER SESSION`, `SET ROLE`, `DBMS_SESSION`, `DBMS_LOCK`, a temporary table). A step never starts
in a doubtful session, and it is never run twice. The time limit applies to each turn, not to the whole release.
If the command dies, SQLcl stops at its next turn and applies nothing more.

Two things the checks do not know: a lock that a called procedure takes with `DBMS_LOCK` and keeps, and what a
logon trigger does besides the settings above. If your release depends on a fresh login for every step, run it
with `SQLCL_PERSISTENT_SESSIONS=0`.

## The session pool

- **Readers**: up to `SQLCL_POOL_MAX_READERS` processes (default 2) per connection run the read-only scripts.
- **Writer**: a script that writes gets one process per connection, and a check after it never runs in the
  session that wrote, so it sees only committed data. `compare-schema` only reads.

## What is reset between scripts

This section and the next one are about the pool. Each process normally reuses its database session.
Before every script except its first, a PL/SQL call does the following:

- rolls back;
- re-enables `COMMIT IN PROCEDURE`;
- sets `CURRENT_SCHEMA` back to the login;
- restores NLS and PL/SQL compiler settings to the values the session started with;
- clears package state (`DBMS_SESSION.RESET_PACKAGE`).

A second call restores the `DBMS_METADATA` transforms after the package reset has taken effect.
SQLcl's own `SET` options come back from a `STORE SET` baseline, and the column, break and compute settings
are cleared. Variables a script defined are undefined, including those defined in the scripts it runs with `@`, `@@` or
`START`, and the positional variables (`&1`, `&2`, ...) an include was given.

If any part of the reset fails, the process ends and the next script gets a new one. A script that fails
still ends its SQLcl process through `WHENEVER SQLERROR EXIT`.

A driver’s timeout includes waiting for a pooled session, startup, reset and script execution. If the
timeout expires or the request is cancelled before dispatch, the driver does not run. A timeout or
cancellation after dispatch terminates the SQLcl process tree. A one-shot fallback uses the time
remaining and requires that the pooled process has never dispatched that driver.

Each script's run folder keeps `sqlcl-output.log` and a `sqlcl-session.json` record
with the driver name, phase, role, transport, outcome, and any cold-start or
replacement reason. Pooled records include the PID and the script's sequence
in that process. Acquisition, startup, reset, and driver time are separate for
pooled runs. One-shot driver time includes its launch and connection.

The pool's own report counts driver calls, dispatches by
transport, launcher starts, connection attempts, confirmed session baselines,
resets, and fallbacks.
`mode` is `pooled`, `one-shot`, `mixed`, or `none` when no driver was dispatched.
`processesStarted` counts launcher starts and `scripts` counts dispatched
drivers. `databaseSessions` counts confirmed sessions for pooled-only runs.
It is null for one-shot and mixed runs because their connection attempts do not
independently confirm session counts. Summed driver timings can overlap when
readers run concurrently. These diagnostics are informational.

## Settings

| Setting | Default | Meaning |
| --- | --- | --- |
| `SQLCL_PERSISTENT_SESSIONS` | `1` | `0` starts one SQLcl per script, as earlier versions did |
| `SQLCL_POOL_MAX_READERS` | `2` | Read-only processes per connection in the pool, 1 to 4 |

An explicit process environment value overrides the root `.env` for these two settings. For example,
`SQLCL_PERSISTENT_SESSIONS=0 scripts/team.sh release run ...` starts one SQLcl per script for that invocation.

`SQLCL_RESTRICTED` is about safety, not speed: see
[What a bundle file may contain](release-workflow.md#what-a-bundle-file-may-contain).

## Limits

- **Session state the pool's reset cannot clear.** A reset cannot clear rows a script leaves in a session-duration
  global temporary table, application contexts it sets, roles changed with `SET ROLE`, or session events.
  No generated script does these. A project script that does should run with `SQLCL_PERSISTENT_SESSIONS=0`.
- **Owner logins without catalog access.** When the login cannot read `V$PARAMETER` (often an owner login
  on DEV without catalog access), the writer reconnects before each apply instead of reusing its session.
  That reconnect costs about a SQLcl start.
- **Windows** runs one SQLcl per script for now, in a release one per turn of a schema.
- **APEX imports** (`deploy`, `publish`) keep their own SQLcl processes.
