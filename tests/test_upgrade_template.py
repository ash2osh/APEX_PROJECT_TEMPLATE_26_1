import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import subprocess
import _test_subprocess_safety  # noqa: F401
import tempfile
import time
import unittest
import sys
from unittest.mock import patch
from pathlib import Path

import _windows_lf  # noqa: F401  (Path.write_text writes LF on Windows too)
from scripts import upgrade_template as upgrade_engine


ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "scripts" / "upgrade_template.py"
MANIFEST = {
    "schemaVersion": 1,
    "upstream": "unused",
    "templateOwned": ["AGENTS.md", "scripts/**", "docs/migration-rules.md", "template-manifest.json"],
    "projectOwned": ["AGENTS.project.md"],
    "templateOnly": ["docs/plan.md"],
}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def init_repo(path: Path) -> None:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "t@example.com")
    git(path, "config", "user.name", "t")


def write(root: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


def commit_all(root: Path, message: str) -> None:
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


class UpgradeTemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.template = base / "template"
        self.project = base / "project"
        init_repo(self.template)
        template_manifest = {**MANIFEST, "upstream": str(self.template)}
        write(
            self.template,
            {
                "template-manifest.json": json.dumps(template_manifest),
                "AGENTS.md": "rules v1\n",
                "docs/migration-rules.md": "migration rules v1\n",
                "AGENTS.project.md": "<!-- placeholder -->\n",
                "scripts/tool.sh": "echo v1\n",
                "scripts/old.sh": "echo old\n",
                "docs/plan.md": "template only\n",
            },
        )
        commit_all(self.template, "v1")
        # A project created from v1 by copying files (no shared history).
        init_repo(self.project)
        write(
            self.project,
            {
                "template-manifest.json": json.dumps(template_manifest),
                "AGENTS.md": "rules v1\n",
                "docs/migration-rules.md": "migration rules v1\n",
                "AGENTS.project.md": "our project rules\n",
                "scripts/tool.sh": "echo v1\n",
                "scripts/old.sh": "echo old\n",
                "apps/DEMO/100/application.apx": "app X ()\n",
                "migrations/2026-09-27_create-customers-r001/001-create-table.sql": "CREATE TABLE CUSTOMERS (ID NUMBER);\n",
                "migrations/2026-09-27_create-customers-r001/checks.json": "{\"schemaVersion\":1}\n",
                "migrations/2026-09-27_create-customers-r001/status.dev.json": "{\"state\":\"verified\"}\n",
            },
        )
        commit_all(self.project, "created from template")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def upgrade(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ENGINE), "--project-root", str(self.project), "--source", str(self.template), *extra],
            text=True,
            capture_output=True,
            check=False,
        )

    def upgrade_without_source(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(ENGINE), "--project-root", str(self.project), *extra],
            text=True,
            capture_output=True,
            check=False,
        )

    def release_v2(self, files: dict[str, str], removed: tuple[str, ...] = ()) -> None:
        write(self.template, files)
        for relative in removed:
            (self.template / relative).unlink()
        commit_all(self.template, "v2")

    def read(self, relative: str) -> str:
        return (self.project / relative).read_text(encoding="utf-8")

    def lock(self) -> dict:
        return json.loads(self.read(".template-lock.json"))

    def adopt(self) -> None:
        # First upgrade of an identical copy: everything UNCHANGED, lock written.
        result = self.upgrade()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        commit_all(self.project, "adopt template lock")

    def adopt_with_tests_and_workflows(self, files: dict[str, str]) -> None:
        """Both repositories hold the files under tests/ and .github/, owned by the template, and the lock records them."""
        manifest = {**MANIFEST, "upstream": str(self.template),
                    "templateOwned": [*MANIFEST["templateOwned"], "tests/**", ".github/**"]}
        for root in (self.template, self.project):
            write(root, {"template-manifest.json": json.dumps(manifest), **files})
            commit_all(root, "add template tests")
        self.adopt()

    def delete_from_project(self, *paths: str) -> None:
        for relative in paths:
            (self.project / relative).unlink()
        commit_all(self.project, "post-clone cleanup")

    def test_cleanup_deletions_do_not_fail_the_upgrade(self) -> None:
        self.adopt_with_tests_and_workflows({"tests/test_a.py": "a = 1\n"})
        self.delete_from_project("tests/test_a.py")
        self.release_v2({"scripts/tool.sh": "echo v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("KEEP-DELETED tests/test_a.py", result.stdout)
        self.assertIn("1 file(s) removed by the post-clone cleanup stay removed.", result.stderr)
        self.assertNotIn(".template-new", result.stderr)
        self.assertNotIn("kept as they are", result.stderr)

    def test_deleted_script_still_needs_review(self) -> None:
        self.adopt()
        self.delete_from_project("scripts/tool.sh")
        self.release_v2({"AGENTS.md": "rules v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("1 file(s) kept as they are (KEEP-DELETED or KEEP-REMOVED); review them.", result.stderr)
        self.assertNotIn("merge each", result.stderr)

    def test_conflict_asks_to_merge_the_new_file(self) -> None:
        self.adopt()
        write(self.project, {"AGENTS.md": "our rules\n"})
        commit_all(self.project, "customize rules")
        self.release_v2({"AGENTS.md": "rules v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("Review 1 conflict(s): merge each .template-new into its file and delete it.", result.stderr)
        self.assertNotIn("kept as they are", result.stderr)

    def test_new_files_under_a_cleaned_folder_are_skipped(self) -> None:
        self.adopt_with_tests_and_workflows(
            {"tests/test_a.py": "a = 1\n", ".github/workflows/template-checks.yml": "name: checks\n"}
        )
        self.delete_from_project("tests/test_a.py", ".github/workflows/template-checks.yml")
        self.release_v2({"tests/test_new.py": "b = 2\n", ".github/workflows/new.yml": "name: new\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for relative in ("tests/test_new.py", ".github/workflows/new.yml"):
            with self.subTest(path=relative):
                self.assertIn(f"SKIP-CLEANED {relative}", result.stdout)
                self.assertFalse((self.project / relative).exists())
                self.assertIn(relative, self.lock()["files"])
        # The next upgrade sees them as files the project removed.
        commit_all(self.project, "upgrade")
        again = self.upgrade()
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertIn("KEEP-DELETED tests/test_new.py", again.stdout)

    def test_partial_cleanup_still_creates_new_tests(self) -> None:
        self.adopt_with_tests_and_workflows({"tests/test_a.py": "a = 1\n", "tests/test_b.py": "b = 1\n"})
        self.delete_from_project("tests/test_a.py")
        self.release_v2({"tests/test_new.py": "c = 2\n"})

        result = self.upgrade()

        self.assertIn("CREATE tests/test_new.py", result.stdout)
        self.assertTrue((self.project / "tests/test_new.py").exists())
        self.assertFalse((self.project / "tests/test_a.py").exists())

    def add_environment_files(self) -> None:
        manifest = {**MANIFEST, "upstream": str(self.template)}
        manifest["templateOwned"] = [*MANIFEST["templateOwned"], ".env.example"]
        common = {
            "template-manifest.json": json.dumps(manifest),
            ".env.example": "DEVELOPER_NAME=EXAMPLE\nTABLES_SQLCL_CONNECTION=demo-dev\n",
        }
        write(self.template, common)
        commit_all(self.template, "add environment example")
        write(self.project, {
            **common,
            ".env": "DEVELOPER_NAME=ALICE\nTABLES_SQLCL_CONNECTION=alice-dev\n",
            ".env.local": "PROJECT_NAME=local settings\n",
            ".env.example.backup": "PROJECT_NAME=example backup\n",
        })
        commit_all(self.project, "configure credential-free environment")

    def test_first_upgrade_env_example_conflict_preserves_tracked_environment(self) -> None:
        self.add_environment_files()
        self.assertIn(".env", git(self.project, "ls-files").splitlines())
        self.assertFalse((self.project / ".template-lock.json").exists())
        self.release_v2({".env.example": "DEVELOPER_NAME=EXAMPLE\nTABLES_SQLCL_CONNECTION=new-demo-dev\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("CONFLICT .env.example", result.stdout)
        self.assertEqual(self.read(".env.example.template-new"),
                         "DEVELOPER_NAME=EXAMPLE\nTABLES_SQLCL_CONNECTION=new-demo-dev\n")
        self.assertEqual(self.read(".env.example"), "DEVELOPER_NAME=EXAMPLE\nTABLES_SQLCL_CONNECTION=demo-dev\n")
        self.assertEqual(self.read(".env"), "DEVELOPER_NAME=ALICE\nTABLES_SQLCL_CONNECTION=alice-dev\n")
        self.assertEqual(self.read(".env.local"), "PROJECT_NAME=local settings\n")
        self.assertEqual(self.read(".env.example.backup"), "PROJECT_NAME=example backup\n")
        self.assertNotIn(".env", self.lock()["files"])
        self.assertNotIn(".env.example.template-new", self.lock()["files"])

    def test_existing_lock_env_example_conflict_preserves_customized_example(self) -> None:
        self.add_environment_files()
        self.adopt()
        write(self.project, {".env.example": "DEVELOPER_NAME=OUR_EXAMPLE\n"})
        commit_all(self.project, "customize environment example")
        self.release_v2({".env.example": "DEVELOPER_NAME=NEW_EXAMPLE\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.read(".env.example"), "DEVELOPER_NAME=OUR_EXAMPLE\n")
        self.assertEqual(self.read(".env.example.template-new"), "DEVELOPER_NAME=NEW_EXAMPLE\n")
        self.assertEqual(self.read(".env"), "DEVELOPER_NAME=ALICE\nTABLES_SQLCL_CONNECTION=alice-dev\n")

    def test_manifest_cannot_manage_environment_or_generated_candidate(self) -> None:
        self.add_environment_files()
        for path in (".env", ".env.local", ".env.example.template-new", ".template-lock.json"):
            with self.subTest(path=path):
                manifest = {**MANIFEST, "upstream": str(self.template)}
                manifest["templateOwned"] = [*MANIFEST["templateOwned"], path]
                write(self.template, {
                    "template-manifest.json": json.dumps(manifest),
                    path: "PROJECT_NAME=untrusted template settings\n",
                })
                commit_all(self.template, "unsafe environment ownership")

                result = self.upgrade()

                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertEqual(git(self.project, "status", "--porcelain"), "")
                self.assertEqual(self.read(".env"), "DEVELOPER_NAME=ALICE\nTABLES_SQLCL_CONNECTION=alice-dev\n")
                self.assertFalse((self.project / ".env.example.template-new").exists())
                self.assertFalse((self.project / ".template-lock.json").exists())

    def test_lock_cannot_manage_environment_or_generated_candidate(self) -> None:
        self.add_environment_files()
        self.adopt()
        original_lock = self.lock()
        for path in (".env", ".env.local", ".env.example.template-new", ".template-lock.json"):
            with self.subTest(path=path):
                lock = {**original_lock, "files": {**original_lock["files"], path: "a" * 64}}
                write(self.project, {".template-lock.json": json.dumps(lock)})
                commit_all(self.project, "unsafe environment lock entry")

                result = self.upgrade()

                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn("protected project data", result.stderr)
                self.assertEqual(git(self.project, "status", "--porcelain"), "")
                self.assertEqual(self.read(".env"), "DEVELOPER_NAME=ALICE\nTABLES_SQLCL_CONNECTION=alice-dev\n")
                self.assertFalse((self.project / ".env.example.template-new").exists())

    def test_ignored_environment_conflict_candidate_blocks_next_upgrade(self) -> None:
        self.add_environment_files()
        write(self.project, {".gitignore": ".env.*\n!/.env.example\n"})
        commit_all(self.project, "ignore local environment variants")
        self.release_v2({".env.example": "DEVELOPER_NAME=NEW_EXAMPLE\n"})
        first = self.upgrade()
        self.assertEqual(first.returncode, 1, first.stdout + first.stderr)
        commit_all(self.project, "record upgrade without resolving ignored candidate")
        self.assertNotIn(".env.example.template-new", git(self.project, "ls-files").splitlines())
        before = self.read(".template-lock.json")

        result = self.upgrade()

        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("resolve and delete", result.stderr)
        self.assertEqual(self.read(".env.example.template-new"), "DEVELOPER_NAME=NEW_EXAMPLE\n")
        self.assertEqual(self.read(".env.example"), "DEVELOPER_NAME=EXAMPLE\nTABLES_SQLCL_CONNECTION=demo-dev\n")
        self.assertEqual(self.read(".template-lock.json"), before)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_environment_candidate_is_not_a_general_write_destination(self) -> None:
        self.add_environment_files()
        write(self.template, {".env.example.template-new": "PROJECT_NAME=not a conflict\n"})

        for kind in ("CREATE", "DELETE", "CONFLICT"):
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(upgrade_engine.UpgradeError, "protected project data"):
                    upgrade_engine.apply_actions(
                        self.project, self.template,
                        [upgrade_engine.Action("CONFLICT", ".env.example"),
                         upgrade_engine.Action(kind, ".env.example.template-new", None)],
                        "unused", "0" * 40, {},
                    )

                self.assertEqual(git(self.project, "status", "--porcelain"), "")
                self.assertFalse((self.project / ".env.example.template-new").exists())
                self.assertFalse((self.project / ".template-lock.json").exists())

    def test_first_upgrade_of_identical_copy_writes_lock_without_changes(self) -> None:
        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UNCHANGED AGENTS.md", result.stdout)
        self.assertEqual(self.lock()["commit"], git(self.template, "rev-parse", "HEAD"))
        self.assertIn("scripts/tool.sh", self.lock()["files"])
        self.assertNotIn("AGENTS.project.md", self.lock()["files"])

    def test_fresh_template_clone_uses_manifest_upstream_without_source_or_lock(self) -> None:
        result = self.upgrade_without_source("--dry-run")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UNCHANGED AGENTS.md", result.stdout)
        self.assertFalse((self.project / ".template-lock.json").exists())

    def test_historical_team_lock_recovers_with_explicit_26_1_source(self) -> None:
        self.adopt()
        team_url = "https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_TEAM.git"
        release_url = "https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_26_1.git"
        lock = self.lock()
        lock["upstream"] = team_url
        write(self.project, {".template-lock.json": json.dumps(lock)})
        commit_all(self.project, "historical TEAM source")
        self.release_v2({"scripts/tool.sh": "echo repaired-26.1\n"})

        historical = self.template.parent / "historical-team"
        init_repo(historical)
        write(historical, {"template-manifest.json": json.dumps({**MANIFEST, "schemaVersion": 2, "upstream": team_url})})
        commit_all(historical, "incompatible TEAM release")
        before = {name: (self.project / name).read_bytes() for name in git(self.project, "ls-files").splitlines()}
        # Exercise the real CLI/clone/apply path, routing public URLs to local
        # fixture repositories. Any unrewritten network protocol is forbidden.
        with patch.dict(os.environ, {
            "GIT_CONFIG_COUNT": "2", "GIT_ALLOW_PROTOCOL": "file",
            "GIT_CONFIG_KEY_0": f"url.{self.template.as_uri()}.insteadOf", "GIT_CONFIG_VALUE_0": release_url,
            "GIT_CONFIG_KEY_1": f"url.{historical.as_uri()}.insteadOf", "GIT_CONFIG_VALUE_1": team_url,
        }):
            refused = self.upgrade_without_source("--dry-run")
            self.assertEqual(refused.returncode, 2, refused.stdout + refused.stderr)
            self.assertIn("unsupported template manifest schemaVersion", refused.stderr)

            dry_run = self.upgrade_without_source("--source", release_url, "--dry-run")
            self.assertEqual(dry_run.returncode, 0, dry_run.stdout + dry_run.stderr)
            self.assertEqual({name: (self.project / name).read_bytes() for name in before}, before)
            self.assertEqual(git(self.project, "status", "--porcelain"), "")
            self.assertEqual(self.lock()["upstream"], team_url)

            result = self.upgrade_without_source("--source", release_url)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read("scripts/tool.sh"), "echo repaired-26.1\n")
        self.assertEqual(self.lock()["upstream"], release_url)
        self.assertEqual(self.lock()["commit"], git(self.template, "rev-parse", "HEAD"))
        self.assertEqual(self.read("AGENTS.project.md"), "our project rules\n")
        self.assertEqual(self.read("apps/DEMO/100/application.apx"), "app X ()\n")

    def test_recorded_custom_fork_wins_over_manifest_without_override(self) -> None:
        self.adopt()
        fork = self.template.parent / "chosen-fork"
        shutil.copytree(self.template, fork)
        write(fork, {"scripts/tool.sh": "echo chosen-fork\n"})
        commit_all(fork, "fork-specific change")
        lock = self.lock()
        lock["upstream"] = str(fork)
        write(self.project, {".template-lock.json": json.dumps(lock)})
        commit_all(self.project, "record custom fork")
        self.release_v2({"scripts/tool.sh": "echo official-release\n"})

        result = self.upgrade_without_source()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read("scripts/tool.sh"), "echo chosen-fork\n")
        self.assertEqual(self.lock()["upstream"], str(fork.resolve()))
        self.assertEqual(self.lock()["commit"], git(fork, "rev-parse", "HEAD"))

    def test_explicit_source_recovery_preserves_local_conflicts(self) -> None:
        self.adopt()
        lock = self.lock()
        lock["upstream"] = "https://github.com/ash2osh/APEX_PROJECT_TEMPLATE_TEAM.git"
        write(self.project, {".template-lock.json": json.dumps(lock), "scripts/tool.sh": "echo project-specific\n"})
        commit_all(self.project, "historical lock and local customization")
        self.release_v2({"scripts/tool.sh": "echo release-fix\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(self.read("scripts/tool.sh"), "echo project-specific\n")
        self.assertEqual(self.read("scripts/tool.sh.template-new"), "echo release-fix\n")
        self.assertEqual(self.lock()["upstream"], str(self.template.resolve()))

    def test_unmodified_template_files_are_updated_and_new_files_created(self) -> None:
        self.adopt()
        self.release_v2({"scripts/tool.sh": "echo v2\n", "scripts/new.sh": "echo new\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UPDATE scripts/tool.sh", result.stdout)
        self.assertIn("CREATE scripts/new.sh", result.stdout)
        self.assertEqual(self.read("scripts/tool.sh"), "echo v2\n")
        self.assertEqual(self.read("scripts/new.sh"), "echo new\n")

    def test_browser_mcp_release_updates_and_adds_owned_files_without_configuring_clients(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            template = root / "template"
            project = root / "project"
            init_repo(template)
            manifest = {
                "schemaVersion": 1,
                "upstream": str(template),
                "templateOwned": [
                    ".gitignore",
                    "README.md",
                    "AGENTS.md",
                    "scripts/**",
                    "docs/browser-mcp.md",
                    ".agents/skills/**",
                    "tests/**",
                    "template-manifest.json",
                ],
                "projectOwned": [
                    "AGENTS.project.md",
                    ".agents/rules/project.md",
                    ".agents/styles/personal.md",
                ],
                "templateOnly": ["docs/superpowers/**"],
            }
            version_one = {
                "template-manifest.json": json.dumps(manifest) + "\n",
                ".gitignore": "# template v1\n",
                "README.md": "browser setup is not documented\n",
                "AGENTS.md": "template rules v1\n",
                "scripts/team.sh": "# wrapper v1\n",
                "AGENTS.project.md": "template project placeholder\n",
                ".agents/rules/project.md": "template project rule placeholder\n",
                ".agents/styles/personal.md": "template personal style placeholder\n",
            }
            write(template, version_one)
            commit_all(template, "template v1")

            init_repo(project)
            write(project, version_one)
            write(
                project,
                {
                    "AGENTS.project.md": "project agent rules\n",
                    ".agents/rules/project.md": "project rule\n",
                    ".agents/styles/personal.md": "personal style\n",
                },
            )
            commit_all(project, "downstream from template v1")
            first = subprocess.run(
                [sys.executable, str(ENGINE), "--project-root", str(project), "--source", str(template)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            commit_all(project, "adopt v1 lock")

            manifest_v2 = {
                **manifest,
                "templateOwned": [*manifest["templateOwned"], ".claude/skills/**", "docs/CHROME_DEVTOOLS_MCP.md"],
            }
            version_two = {
                "template-manifest.json": json.dumps(manifest_v2) + "\n",
                ".gitignore": "# template v2\n/.mcp.json\n/.browser-mcp-selection.json\n/.codex/config.toml\n",
                "README.md": "Choose Chrome, Firefox, both, or none for this checkout.\n",
                "AGENTS.md": "template rules v2: inspect the browser MCP guide\n",
                ".agents/skills/chrome-devtools-mcp/SKILL.md": "# Updated Chrome MCP skill\n",
                ".agents/skills/initialize-project/SKILL.md": "# Updated APEX initialization guidance\n",
                ".agents/skills/firefox-devtools-mcp/SKILL.md": "# Firefox MCP skill\n",
                ".claude/skills/firefox-devtools-mcp/SKILL.md": "# Firefox MCP skill for Claude\n",
                ".claude/skills/initialize-project/SKILL.md": "# Updated Claude APEX initialization guidance\n",
                "docs/CHROME_DEVTOOLS_MCP.md": "# Updated Chrome setup guide\n",
                "scripts/team.sh": "# wrapper v2\nmcp setup --choice chrome|firefox|both|none\n",
                "scripts/team.ps1": "# PowerShell wrapper v2\n",
                "scripts/browser_mcp.py": "# browser setup code\nprint('No browser or MCP process was started.')\n",
                "docs/browser-mcp.md": "# Browser MCP selection\n",
                "tests/test_browser_mcp.py": "# browser MCP regressions\n",
                "tests/test_chrome_devtools_docs.py": "# Chrome and Firefox documentation regressions\n",
                "tests/test_template_manifest.py": "# Template ownership regressions\n",
                "tests/test_upgrade_template.py": "# Upgrade regression coverage\n",
            }
            write(template, version_two)
            commit_all(template, "template v2 browser MCP choice")
            second = subprocess.run(
                [sys.executable, str(ENGINE), "--project-root", str(project), "--source", str(template)],
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertIn("UPDATE template-manifest.json", second.stdout)
            self.assertIn("UPDATE .gitignore", second.stdout)
            self.assertIn("UPDATE scripts/team.sh", second.stdout)
            for relative, contents in version_two.items():
                with self.subTest(path=relative):
                    self.assertEqual((project / relative).read_text(encoding="utf-8"), contents)
            for relative, contents in (
                ("AGENTS.project.md", "project agent rules\n"),
                (".agents/rules/project.md", "project rule\n"),
                (".agents/styles/personal.md", "personal style\n"),
            ):
                self.assertEqual((project / relative).read_text(encoding="utf-8"), contents)
            for relative in (".mcp.json", ".codex/config.toml", ".browser-mcp-selection.json"):
                self.assertFalse((project / relative).exists(), f"upgrade unexpectedly configured {relative}")

    def test_edit_saved_after_planning_is_not_overwritten(self) -> None:
        self.adopt()
        original_lock = self.read(".template-lock.json")
        self.release_v2({"AGENTS.md": "rules v2\n", "scripts/tool.sh": "echo v2\n"})
        manifest = upgrade_engine.load_manifest(self.template)
        template_owned, placeholders = upgrade_engine.classify(self.template, manifest)
        lock = upgrade_engine.read_lock(self.project)
        actions, new_lock = upgrade_engine.plan_upgrade(self.project, self.template, template_owned, placeholders, lock)
        self.assertIn(upgrade_engine.Action("UPDATE", "scripts/tool.sh", upgrade_engine.sha256(self.project / "scripts/tool.sh")), actions)
        (self.project / "scripts/tool.sh").write_text("echo saved after planning\n", encoding="utf-8")

        with self.assertRaisesRegex(upgrade_engine.UpgradeError, "changed after the upgrade was planned"):
            upgrade_engine.apply_actions(
                self.project, self.template, actions, str(self.template),
                git(self.template, "rev-parse", "HEAD"), new_lock,
            )

        self.assertEqual(self.read("scripts/tool.sh"), "echo saved after planning\n")
        self.assertEqual(self.read("AGENTS.md"), "rules v1\n")
        self.assertEqual(self.read(".template-lock.json"), original_lock)

    def test_file_recreated_while_moved_aside_is_kept(self) -> None:
        self.adopt()
        self.release_v2({"scripts/tool.sh": "echo v2\n"})
        manifest = upgrade_engine.load_manifest(self.template)
        template_owned, placeholders = upgrade_engine.classify(self.template, manifest)
        lock, lock_hash = upgrade_engine.read_lock_with_hash(self.project)
        actions, new_lock = upgrade_engine.plan_upgrade(self.project, self.template, template_owned, placeholders, lock)
        real_replace = os.replace
        tool = self.project / "scripts" / "tool.sh"

        def save_after_move_aside(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
            real_replace(source, target)
            if Path(source) == tool:
                tool.write_text("echo saved meanwhile\n", encoding="utf-8")

        with patch("scripts.upgrade_template.os.replace", side_effect=save_after_move_aside):
            with self.assertRaisesRegex(upgrade_engine.UpgradeError, "recreated"):
                upgrade_engine.apply_actions(
                    self.project, self.template, actions, str(self.template),
                    git(self.template, "rev-parse", "HEAD"), new_lock, lock_hash=lock_hash,
                )

        self.assertEqual(self.read("scripts/tool.sh"), "echo saved meanwhile\n")

    def test_lock_changed_after_it_was_read_is_not_overwritten(self) -> None:
        self.adopt()
        self.release_v2({"scripts/tool.sh": "echo v2\n"})
        lock_hash = upgrade_engine.sha256(self.project / ".template-lock.json")
        manifest = upgrade_engine.load_manifest(self.template)
        template_owned, placeholders = upgrade_engine.classify(self.template, manifest)
        actions, new_lock = upgrade_engine.plan_upgrade(
            self.project, self.template, template_owned, placeholders, upgrade_engine.read_lock(self.project),
        )
        changed_lock = self.read(".template-lock.json").replace('"schemaVersion": 1', '"schemaVersion": 1 ')
        (self.project / ".template-lock.json").write_text(changed_lock, encoding="utf-8")

        with self.assertRaisesRegex(upgrade_engine.UpgradeError, "changed after the upgrade was planned"):
            upgrade_engine.apply_actions(
                self.project, self.template, actions, str(self.template),
                git(self.template, "rev-parse", "HEAD"), new_lock, lock_hash=lock_hash,
            )

        self.assertEqual(self.read(".template-lock.json"), changed_lock)
        self.assertEqual(self.read("scripts/tool.sh"), "echo v1\n")

    def test_filesystem_failure_rolls_back_prior_updates_and_lock(self) -> None:
        self.adopt()
        original_lock = self.read(".template-lock.json")
        self.release_v2({"AGENTS.md": "rules v2\n", "scripts/tool.sh": "echo v2\n"})
        actions = [
            upgrade_engine.Action("UPDATE", "AGENTS.md"),
            upgrade_engine.Action("UPDATE", "scripts/tool.sh"),
        ]
        real_install = upgrade_engine._install_no_replace

        def fail_installing_tool(source: Path, target: Path) -> None:
            # scripts/tool.sh has already moved aside when its install fails.
            if target.name == "tool.sh":
                raise OSError("injected filesystem failure")
            real_install(source, target)

        with patch("scripts.upgrade_template._install_no_replace", side_effect=fail_installing_tool):
            with self.assertRaisesRegex(upgrade_engine.UpgradeError, "filesystem update failed and was rolled back"):
                upgrade_engine.apply_actions(
                    self.project,
                    self.template,
                    actions,
                    str(self.template),
                    git(self.template, "rev-parse", "HEAD"),
                    {"AGENTS.md": "a" * 64, "scripts/tool.sh": "b" * 64},
                )

        self.assertEqual(self.read("AGENTS.md"), "rules v1\n")
        self.assertEqual(self.read("scripts/tool.sh"), "echo v1\n")
        self.assertEqual(self.read(".template-lock.json"), original_lock)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_interrupt_rolls_back_prior_updates_and_lock_like_a_failure(self) -> None:
        # Ctrl-C is a KeyboardInterrupt, not an OSError. It used to skip the
        # rollback and the cleanup then deleted the backups, leaving a half
        # applied upgrade whose lock already listed the new hashes.
        self.adopt()
        original_lock = self.read(".template-lock.json")
        self.release_v2({"AGENTS.md": "rules v2\n", "scripts/tool.sh": "echo v2\n"})
        actions = [
            upgrade_engine.Action("UPDATE", "AGENTS.md"),
            upgrade_engine.Action("UPDATE", "scripts/tool.sh"),
        ]
        real_install = upgrade_engine._install_no_replace

        def interrupt_installing_tool(source: Path, target: Path) -> None:
            if target.name == "tool.sh":
                raise KeyboardInterrupt
            real_install(source, target)

        with patch("scripts.upgrade_template._install_no_replace", side_effect=interrupt_installing_tool):
            with self.assertRaises(KeyboardInterrupt):
                upgrade_engine.apply_actions(
                    self.project,
                    self.template,
                    actions,
                    str(self.template),
                    git(self.template, "rev-parse", "HEAD"),
                    {"AGENTS.md": "a" * 64, "scripts/tool.sh": "b" * 64},
                )

        self.assertEqual(self.read("AGENTS.md"), "rules v1\n")
        self.assertEqual(self.read("scripts/tool.sh"), "echo v1\n")
        self.assertEqual(self.read(".template-lock.json"), original_lock)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")
        self.assertEqual(list(self.project.glob(".apex-template-upgrade-*")), [])

    def test_interrupt_right_after_a_file_is_moved_aside_still_restores_it(self) -> None:
        # The signal can land after the original moved to its backup but before
        # the bookkeeping flag is set; rollback must look at the files, not the flag.
        self.adopt()
        original_lock = self.read(".template-lock.json")
        self.release_v2({"AGENTS.md": "rules v2\n"})
        actions = [upgrade_engine.Action("UPDATE", "AGENTS.md")]
        real_replace = upgrade_engine.os.replace
        interrupted = []

        def replace_then_interrupt(source, destination, *args, **keywords):
            real_replace(source, destination, *args, **keywords)
            if Path(destination).name.startswith("backup-") and not interrupted:
                interrupted.append(destination)
                raise KeyboardInterrupt

        with patch("scripts.upgrade_template.os.replace", side_effect=replace_then_interrupt):
            with self.assertRaises(KeyboardInterrupt):
                upgrade_engine.apply_actions(
                    self.project,
                    self.template,
                    actions,
                    str(self.template),
                    git(self.template, "rev-parse", "HEAD"),
                    {"AGENTS.md": "a" * 64},
                )

        self.assertTrue(interrupted, "the injected interrupt never fired")
        self.assertEqual(self.read("AGENTS.md"), "rules v1\n")
        self.assertEqual(self.read(".template-lock.json"), original_lock)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def interrupt_right_after_installing(self, name: str, actions: list) -> None:
        # The signal can land after a file is installed but before the bookkeeping
        # flag says so; rollback must still remove it (new file) or restore the old one.
        real_install = upgrade_engine._install_no_replace
        interrupted = []

        def install_then_interrupt(source: Path, target: Path) -> None:
            real_install(source, target)
            if target.name == name and not interrupted:
                interrupted.append(target)
                raise KeyboardInterrupt

        with patch("scripts.upgrade_template._install_no_replace", side_effect=install_then_interrupt):
            with self.assertRaises(KeyboardInterrupt):
                upgrade_engine.apply_actions(
                    self.project, self.template, actions, str(self.template),
                    git(self.template, "rev-parse", "HEAD"), {action.path: "a" * 64 for action in actions},
                )
        self.assertTrue(interrupted, "the injected interrupt never fired")

    def test_interrupt_right_after_a_new_file_is_installed_removes_it(self) -> None:
        self.adopt()
        original_lock = self.read(".template-lock.json")
        self.release_v2({"AGENTS.md": "rules v2\n", "scripts/new_tool.sh": "echo new\n"})

        self.interrupt_right_after_installing(
            "new_tool.sh",
            [upgrade_engine.Action("UPDATE", "AGENTS.md"), upgrade_engine.Action("CREATE", "scripts/new_tool.sh")],
        )

        self.assertFalse((self.project / "scripts" / "new_tool.sh").exists())
        self.assertEqual(self.read("AGENTS.md"), "rules v1\n")
        self.assertEqual(self.read(".template-lock.json"), original_lock)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")
        self.assertEqual(list(self.project.glob(".apex-template-upgrade-*")), [])

    def test_interrupt_right_after_a_file_is_replaced_restores_the_old_one(self) -> None:
        self.adopt()
        original_lock = self.read(".template-lock.json")
        self.release_v2({"AGENTS.md": "rules v2\n"})

        self.interrupt_right_after_installing("AGENTS.md", [upgrade_engine.Action("UPDATE", "AGENTS.md")])

        self.assertEqual(self.read("AGENTS.md"), "rules v1\n")
        self.assertEqual(self.read(".template-lock.json"), original_lock)
        self.assertEqual(git(self.project, "status", "--porcelain"), "")
        self.assertEqual(list(self.project.glob(".apex-template-upgrade-*")), [])

    def test_interrupt_message_says_the_project_was_restored(self) -> None:
        self.adopt()
        self.release_v2({"AGENTS.md": "rules v2\n"})
        with patch("scripts.upgrade_template.fetch_template", side_effect=KeyboardInterrupt):
            with patch("sys.stderr") as stderr:
                status = upgrade_engine.main(["--project-root", str(self.project), "--source", str(self.template)])
        self.assertEqual(status, 130)
        written = "".join(call.args[0] for call in stderr.write.call_args_list)
        self.assertIn("interrupted", written)

    @unittest.skipUnless(hasattr(signal, "SIGTERM") and os.name == "posix", "needs POSIX signals")
    @unittest.skipIf(os.name == "nt", "os.kill(os.getpid(), SIGTERM) terminates the process on Windows instead of raising the handler")
    def test_sigterm_is_handled_like_ctrl_c(self) -> None:
        previous = signal.getsignal(signal.SIGTERM)
        try:
            upgrade_engine._interrupt_on_sigterm()
            with self.assertRaises(KeyboardInterrupt):
                os.kill(os.getpid(), signal.SIGTERM)
                time.sleep(1)
        finally:
            signal.signal(signal.SIGTERM, previous)

    def test_failed_rollback_retains_backup_and_does_not_claim_success(self) -> None:
        self.adopt()
        self.release_v2({"AGENTS.md": "rules v2\n", "scripts/tool.sh": "echo v2\n"})
        actions = [
            upgrade_engine.Action("UPDATE", "AGENTS.md"),
            upgrade_engine.Action("UPDATE", "scripts/tool.sh"),
        ]
        real_install = upgrade_engine._install_no_replace
        real_replace = os.replace

        def fail_installing_tool(source: Path, target: Path) -> None:
            if target.name == "tool.sh":
                raise OSError("injected install failure")
            real_install(source, target)

        def fail_restoring_tool(source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
            # Moving scripts/tool.sh aside works; restoring it fails.
            if Path(target).name == "tool.sh":
                raise OSError("injected restore failure")
            real_replace(source, target)

        with patch("scripts.upgrade_template._install_no_replace", side_effect=fail_installing_tool), \
                patch("scripts.upgrade_template.os.replace", side_effect=fail_restoring_tool):
            with self.assertRaises(upgrade_engine.UpgradeError) as caught:
                upgrade_engine.apply_actions(
                    self.project,
                    self.template,
                    actions,
                    str(self.template),
                    git(self.template, "rev-parse", "HEAD"),
                    {"AGENTS.md": "a" * 64, "scripts/tool.sh": "b" * 64},
                )

        message = str(caught.exception)
        self.assertIn("rollback incomplete", message)
        self.assertIn("recovery backups retained at", message)
        self.assertNotIn("was rolled back", message)
        recovery = Path(message.split("recovery backups retained at ", 1)[1])
        self.assertTrue(recovery.is_dir())
        self.assertIn(b"echo v1\n", [path.read_bytes() for path in recovery.iterdir() if path.is_file()])
        self.assertEqual(self.read("AGENTS.md"), "rules v1\n")

    def test_rollback_keeps_an_edit_saved_after_install(self) -> None:
        self.adopt()
        self.release_v2({"AGENTS.md": "rules v2\n", "scripts/tool.sh": "echo v2\n"})
        actions = [
            upgrade_engine.Action("UPDATE", "AGENTS.md"),
            upgrade_engine.Action("UPDATE", "scripts/tool.sh"),
        ]
        real_install = upgrade_engine._install_no_replace

        def edit_agents_then_fail(source: Path, target: Path) -> None:
            if target.name == "tool.sh":
                (self.project / "AGENTS.md").write_text("rules edited during upgrade\n", encoding="utf-8")
                raise OSError("injected install failure")
            real_install(source, target)

        with patch("scripts.upgrade_template._install_no_replace", side_effect=edit_agents_then_fail):
            with self.assertRaisesRegex(upgrade_engine.UpgradeError, "changed after the upgrade installed it"):
                upgrade_engine.apply_actions(
                    self.project, self.template, actions, str(self.template),
                    git(self.template, "rev-parse", "HEAD"),
                    {"AGENTS.md": "a" * 64, "scripts/tool.sh": "b" * 64},
                )

        self.assertEqual(self.read("AGENTS.md"), "rules edited during upgrade\n")
        self.assertEqual(self.read("scripts/tool.sh"), "echo v1\n")

    def test_locally_modified_file_changed_upstream_is_a_conflict(self) -> None:
        self.adopt()
        write(self.project, {"AGENTS.md": "rules v1 plus ours\n"})
        commit_all(self.project, "customize")
        self.release_v2({"AGENTS.md": "rules v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("CONFLICT AGENTS.md", result.stdout)
        self.assertEqual(self.read("AGENTS.md"), "rules v1 plus ours\n")
        self.assertEqual(self.read("AGENTS.md.template-new"), "rules v2\n")

    def test_resolved_conflict_is_not_reported_again(self) -> None:
        self.adopt()
        write(self.project, {"AGENTS.md": "rules v1 plus ours\n"})
        commit_all(self.project, "customize")
        self.release_v2({"AGENTS.md": "rules v2\n"})
        self.upgrade()
        write(self.project, {"AGENTS.md": "rules v2 plus ours\n"})
        (self.project / "AGENTS.md.template-new").unlink()
        commit_all(self.project, "merge template v2")

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("KEEP-LOCAL AGENTS.md", result.stdout)
        self.assertEqual(self.read("AGENTS.md"), "rules v2 plus ours\n")

    def test_customized_file_unchanged_upstream_is_kept(self) -> None:
        self.adopt()
        write(self.project, {"scripts/tool.sh": "echo ours\n"})
        commit_all(self.project, "customize")
        self.release_v2({"AGENTS.md": "rules v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("KEEP-LOCAL scripts/tool.sh", result.stdout)
        self.assertEqual(self.read("scripts/tool.sh"), "echo ours\n")

    def test_project_placeholders_are_never_overwritten_but_are_created_when_missing(self) -> None:
        self.release_v2({"AGENTS.project.md": "<!-- placeholder v2 -->\n"})
        result = self.upgrade()
        self.assertIn("KEEP-PLACEHOLDER AGENTS.project.md", result.stdout)
        self.assertEqual(self.read("AGENTS.project.md"), "our project rules\n")

        (self.project / "AGENTS.project.md").unlink()
        commit_all(self.project, "remove placeholder")
        result = self.upgrade()
        self.assertIn("PLACEHOLDER AGENTS.project.md", result.stdout)
        self.assertEqual(self.read("AGENTS.project.md"), "<!-- placeholder v2 -->\n")

    def test_template_owned_file_becoming_placeholder_is_preserved(self) -> None:
        self.adopt()
        path = "scripts/old.sh"
        manifest = {**MANIFEST, "upstream": str(self.template),
                    "templateOwned": [name for name in MANIFEST["templateOwned"] if name != "scripts/**"]
                    + ["scripts/tool.sh"],
                    "projectOwned": [*MANIFEST["projectOwned"], path]}
        self.release_v2({"template-manifest.json": json.dumps(manifest), path: "echo placeholder\n"})
        result = self.upgrade()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(f"KEEP-PLACEHOLDER {path}", result.stdout)
        self.assertNotIn(f"DELETE {path}", result.stdout)
        self.assertEqual(self.read(path), "echo old\n")
        self.assertNotIn(path, json.loads(self.read(".template-lock.json"))["files"])

    def test_apply_refuses_delete_conflicting_with_placeholder(self) -> None:
        path = "scripts/old.sh"
        digest = hashlib.sha256((self.project / path).read_bytes()).hexdigest()
        actions = [upgrade_engine.Action("DELETE", path, digest),
                   upgrade_engine.Action("KEEP-PLACEHOLDER", path, digest)]
        with self.assertRaisesRegex(upgrade_engine.UpgradeError, "placeholder"):
            upgrade_engine.apply_actions(self.project, self.template, actions, str(self.template), "commit", {})
        self.assertEqual(self.read(path), "echo old\n")

    def test_interrupted_post_upgrade_refresh_reports_installed_files(self) -> None:
        self.adopt()
        self.release_v2({"scripts/tool.sh": "echo v2\n"})
        errors = io.StringIO()
        with patch.object(upgrade_engine, "_post_upgrade_sync", side_effect=KeyboardInterrupt):
            with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
                result = upgrade_engine.main(["--project-root", str(self.project), "--source", str(self.template)])
        self.assertEqual(result, 130, errors.getvalue())
        self.assertEqual(self.read("scripts/tool.sh"), "echo v2\n")
        self.assertIn("upgrade was installed", errors.getvalue())
        self.assertIn("refresh was interrupted", errors.getvalue())

    def test_files_removed_upstream_are_deleted_only_when_unmodified(self) -> None:
        self.adopt()
        write(self.project, {"scripts/tool.sh": "echo ours\n"})
        commit_all(self.project, "customize")
        self.release_v2({}, removed=("scripts/old.sh", "scripts/tool.sh"))

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("DELETE scripts/old.sh", result.stdout)
        self.assertIn("KEEP-REMOVED scripts/tool.sh", result.stdout)
        self.assertFalse((self.project / "scripts/old.sh").exists())
        self.assertEqual(self.read("scripts/tool.sh"), "echo ours\n")

    def test_workflow_pack_retirement_preserves_selection_and_local_install_inventory(self) -> None:
        retired = (".agents/skills/brainstorming/SKILL.md", ".claude/skills/brainstorming/SKILL.md")
        manifest = {**MANIFEST, "upstream": str(self.template),
                    "templateOwned": [*MANIFEST["templateOwned"], ".gitignore", ".agents/skills/**", ".claude/skills/**"],
                    "projectOwned": [*MANIFEST["projectOwned"], ".agent-skills.json"]}
        initial = {"template-manifest.json": json.dumps(manifest),
                   ".gitignore": ".agent-skills.lock.json\n.agents/skills/tdd/\n",
                   ".agent-skills.json": '{"schemaVersion":1,"selection":"none","primary":"none"}\n',
                   **{path: "old bundled skill\n" for path in retired}}
        write(self.template, initial)
        commit_all(self.template, "bundled workflow")
        write(self.project, initial)
        commit_all(self.project, "legacy downstream")
        self.adopt()
        selected = '{"schemaVersion":1,"selection":"mattpocock","primary":"mattpocock"}\n'
        write(self.project, {".agent-skills.json": selected, retired[1]: "custom workflow\n"})
        commit_all(self.project, "project selection and custom workflow")
        # Generated, untracked pack files must not become template-managed on upgrade.
        write(self.project, {".agents/skills/tdd/SKILL.md": "local optional pack\n",
                             ".agent-skills.lock.json": "local content inventory\n"})
        self.release_v2({}, removed=retired)

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertFalse((self.project / retired[0]).exists())
        self.assertIn(f"KEEP-REMOVED {retired[1]}", result.stdout)
        self.assertEqual(self.read(retired[1]), "custom workflow\n")
        self.assertEqual(self.read(".agent-skills.json"), selected)
        self.assertEqual(self.read(".agents/skills/tdd/SKILL.md"), "local optional pack\n")
        self.assertEqual(self.read(".agent-skills.lock.json"), "local content inventory\n")
        self.assertNotIn(".agents/skills/tdd/SKILL.md", self.lock()["files"])
        self.assertTrue(all(path not in self.lock()["files"] for path in retired))

    def test_project_data_and_template_only_files_are_untouched(self) -> None:
        self.release_v2({"docs/plan.md": "template only v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read("apps/DEMO/100/application.apx"), "app X ()\n")
        self.assertEqual(self.read("docs/migration-rules.md"), "migration rules v1\n")
        self.assertFalse((self.project / "docs/plan.md").exists())
        self.assertEqual(
            self.read("migrations/2026-09-27_create-customers-r001/001-create-table.sql"),
            "CREATE TABLE CUSTOMERS (ID NUMBER);\n",
        )
        self.assertEqual(
            self.read("migrations/2026-09-27_create-customers-r001/checks.json"),
            "{\"schemaVersion\":1}\n",
        )
        self.assertEqual(
            self.read("migrations/2026-09-27_create-customers-r001/status.dev.json"),
            "{\"state\":\"verified\"}\n",
        )

    def test_upgrade_updates_template_files_and_preserves_feature_release_and_unrelated_project_data(self) -> None:
        self.adopt()
        protected = {
            "features/dispatch/APP_CODE/packages/dispatch.pks.sql": "local package source\n",
            "features/dispatch/APP_CODE/checks.json": "local feature checks\n",
            "releases/current.json": "local release manifest\n",
            "releases/.local-state.json": "local unresolved-attempt state\n",
            "custom-notes.md": "unrelated project change\n",
        }
        write(self.project, protected)
        commit_all(self.project, "add feature release project data")

        manifest_v2 = {
            **MANIFEST,
            "upstream": str(self.template),
            "templateOwned": [*MANIFEST["templateOwned"], "docs/feature-releases.md", "docs/feature-release.example.json"],
        }
        updates = {
            "template-manifest.json": json.dumps(manifest_v2) + "\n",
            "AGENTS.md": "rules v2 with feature releases\n",
            "docs/feature-releases.md": "feature release workflow v1\n",
            "docs/feature-release.example.json": '{"schemaVersion":2}\n',
        }
        self.release_v2(updates)

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read("AGENTS.md"), updates["AGENTS.md"])
        self.assertEqual(self.read("docs/feature-releases.md"), updates["docs/feature-releases.md"])
        for relative, expected in protected.items():
            with self.subTest(path=relative):
                self.assertEqual(self.read(relative), expected)

    def test_migration_guide_is_updated_but_local_migration_files_and_receipts_are_untouched(self) -> None:
        self.adopt()
        self.release_v2({"docs/migration-rules.md": "migration rules v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UPDATE docs/migration-rules.md", result.stdout)
        self.assertEqual(self.read("docs/migration-rules.md"), "migration rules v2\n")
        self.assertEqual(
            self.read("migrations/2026-09-27_create-customers-r001/status.dev.json"),
            "{\"state\":\"verified\"}\n",
        )

    def test_first_upgrade_never_overwrites_a_differing_file(self) -> None:
        write(self.project, {"AGENTS.md": "rules edited before any lock\n"})
        commit_all(self.project, "edit")

        result = self.upgrade()

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("CONFLICT AGENTS.md", result.stdout)
        self.assertEqual(self.read("AGENTS.md"), "rules edited before any lock\n")

    def test_dirty_tree_or_pending_conflict_file_is_refused(self) -> None:
        write(self.project, {"scratch.txt": "uncommitted\n"})
        result = self.upgrade()
        self.assertEqual(result.returncode, 2)
        self.assertIn("uncommitted changes", result.stderr)
        (self.project / "scratch.txt").unlink()

        write(self.project, {"AGENTS.md.template-new": "left over\n"})
        git(self.project, "add", "-A")
        git(self.project, "commit", "-q", "-m", "oops")
        result = self.upgrade()
        self.assertEqual(result.returncode, 2)
        self.assertIn(".template-new", result.stderr)

    def test_a_working_copy_that_only_differs_by_line_endings_is_not_a_dirty_tree(self) -> None:
        # With core.autocrlf=true and eol=lf, `git status` calls a file modified after an editor
        # saved it with CRLF although `git diff` has nothing to show. The guard is about content,
        # so it asks `git diff`.
        git(self.project, "config", "core.autocrlf", "true")
        # Bytes, not text: write_text would turn these LF files into CRLF ones on Windows.
        (self.project / ".gitattributes").write_bytes(b"* text=auto eol=lf\n")
        (self.project / "docs").mkdir(exist_ok=True)
        (self.project / "docs" / "note.md").write_bytes(b"line one\nline two\n")
        commit_all(self.project, "attributes and a note")
        (self.project / "docs" / "note.md").write_bytes(b"line one\r\nline two\r\n")
        if not git(self.project, "status", "--porcelain"):
            self.skipTest("this Git does not report a line-ending-only change as modified")

        result = self.upgrade("--dry-run")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("uncommitted changes", result.stderr)

    def test_a_real_edit_of_a_tracked_file_is_still_a_dirty_tree(self) -> None:
        write(self.project, {"scripts/tool.sh": "echo edited\n"})

        result = self.upgrade("--dry-run")

        self.assertEqual(result.returncode, 2)
        self.assertIn("uncommitted changes", result.stderr)

    def test_a_staged_change_is_still_a_dirty_tree(self) -> None:
        write(self.project, {"scripts/tool.sh": "echo edited\n"})
        git(self.project, "add", "scripts/tool.sh")

        result = self.upgrade("--dry-run")

        self.assertEqual(result.returncode, 2)
        self.assertIn("uncommitted changes", result.stderr)

    def test_dry_run_changes_nothing(self) -> None:
        self.adopt()
        self.release_v2({"scripts/tool.sh": "echo v2\n"})

        result = self.upgrade("--dry-run")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("UPDATE scripts/tool.sh", result.stdout)
        self.assertEqual(self.read("scripts/tool.sh"), "echo v1\n")
        self.assertEqual(git(self.project, "status", "--porcelain"), "")

    def test_generated_lock_persists_branch_and_notice_matches_upgrade_preview(self) -> None:
        git(self.template, "branch", "release-26.1")
        self.release_v2({"AGENTS.md": "main rules\n"})
        installed = self.upgrade("--ref", "release-26.1")
        self.assertEqual(0, installed.returncode, installed.stderr)
        lock = json.loads((self.project / ".template-lock.json").read_text())
        self.assertEqual("release-26.1", lock.get("templateRef"))
        commit_all(self.project, "install release")
        git(self.template, "checkout", "-q", "release-26.1")
        self.release_v2({"AGENTS.md": "release rules\n"})
        expected = git(self.template, "rev-parse", "HEAD")
        notice = subprocess.run(
            [sys.executable, str(ROOT / "scripts/check_template_update.py"), "--repo-root", str(self.project)],
            capture_output=True, text=True, check=False,
        )
        self.assertEqual(0, notice.returncode, notice.stderr)
        self.assertIn(expected[:7], notice.stdout)
        preview = self.upgrade_without_source("--dry-run")
        self.assertEqual(0, preview.returncode, preview.stderr)
        self.assertIn("Template " + expected, preview.stdout)
        self.assertEqual("rules v1\n", (self.project / "AGENTS.md").read_text())
        applied = self.upgrade_without_source()
        self.assertEqual(0, applied.returncode, applied.stderr)
        self.assertEqual("release rules\n", (self.project / "AGENTS.md").read_text())
        self.assertEqual("release-26.1", json.loads((self.project / ".template-lock.json").read_text())["templateRef"])

    def test_generated_lock_records_default_branch_and_legacy_apply_needs_explicit_ref(self) -> None:
        result = self.upgrade()
        self.assertEqual(0, result.returncode, result.stderr)
        path = self.project / ".template-lock.json"
        lock = json.loads(path.read_text())
        self.assertEqual("main", lock.get("templateRef"))
        del lock["templateRef"]
        path.write_text(json.dumps(lock), encoding="utf-8")
        commit_all(self.project, "legacy lock")
        result = self.upgrade()
        self.assertEqual(2, result.returncode)
        self.assertIn("pass --ref", result.stderr)
        result = self.upgrade("--ref", "main")
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("main", json.loads(path.read_text())["templateRef"])

    def test_qualified_non_default_branch_resolves_to_its_commit(self) -> None:
        from scripts.upgrade_template import UpgradeError, fetch_template
        git(self.template, "branch", "qualified-release")
        expected = git(self.template, "rev-parse", "qualified-release")
        try:
            observed = fetch_template(str(self.template), "refs/heads/qualified-release",
                                      Path(self.temporary.name) / "selected-template")
        except UpgradeError as exc:
            self.fail(str(exc))
        self.assertEqual(expected, observed)

    def test_ref_selects_the_template_version(self) -> None:
        v1 = git(self.template, "rev-parse", "HEAD")
        self.release_v2({"scripts/tool.sh": "echo v2\n"})

        result = self.upgrade("--ref", v1)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.read("scripts/tool.sh"), "echo v1\n")
        self.assertEqual(self.lock()["commit"], v1)

    def test_source_that_begins_with_a_dash_is_refused_before_git_runs(self) -> None:
        self.adopt()
        lock = self.lock()
        # git clone reads "-bogus-option" as "-b ogus-option", so a lock or flag
        # that names an option must never reach the clone.
        lock["upstream"] = "-bogus-option"
        write(self.project, {".template-lock.json": json.dumps(lock)})
        commit_all(self.project, "lock names an option as its source")
        before = git(self.project, "status", "--porcelain")

        from_lock = self.upgrade_without_source("--dry-run")
        explicit = self.upgrade_without_source("--source=-bogus-option", "--dry-run")

        for result in (from_lock, explicit):
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn("template source must not begin with '-'", result.stderr)
        self.assertEqual(git(self.project, "status", "--porcelain"), before)

    def test_invalid_manifest_paths_are_refused_without_changes(self) -> None:
        bad_manifest = dict(MANIFEST)
        bad_manifest["templateOwned"] = ["../outside/**"]
        write(self.template, {"template-manifest.json": json.dumps(bad_manifest)})
        commit_all(self.template, "invalid manifest")
        before = git(self.project, "status", "--porcelain")

        result = self.upgrade()

        self.assertEqual(result.returncode, 2)
        self.assertIn("unsafe path pattern", result.stderr)
        self.assertEqual(git(self.project, "status", "--porcelain"), before)
        self.assertFalse((self.project.parent / "outside").exists())

    def test_lock_entries_cannot_escape_the_project_root(self) -> None:
        self.adopt()
        outside = self.project.parent / "outside.txt"
        outside.write_text("keep me\n", encoding="utf-8")
        data = self.lock()
        data["files"]["../outside.txt"] = "a" * 64
        write(self.project, {".template-lock.json": json.dumps(data)})
        commit_all(self.project, "corrupt lock path")

        result = self.upgrade()

        self.assertEqual(result.returncode, 2)
        self.assertIn("unsafe path", result.stderr)
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep me\n")

    @unittest.skipIf(os.name == "nt", "symbolic links need privileges on Windows")
    def test_symlinked_project_parent_is_refused(self) -> None:
        self.adopt()
        outside = self.project.parent / "outside"
        outside.mkdir()
        (outside / "tool.sh").write_text("echo external\n", encoding="utf-8")
        shutil.rmtree(self.project / "scripts")
        (self.project / "scripts").symlink_to(outside, target_is_directory=True)
        commit_all(self.project, "replace managed dir with symlink")
        self.release_v2({"scripts/tool.sh": "echo v2\n"})

        result = self.upgrade()

        self.assertEqual(result.returncode, 2)
        self.assertIn("symbolic link", result.stderr)
        self.assertEqual((outside / "tool.sh").read_text(encoding="utf-8"), "echo external\n")

    def test_lock_cannot_direct_deletes_outside_current_manifest(self) -> None:
        self.adopt()
        outside = self.project / "private.txt"
        outside.write_text("keep me\n", encoding="utf-8")
        data = self.lock()
        data["files"]["private.txt"] = "a" * 64
        write(self.project, {".template-lock.json": json.dumps(data)})
        commit_all(self.project, "corrupt lock ownership")

        result = self.upgrade()

        self.assertEqual(result.returncode, 2)
        self.assertIn("not template-owned", result.stderr)
        self.assertEqual(outside.read_text(encoding="utf-8"), "keep me\n")

    def test_retired_template_owned_paths_in_old_lock_upgrade_cleanly(self) -> None:
        self.adopt()
        self.assertIn("docs/migration-rules.md", self.lock()["files"])
        retired_manifest = {
            **MANIFEST,
            "upstream": str(self.template),
            "templateOwned": ["AGENTS.md", "scripts/**", "template-manifest.json"],
        }
        self.release_v2(
            {"template-manifest.json": json.dumps(retired_manifest)},
            removed=("docs/migration-rules.md",),
        )

        result = self.upgrade()

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("DELETE docs/migration-rules.md", result.stdout)
        self.assertFalse((self.project / "docs/migration-rules.md").exists())
        self.assertNotIn("docs/migration-rules.md", self.lock()["files"])

    def test_missing_local_manifest_recovers_from_locked_commit_and_blocks_unverified_deletes(self) -> None:
        self.adopt()
        retired_manifest = {
            **MANIFEST,
            "upstream": str(self.template),
            "templateOwned": ["AGENTS.md", "scripts/**", "template-manifest.json"],
        }
        self.release_v2(
            {"template-manifest.json": json.dumps(retired_manifest)},
            removed=("docs/migration-rules.md",),
        )
        # Case 1: local template-manifest.json removed, but lock["commit"] resolves in template history.
        (self.project / "template-manifest.json").unlink()
        data = self.lock()
        data["files"].pop("template-manifest.json", None)
        write(self.project, {".template-lock.json": json.dumps(data)})
        commit_all(self.project, "remove local manifest while keeping real commit")

        recovered = self.upgrade("--dry-run")
        self.assertEqual(recovered.returncode, 0, recovered.stdout + recovered.stderr)
        self.assertIn("DELETE docs/migration-rules.md", recovered.stdout)

        # Case 2: unresolvable commit + missing local manifest must refuse DELETE / unverified paths.
        write(self.project, {"PROJECT.md": "downstream notes\n"})
        data["commit"] = "0" * 40
        write(self.project, {".template-lock.json": json.dumps(data)})
        commit_all(self.project, "unresolvable commit in lock")
        refused_retired = self.upgrade("--dry-run")
        self.assertEqual(refused_retired.returncode, 2)
        self.assertIn("cannot be verified without local template-manifest.json", refused_retired.stderr)

        # Case 3: unresolvable commit + missing local manifest also protects PROJECT.md even if listed in lock.
        data["files"] = {"AGENTS.md": data["files"]["AGENTS.md"], "PROJECT.md": "a" * 64}
        write(self.project, {".template-lock.json": json.dumps(data)})
        commit_all(self.project, "poisoned PROJECT.md lock entry")
        refused_project = self.upgrade("--dry-run")
        self.assertEqual(refused_project.returncode, 2)
        self.assertIn("protected project data", refused_project.stderr)

    @unittest.skipIf(os.name == "nt", "symbolic links need privileges on Windows")
    def test_symbolic_link_in_template_is_refused(self) -> None:
        (self.template / "scripts/link.sh").symlink_to("tool.sh")
        commit_all(self.template, "link")

        result = self.upgrade()

        self.assertEqual(result.returncode, 2)
        self.assertIn("symbolic link", result.stderr)
        self.assertFalse((self.project / "scripts/link.sh").exists())


class EnvironmentGitPolicyTests(unittest.TestCase):
    def test_root_configuration_is_trackable_but_nested_and_variant_env_files_are_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary) / "project"
            init_repo(project)
            (project / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
            paths = {
                ".env": False,
                ".env.example": False,
                ".env.local": True,
                ".env.example.template-new": True,
                "nested/.env": True,
                "nested/.env.local": True,
                "nested/.env.example": True,
            }
            for path, ignored in paths.items():
                with self.subTest(path=path):
                    write(project, {path: "PROJECT_NAME=credential-free fixture\n"})
                    result = subprocess.run(
                        ["git", "-C", str(project), "check-ignore", "-q", path], check=False,
                    )
                    self.assertEqual(result.returncode, 0 if ignored else 1)
            add = subprocess.run(
                ["git", "-C", str(project), "add", ".env", ".env.example"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(add.returncode, 0, add.stderr)
            self.assertEqual(git(project, "ls-files").splitlines(), [".env", ".env.example"])


class PostUpgradeSyncTests(unittest.TestCase):
    def test_failed_graphify_sync_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "graphify-out").mkdir()
            write(project, {"scripts/setup_graphify_apx.py": "import sys\nprint('boom', file=sys.stderr)\nsys.exit(3)\n"})
            errors = io.StringIO()

            with contextlib.redirect_stderr(errors):
                upgrade_engine._post_upgrade_sync(project, [])

            self.assertIn(
                "notice: setup_graphify_apx.py failed (exit 3): boom; run python3 scripts/setup_graphify_apx.py",
                errors.getvalue(),
            )


class LineEndingPlanTests(unittest.TestCase):
    """plan_upgrade must not treat a CRLF/LF difference as a customization.

    Git for Windows checks text out as CRLF by default, so one template file has
    different bytes on different machines.
    """

    def plan(self, template_bytes: bytes, project_bytes: bytes | None, lock_files: dict[str, str]):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            template, project = base / "template", base / "project"
            template.mkdir()
            project.mkdir()
            (template / "AGENTS.md").write_bytes(template_bytes)
            if project_bytes is not None:
                (project / "AGENTS.md").write_bytes(project_bytes)
            actions, new_lock = upgrade_engine.plan_upgrade(
                project, template, ["AGENTS.md"], [], {"files": lock_files}
            )
        return {action.path: action.kind for action in actions}, new_lock

    def test_crlf_template_and_lf_project_are_unchanged_not_a_conflict(self) -> None:
        kinds, _ = self.plan(b"rules v1\r\nmore\r\n", b"rules v1\nmore\n", {})

        self.assertEqual(kinds["AGENTS.md"], "UNCHANGED")

    def test_lf_template_and_crlf_project_are_unchanged_not_a_conflict(self) -> None:
        kinds, _ = self.plan(b"rules v1\nmore\n", b"rules v1\r\nmore\r\n", {})

        self.assertEqual(kinds["AGENTS.md"], "UNCHANGED")

    def test_a_real_edit_is_still_a_conflict(self) -> None:
        kinds, _ = self.plan(b"rules v2\r\n", b"our edit\n", {"AGENTS.md": "0" * 64})

        self.assertEqual(kinds["AGENTS.md"], "CONFLICT")

    def test_lock_written_before_normalization_still_recognizes_an_untouched_file(self) -> None:
        # Older locks hold the hash of the exact bytes, here a CRLF checkout.
        raw_lock_hash = hashlib.sha256(b"rules v1\r\n").hexdigest()

        kinds, new_lock = self.plan(b"rules v2\n", b"rules v1\r\n", {"AGENTS.md": raw_lock_hash})

        self.assertEqual(kinds["AGENTS.md"], "UPDATE")
        self.assertEqual(new_lock["AGENTS.md"], hashlib.sha256(b"rules v2\n").hexdigest())

    def test_lock_hash_is_the_same_for_lf_and_crlf_template_bytes(self) -> None:
        _, lf_lock = self.plan(b"a\nb\n", None, {})
        _, crlf_lock = self.plan(b"a\r\nb\r\n", None, {})

        self.assertEqual(lf_lock, crlf_lock)
        self.assertEqual(lf_lock["AGENTS.md"], hashlib.sha256(b"a\nb\n").hexdigest())

    def test_binary_content_is_compared_byte_for_byte(self) -> None:
        kinds, _ = self.plan(b"\x00a\r\nb", b"\x00a\nb", {})

        self.assertEqual(kinds["AGENTS.md"], "CONFLICT")

    def project_and_template(self, base: Path, template_bytes: bytes, project_bytes: bytes) -> tuple[Path, Path]:
        template, project = base / "template", base / "project"
        template.mkdir()
        project.mkdir()
        (template / "AGENTS.md").write_bytes(template_bytes)
        (project / "AGENTS.md").write_bytes(project_bytes)
        return project, template

    def test_an_older_lock_upgrades_an_untouched_crlf_file_and_is_rewritten_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, template = self.project_and_template(Path(temporary), b"rules v2\n", b"rules v1\r\n")
            raw_lock = {"AGENTS.md": hashlib.sha256(b"rules v1\r\n").hexdigest()}
            actions, new_lock = upgrade_engine.plan_upgrade(project, template, ["AGENTS.md"], [], {"files": raw_lock})

            upgrade_engine.apply_actions(project, template, actions, "unused", "0" * 40, new_lock)

            self.assertEqual((project / "AGENTS.md").read_bytes(), b"rules v2\n")
            written = json.loads((project / upgrade_engine.LOCK_NAME).read_text(encoding="utf-8"))
            self.assertEqual(written["files"], {"AGENTS.md": hashlib.sha256(b"rules v2\n").hexdigest()})

    def test_a_line_ending_only_save_after_planning_is_not_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project, template = self.project_and_template(Path(temporary), b"rules v2\n", b"rules v1\r\n")
            raw_lock = {"AGENTS.md": hashlib.sha256(b"rules v1\r\n").hexdigest()}
            actions, new_lock = upgrade_engine.plan_upgrade(project, template, ["AGENTS.md"], [], {"files": raw_lock})
            self.assertEqual({action.path: action.kind for action in actions}, {"AGENTS.md": "UPDATE"})
            # The planning decision ignores line endings, the race guard must not.
            (project / "AGENTS.md").write_bytes(b"rules v1\n")

            with self.assertRaisesRegex(upgrade_engine.UpgradeError, "changed after the upgrade was planned"):
                upgrade_engine.apply_actions(project, template, actions, "unused", "0" * 40, new_lock)

            self.assertEqual((project / "AGENTS.md").read_bytes(), b"rules v1\n")
            self.assertFalse((project / upgrade_engine.LOCK_NAME).exists())

    # ASHARIF 2026-10-24: Test post-upgrade synchronization for Graphify
    def test_post_upgrade_sync_runs_setup_graphify_when_extractor_touched_and_graph_in_use(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scripts = project / "scripts"
            scripts.mkdir(parents=True, exist_ok=True)
            (project / "graphify-out").mkdir()
            setup_script = scripts / "setup_graphify_apx.py"
            setup_script.write_text("#!/usr/bin/env python3\n", encoding="utf-8")

            actions = [upgrade_engine.Action("UPDATE", "scripts/graphify_apexlang_extractor.py")]
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
                upgrade_engine._post_upgrade_sync(project, actions)
                mock_run.assert_called_once_with(
                    [sys.executable, str(setup_script)],
                    cwd=project,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )

    def test_post_upgrade_sync_runs_setup_graphify_when_extractor_is_created_and_graph_in_use(self) -> None:
        # An upgrade that adds the extractor reports CREATE, never ADD.
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scripts = project / "scripts"
            scripts.mkdir(parents=True, exist_ok=True)
            (project / "graphify-out").mkdir()
            setup_script = scripts / "setup_graphify_apx.py"
            setup_script.write_text("#!/usr/bin/env python3\n", encoding="utf-8")

            actions = [upgrade_engine.Action("CREATE", "scripts/graphify_apexlang_extractor.py")]
            with patch("subprocess.run") as mock_run:
                mock_run.return_value = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
                upgrade_engine._post_upgrade_sync(project, actions)
                mock_run.assert_called_once_with(
                    [sys.executable, str(setup_script)],
                    cwd=project,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )

    def test_post_upgrade_sync_skipped_when_extractor_created_but_graphify_never_used(self) -> None:
        # Shipping a new extractor must not install Graphify into a project that lacks it.
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scripts = project / "scripts"
            scripts.mkdir(parents=True, exist_ok=True)
            (scripts / "setup_graphify_apx.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")

            actions = [
                upgrade_engine.Action("CREATE", "scripts/graphify_apexlang_extractor.py"),
                upgrade_engine.Action("UPDATE", "scripts/setup_graphify_apx.py"),
            ]
            with patch("subprocess.run") as mock_run:
                upgrade_engine._post_upgrade_sync(project, actions)
                mock_run.assert_not_called()

    def test_post_upgrade_sync_skipped_without_setup_script_even_with_graph(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            (project / "scripts").mkdir(parents=True, exist_ok=True)
            (project / "graphify-out").mkdir()

            actions = [upgrade_engine.Action("UPDATE", "scripts/graphify_apexlang_extractor.py")]
            with patch("subprocess.run") as mock_run:
                upgrade_engine._post_upgrade_sync(project, actions)
                mock_run.assert_not_called()

    # ASHARIF 2026-10-24: Test post-upgrade synchronization skipped when untargeted
    def test_post_upgrade_sync_skipped_when_extractor_untouched_and_no_graph(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            scripts = project / "scripts"
            scripts.mkdir(parents=True, exist_ok=True)
            (scripts / "setup_graphify_apx.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")

            actions = [upgrade_engine.Action("UPDATE", "AGENTS.md")]
            with patch("subprocess.run") as mock_run:
                upgrade_engine._post_upgrade_sync(project, actions)
                mock_run.assert_not_called()


class ModeOnlyPlanTests(unittest.TestCase):
    """A Git executable-bit change with identical bytes must reach the project.

    scripts/build_release.sh changed 100644 -> 100755 upstream with no content
    change. The digest matched, so the file was UNCHANGED and stayed
    non-executable in downstream copies.
    """

    CONTENT = b"echo v1\n"
    LOCK_HASH = hashlib.sha256(b"echo v1\n").hexdigest()

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        base = Path(self.temporary.name)
        self.template = base / "template"
        self.project = base / "project"
        (self.template / "scripts").mkdir(parents=True)
        (self.project / "scripts").mkdir(parents=True)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def install(self, template_bytes: bytes, template_mode: int, project_bytes: bytes, project_mode: int) -> None:
        template_file = self.template / "scripts" / "tool.sh"
        project_file = self.project / "scripts" / "tool.sh"
        template_file.write_bytes(template_bytes)
        template_file.chmod(template_mode)
        project_file.write_bytes(project_bytes)
        project_file.chmod(project_mode)

    def plan(self, lock_hash: str):
        actions, new_lock = upgrade_engine.plan_upgrade(
            self.project, self.template, ["scripts/tool.sh"], [], {"files": {"scripts/tool.sh": lock_hash}}
        )
        return {action.path: action for action in actions}, new_lock

    @unittest.skipIf(os.name == "nt", "POSIX executable bits")
    def test_mode_only_upstream_change_is_an_update_that_sets_the_bit(self) -> None:
        self.install(self.CONTENT, 0o755, self.CONTENT, 0o644)

        actions, new_lock = self.plan(self.LOCK_HASH)
        self.assertEqual(actions["scripts/tool.sh"].kind, "UPDATE")

        upgrade_engine.apply_actions(
            self.project, self.template, list(actions.values()), "unused", "0" * 40, new_lock
        )
        target = self.project / "scripts" / "tool.sh"
        self.assertEqual(target.read_bytes(), self.CONTENT)
        self.assertTrue(target.stat().st_mode & 0o111, "executable bit was not applied")

    def test_identical_content_and_mode_stays_unchanged(self) -> None:
        self.install(self.CONTENT, 0o644, self.CONTENT, 0o644)

        actions, _ = self.plan(self.LOCK_HASH)

        self.assertEqual(actions["scripts/tool.sh"].kind, "UNCHANGED")

    @unittest.skipIf(os.name == "nt", "POSIX executable bits")
    def test_identical_content_with_an_extra_local_executable_bit_is_left_alone(self) -> None:
        # Only a template-executable, project-non-executable file is acted on: a file system that cannot record the
        # bit reports every file as executable, which must not make every file look changed.
        self.install(self.CONTENT, 0o644, self.CONTENT, 0o755)

        actions, _ = self.plan(self.LOCK_HASH)
        self.assertEqual(actions["scripts/tool.sh"].kind, "UNCHANGED")

    def test_content_and_mode_both_differing_keeps_the_content_decision(self) -> None:
        # The template changed and the project was edited: a conflict, as before.
        self.install(b"echo v2\n", 0o755, b"our edit\n", 0o644)
        actions, _ = self.plan(hashlib.sha256(b"echo v1\n").hexdigest())
        self.assertEqual(actions["scripts/tool.sh"].kind, "CONFLICT")

        # The lock records the project's own bytes: an update, as before.
        actions, _ = self.plan(hashlib.sha256(b"our edit\n").hexdigest())
        self.assertEqual(actions["scripts/tool.sh"].kind, "UPDATE")


SYNTHETIC_CREDENTIAL_URL ="https://synthuser:synthsecret@example.invalid/owner/repo.git"


class SourceCredentialTests(unittest.TestCase):
    """Template sources must not carry credentials into the lock, errors or git arguments."""

    def test_allowed_source_forms_are_accepted(self) -> None:
        for source in (
            "ssh://git@github.com/owner/repo.git",
            "git@github.com:owner/repo.git",
            "https://github.com/owner/repo.git",
            "/home/dev/template",
            "../template",
        ):
            with self.subTest(source=source):
                upgrade_engine._reject_credentials(source)

    def test_credential_forms_are_refused_without_echoing_the_secret(self) -> None:
        for source in (
            SYNTHETIC_CREDENTIAL_URL,
            "https://synthuser@example.invalid/owner/repo.git",
            "http://synthuser@example.invalid/owner/repo.git",
            "https://:synthsecret@example.invalid/owner/repo.git",
            "ssh://synthuser:synthsecret@example.invalid/owner/repo.git",
        ):
            with self.subTest(source=source):
                with self.assertRaises(upgrade_engine.UpgradeError) as caught:
                    upgrade_engine._reject_credentials(source)
                self.assertIn("template source must not contain credentials", str(caught.exception))
                self.assertNotIn("synthsecret", str(caught.exception))

    def test_lock_bytes_refuses_a_credential_upstream(self) -> None:
        with self.assertRaises(upgrade_engine.UpgradeError) as caught:
            upgrade_engine._lock_bytes(SYNTHETIC_CREDENTIAL_URL, "a" * 40, {"AGENTS.md": "b" * 64})
        self.assertIn("remove it from .template-lock.json", str(caught.exception))
        self.assertNotIn("synthsecret", str(caught.exception))
        with self.assertRaises(upgrade_engine.UpgradeError):
            upgrade_engine._lock_bytes("https://synthuser@example.invalid/owner/repo.git", "a" * 40, {})

    def test_lock_read_refuses_a_credential_upstream(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            lock = {"schemaVersion": 1, "upstream": SYNTHETIC_CREDENTIAL_URL, "commit": "a" * 40,
                    "files": {"AGENTS.md": "b" * 64}}
            (root / ".template-lock.json").write_text(json.dumps(lock), encoding="utf-8")
            with self.assertRaises(upgrade_engine.UpgradeError) as caught:
                upgrade_engine.read_lock(root)
            self.assertNotIn("synthsecret", str(caught.exception))

    def test_run_git_error_text_redacts_the_userinfo(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(upgrade_engine.UpgradeError) as caught:
                upgrade_engine.run_git(
                    root, "clone", "--quiet", "--", "https://synthuser:synthsecret@127.0.0.1:9/x.git", str(root / "dest")
                )
            self.assertNotIn("synthsecret", str(caught.exception))
            self.assertNotIn("synthuser", str(caught.exception))
            self.assertIn("***@", str(caught.exception))

    def test_cli_refuses_credential_source_before_any_git_command(self) -> None:
        import contextlib
        import io

        calls: list[tuple] = []

        def forbidden_git(*args: str) -> str:
            calls.append(args)
            raise AssertionError("git must not run for a credential source")

        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(upgrade_engine, "run_git", side_effect=forbidden_git):
                stderr = io.StringIO()
                with contextlib.redirect_stderr(stderr):
                    code = upgrade_engine.main(
                        ["--project-root", temporary, "--source", SYNTHETIC_CREDENTIAL_URL, "--dry-run"]
                    )
        self.assertEqual(code, 2)
        self.assertIn("template source must not contain credentials", stderr.getvalue())
        self.assertNotIn("synthsecret", stderr.getvalue())
        self.assertEqual(calls, [])


class LockReadStateTests(unittest.TestCase):
    """A lock read from disk must record an installed commit and at least one file."""

    def read_payload(self, payload: dict) -> dict:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / ".template-lock.json").write_text(json.dumps(payload), encoding="utf-8")
            return upgrade_engine.read_lock(root)

    def test_empty_files_lock_is_refused_on_read(self) -> None:
        with self.assertRaises(upgrade_engine.UpgradeError) as caught:
            self.read_payload({"schemaVersion": 1, "upstream": "https://example.invalid/t.git",
                               "commit": "a" * 40, "files": {}})
        self.assertIn("must record the installed commit and at least one installed file", str(caught.exception))

    def test_missing_commit_is_refused_on_read(self) -> None:
        with self.assertRaises(upgrade_engine.UpgradeError) as caught:
            self.read_payload({"schemaVersion": 1, "upstream": "https://example.invalid/t.git",
                               "files": {"AGENTS.md": "b" * 64}})
        self.assertIn("must record the installed commit and at least one installed file", str(caught.exception))

    def test_non_hex_commit_is_refused_on_read(self) -> None:
        with self.assertRaises(upgrade_engine.UpgradeError):
            self.read_payload({"schemaVersion": 1, "upstream": "https://example.invalid/t.git",
                               "commit": "main", "files": {"AGENTS.md": "b" * 64}})

    def test_normal_lock_still_reads(self) -> None:
        lock = self.read_payload({"schemaVersion": 1, "upstream": "https://example.invalid/t.git",
                                  "commit": "a" * 40, "files": {"AGENTS.md": "b" * 64}})
        self.assertEqual(lock["commit"], "a" * 40)

    def test_absent_lock_is_still_the_internal_first_install_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            self.assertEqual(upgrade_engine.read_lock(Path(temporary)), {"files": {}})


if __name__ == "__main__":
    unittest.main()
