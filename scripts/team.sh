#!/usr/bin/env bash
# Unified entry point for local APEX team workflows.
set -euo pipefail

# Bash 4.4 or newer: the scripts expand empty arrays under `set -u`, which Bash before 4.4 rejects.
# Keep this block parseable by Bash 3.2 (the macOS default), so the message can be printed by an old shell.
team_require_bash() {
  local major="$1" minor="$2" version="$3"
  if (( major < 4 || (major == 4 && minor < 4) )); then
    printf 'team error: Bash 4.4 or newer is required (found %s); on macOS install one with: brew install bash\n' "${version%%[(]*}" >&2
    exit 2
  fi
}
team_require_bash "${BASH_VERSINFO[0]}" "${BASH_VERSINFO[1]}" "$BASH_VERSION"

usage() {
  cat <<'USAGE'
Usage: scripts/team.sh <command> [arguments]

Commands:
  doctor                                      Validate .env and the DEV SQLcl identities (ORDS too, when configured)
  export <app_id>                             Export one numeric APEX app from DEV
  publish <app_id> [--env dev] [--force]      Drift-check and import to DEV
  release list [--format text|json]           List open draft and deployed release bundles offline
  release new <slug>                          Create a new draft release bundle under releases/<slug>/
    --feature "<text>" --environments <list>  What it holds (repeatable); dev,staging,prod or fewer
    --developer-chose-new                     Required: the developer chose a new folder
  release collect <bundle> --from <env> --schema <SCHEMA> --object <TYPE:NAME> --mode <new|replace|patch> [--target-env <env>] [--file <relpath>]
                                              Export live source into 02-code/ and update release.json
  release check <bundle> --env <dev|staging|prod> [--format text|json] [--allow-existing] [--full] [--resume]
                                              Read-only preflight, patch SHA-256 check, and plan preview (apply/skip/drift)
  release run <bundle> --env <dev|staging|prod> --confirm-target <db_unique_name> [--allow-existing] [--skip-backup] [--allow-unbacked-ords] [--report <path>] [--full] [--no-staging-proof] [--resume]
                                              Zero-prompt 6-step backup, apply, invalid-delta check, verify, app deploy, report & prod lock;
                                              DEV/staging apply only steps changed since state/<env>.json (--resume skips DDL a failed run finished); prod requires a matching staging record
  release status <bundle> [--format text|json] [--live --env <env>]
                                              What each environment holds of a bundle (offline; --live reads drift read-only)
  release adopt <bundle> --env <dev|staging> [--report <path>] [--commit <sha>] [--replace] [--dry-run] [--format text|json]
                                              Record what a bundle that ran before release state already holds (read-only; applies nothing)
  release order [--env <dev|staging|prod>] [--write] [--format text|json]
                                              Bundle order from after/supersedes (offline; --write rewrites releases/ORDER.txt)
  dev-test [--plan|--run|--report RUN_ID|--cleanup RUN_ID] [--env dev] [--schema NAME]
           [--suite FILE] [--scenario ID ...] [--format text|json|markdown]
                                              Plan/run retained DEV fixtures or report/clean one saved run
  query --env <env> --connection <profile> [--file <path> | SQL]
                                              Run one bounded, conservative SELECT read-only
  compare-env --from <env> --to <env> [--section <name>] [...] [--format text|json|markdown]
              [--emit-dba-script <file>]
                                              Compare complete environment catalogs by name, read-only
  compare-schema [--from <env>] (--to <env>|--env <env>)
                (--object <name>|--pattern <glob>) [...] [--format text|json]
                                              Compare selected live schema objects read-only
  backup-db                                   Refresh the table and code mirrors (and ORDS, when configured)
  backup-ords                                 Export ORDS metadata read-only to database/<SCHEMA>/ords/schema.sql
  deploy <app_id> --env <staging|prod> [--manual]
         [--yes|-y] [--confirm-target <db_unique_name>]
                                              Confirm a promotion or print a DBA runbook
  mcp setup [--choice chrome|firefox|both|none] [--yes|-y]
                                              Choose browser MCP servers for this checkout
  mcp status                                  Show the saved browser MCP choice
  upgrade-template [--source <url|path>] [--ref <ref>] [--dry-run]
                                              Update template-owned files from the template
  skills setup none|superpowers|mattpocock|both [--primary superpowers|mattpocock]
                                              Set up optional repository workflow packs
  skills status [--format text|json]          Inspect repository workflow packs offline
  verify-local [--format text|json] [--live]
                                              Check .env, template lock, apps and descriptors offline (no database)
  clean-project [--apply]                     List what a new project inherited from the template but does not need;
                                              with --apply, remove it (staged, not committed)
  template-status [--format text|json] [--upstream --ref <ref>]
                                              Inspect local template drift; fetch upstream only when requested
  targets [--format text|json]                Show the schema, connection and login each operation uses (offline; no database)
  staging-neutralize --capture|--check|--apply|--restore FILE [--confirm-target <db_unique_name>] [--yes|-y]
                                              Report, check, disable or undo a restored staging copy's jobs,
                                              APEX automations and network grants (DBA alias)
Options:
  --schema <NAME>                             Run one configured schema (except upgrade-template, verify-local, template-status, clean-project, targets, release, dev-test, skills, mcp and staging-neutralize)
  --help                                      Show this help
Environment:
  <ENV>_DBA_SQLCL_CONNECTION                   Read-only compare-env connection
USAGE
}

