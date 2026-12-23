@AGENTS.md
@AGENTS.project.md

For optional multi-user DEV acceptance checks, see the [Playwright guide](docs/playwright-testing.md) and [skill](.claude/skills/playwright-browser-testing/SKILL.md).

## Session startup reminder
When a conversation starts without a named release bundle, run `scripts/team.sh release list` first; if open folders exist, ask the developer to choose one by number (`1- ...`, `2- ...`, `N- Create a new release folder`). All `release` commands are non-interactive (`--confirm-target <db_unique_name>` replaces stdin `[y/N]` prompts).

## Release folder choice (the whole session)
Before any change under `releases/` or to any release code, show the numbered folder list with features and wait for the developer's number: best match first, marked "(recommended)", an existing folder is the default. A clear task or an approved plan is not an answer. Ask again only when the work moves to a feature the folder does not list. Update `features` in the same commit when something new is added. A release that drops an object must have `needs`. Never pass `--developer-chose-new` unless the developer chose a new folder.
