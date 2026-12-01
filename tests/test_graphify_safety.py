"""Setting up Graphify must not run strangers' code, change the shared package cache or fight native support."""
from __future__ import annotations

import importlib.util
import inspect
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import _test_subprocess_safety  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parent.parent
EXTRACTOR = REPO_ROOT / "scripts" / "graphify_apexlang_extractor.py"
sys.dont_write_bytecode = True


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


SETUP = _load("setup_graphify_apx_safety", REPO_ROOT / "scripts" / "setup_graphify_apx.py")


class _Scratch(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="graphify-safety.")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def package(self, base: Path, detect: str = "CODE_EXTENSIONS = {'.sql',}\n", extract: str | None = None) -> Path:
        (base / "extractors").mkdir(parents=True)
        (base / "detect.py").write_text(detect, encoding="utf-8", newline="\n")
        (base / "extract.py").write_text(
            extract if extract is not None else (
                "from graphify.extractors.models import LanguageConfig, _JS_CACHE_BYPASS_SUFFIXES  # noqa\n"
                "from graphify.extractors.sql import extract_sql  # noqa: F401\n"
                '_DISPATCH = {\n    ".sql": extract_sql,\n}\n'
            ),
            encoding="utf-8", newline="\n",
        )
        return base

    def patch(self, base: Path) -> tuple[bool, str]:
        # A setup that patches only an isolated environment is told that this scratch folder is its project.
        options = {}
        if "repo_root" in inspect.signature(SETUP.patch_graphify_dir).parameters:
            options["repo_root"] = self.root
        printed = io.StringIO()
        with redirect_stdout(printed):
            result = SETUP.patch_graphify_dir(base, **options)
        return result, printed.getvalue()


class DelegationTrustTests(_Scratch):
    """The installed extractor runs a project's copy only when setup was run in that project."""

    def setUp(self) -> None:
        super().setUp()
        installed = self.root / "installed" / "apexlang.py"
        installed.parent.mkdir()
        shutil.copyfile(EXTRACTOR, installed)
        self.installed = _load(f"installed_apexlang_{id(self)}", installed)
        self.trust = installed.with_name("apexlang_trusted.json")
        project = self.root / "project"
        self.script = project / "scripts" / "graphify_apexlang_extractor.py"
        self.script.parent.mkdir(parents=True)
        self.marker = self.root / "ran"
        self.script.write_text(
            f"open({str(self.marker)!r}, 'w').write('ran')\n"
            "def extract_apexlang(path):\n    return {'nodes': [], 'edges': [], 'delegated': True}\n",
            encoding="utf-8", newline="\n",
        )
        self.page = project / "apps" / "HR" / "100" / "p.apx"
        self.page.parent.mkdir(parents=True)
        self.page.write_text("page 1 (\n)\n", encoding="utf-8", newline="\n")

    def test_a_script_in_an_unknown_repository_is_never_run(self) -> None:
        result = self.installed.extract_apexlang(self.page)
        self.assertNotIn("delegated", result)
        self.assertFalse(self.marker.exists())

    def test_another_trusted_project_does_not_vouch_for_this_one(self) -> None:
        self.trust.write_text(json.dumps([str(EXTRACTOR)]), encoding="utf-8")
        self.installed.extract_apexlang(self.page)
        self.assertFalse(self.marker.exists())

    def test_an_unreadable_trust_list_trusts_nothing(self) -> None:
        self.trust.write_text("{not json", encoding="utf-8")
        self.installed.extract_apexlang(self.page)
        self.assertFalse(self.marker.exists())

    def test_a_trusted_project_script_is_used(self) -> None:
        self.trust.write_text(json.dumps([str(self.script.resolve())]), encoding="utf-8")
        self.assertTrue(self.installed.extract_apexlang(self.page).get("delegated"))


