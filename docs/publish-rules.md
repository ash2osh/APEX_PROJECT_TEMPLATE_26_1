# Publish rules: why publish refuses and what to do

`scripts/team.sh publish <id> --env dev` imports the APEXlang files in your
app folder, committed or not, into the shared DEV app. The public wrapper command
`publish` targets DEV only; promotions to staging or production use `scripts/team.sh deploy <id> --env <staging|prod>`.
The underlying `publish_app.sh`/`publish_app.ps1` script is an internal implementation helper
used by `publish` for DEV and `deploy` for promotions. The shared database is
the source of truth, so you may commit before or after publishing. Because the whole team edits that one app,
publish first proves that nobody changed the app since you last took a copy
of it. If it cannot prove that, it refuses rather than silently overwriting a
teammate's work.

## How the check works

The check sees saved changes only: it cannot see unsaved edits in an open Builder page, so ask teammates before publishing a shared app.

Every export and every successful publish records a **baseline** in the local,
Git-ignored file `apps/<schema>/<id>/apex-team-export.json`. The baseline is
what the live app looked like at that moment:

- **Builder timestamp** (`last_updated_on`). APEX sets it whenever someone
  saves the app in Builder, and clears it (NULL) whenever someone imports the
  app.
- **Version text**, which ends with a publish tag such as
  `[ASHARIF-2026-09-26r001]`. Each DEV publish stamps a new tag into
  `application.apx` before importing, so the version shows which import is
  live.

Before importing, publish reads the same two values from the live app and
compares them with your baseline. The import session then reads them once more,
immediately before `apex import`, and refuses if they changed after the drift
check approved them. That shrinks the window for a save to slip in to the
import itself; it still cannot see Builder edits that were never saved, so tell
the team before you publish.

APEX does not stamp `last_updated_on` while importing, so an app installed or published
from APEXlang has no Builder timestamp until someone saves it in Builder. The version
tag below is what identifies that import instead.

The export reads the app's Builder timestamp and version before it reads the APEXlang
files and again when it finishes. If the app changed while it ran (a Builder save or an
import), export refuses with `export error: APEX App <id> changed (Builder save or
import) while export was running` and installs nothing.

The guard compares Builder's timestamp with the database clock (`SYSDATE`, read in
the same SQLcl session), not with your workstation's clock, so your time zone does
not affect the check. Oracle's `DATE` type has one-second precision. When the saved
timestamp falls in the current database second, the guard cannot tell whether a
save came before or after your export, so it refuses with `matches the current
database second`; wait one second and retry.

Two people who publish the same app within one import's duration (about twenty
seconds) can both pass both checks. Their imports then run one after the other
and the later one wins. The earlier publish fails its post-import verification
with `the live publish tag is [...], not the [...] this publish stamped, so a
teammate's import replaced yours`: nothing is lost, because your edits are still
in your files, but DEV runs the other developer's source. Commit your stamped
`application.apx`, export, merge, and publish again, after agreeing with them
who goes next.

## The publish tag

Each DEV publish stamps a tag into the end of the application version in
`application.apx`, before it imports:

```text
version: "V2 Powered By xxx [ASHARIF-2026-09-26r001]"
```

The tag is `DEVELOPER_NAME` from `.env`, the publish date, and a counter. The counter
counts up with each publish of that date, whoever published, and restarts at `r001`
on a later date. The date never moves back, so a tag is never reused: a repeated tag
would hide the imports in between from the drift guard. Publish only proceeds when
the live version equals your baseline, so each tag builds on the one before it, and
a teammate's import shows up as a version the guard refuses. The tag appears wherever
the theme renders `#APP_VERSION#`, such as the Universal Theme footer, and `deploy`
ships it to staging and production unchanged. Commit the stamped `application.apx`
after a successful publish.

## The usual fix

Almost every drift refusal is fixed the same way:

