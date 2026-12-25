"""26.1-owned: the graph coverage check refuses nodes for deleted or excluded .apx sources."""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_checker():
    spec = importlib.util.spec_from_file_location("stale_check_graphify_apx", ROOT / "scripts/check_graphify_apx.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    with mock.patch.object(sys, "path", [str(ROOT / "scripts"), *sys.path]):
        spec.loader.exec_module(module)
    return module


class StaleGraphSourceTests(unittest.TestCase):
    def setUp(self):
        self.checker = load_checker()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "apps/DEMO/102/pages/page.apx"
        self.path.parent.mkdir(parents=True)
        self.path.write_text("page 4 (\n)\n", encoding="utf-8")
        self.graph = self.root / "graph.json"

    def run_check(self, sources):
        self.graph.write_text(json.dumps({"nodes": [{"source_file": s} for s in sources], "links": []}),
                              encoding="utf-8")
        output = io.StringIO()
        with mock.patch.object(self.checker, "scan_files", return_value=[self.path]), redirect_stdout(output):
            status = self.checker.main(["--root", str(self.root), "--graph", str(self.graph)])
        return status, output.getvalue()

    def test_node_for_deleted_source_fails(self):
        status, output = self.run_check(["apps/DEMO/102/pages/page.apx", "apps/DEMO/102/pages/removed.apx"])
        self.assertEqual(1, status, output)
        self.assertIn("apps/DEMO/102/pages/removed.apx: in graph but not an eligible source", output)

    def test_non_apx_and_outside_nodes_are_left_alone(self):
        status, output = self.run_check(["apps/DEMO/102/pages/page.apx", "docs/notes.md", "/elsewhere/x.apx"])
        self.assertEqual(0, status, output)

    def test_module_invocation_works(self):
        import subprocess
        proc = subprocess.run(
            [sys.executable, "-m", "scripts.check_graphify_apx", "--help"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(0, proc.returncode, proc.stderr)


if __name__ == "__main__":
    unittest.main()
