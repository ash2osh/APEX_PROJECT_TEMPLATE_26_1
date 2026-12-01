"""The startup refresh forces a refused update only, and never keeps a graph that emptied a file."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _test_subprocess_safety  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("graphify_refresh", REPO_ROOT / "scripts" / "graphify_refresh.py")
assert _SPEC and _SPEC.loader
REFRESH = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = REFRESH
_SPEC.loader.exec_module(REFRESH)

# The messages Graphify 0.9.106 prints.
SMALLER = (
    "[graphify] WARNING: new graph has 3 nodes but existing graph.json has 5. Refusing to overwrite — "
    "you may be missing chunk files from a previous session. Pass --force to override.\n"
)
SEMANTIC = (
    "[graphify] WARNING: Refusing to overwrite — saved semantic node(s) are missing from the new graph: x.\n" + SMALLER
)
UNREADABLE = "error: Cannot read graphify-out/graph.json: bad. Refusing to overwrite; delete the file and run a full rebuild.\n"


def node(identifier: str, source: str, origin: str = "ast") -> dict:
    return {"id": identifier, "label": identifier, "source_file": source, "_origin": origin}


class RefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="graphify-refresh.")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        for name in ("database/emp.sql", "database/dept.sql", "app_context/rules.md"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
        self.out = self.root / "graphify-out"
        self.out.mkdir()
        # "database/gone.sql" was deleted since this graph was built.
        self.old = [
            node("emp", "database/emp.sql"), node("dept", "database/dept.sql"), node("gone", "database/gone.sql"),
            node("rule", "app_context/rules.md"), node("extra", "app_context/rules.md", "semantic"),
        ]
        self.graph(self.old)
        (self.out / "manifest.json").write_text('{"old": 1}\n', encoding="utf-8")
        self.calls: list[bool] = []
        self.said: list[str] = []

    def graph(self, nodes: list[dict]) -> None:
        (self.out / "graph.json").write_text(json.dumps({"nodes": nodes}), encoding="utf-8")

    def updates(self, plain: tuple[int, str], forced=None):
        """A stand-in for `graphify update`: `forced` rewrites the outputs and returns (code, output)."""
        def run(root: Path, force: bool) -> tuple[int, str]:
            self.calls.append(force)
            return forced() if force else plain
        return run

    def forced_to(self, nodes: list[dict], code: int = 0):
        def write() -> tuple[int, str]:
            self.graph(nodes)
            (self.out / "manifest.json").write_text('{"new": 1}\n', encoding="utf-8")
            (self.out / ".graphify_build_state.json").write_text("{}", encoding="utf-8")
            return code, "rebuilt\n"
        return write

    def refresh(self, run) -> int:
        return REFRESH.refresh(self.root, run, self.said.append)

    def snapshot(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in self.out.iterdir() if p.is_file() and p.name != REFRESH.LOCK_NAME}

    def assert_restored(self, before: dict[str, bytes]) -> None:
        self.assertEqual(self.snapshot(), before)
        self.assertEqual([p.name for p in self.out.iterdir() if p.is_dir()], [])

    def test_an_accepted_update_is_never_forced(self) -> None:
        self.assertEqual(self.refresh(self.updates((0, "Rebuilt\n"))), 0)
        self.assertEqual(self.calls, [False])
        self.assertEqual(self.said, [])

    def test_a_refused_smaller_graph_is_forced_and_kept_when_every_file_still_has_nodes(self) -> None:
        kept = [n for n in self.old if n["id"] not in ("gone", "extra")]
        self.assertEqual(self.refresh(self.updates((1, SMALLER), self.forced_to(kept))), 0)
        self.assertEqual(self.calls, [False, True])
        self.assertEqual(json.loads((self.out / "graph.json").read_text(encoding="utf-8"))["nodes"], kept)
        notice = " ".join(self.said)
        self.assertIn("NOTICE", notice)
        self.assertIn("nodes 5 -> 3", notice)
        self.assertIn("1 semantic node(s)", notice)
        self.assertEqual([p.name for p in self.out.iterdir() if p.is_dir()], [])

    def test_a_forced_graph_that_empties_an_existing_file_is_thrown_away(self) -> None:
        before = self.snapshot()
        emptied = [n for n in self.old if n["id"] not in ("gone", "dept")]
        self.assertEqual(self.refresh(self.updates((1, SMALLER), self.forced_to(emptied))), 1)
        self.assert_restored(before)
        self.assertIn("database/dept.sql", " ".join(self.said))
        self.assertNotIn("database/gone.sql", " ".join(self.said))

    def test_other_refusals_are_not_forced(self) -> None:
        for output in (SEMANTIC, UNREADABLE, "Traceback: boom\n"):
            with self.subTest(output=output[:40]):
                self.calls.clear()
                before = self.snapshot()
                self.assertEqual(self.refresh(self.updates((1, output))), 1)
                self.assertEqual(self.calls, [False])
                self.assert_restored(before)
        self.assertIn("boom", " ".join(self.said))

    def test_a_failed_or_unreadable_forced_run_restores_the_old_graph(self) -> None:
        def broken() -> tuple[int, str]:
            (self.out / "graph.json").write_text("{half", encoding="utf-8")
            return 0, ""

        for forced in (self.forced_to([], code=1), broken, self.forced_to([])):
            before = self.snapshot()
            self.assertEqual(self.refresh(self.updates((1, SMALLER), forced)), 1)
            self.assert_restored(before)

    def test_an_interrupted_forced_run_restores_the_old_graph(self) -> None:
        def interrupted() -> tuple[int, str]:
            self.graph([])
            raise KeyboardInterrupt

        before = self.snapshot()
        with self.assertRaises(KeyboardInterrupt):
            self.refresh(self.updates((1, SMALLER), interrupted))
        self.assert_restored(before)

    def test_a_backup_left_by_a_killed_run_is_restored_first(self) -> None:
        before = self.snapshot()
        leftover = self.out / REFRESH.BACKUP_NAME
        leftover.mkdir()
        for name, content in before.items():
            (leftover / name).write_bytes(content)
        self.graph([])
        self.assertEqual(self.refresh(self.updates((0, ""))), 0)
        self.assert_restored(before)

    def test_a_second_refresh_leaves_a_running_one_alone(self) -> None:
        with REFRESH.exclusive_lock(self.out / REFRESH.LOCK_NAME) as held:
            self.assertTrue(held)
            self.assertEqual(self.refresh(self.updates((0, ""))), 0)
        self.assertEqual(self.calls, [])
        self.assertIn("already running", " ".join(self.said))

    def test_without_a_graph_nothing_runs(self) -> None:
        (self.out / "graph.json").unlink()
        self.assertEqual(self.refresh(self.updates((0, ""))), 0)
        self.assertEqual(self.calls, [])

    def test_messages_stay_ascii(self) -> None:
        self.refresh(self.updates((1, "فشل — boom\n")))
        self.assertTrue(all(line.isascii() for line in self.said), self.said)

    def test_the_update_commands_ignore_a_force_setting_from_the_environment(self) -> None:
        done = mock.Mock(returncode=0, stdout="out", stderr="err")
        with mock.patch.dict(os.environ, {"GRAPHIFY_FORCE": "1"}), \
                mock.patch.object(REFRESH.shutil, "which", return_value="graphify-exe"), \
                mock.patch.object(REFRESH.subprocess, "run", return_value=done) as run:
            self.assertEqual(REFRESH.run_update(self.root, False), (0, "outerr"))
            REFRESH.run_update(self.root, True)
        plain, forced = run.call_args_list
        self.assertEqual(plain.args[0], ["graphify-exe", "update", "."])
        self.assertEqual(forced.args[0], ["graphify-exe", "update", ".", "--force"])
        for call in (plain, forced):
            self.assertNotIn("GRAPHIFY_FORCE", call.kwargs["env"])
            self.assertEqual(call.kwargs["cwd"], self.root)

    def test_the_startup_instructions_use_the_script(self) -> None:
        for name in ("AGENTS.md", ".agents/rules/graphify.md"):
            text = " ".join((REPO_ROOT / name).read_text(encoding="utf-8").split())
            with self.subTest(name=name):
                self.assertIn("scripts/graphify_refresh.py", text)
        rules = (REPO_ROOT / ".agents/rules/graphify.md").read_text(encoding="utf-8")
        startup = next(line for line in rules.splitlines() if line.startswith("- At the start of every new conversation"))
        self.assertIn("python3 scripts/graphify_refresh.py", startup)
        self.assertNotIn("graphify update . --force", startup)


if __name__ == "__main__":
    unittest.main()