```bash
scripts/team.sh export <id>          # take the current live app
git diff -- apps/<schema>/<id>/      # see what the teammate changed
# merge your changes with theirs, then:
git add apps/<schema>/<id>/ && git commit -m "Merge DEV changes into app <id>"
scripts/team.sh publish <id> --env dev
```

Export refuses to overwrite uncommitted files, so commit (or stash) your own
edits first and merge after the export. Tell the teammate before you publish
over their work.

## Drift guard rules

The guard runs before import and changes nothing when it refuses.

| Your baseline | Live app now | Result | Message |
| --- | --- | --- | --- |
| No `apex-team-export.json` at all (never exported) | App absent | OK: a first publish only creates the app | `does not exist in the target yet` |
| No `apex-team-export.json` at all | App exists, or cannot be read | Refused | `Database export baseline is unavailable` |
| A marker from an export made before the version was recorded, or a damaged one | – | Refused | `Database export baseline is unavailable` |
| – | SQLcl cannot read it | Refused | `Could not read live APEX App` |
| App absent | App absent | OK | `remains absent since the local export` |
| App absent | App exists | Refused | `was created after the local export` |
| App exists | App absent | Refused | `no longer exists in the target after the local export` |
| No timestamp, version X | No timestamp, version X | OK | `has no Builder edits since its last import` |
| No timestamp, version X | No timestamp, version Y | Refused: someone imported | `was re-imported since the local export` |
| Timestamp | No timestamp | Refused: someone imported | `was re-imported after the local export` |
| No timestamp | Timestamp | Refused: someone saved in Builder | `was modified in Builder on` |
| Timestamp T | Later than T | Refused: someone saved in Builder | `was modified in Builder on` |
| Timestamp T | Equal to T, in the current second | Refused: ambiguous | `matches the current database second` |
| Timestamp T | T or earlier, different version | Refused | `changed version since the local export` |
| Timestamp T | T or earlier, same version | OK | `No uncaptured Builder edits detected` |

What to do:

| Message | Action |
| --- | --- |
| `Database export baseline is unavailable` | The app exists in the target but you have no export of it (or the marker is damaged). Run `scripts/team.sh export <id>` once, then publish. A brand-new app ID that is not in the target yet needs no export: the guard prints `does not exist in the target yet` and publishes. |
| `Could not read live APEX App` | Fix the SQLcl connection (`scripts/team.sh doctor`) and retry. |
| `was created after the local export` | Someone created the app after your export. Export, merge, publish. |
| `no longer exists in the target after the local export` | Someone deleted the app. Ask the team before recreating it. |
| `was re-imported since the local export` / `was re-imported after the local export` | A teammate published. The message shows both publish tags. Export, merge, publish. |
| `was modified in Builder on` | Someone saved in Builder. Export, merge, publish. |
| `matches the current database second` | Wait one second and retry. |
| `changed version since the local export` | The version text changed. Export, merge, publish. |

`--force` skips only this guard. Use it only after you have reviewed the live
app and agreed with the team that your files should replace it.

## Staging and production confirmation

The old `TEAM_ACK_FROM_STDIN` variable is retired and ignored: a confirmation is typed at a terminal or given as a flag.

`deploy` (and `publish` with a non-DEV target, which `deploy` calls) shows the workspace, schema
and connection, then asks `Deploying to <TARGET>. Proceed? [y/N]`. The answer is typed at a
terminal; piped or redirected input is refused and nothing is imported. `-y` / `--yes` accepts the
question on staging. On production, `-y` alone is refused before any SQLcl session starts;
`-y --confirm-target <db_unique_name>` imports only when that name equals the `db_unique_name` read
from the database before the import. `--confirm-target` alone replaces the question the same way.
A mismatch imports nothing. Production takes committed app source only, so what was deployed can always be found in Git:
uncommitted, untracked and Git-ignored files in the app folder are refused before anything connects (except
`apex-team-export.json` and `deployments/default.json`, which `export` writes), also inside a Git submodule, and so is a
folder Git cannot check.
Staging and `--manual` print a warning instead. `--app-source-dir` is for the copy `release run` makes from a commit, so
a folder outside `apps/` is not checked. `--manual` takes neither flag, and `publish --force` is unchanged.
`publish` keeps no run report, so the printed `Confirmed by ...` line is its only record; a
rollout that runs an app deployment records the confirmation in its own report.

