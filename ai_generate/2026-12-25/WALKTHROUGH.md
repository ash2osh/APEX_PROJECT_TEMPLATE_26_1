# Walkthrough 2026-12-25

## 1. The open suggestions of the 2026-12-24 review, and `@file` in releases

**Request / decision:** the maintainer asked for all parked suggestions of the review to be done, and for `@file` to be
allowed in release files when SQLcl's restricted mode is switched off.

**What changed:** most of it is in the shared core (see `.core-stamp.json`); the template's own files are in
[review-suggestions.patch](review-suggestions.patch). The 26.2 template received the same changes.

1. **`backup-db` mirrors more.** New folders `types/`, `materialized_views/` and `indexes/`. The knowledge graph resolves a
   materialized view to its file, scans types for what they use, and leaves index files out.
2. **`clean-project`.** Lists what a new project inherited from the template, and removes it with `--apply` (staged, not
   committed). It removes a file only when the template once had exactly that content at that path.
3. **Faster releases that keep switching schemas.** Each login keeps one SQLcl open during the apply phase. 200 alternating
   steps on a local database: 428 s before, 49 s after. With 50 ms of network delay: 5.8 s per step before, 1.6 s after.
4. **`@file`, `@@file` and `START file` in release files**, only with `SQLCL_RESTRICTED=0` in `.env`. The runner puts the
   text of the included file in place before anything is checked, so an include cannot bring in a refused command.

**Found on the way and fixed:** `backup-db` failed for a schema that has an index-organized table with an overflow segment
(ORA-31603). The helper tables of text and vector indexes were mirrored as if the project owned them.

**Checked live** (Linux, Oracle 23.26.3, three throwaway databases): the mirrored types, tables, materialized views and
indexes were replayed on an empty database without an error; a release was stopped with SIGTERM after 16 of 40 steps and
finished with `--resume`; includes were run on staging and, from the release commit, on production; `HOST` inside an
included file was refused. `clean-project` was run in a fresh clone of each template, with Bash and PowerShell.

**Not checked:** Windows by hand (CI runs the offline tests there), Oracle 19c for the new mirror folders.

**Lessons:**

- A SQLcl session that stays open costs round trips for `SERVEROUTPUT` and for CLOB bind variables. Switch the first off
  between steps, and hash long values in the database.
- `DBMS_METADATA` cannot return the overflow segment of an index-organized table. Filter on `iot_type`, not on the name.
- Export text is not proof that the object can be rebuilt. Replaying the whole mirror on an empty database found what
  reading the files did not.
