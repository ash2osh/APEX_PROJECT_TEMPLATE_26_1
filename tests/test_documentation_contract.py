import json
import re
import subprocess
import _test_subprocess_safety  # noqa: F401
import unittest
from fake_sqlcl import BASH
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "template-checks.yml"
# ASHARIF 2026-12-24: the post-clone cleanup removes this workflow from a project; the template itself must keep it.
template_workflow_only = unittest.skipIf(
    (ROOT / ".template-lock.json").exists() and not WORKFLOW.is_file(), "this project removed the template's own workflow",
)
DOCS = (
    ROOT / "AGENTS.md",
    ROOT / "CLAUDE.md",
    ROOT / "README.md",
    ROOT / ".agents" / "workflows" / "team-flow.md",
    ROOT / ".agents" / "rules" / "agent-safety.md",
    ROOT / "app_context" / "README.md",
    ROOT / "docs" / "release-workflow.md",
    ROOT / "docs" / "compare-env.md",
    ROOT / "docs" / "publish-rules.md",
    ROOT / "docs" / "GETTING_STARTED.md",
    ROOT / "docs" / "EXAMPLES.md",
    ROOT / "docs" / "TROUBLESHOOTING.md",
    ROOT / "docs" / "known-limitations.md",
    ROOT / "docs" / "login-acts-as-schema.md",
)
# Each refusal the publish guide explains, and the script that prints it. The
# guide quotes these verbatim, so rewording a message must update the guide.
PUBLISH_REFUSALS = (
    ("scripts/check_builder_drift.py", "Database export baseline is unavailable"),
    ("scripts/check_builder_drift.py", "Could not read live APEX App"),
    ("scripts/check_builder_drift.py", "was created after the local export"),
    ("scripts/check_builder_drift.py", "no longer exists in the target after the local export"),
    ("scripts/check_builder_drift.py", "was re-imported since the local export"),
    ("scripts/check_builder_drift.py", "was re-imported after the local export"),
    ("scripts/check_builder_drift.py", "was modified in Builder on"),
    ("scripts/check_builder_drift.py", "changed version since the local export"),
    ("scripts/check_builder_drift.py", "matches the current database second"),
    ("scripts/check_db_target.sh", "resembles production but DB_ENVIRONMENT"),
    ("scripts/team.sh", "publish targets DEV only"),
    ("scripts/publish_app.sh", "deployment descriptor not found"),
    ("scripts/publish_app.sh", "is stored under apps/"),
    ("scripts/publish_app.sh", "does not match the application's parsing schema"),
    ("scripts/publish_app.sh", "is not listed in APEX_PARSING_SCHEMA"),
    ("scripts/publish_app.sh", "is not listed in STAGING_SCHEMA"),
    ("scripts/publish_app.sh", "is parsed by"),
    ("scripts/validate_app_source.py", "application source is outside the repository"),
    ("scripts/validate_app_source.py", "symbolic links or reparse points are not supported"),
    ("scripts/validate_app_source.py", "the application path contains characters SQLcl cannot pass"),
    ("scripts/publish_app.sql", "is parsed by"),
    ("scripts/publish_app.sql", "Live application changed after the Builder drift check"),
    ("scripts/publish_app.sh", "changed while publishing; left as is"),
    ("scripts/publish_app.sh", "DEV publish needs application.apx to stamp the publish tag"),
    ("scripts/publish_app.sh", "application.apx changed while the publish tag was stamped"),
    ("scripts/publish_app.sh", "could not move application.apx to stamp the publish tag"),
    ("scripts/publish_app.ps1", "could not move application.apx to stamp the publish tag"),
    ("scripts/publish_app.sh", "could not install the stamped application.apx"),
    ("scripts/publish_app.sh", "could not remove the publish tag"),
    ("scripts/stamp_publish_version.py", "could not stamp the application version"),
    ("scripts/publish_app.sh", "SQLcl application import failed"),
    ("scripts/publish_app.sh", "SQLcl reported a client or database error during the application import"),
    ("scripts/publish_app.sh", "SQLcl did not verify the imported application"),
    ("scripts/publish_app.sh", "SQLcl did not report a successful APEX import"),
    ("scripts/publish_app.sh", "post-import APEX export failed"),
    ("scripts/verify_publish_state.py", "APEXlang source file set does not match the post-import re-export"),
    ("scripts/verify_publish_state.py", "APEXlang source bytes do not match the post-import re-export"),
    ("scripts/verify_publish_state.py", "is not visible in the post-import state"),
    ("scripts/verify_publish_state.py", "changed while its post-import source was being verified"),
    ("scripts/verify_publish_state.py", "same database second"),
    ("scripts/verify_publish_state.py", "later than the database-time observation"),
)
RETIRED_TERMS = (
    "prepare-publish",
    "ack-publish",
    "publish-app --prepared",
    "TEAM_CHECKOUT_UUID",
    "TEAM_APP_MUTEX",
    "TEAM_MIGRATION_MEMBER",
    "METADATA_SCHEMA",
    "team.py",
    "export-app",
)