| Message | Meaning |
| --- | --- |
| `production also needs --confirm-target <db_unique_name>` | `-y` on production without the name. Nothing ran. |
| `--confirm-target '<name>' does not match the observed db_unique_name '<observed>'; nothing imported` | The name differs from the database. Nothing was imported. |
| `piped or redirected answers are not accepted` | The question got its answer from a pipe or file. Run the command in a terminal, or pass `--yes`. |
| `--confirm-target applies only to --env staging or prod` | Used on DEV. |
| `file(s) of apps/... are not committed` | On production: nothing ran; commit or stash the files it names, then deploy again. On staging it is a warning. |
| `Git cannot tell whether apps/... is committed` | The project is not a Git checkout, or Git cannot read it. On production nothing ran: run the `git status` command it prints and solve that first. On staging it is a note. |
| `--yes and --confirm-target do not apply to --manual` | `deploy --manual` connects to nothing and asks nothing. |

## Other refusals

**Before connecting.** Nothing is changed.

| Message | Meaning and action |
| --- | --- |
| `publish targets DEV only` | Use `scripts/team.sh deploy <id> --env staging\|prod`. |
| `resembles production but DB_ENVIRONMENT` | The connection name looks like production. Check `.env`, and ask before continuing. |
| `deployment descriptor not found` | Add `apps/<schema>/<id>/deployments/dev.json`; copy it from `apps/templates/deployments/`. |
| `invalid deployment descriptor: it starts with a UTF-8 byte-order mark` | SQLcl cannot parse a descriptor that starts with a byte-order mark (Windows PowerShell's `-Encoding UTF8` writes one), and imports nothing. Save the file as UTF-8 without a BOM. |
| `is stored under apps/` | The app folder and descriptor name different parsing schemas. Move the folder under `apps/<PARSING_SCHEMA>/` or correct the descriptor. |
| `does not match the application's parsing schema` | The selected `--schema` differs from the descriptor. Drop or correct `--schema`. |
| `is not listed in APEX_PARSING_SCHEMA` | The app's parsing schema has no DEV APEX profile entry. Add the schema, connection, and expected user to the aligned APEX profile lists in `.env`. |
| `is not listed in STAGING_SCHEMA` / `is not listed in PROD_SCHEMA` | The app's parsing schema has no entry for that target. Add its schema, connection, and expected user to the aligned staging or production lists in `.env`. |
| `application source is outside the repository` / `symbolic links or reparse points are not supported` | Keep the app source as real files inside the checkout. |
| `the application path contains characters SQLcl cannot pass` | The repository path contains `'`, `"` or `&`, which SQLcl would cut short or substitute. Move the checkout to a path without them. |
| `automatic supporting-object execution is not authorized by app publication` | The app source sets `includeInAppExport: autoInstall`, which lets Oracle run supporting-object scripts during an import. Publish refuses before it stamps the source and before SQLcl starts, so nothing is imported. Remove `autoInstall` (the check also matches the setting inside comments), and apply any schema change through a reviewed migration. |
| `DEV publish needs application.apx to stamp the publish tag` | The app source is incomplete; export it again. |
| `could not stamp the application version` | Fix the `version:` line in `application.apx` as the message says (for example, a duplicate line or a version over 255 bytes). |
| `application.apx changed while the publish tag was stamped` | You saved `application.apx` while publish was stamping it. Your save is kept; publish again. |
| `could not move application.apx to stamp the publish tag` | The file or its folder cannot be renamed: on Windows an editor or another program usually holds it open; elsewhere check the folder's permissions. Close it or fix the permissions and publish again. |
| `could not install the stamped application.apx` | The stamped copy could not be moved into place; your file was put back and nothing was imported. Publish again. |

**After connecting, before import.** Nothing is changed when this check refuses.

| Message | Meaning and action |
| --- | --- |
| `is parsed by` (also ORA-20017) | The live application uses a different parsing schema than the descriptor. Nothing was imported. Review the live app and correct the descriptor and folder, or arrange the intended schema change with the team before importing. |
| `Live application changed after the Builder drift check` (ORA-20016) | Someone saved or imported the app between the drift check and the import. Nothing was imported. Export, merge, publish. |

**During import.** Publish restores your unstamped `application.apx`; when SQLcl
failed, read its output printed above the message (an interrupt prints none: see
the first row below). If the file changed while publish ran
(you saved it in an editor), publish leaves your edit in place and warns
`changed while publishing; left as is`; check its `version:` line. If the file
could not be swapped back (for example an editor holds it open), publish warns
`could not remove the publish tag`; remove the tag from its `version:` line by
hand. Publish swaps `application.apx` by moving it into `scratch/apex-publish.*`
(PowerShell: `scratch/apex-publish-*`) first; if a publish is killed at that
moment the file is missing from the app folder, and its previous bytes are in
that scratch folder as `application.apx.before-stamp` or
`application.apx.displaced`. Publish deletes the folder when it ends. If a
program still holds a file in it open (on Windows an editor, a virus scanner or
an Explorer window), publish warns `could not remove the temporary directory
scratch/apex-publish...`: close whatever holds it and delete that folder; nothing
else is needed.

Ctrl-C is handled by both wrappers, and `kill` (SIGTERM) by Bash. Bash also
reports a signal that ends only SQLcl, or the subshell running it, as an
interrupt (status 130, 143, ...), since SQLcl may have finished the import. A publish
stopped any other way (`kill -9`, closing the window, SIGTERM sent to PowerShell)
cannot clean up: `application.apx` keeps the stamped version, its scratch folder
stays behind (delete it), no recovery guidance is printed, and DEV may or may
not run your source. Treat it like an unverified import (see "After import"
below): commit the file as it is, run `scripts/team.sh export <id>`, read the
live version, then reconcile and commit.

| Message | Meaning and action |
| --- | --- |
| `interrupted while the import was running, so its result is unknown` | You (or a signal) stopped publish while SQLcl was importing, before publish read its output. SQLcl may already have finished: DEV may or may not run your source. Your old `application.apx` is put back. Commit your changes, run `scripts/team.sh export <id>`, and read the live version: the tag publish printed as stamped means the import completed. Then reconcile and commit. |
| `SQLcl application import failed` | SQLcl exited with an error. Fix the reported problem and retry. |
| `SQLcl reported a client or database error during the application import` | An `ORA-`, `SP2-`, `PLS-`, or `TNS-` error was printed. Fix it and retry. |
| `SQLcl did not report a successful APEX import` | SQLcl skipped the import, for example because `dev.json` names a workspace that does not exist. Fix the descriptor. Publish requires SQLcl's `Import successful.` line as well as a visible app, because SQLcl can exit 0 without importing. |
| `SQLcl did not verify the imported application` | The import result is unknown. Export and compare before retrying. |

After a successful DEV import, `publish` exports the app again and compares the
APEXlang file names and bytes with the local source, excluding the local deployment
descriptors and export marker. An automation's schedule status may differ, because
publish keeps the status the target had; it prints a `NOTICE` for that.
Publish advances the drift baseline only when that source
matches and the live Builder revision stayed stable during the verification export.
If SQLcl reports an error, the source differs, or the revision is ambiguous, publish
fails and leaves the old baseline in place. SQLcl can exit successfully without
importing, for example when a descriptor names an unknown workspace, so publish also
requires its `Import successful.` line.

**After import.** The import has already changed DEV, but publish could not
prove the result, so it keeps your old baseline and the next publish refuses.
Your stamped `application.apx` is kept, because that is what was imported.
Commit it first (export refuses to write over uncommitted changes), then run
`scripts/team.sh export <id>` to see exactly what is live, reconcile, and
commit. Publish prints these steps when it stops here.

| Message | Meaning |
| --- | --- |
| `SQLcl reported a client or database error, but the application import completed` | SQLcl printed an error and also both lines that prove the import. Publish did not restore the automations; check them in Builder, then follow the steps above. |
| `post-import APEX export failed` | The verification export failed. |
| `APEXlang source file set does not match the post-import re-export` | APEX wrote a different set of files than you committed. The one exception is an empty `supporting-objects/deinstall-script.sql`, which SQLcl's starter application (`apex generate`) ships and APEX leaves out of an export: it is accepted as missing, and any content in it is not. |
| `APEXlang source bytes do not match the post-import re-export` | APEX normalized something you wrote by hand, or (when the message goes on to name another live publish tag) a teammate's import replaced yours. After exporting, commit APEX's form, or merge their change. |
| `NOTICE: automation ... is ... on the target` | Not an error. The automation's schedule status differs from your source, because publish and deploy keep the status the target had before the import. Everything else matched. Change it in Builder, or in the source, if it is not what you want. |
| `is not visible in the post-import state` | The app is missing after import. |
| `changed while its post-import source was being verified` | Someone edited or imported during the verification. |
| `same database second` / `later than the database-time observation` | The revision is ambiguous; export and retry. |

**A new app from `apex generate`.** SQLcl's starter application is not in the form
APEX exports back: every file ends with one extra blank line, and
`supporting-objects/supporting-objects.apx` names an empty `deinstall-script.sql`
that APEX leaves out. The first publish therefore imports the app (the guard prints
`does not exist in the target yet`), then stops with `APEXlang source bytes do not
match the post-import re-export` and records no baseline. That is the "After
import" case above: commit the stamped `application.apx`, run
`scripts/team.sh export <id>`, check with `git diff` that only those normalizations
changed, and commit the canonical source. Publishing after that works as usual.
Generate the app while connected to the target database (`sql -name <connection>`,
then `apex generate`): offline, SQLcl writes its own, newer APEXlang version, which an
older APEX cannot import.

## Example

Two developers, ASHARIF and BOB, both export app 9000. ASHARIF publishes
twice (`r001`, `r002`). BOB then publishes from the older export and is
refused with `was re-imported after the local export`, because the app's
Builder timestamp was cleared by ASHARIF's import. BOB exports, merges, and
publishes (`r003`). When ASHARIF publishes again, the guard reports
`was re-imported since the local export`, showing live `[BOB-2026-09-26r003]`
against their baseline `[ASHARIF-2026-09-26r002]`. ASHARIF exports, merges,
and publishes `r004`.

## Promotion identity and recovery evidence

Direct imports establish the descriptor's parsing schema before comparing the
writer session with the captured database identity. The authenticated session
user must still match the configured expected user; a separate deployment
login and parsing schema are supported.

The `deploy --manual` runbook captures lifecycle state and validates that
snapshot before passing all eight encoded identity values to the import.
Follow the automation restoration, source comparison and lifecycle read-back
steps before treating the deployment as verified. Its temporary evidence is
retained until those checks complete.

A failed full publish keeps the old DEV baseline and the attempted import's
`scratch/apex-publish.*` evidence (PowerShell: `scratch/apex-publish-*`). Inspect
`publish-verification.json` and the lifecycle report: `sourceVerified` records
the source comparison separately from `lifecycleStatus`. Reconcile the live
application before retrying an ambiguous or failed import.