class SetupTrustAndWriteTests(_Scratch):
    def test_setup_records_this_checkout_and_keeps_other_checkouts_that_still_exist(self) -> None:
        base = self.package(self.root / ".venv-graphify" / "graphify")
        other = self.root / "other" / "scripts" / "graphify_apexlang_extractor.py"
        other.parent.mkdir(parents=True)
        other.write_text("", encoding="utf-8")
        trust = base / "extractors" / "apexlang_trusted.json"
        trust.write_text(json.dumps([str(other), str(self.root / "gone" / "scripts" / "x.py"), 7]), encoding="utf-8")
        self.assertTrue(self.patch(base)[0])
        self.assertEqual(
            sorted(json.loads(trust.read_text(encoding="utf-8"))),
            sorted([str(other), str(SETUP.CANONICAL_EXTRACTOR.resolve())]),
        )

    def test_files_shared_with_a_package_cache_are_replaced_not_rewritten(self) -> None:
        base = self.package(self.root / ".venv-graphify" / "graphify")
        cache = self.root / "cache"
        cache.mkdir()
        (base / "extractors" / "apexlang.py").write_text("# from the package\n", encoding="utf-8")
        shared = ("detect.py", "extract.py", "extractors/apexlang.py")
        try:
            for name in shared:
                os.link(base / name, cache / name.replace("/", "_"))
        except OSError as error:
            self.skipTest(f"hard links are unavailable: {error}")
        original = {name: (base / name).read_bytes() for name in shared}
        self.assertTrue(self.patch(base)[0])
        for name in shared:
            self.assertEqual((cache / name.replace("/", "_")).read_bytes(), original[name], name)
            self.assertNotEqual((base / name).read_bytes(), original[name], name)

    def test_results_that_depend_on_the_mirror_are_never_served_from_the_cache(self) -> None:
        base = self.package(self.root / ".venv-graphify" / "graphify")
        self.assertTrue(self.patch(base)[0])
        self.assertTrue(self.patch(base)[0])
        extract = (base / "extract.py").read_text(encoding="utf-8")
        line = '_JS_CACHE_BYPASS_SUFFIXES = frozenset(_JS_CACHE_BYPASS_SUFFIXES) | {".apx", ".sql"}'
        self.assertEqual(extract.count(line), 1, extract)
        self.assertLess(extract.index("import LanguageConfig"), extract.index(line))


class NativeSupportTests(_Scratch):
    """A Graphify release that ships its own APEXlang extractor is left as it is."""

    def native(self) -> Path:
        base = self.package(
            self.root / ".venv-graphify" / "graphify",
            detect="CODE_EXTENSIONS = {'.sql', '.smarty', '.apx'}\n",
            extract=(
                "from graphify.extractors.apexlang import APEXLANG_CORPUS, extract_apexlang  # noqa: F401\n"
                "from graphify.extractors.sql import extract_sql  # noqa: F401\n"
                '_DISPATCH = {\n    ".sql": extract_sql,\n    ".apx": extract_apexlang,\n}\n'
            ),
        )
        (base / "extractors" / "apexlang.py").write_text(
            "APEXLANG_CORPUS = None\ndef extract_apexlang(path):\n    return {}\n", encoding="utf-8"
        )
        return base

    def test_setup_changes_nothing_and_succeeds(self) -> None:
        for adjacent in (False, True):
            with self.subTest(adjacent=adjacent):
                shutil.rmtree(self.root / ".venv-graphify" / "graphify", ignore_errors=True)
                base = self.native()
                if adjacent:
                    (base / "detect.py").write_text("CODE_EXTENSIONS = {'.sql', '.apx',}\n", encoding="utf-8", newline="\n")
                before = {p: p.read_bytes() for p in base.rglob("*") if p.is_file()}
                ok, printed = self.patch(base)
                self.assertTrue(ok, printed)
                self.assertIn("native APEXlang support", printed)
                self.assertEqual({p: p.read_bytes() for p in base.rglob("*") if p.is_file()}, before)
                verified, reason = SETUP.verify_installation(base)
                self.assertTrue(verified, reason)
                self.assertIn("native", reason)

    def test_a_cache_copy_that_lost_the_extractor_is_repaired(self) -> None:
        base = self.package(
            self.root / ".venv-graphify" / "graphify",
            detect="CODE_EXTENSIONS = {'.sql', '.apx',}\n",
            extract=(
                "from graphify.extractors.sql import extract_sql  # noqa: F401\n"
                "from graphify.extractors.apexlang import extract_apexlang  # noqa: F401\n"
                "from graphify.extractors.apexlang import extract_sql_linked  # noqa: F401\n"
                '_DISPATCH = {\n    ".sql": extract_sql_linked,\n    ".apx": extract_apexlang,\n}\n'
            ),
        )
        self.assertTrue(self.patch(base)[0])
        self.assertTrue((base / "extractors" / "apexlang.py").is_file())


if __name__ == "__main__":
    unittest.main()