# No command prints only the everyday commands; --help prints all of them.
usage_everyday() {
  cat <<'USAGE'
Usage: scripts/team.sh <command> [arguments]

Everyday commands:
  doctor                                  Check .env and the database connections
  export <app_id>                         Copy a live app from DEV into Git
  publish <app_id> --env dev              Import your edited app files to DEV
  release list                            List open draft and deployed release bundles
  release check <bundle> --env dev        Preflight and preview a release bundle
  release run <bundle> --env dev --confirm-target <db>
                                          Execute a release bundle against DEV
  backup-db                               Refresh the local database mirror
  upgrade-template --dry-run              Preview a template upgrade

Run scripts/team.sh --help for every command and option.
USAGE
}

fail() { printf 'team error: %s\n' "$*" >&2; exit 2; }

if [ -z "${1:-}" ]; then
  usage_everyday
  exit 0
fi
if [ "${1:-}" = "--help" ] || [ "${1:-}" = "-h" ]; then
  usage
  exit 0
fi

command_name="$1"
shift
# --schema NAME is the one selection channel: strip it and export PROJECT_SCHEMA
# so every child script's loader narrows to that schema.
if [ "$command_name" != upgrade-template ] && [ "$command_name" != verify-local ] && [ "$command_name" != template-status ] && [ "$command_name" != clean-project ] && [ "$command_name" != targets ] && [ "$command_name" != release ] && [ "$command_name" != dev-test ] && [ "$command_name" != skills ] && [ "$command_name" != mcp ] && [ "$command_name" != staging-neutralize ]; then
  schema_filtered=()
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --schema)
        # An empty name would select nothing, which means every schema.
        [ "$#" -ge 2 ] && [ -n "$2" ] || fail "--schema requires a schema name"
        export PROJECT_SCHEMA="$2"
        shift 2
        ;;
      --schema=*)
        [ -n "${1#--schema=}" ] || fail "--schema requires a schema name"
        export PROJECT_SCHEMA="${1#--schema=}"
        shift
        ;;
      *)
        schema_filtered+=("$1")
        shift
        ;;
    esac
  done
  set -- ${schema_filtered[@]+"${schema_filtered[@]}"}
  if [ -n "${PROJECT_SCHEMA:-}" ]; then
    schema_pattern='^[A-Z][A-Z0-9_$#]{0,127}$'
    # C locale: in en_US.UTF-8 [A-Z] also matches accented capitals.
    ( LC_ALL=C; [[ "$PROJECT_SCHEMA" =~ $schema_pattern ]] ) || fail "--schema must be an uppercase Oracle identifier"
  fi
fi
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"