class DocumentationContractTests(unittest.TestCase):
    def test_compare_env_guide_documents_the_read_only_catalog_contract(self) -> None:
        guide = (ROOT / "docs" / "compare-env.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/compare-env.md", readme)
        for phrase in (
            "does not write to either database",
            "SQLcl 26.3.0.0",
            "Use `--section` more than once",
            "not compared",
            "not a source export",
        ):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, guide)

    def test_active_team_guidance_uses_the_current_cli(self) -> None:
        contents = {path: path.read_text(encoding="utf-8") for path in DOCS}
        for path, document in contents.items():
            with self.subTest(path=path.relative_to(ROOT)):
                for term in RETIRED_TERMS:
                    self.assertNotIn(term, document)

        readme = contents[ROOT / "README.md"]
        for command in (
            "doctor",
            "export 100",
            "publish 100",
            "release list",
            "release new",
            "release collect",
            "release check",
            "release run",
            "--confirm-target",
            "--env dev",
            "compare-schema",
            "backup-db",
            "deploy 100 --env staging",
            "--manual",
        ):
            with self.subTest(command=command):
                self.assertIn(command, readme)
        # The publish flow moved from the README into its owning doc; the README now links to it.
        publish_rules = contents[ROOT / "docs" / "publish-rules.md"]
        self.assertIn("publish-rules.md", readme)
        self.assertIn("After a successful DEV import", publish_rules)
        self.assertIn("APEXlang file names and bytes", publish_rules)
        self.assertIn("leaves the old baseline in place", publish_rules)
        self.assertIn("APEX does not stamp `last_updated_on` while importing", publish_rules)
        self.assertIn("[ASHARIF-2026-09-26r001]", publish_rules)
        self.assertIn("Commit the stamped", publish_rules)
        self.assertIn("DEVELOPER_NAME", contents[ROOT / "AGENTS.md"])
        self.assertIn("scripts/team.sh upgrade-template", readme)
        self.assertIn("AGENTS.project.md", readme)
        self.assertIn(".template-new", readme)
        self.assertIn("python3 /tmp/apex-template/scripts/upgrade_template.py", readme)
        release_guide = contents[ROOT / "docs" / "release-workflow.md"]
        for required in (
            "01-ddl/", "02-code/", "03-ords/", "04-verify/",
            "baseSha256", "--confirm-target", "PLSQL_CODE_TYPE",
            "scratch/backups/", "scratch/release-reports/", "status",
        ):
            with self.subTest(release_guide=required):
                self.assertIn(required, release_guide)
        limitations = contents[ROOT / "docs" / "known-limitations.md"]
        for limitation in ("whitespace-only lines", "trailing hyphen", "patch levels"):
            with self.subTest(limitation=limitation):
                self.assertIn(limitation, limitations)

    def test_publish_guide_explains_every_refusal_and_is_linked(self) -> None:
        guide = (ROOT / "docs" / "publish-rules.md").read_text(encoding="utf-8")
        for script, message in PUBLISH_REFUSALS:
            with self.subTest(message=message):
                self.assertIn(message, (ROOT / script).read_text(encoding="utf-8"))
                self.assertIn(message, guide)
        for path in (ROOT / "AGENTS.md", ROOT / "README.md", ROOT / ".agents" / "workflows" / "team-flow.md"):
            with self.subTest(pointer=path.name):
                self.assertIn("docs/publish-rules.md", path.read_text(encoding="utf-8"))

    def test_publish_guide_explains_the_first_publish_of_a_generated_starter_app(self) -> None:
        # `apex generate` writes files APEX does not export back byte for byte, so the first
        # publish imports the app and then refuses to record a baseline; the guide says what to do.
        guide = (ROOT / "docs" / "publish-rules.md").read_text(encoding="utf-8")
        for phrase in ("apex generate", "extra blank line", "deinstall", "scripts/team.sh export <id>"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, guide)

    def test_getting_started_gives_the_python_check_that_works_on_windows(self) -> None:
        # A python.org or winget install provides python.exe and py, but no python3.
        guide = (ROOT / "docs" / "GETTING_STARTED.md").read_text(encoding="utf-8")
        self.assertIn("py -3 --version", guide)

    def test_clone_and_upgrade_examples_select_the_26_1_release(self) -> None:
        for path in (ROOT / "docs" / "GETTING_STARTED.md", ROOT / "README.md"):
            with self.subTest(document=path.name):
                # Historical TEAM URLs in recovery explanations are deliberate.
                # Check executable examples rather than banning their provenance.
                examples = re.findall(r"```bash\n(.*?)```", path.read_text(encoding="utf-8"), re.DOTALL)
                commands = [line for block in examples for line in block.splitlines()
                            if ("git clone " in line or "--source " in line) and "APEX_PROJECT_TEMPLATE_" in line]
                self.assertTrue(commands)
                for command in commands:
                    self.assertIn("https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git", command)

    def test_release_folder_choice_applies_during_the_whole_session(self) -> None:
        for relative in ("AGENTS.md", "CLAUDE.md", "docs/release-workflow.md"):
            text = " ".join((ROOT / relative).read_text(encoding="utf-8").split())
            for phrase in (
                "Before any change under `releases/`", "wait for the developer's number", 'marked "(recommended)"',
                "A clear task or an approved plan is not an answer", "a feature the folder does not list",
                "same commit", "drops an object must have `needs`", "--developer-chose-new",
            ):
                with self.subTest(path=relative, phrase=phrase):
                    self.assertIn(phrase.lower(), text.lower())
        guide = (ROOT / "docs" / "release-workflow.md").read_text(encoding="utf-8")
        for name in ("needs", "environments", "features", "acceptsChanges"):
            with self.subTest(field=name):
                self.assertIn(f"  - `{name}`:", guide)

    def test_release_startup_picker_and_zero_prompt_rules_are_documented(self) -> None:
        agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        claude = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        for text in (agents, claude):
            self.assertIn("scripts/team.sh release list", text)
            self.assertIn("--confirm-target", text)
        self.assertIn("Create a new release folder", agents)
        self.assertIn("Create a new release folder", claude)
        self.assertIn("zero interactive", agents.lower())

    def test_troubleshooting_explains_the_team_ps1_refusals_about_bash(self) -> None:
        # The table quotes these messages verbatim, so rewording one must update it.
        troubleshooting = (ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8")
        script = (ROOT / "scripts" / "team.ps1").read_text(encoding="utf-8")
        for message in (
            "TEAM_BASH is set but is not a file",
            "Bash is required for",
            "Git Bash cannot receive an argument with a single quote",
        ):
            with self.subTest(message=message):
                self.assertIn(message, script)
                self.assertIn(message, troubleshooting)

    def test_application_context_describes_only_current_numeric_paths_and_guards(self) -> None:
        context = (ROOT / "app_context" / "README.md").read_text(encoding="utf-8")
        self.assertIn("app_context/<numeric-app-id>/", context)
        self.assertIn("apps/<schema>/<numeric-app-id>/", context)
        self.assertIn("releases/<slug>/", context)
        self.assertIn("docs/release-workflow.md", context)
        self.assertIn("do not enforce", context)
        self.assertNotIn("app_context/<alias>/", context)
        self.assertNotIn("release builder resolves", context)

    def test_release_workflow_guide_documents_all_six_steps_and_guards(self) -> None:
        guide = (ROOT / "docs" / "release-workflow.md").read_text(encoding="utf-8")
        for required in (
            "Step 1", "Step 2", "Step 3", "Step 4", "Step 5", "Step 6",
            "release.json", "01-ddl/", "02-code/", "03-ords/", "04-verify/",
            "baseSha256", "--confirm-target", "PLSQL_CODE_TYPE",
            "forbiddenPatterns", "scratch/release-diffs/", "scratch/backups/",
            "scratch/release-reports/", '"deployed"',
        ):
            with self.subTest(required=required):
                self.assertIn(required, guide)

    @template_workflow_only
    def test_ci_runs_behavioral_unittest_suite(self) -> None:
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("python3 scripts/ci_run_tests.py", workflow)
        self.assertIn("python scripts/ci_run_tests.py", workflow)
        self.assertIn('"discover", "-s", "tests", "-v"', (ROOT / "scripts" / "ci_run_tests.py").read_text(encoding="utf-8"))
        self.assertIn("python3 -m pip install --dry-run", workflow)
        self.assertIn(".[graph]", workflow)

    @template_workflow_only
    def test_ci_shards_windows_and_scopes_each_run(self) -> None:
        # ASHARIF 2026-11-26: three Windows shards, one required `windows-offline` result, docs-only and push runs
        # skip the heavy jobs, and the full matrix runs nightly.
        workflow = WORKFLOW.read_text(encoding="utf-8")
        headers = [(match.start(), match.group(1)) for match in re.finditer(r"(?m)^  ([A-Za-z0-9_-]+):$", workflow)]
        jobs = {}
        for index, (start, name) in enumerate(headers):
            end = headers[index + 1][0] if index + 1 < len(headers) else len(workflow)
            jobs[name] = workflow[start:end]
        self.assertIn("schedule:", workflow)
        self.assertIn("full: ${{ steps.scope.outputs.full }}", jobs["changes"])
        self.assertIn("shard: [1, 2, 3]", jobs["windows-tests"])
        self.assertIn("CI_TEST_SHARD: ${{ matrix.shard }}/3", jobs["windows-tests"])
        self.assertIn("python scripts/ci_run_tests.py", jobs["windows-tests"])
        self.assertIn("needs: [changes, windows-tests]", jobs["windows-offline"])
        self.assertIn("if: always()", jobs["windows-offline"])
        for heavy in ("windows-tests", "offline-latest-python", "windows-powershell-51"):
            with self.subTest(job=heavy):
                self.assertIn("if: needs.changes.outputs.full == 'true'", jobs[heavy])
        # `offline` and `macos-installer` are required checks and always run.
        self.assertNotIn("needs:", jobs["offline"])
        self.assertNotIn("needs:", jobs["macos-installer"])

    @template_workflow_only
    def test_ci_runs_the_suite_on_the_oldest_and_the_newest_linux_python(self) -> None:
        # `offline` keeps its name (a required check) on the oldest supported Python; the newest 3.x runs beside it.
        workflow = WORKFLOW.read_text(encoding="utf-8")
        headers = [(match.start(), match.group(1)) for match in re.finditer(r"(?m)^  ([A-Za-z0-9_-]+):$", workflow)]
        jobs = {}
        for index, (start, name) in enumerate(headers):
            end = headers[index + 1][0] if index + 1 < len(headers) else len(workflow)
            jobs[name] = workflow[start:end]
        self.assertIn("python-version: '3.10'", jobs["offline"])
        self.assertIn("runs-on: ubuntu-latest", jobs["offline-latest-python"])
        self.assertIn("python-version: '3.x'", jobs["offline-latest-python"])
        self.assertIn("python3 -m compileall -q scripts/ tools/ tests/", jobs["offline-latest-python"])
        self.assertIn("python3 scripts/ci_run_tests.py", jobs["offline-latest-python"])
        self.assertIn("CI_TEST_JOBS: '4'", jobs["offline-latest-python"])
        self.assertNotRegex(jobs["offline"], r"(?m)^    (strategy|matrix):")
        self.assertIn("actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0", jobs["offline-latest-python"])
        self.assertIn("actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1", jobs["offline-latest-python"])

    def test_active_markdown_links_resolve(self) -> None:
        for path in DOCS:
            content = path.read_text(encoding="utf-8")
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", content):
                if "://" in target or target.startswith("#"):
                    continue
                relative_target = target.split("#", 1)[0]
                if not relative_target:
                    continue
                resolved = (path.parent / relative_target).resolve()
                with self.subTest(file=path.relative_to(ROOT), target=target):
                    self.assertTrue(resolved.exists(), f"broken local Markdown link: {target}")


def heading_slugs(markdown: str) -> set[str]:
    """GitHub-style anchors for every heading outside fenced code blocks."""
    slugs = set()
    in_fence = False
    for line in markdown.splitlines():
        if line.startswith("```"):
            in_fence = not in_fence
        match = None if in_fence else re.match(r"#{1,6}\s+(.*?)\s*#*\s*$", line)
        if match:
            text = re.sub(r"[`*_]", "", match.group(1)).lower()
            slugs.add(re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", text)))
    return slugs


def markdown_section(markdown: str, start: str, end: str) -> str:
    """The text from the heading that starts with `start` up to the heading that starts with `end`."""
    begin = markdown.index(start)
    return markdown[begin:markdown.index(end, begin)]


def team_commands() -> list[str]:
    """The command names `scripts/team.sh --help` lists."""
    help_text = subprocess.run(
        [BASH, str(ROOT / "scripts" / "team.sh"), "--help"], capture_output=True, text=True, check=True
    ).stdout
    commands = re.findall(r"^  ([a-z][a-z-]+)(?: |$)", help_text.split("Options:")[0], re.MULTILINE)
    return [name for name in commands if name != "help"]


class AgentContractSizeTests(unittest.TestCase):
    CEILING = 15000  # bytes; AGENTS.md is loaded into every conversation

    def test_agent_contract_stays_short_and_keeps_its_gates(self) -> None:
        raw = (ROOT / "AGENTS.md").read_bytes()
        self.assertLessEqual(len(raw), self.CEILING, "move command detail into the guides")
        text = " ".join(raw.decode("utf-8").split())
        for gate in (
            "explicit user authorization", "--confirm-target", "never guessing or copying",
            "exact name the developer typed", "never compare a whole schema", "--no-staging-proof",
            "Use `--force` only when", "ask where the work belongs",
        ):
            with self.subTest(gate=gate):
                self.assertIn(gate, text)


class TodoScaffoldTests(unittest.TestCase):
    def test_todo_scaffold_names_no_missing_files(self) -> None:
        # TODO.md is copied into every new project, so it must not carry the template's own history.
        todo = (ROOT / "TODO.md").read_text(encoding="utf-8")
        named = re.findall(r"(?<![\w./-])((?:scripts|tests|tools|docs)/[\w./-]+\.(?:py|sh|ps1|sql|md))", todo)
        self.assertEqual([], sorted({path for path in named if not (ROOT / path).is_file()}))


class GuideContractTests(unittest.TestCase):
    """The newcomer guides must stay true to the code and the skill folders."""

    def readme_section(self, heading: str) -> str:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        start = readme.index(f"## {heading}")
        end = readme.find("\n## ", start + 1)
        return readme[start:] if end == -1 else readme[start:end]

    def test_claude_skill_descriptions_match_the_canonical_ones(self) -> None:
        # Claude Code picks a skill by this line, so a pointer file must carry the full description.
        def description(path: Path) -> str:
            return re.search(r"(?m)^description:.*$", path.read_text(encoding="utf-8")).group(0)

        for skill in sorted((ROOT / ".agents" / "skills").iterdir()):
            if not skill.is_dir():
                continue
            with self.subTest(skill=skill.name):
                self.assertEqual(description(ROOT / ".claude" / "skills" / skill.name / "SKILL.md"),
                                 description(skill / "SKILL.md"))

    def test_readme_lists_every_skill_and_only_real_skills(self) -> None:
        skills = {path.name for path in (ROOT / ".agents" / "skills").iterdir() if path.is_dir()}
        mirrored = {path.name for path in (ROOT / ".claude" / "skills").iterdir() if path.is_dir()}
        self.assertEqual(skills, mirrored, ".agents/skills and .claude/skills must list the same skills")
        section = self.readme_section("Skills and agent support")
        named = set(re.findall(r"`([a-z][a-z0-9-]+)`", section))
        self.assertEqual(set(), skills - named, "skills missing from the README skills list")
        ghosts = {
            name for name in named - skills
            if re.search(rf"(^\| `{re.escape(name)}` \|)", section, re.MULTILINE)
        }
        self.assertEqual(set(), ghosts, "README lists skills that do not exist")

    def test_readme_states_the_real_number_of_skills(self) -> None:
        skills = [path for path in (ROOT / ".agents" / "skills").iterdir() if path.is_dir()]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        counts = {int(number) for number in re.findall(r"\b(\d+) skills\b", readme)}
        self.assertEqual({len(skills)}, counts)

    def test_every_skill_folder_has_a_described_skill_file(self) -> None:
        for path in sorted((ROOT / ".agents" / "skills").iterdir()):
            if path.is_dir():
                with self.subTest(skill=path.name):
                    text = (path / "SKILL.md").read_text(encoding="utf-8")
                    self.assertRegex(text, r"(?m)^description:\s*\S")

    def test_readme_command_reference_covers_every_team_command(self) -> None:
        reference = self.readme_section("Command reference")
        commands = team_commands()
        self.assertGreaterEqual(len(commands), 9)
        for command in commands:
            with self.subTest(command=command):
                self.assertIn(f"scripts/team.sh {command}", reference)

    def test_guides_only_use_real_team_commands(self) -> None:
        commands = set(team_commands())
        for name in ("GETTING_STARTED.md", "EXAMPLES.md", "TROUBLESHOOTING.md"):
            text = (ROOT / "docs" / name).read_text(encoding="utf-8")
            for used in re.findall(r"scripts/team\.(?:sh|ps1) ([a-z][a-z-]+)", text):
                with self.subTest(file=name, command=used):
                    self.assertIn(used, commands)

    def test_getting_started_checks_the_schema_and_login_before_the_connection(self) -> None:
        guide = (ROOT / "docs" / "GETTING_STARTED.md").read_text(encoding="utf-8")
        configure = markdown_section(guide, "## 6. Configure `.env`", "## 7. ")
        check = markdown_section(guide, "## 7. ", "## 8. ")
        self.assertIn("scripts/team.sh targets", configure)
        self.assertIn("scripts/team.sh targets", check)
        self.assertIn("REFUSED", check)
        # The offline report comes before the database check that connects.
        self.assertLess(check.index("scripts/team.sh targets"), check.index("scripts/team.sh doctor"))
        cheat_sheet = markdown_section(guide, "## 11. Everyday cheat sheet", "## Next steps")
        self.assertIn("| `scripts/team.sh targets` (offline) |", cheat_sheet)

    def test_verify_local_is_never_asked_for_before_the_first_export(self) -> None:
        # A fresh checkout has no application folder, so verify-local reports every configured app as FAIL.
        # Step 7 may explain that, but no command block there may run it: the newcomer runs it after the export.
        guide = (ROOT / "docs" / "GETTING_STARTED.md").read_text(encoding="utf-8")
        check = markdown_section(guide, "## 7. ", "## 8. ")
        self.assertIn("is expected", check)
        self.assertIn("directory not found under apps/", check)
        self.assertNotIn("fix every", check.lower())
        check_commands = [line for block in re.findall(r"```bash\n(.*?)```", check, re.DOTALL) for line in block.splitlines()]
        self.assertEqual([], [line for line in check_commands if "verify-local" in line])
        first_export = guide.index("scripts/team.sh export 100")
        for block in re.findall(r"```bash\n(.*?)```", guide, re.DOTALL):
            if "scripts/team.sh verify-local" in block:
                with self.subTest(block=block):
                    self.assertGreater(guide.index(block), first_export)
        step8 = markdown_section(guide, "## 8. ", "## 9. ")
        self.assertLess(step8.index("scripts/team.sh export 100"), step8.index("scripts/team.sh verify-local"))
        self.assertIn("Every line should say `PASS`", step8)

    def test_local_links_point_at_real_headings(self) -> None:
        for path in DOCS:
            content = path.read_text(encoding="utf-8")
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", content):
                if "://" in target or "#" not in target:
                    continue
                file_part, fragment = target.split("#", 1)
                linked = path if not file_part else (path.parent / file_part).resolve()
                if linked.suffix != ".md" or not linked.exists():
                    continue
                with self.subTest(file=path.relative_to(ROOT), target=target):
                    self.assertIn(fragment, heading_slugs(linked.read_text(encoding="utf-8")))

    def test_json_examples_in_the_guides_parse(self) -> None:
        for name in ("GETTING_STARTED.md", "EXAMPLES.md"):
            text = (ROOT / "docs" / name).read_text(encoding="utf-8")
            for index, block in enumerate(re.findall(r"```json\n(.*?)```", text, re.DOTALL), start=1):
                with self.subTest(file=name, block=index):
                    json.loads(block)

    def test_deployment_descriptor_example_has_the_keys_publish_reads(self) -> None:
        text = (ROOT / "docs" / "GETTING_STARTED.md").read_text(encoding="utf-8")
        descriptors = [
            json.loads(block) for block in re.findall(r"```json\n(.*?)```", text, re.DOTALL) if '"workspace"' in block
        ]
        self.assertEqual(1, len(descriptors))
        descriptor = descriptors[0]
        self.assertIsInstance(descriptor["workspace"]["name"], str)
        self.assertIsInstance(descriptor["app"]["id"], int)
        self.assertRegex(descriptor["app"]["databaseSession"]["parsingSchema"], r"^[A-Z][A-Z0-9_$#]*$")

    def test_publish_targets_dev_and_deploy_targets_staging_and_prod(self) -> None:
        team_sh = (ROOT / "scripts" / "team.sh").read_text(encoding="utf-8")
        team_ps1 = (ROOT / "scripts" / "team.ps1").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        publish_rules = (ROOT / "docs" / "publish-rules.md").read_text(encoding="utf-8")
        getting_started = (ROOT / "docs" / "GETTING_STARTED.md").read_text(encoding="utf-8")

        for script_text in (team_sh, team_ps1):
            self.assertIn("publish <app_id> [--env dev] [--force]", script_text)
            self.assertIn("Drift-check and import to DEV", script_text)
            self.assertIn("deploy <app_id> --env <staging|prod>", script_text)

        self.assertIn("publish targets DEV only", publish_rules)
        self.assertIn("scripts/team.sh deploy <id> --env <staging|prod>", publish_rules)
        self.assertIn("publish_app.sh`/`publish_app.ps1` script is an internal implementation helper", publish_rules)
        self.assertIn("Imports to shared DEV only", readme)
        self.assertIn("`scripts/team.sh publish` targets DEV only", getting_started)

    def test_env_example_and_release_docs_match_26_1_contracts(self) -> None:
        from scripts.local_config import ALLOWED_KEYS

        example = (ROOT / ".env.example").read_text(encoding="utf-8")
        documented = set(re.findall(r"(?m)^#?\s*([A-Z][A-Z0-9_]+)=", example))
        # APEX_WORKSPACE_USERNAME is accepted by the shared loader for 26.2 parity and unused in 26.1.
        self.assertEqual(sorted(ALLOWED_KEYS - documented - {"APEX_WORKSPACE_USERNAME"}), [])

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for subcommand in ("list", "new", "collect", "check", "run", "status", "adopt", "order"):
            self.assertIn(f"scripts/team.sh release {subcommand}", readme)
        for flag in ("--full", "--resume", "--allow-unbacked-ords", "--no-staging-proof"):
            self.assertIn(flag, readme)
        self.assertIn("<tables\\|code\\|apex\\|ords\\|migration>", readme)
        skills = sorted(p.name for p in (ROOT / ".agents" / "skills").iterdir() if p.is_dir())
        self.assertIn(f"{len(skills)} APEX, database, browser and initialization skills", (ROOT / "docs" / "workflow-skills.md").read_text(encoding="utf-8"))

        acts_as = (ROOT / "docs" / "login-acts-as-schema.md").read_text(encoding="utf-8")
        self.assertIn("| `deploy` |", acts_as)
        publish_row = next(line for line in acts_as.splitlines() if line.startswith("| `publish` |"))
        self.assertNotIn("staging", publish_row)
        self.assertNotIn("production", publish_row)


if __name__ == "__main__":
    unittest.main()