# Each helper takes over this process (exec), so a signal sent to team.sh alone
# (timeout, kill, a supervisor) reaches the helper instead of orphaning it.
case "$command_name" in
  doctor)
    [ "$#" -eq 0 ] || fail "doctor does not accept arguments"
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}"
    # shellcheck source=load_env.sh
    source "$REPO_ROOT/scripts/load_env.sh" "$PROJECT_ENV_FILE"
    # shellcheck source=sqlcl_safe.sh
    source "$REPO_ROOT/scripts/sqlcl_safe.sh"
    mkdir -p "$REPO_ROOT/scratch"

    # Ctrl-C or SIGTERM while SQLcl runs must not leave its working directory behind.
    doctor_workdir=""
    trap '[ -z "$doctor_workdir" ] || rm -rf -- "$doctor_workdir"' EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM HUP

    doctor_one() {
      # Never let SQLcl start in the caller's directory: SQLcl executes a
      # login.sql found there before the doctor script. The optional fourth
      # argument names the script (doctor_ords.sql for the ORDS profile).
      local connection="$1" expected_user="$2" schema="$3" doctor_script="${4:-doctor.sql}" workdir stdin output status=0
      workdir="$(mktemp -d "$REPO_ROOT/scratch/sqlcl-doctor.XXXXXX")"
      doctor_workdir="$workdir"
      stdin="$workdir/.sqlcl-stdin"
      : > "$stdin"
      output="$workdir/sqlcl-output.log"
      if ! invoke_sqlcl_safe "$workdir" \
        -S -noupdates -name "$connection" \
        "@$REPO_ROOT/scripts/$doctor_script" \
        "$schema" "$DB_ENVIRONMENT" "$expected_user" \
        < "$stdin" > "$output" 2>&1; then
        cat "$output" >&2
        printf 'team error: SQLcl doctor check failed for schema %s (connection %s)\n' "$schema" "$connection" >&2
        status=1
      else
        cat "$output"
        if [ "$(grep -c '^DATABASE_VERSION_VERIFIED:' "$output" || true)" != 1 ] ||
           ! grep -Eq '^DATABASE_VERSION_VERIFIED:[0-9]+([.][0-9]+)*:[0-9]+([.][0-9]+)*$' "$output"; then
          printf 'team error: database version/compatibility detection is unknown for schema %s\n' "$schema" >&2
          status=1
        fi
        if ! grep -Fxq "APEX_DOCTOR_VERIFIED:$expected_user" "$output"; then
          printf 'team error: SQLcl did not verify the doctor script for schema %s; the result is unknown\n' "$schema" >&2
          status=1
        fi
      fi
      rm -rf -- "$workdir"
      doctor_workdir=""
      return "$status"
    }

    doctor_seen="|"
    doctor_total=0
    doctor_failed=0
    # The ORDS export needs a newer SQLcl than nothing else does: say so once,
    # before any check, instead of per schema. `sql -V` connects to nothing.
    doctor_ords_sqlcl_ok=true
    if [ -n "$ORDS_SCHEMA" ]; then
      doctor_workdir="$(mktemp -d "$REPO_ROOT/scratch/sqlcl-doctor.XXXXXX")"
      sqlcl_require_ords_version "$doctor_workdir" || doctor_ords_sqlcl_ok=false
      rm -rf -- "$doctor_workdir"
      doctor_workdir=""
    fi
    for doctor_profile in apex tables code ords; do
      doctor_script=doctor.sql
      case "$doctor_profile" in
        apex)   doctor_schemas="$APEX_PARSING_SCHEMA"; doctor_connections="$APEX_SQLCL_CONNECTION"; doctor_users="$APEX_EXPECTED_USER" ;;
        tables) doctor_schemas="$TABLES_SCHEMA"; doctor_connections="$TABLES_SQLCL_CONNECTION"; doctor_users="$TABLES_EXPECTED_USER" ;;
        code)   doctor_schemas="$CODE_SCHEMA"; doctor_connections="$CODE_SQLCL_CONNECTION"; doctor_users="$CODE_EXPECTED_USER" ;;
        ords)   doctor_schemas="$ORDS_SCHEMA"; doctor_connections="$ORDS_SQLCL_CONNECTION"; doctor_users="$ORDS_EXPECTED_USER"; doctor_script=doctor_ords.sql ;;
      esac
      [ -n "$doctor_schemas" ] || continue
      IFS=',' read -r -a doctor_schema_list <<< "$doctor_schemas"
      IFS=',' read -r -a doctor_connection_list <<< "$doctor_connections"
      IFS=',' read -r -a doctor_user_list <<< "$doctor_users"
      for ((doctor_index = 0; doctor_index < ${#doctor_schema_list[@]}; doctor_index++)); do
        doctor_key="${doctor_connection_list[$doctor_index]}|${doctor_user_list[$doctor_index]}|${doctor_schema_list[$doctor_index]}"
        # The ORDS check is stricter, so another profile's check never stands in for it.
        [ "$doctor_profile" != ords ] || doctor_key="ords|$doctor_key"
        case "$doctor_seen" in *"|$doctor_key|"*) continue ;; esac
        doctor_seen="$doctor_seen$doctor_key|"
        doctor_total=$((doctor_total + 1))
        PROJECT_ENV_FILE="$PROJECT_ENV_FILE" "$REPO_ROOT/scripts/check_db_target.sh" read "$doctor_profile" \
          "${doctor_schema_list[$doctor_index]}"
        if [ "$PROJECT_MULTI_SCHEMA" = true ]; then
          printf 'Doctor: schema %s via connection %s as %s\n' \
            "${doctor_schema_list[$doctor_index]}" "${doctor_connection_list[$doctor_index]}" "${doctor_user_list[$doctor_index]}"
        fi
        if [ "$doctor_profile" = ords ] && [ "$doctor_ords_sqlcl_ok" != true ]; then
          doctor_failed=$((doctor_failed + 1))
          continue
        fi
        doctor_one "${doctor_connection_list[$doctor_index]}" "${doctor_user_list[$doctor_index]}" \
          "${doctor_schema_list[$doctor_index]}" "$doctor_script" || doctor_failed=$((doctor_failed + 1))
      done
    done
    [ "$doctor_total" -gt 0 ] || fail "no configured profile lists schema ${PROJECT_SCHEMA:-?}"
    [ "$doctor_failed" -eq 0 ] || fail "$doctor_failed of $doctor_total doctor check(s) failed"
    if [ "$doctor_total" -eq 1 ]; then
      printf 'Doctor checks passed for the configured DEV connection.\n'
    else
      printf 'Doctor checks passed for all %s configured DEV schema connections.\n' "$doctor_total"
    fi
    ;;
  export)
    [ "$#" -eq 1 ] || fail "usage: scripts/team.sh export <numeric_app_id>"
    [[ "$1" =~ ^[1-9][0-9]{0,17}$ ]] || fail "expected a positive numeric application id of at most 18 digits"
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}" \
      exec "$REPO_ROOT/scripts/export_apps.sh" "$1"
    ;;
  publish)
    [ "$#" -ge 1 ] || fail "usage: scripts/team.sh publish <numeric_app_id> [--env dev] [--force]"
    publish_arguments=("$@")
    for publish_index in "${!publish_arguments[@]}"; do
      if [ "${publish_arguments[$publish_index]}" = "--env" ]; then
        next_index=$((publish_index + 1))
        [ "$next_index" -lt "${#publish_arguments[@]}" ] || fail "--env requires dev; use deploy for staging or production"
        [ "${publish_arguments[$next_index]}" = dev ] || fail "publish targets DEV only; use deploy for staging or production"
      fi
    done
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}" \
      exec "$REPO_ROOT/scripts/publish_app.sh" "$@"
    ;;
  release)
    [ "$#" -ge 1 ] || fail "usage: scripts/team.sh release <list|new|collect|check|run|status|adopt|order> [arguments]"
    release_help=false
    for release_arg in "$@"; do
      if [ "$release_arg" = "--help" ] || [ "$release_arg" = "-h" ]; then
        release_help=true
        break
      fi
    done
    release_subcommand="$1"
    release_bind_env=false
    if [ "$release_help" = false ]; then
      case "$release_subcommand" in
        list|new) ;;
        collect|check|run|adopt)
          PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}"
          # shellcheck source=load_env.sh
          source "$REPO_ROOT/scripts/load_env.sh" "$PROJECT_ENV_FILE"
          case "$PROJECT_ENV_FILE" in
            /*|[A-Za-z]:[/\\]*) ;;
            *) PROJECT_ENV_FILE="$PWD/$PROJECT_ENV_FILE" ;;
          esac
          export PROJECT_ENV_FILE
          release_bind_env=true
          ;;
        *) ;;
      esac
    fi
    release_root="$REPO_ROOT"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          release_root="$(cygpath -m -- "$REPO_ROOT")"
          if [ "$release_bind_env" = true ]; then
            PROJECT_ENV_FILE="$(cygpath -m -- "$PROJECT_ENV_FILE")"
          fi
        fi
        ;;
    esac
    cd "$REPO_ROOT"
    exec python3 -m scripts.release --repo-root "$release_root" "$@"
    ;;
  targets)
    # Offline and read-only: the report reads the loaded .env names and never connects or starts SQLcl.
    # It lists every configured schema, so --schema is refused and an inherited PROJECT_SCHEMA is cleared.
    for targets_argument in "$@"; do
      case "$targets_argument" in
        --schema|--schema=*) fail "targets does not accept --schema: it reports every configured schema" ;;
      esac
    done
    unset PROJECT_SCHEMA
    # Help is argparse-only and must work without a configured .env, as in compare-env.
    for targets_argument in "$@"; do
      if [ "$targets_argument" = "--help" ] || [ "$targets_argument" = "-h" ]; then
        cd "$REPO_ROOT"
        exec python3 -m scripts.show_targets "$@"
      fi
    done
    targets_env_file="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}"
    # Resolve a relative PROJECT_ENV_FILE as load_env.sh does: the caller's directory first, then the repository root.
    case "$targets_env_file" in
      /*|[A-Za-z]:[/\\]*) ;;
      *) [ -f "$targets_env_file" ] || targets_env_file="$REPO_ROOT/$targets_env_file" ;;
    esac
    cd "$REPO_ROOT"
    if [ -f "$targets_env_file" ]; then
      # shellcheck source=load_env.sh
      source "$REPO_ROOT/scripts/load_env.sh" "$targets_env_file"
      # Extra or unknown arguments are refused by the module's parser (exit 2), as template-status refuses them.
      exec python3 -m scripts.show_targets "$@"
    fi
    # No .env is not an error here, as for template-status: every row reports "not configured". The module reads
    # os.environ, so an empty mapping stops a shell variable such as CODE_SCHEMA from appearing as configuration.
    exec python3 -c 'import sys; from scripts.show_targets import main; raise SystemExit(main(sys.argv[1:], environ={}))' "$@"
    ;;
  dev-test)
    cd "$REPO_ROOT"
    exec "$REPO_ROOT/scripts/dev_test.sh" "$@"
    ;;
  query)
    [ "$#" -ge 1 ] || fail "usage: scripts/team.sh query --env dev|staging|prod --connection tables|code|apex|ords [--file <path> | SQL]"
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}"
    cd "$REPO_ROOT"
    exec python3 -m scripts.read_only_query "$@"
    ;;
  compare-schema)
    [ "$#" -ge 1 ] || fail "usage: scripts/team.sh compare-schema [--from <env>] (--to <env>|--env <env>) (--object <name>|--pattern <glob>) [...]"
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}" \
      exec "$REPO_ROOT/scripts/compare_schema.sh" "$@"
    ;;
  compare-env)
    [ "$#" -ge 1 ] || fail "usage: scripts/team.sh compare-env --from <env> --to <env> [--section <name>] [...] [--format text|json|markdown] [--emit-dba-script <file>]"
    for compare_argument in "$@"; do
      if [ "$compare_argument" = "--help" ] || [ "$compare_argument" = "-h" ]; then
        cd "$REPO_ROOT"
        exec python3 -m scripts.compare_schema compare-env "$@"
      fi
    done
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}" \
      exec "$REPO_ROOT/scripts/compare_schema.sh" compare-env "$@"
    ;;
  staging-neutralize)
    [ "$#" -ge 1 ] || fail "usage: scripts/team.sh staging-neutralize --capture|--check|--apply|--restore FILE [--confirm-target <db_unique_name>] [--yes|-y]"
    staging_neutralize_env="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          staging_neutralize_env="$(cygpath -m -- "$staging_neutralize_env")"
        fi
        ;;
    esac
    cd "$REPO_ROOT"
    PROJECT_ENV_FILE="$staging_neutralize_env" exec python3 -m scripts.staging_neutralize "$@"
    ;;
  backup-db)
    [ "$#" -eq 0 ] || fail "backup-db does not accept arguments"
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}" \
      exec "$REPO_ROOT/scripts/backup_db.sh"
    ;;
  backup-ords)
    [ "$#" -eq 0 ] || fail "backup-ords does not accept arguments"
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}" \
      exec "$REPO_ROOT/scripts/backup_db.sh" --ords-only
    ;;
  deploy)
    [ "$#" -ge 1 ] || fail "usage: scripts/team.sh deploy <numeric_app_id> --env <staging|prod> [--manual]"
    PROJECT_ENV_FILE="${PROJECT_ENV_FILE:-$REPO_ROOT/.env}" \
      exec "$REPO_ROOT/scripts/deploy.sh" "$@"
    ;;
  skills)
    skills_script="$REPO_ROOT/scripts/workflow_skills.py"
    skills_root="$REPO_ROOT"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          skills_script="$(cygpath -m "$skills_script")"
          skills_root="$(cygpath -m "$REPO_ROOT")"
        fi
        ;;
    esac
    exec python3 "$skills_script" --repo-root "$skills_root" "$@"
    ;;
  mcp)
    mcp_script="$REPO_ROOT/scripts/browser_mcp.py"
    mcp_root="$REPO_ROOT"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          mcp_script="$(cygpath -m "$mcp_script")"
          mcp_root="$(cygpath -m "$REPO_ROOT")"
        fi
        ;;
    esac
    exec python3 "$mcp_script" --repo-root "$mcp_root" "$@"
    ;;
  verify-local)
    verify_script="$REPO_ROOT/scripts/verify_local.py"
    verify_root="$REPO_ROOT"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          verify_script="$(cygpath -m "$verify_script")"
          verify_root="$(cygpath -m "$REPO_ROOT")"
        fi
        ;;
    esac
    exec python3 "$verify_script" --repo-root "$verify_root" "$@"
    ;;
  clean-project)
    clean_script="$REPO_ROOT/scripts/clean_project.py"
    clean_root="$REPO_ROOT"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          clean_script="$(cygpath -m "$clean_script")"
          clean_root="$(cygpath -m "$REPO_ROOT")"
        fi
        ;;
    esac
    exec python3 "$clean_script" --project-root "$clean_root" "$@"
    ;;
  template-status)
    drift_script="$REPO_ROOT/scripts/template_drift.py"
    drift_root="$REPO_ROOT"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          drift_script="$(cygpath -m "$drift_script")"
          drift_root="$(cygpath -m "$REPO_ROOT")"
        fi
        ;;
    esac
    exec python3 "$drift_script" --repo-root "$drift_root" "$@"
    ;;
  upgrade-template)
    # A native Python cannot open /c/... paths. Git Bash rewrites them for it only when
    # they hold no glob characters such as [1], so convert them here.
    upgrade_script="$REPO_ROOT/scripts/upgrade_template.py"
    upgrade_root="$REPO_ROOT"
    case "$(uname -s 2>/dev/null)" in
      MINGW*|MSYS*|CYGWIN*)
        if command -v cygpath >/dev/null 2>&1; then
          upgrade_script="$(cygpath -m "$upgrade_script")"
          upgrade_root="$(cygpath -m "$REPO_ROOT")"
        fi
        ;;
    esac
    if python3 "$upgrade_script" --project-root "$upgrade_root" "$@"; then
      upgrade_status=0
    else
      upgrade_status=$?
    fi
    dry_run=false
    for upgrade_argument in "$@"; do [ "$upgrade_argument" != --dry-run ] || dry_run=true; done
    if [ "$upgrade_status" -ne 2 ] && [ "$dry_run" = false ] && [ -f "$REPO_ROOT/.env" ]; then
      if ! env_check="$(bash -c 'source "$1" "$2"' bash "$REPO_ROOT/scripts/load_env.sh" "$REPO_ROOT/.env" 2>&1)"; then
        printf 'warning: .env needs attention after the upgrade:\n%s\n' "$env_check" >&2
      fi
    fi
    exit "$upgrade_status"
    ;;
  *)
    fail "unknown command '$command_name'; use --help to list commands"
    ;;
esac
