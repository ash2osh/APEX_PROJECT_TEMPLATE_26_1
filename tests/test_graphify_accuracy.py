"""Edges the APEXlang extractor must not invent, merge or repeat."""
from __future__ import annotations

import importlib.util
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

import _test_subprocess_safety  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
_SPEC = importlib.util.spec_from_file_location("apexlang_accuracy", REPO_ROOT / "scripts" / "graphify_apexlang_extractor.py")
assert _SPEC and _SPEC.loader
EXTRACTOR = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = EXTRACTOR
_SPEC.loader.exec_module(EXTRACTOR)


class _Corpus(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="graphify-accuracy.")).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        EXTRACTOR.DatabaseMirror.clear_cache()
        self.addCleanup(EXTRACTOR.DatabaseMirror.clear_cache)

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def page(self, body: str, schema: str = "HR", app: int = 100) -> dict:
        path = self.write(f"apps/{schema}/{app}/pages/p00001-home.apx", f"page 1 (\n    region r (\n{body}    )\n)\n")
        return EXTRACTOR.extract_apexlang(path)

    @staticmethod
    def edges(result: dict, relation: str) -> list[tuple[str, str]]:
        return [(e["source"], e["target"]) for e in result["edges"] if e["relation"] == relation]


class NavigationTests(_Corpus):
    def test_prose_that_mentions_a_page_is_not_a_link(self) -> None:
        for line in (
            "htmlCode: <p>Read the manual, page: 5 explains it.</p>",
            "title: See page: 5",
            "comment: moved from page: 5 last year",
            "helpText: See the manual, page: 5",
            "comment: Also see section A, page: 6, and section B",
            "label: Totals { page: 5 }",
        ):
            with self.subTest(line=line):
                self.assertEqual(self.edges(self.page(f"        {line}\n"), "navigates_to"), [])

    def test_the_three_written_forms_of_a_page_target_are_links(self) -> None:
        for body in (
            "        link {\n            target {\n                page: 5\n            }\n        }\n",
            "        link { target: { page: 5 } }\n",
            "        target: { page: 5, clearCache: 5 }\n",
            "        target: { clearCache: 5, page: 5 }\n",
        ):
            with self.subTest(body=body):
                self.assertEqual([t for _, t in self.edges(self.page(body), "navigates_to")], ["apex_app_100_page_5"])


class UnresolvedReferenceTests(_Corpus):
    QUERY = "        source {\n            sqlQuery: select id from emp\n        }\n"

    def test_the_same_unmirrored_name_stays_separate_per_schema(self) -> None:
        (self.root / "database" / "HR").mkdir(parents=True)
        (self.root / "database" / "OPS").mkdir(parents=True)
        first = self.edges(self.page(self.QUERY, "HR", 100), "reads_from")[0][1]
        again = self.edges(self.page(self.QUERY, "HR", 101), "reads_from")[0][1]
        other = self.edges(self.page(self.QUERY, "OPS", 200), "reads_from")[0][1]
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)

    def test_a_schema_qualified_name_is_one_node_for_every_caller(self) -> None:
        query = self.QUERY.replace("from emp", "from ops.emp")
        self.assertEqual(
            self.edges(self.page(query, "HR", 100), "reads_from")[0][1],
            self.edges(self.page(query, "OPS", 200), "reads_from")[0][1],
        )


class SqlLinkTests(_Corpus):
    """extract_sql_linked over a stand-in for Graphify's SQL extractor."""

    def run_linked(self, path: Path, nodes: list[dict], edges: list[dict]) -> dict:
        stand_in = types.ModuleType("graphify.extractors.sql")
        stand_in.extract_sql = lambda _path: {"nodes": [dict(n) for n in nodes], "edges": [dict(e) for e in edges]}
        modules = {
            "graphify": types.ModuleType("graphify"),
            "graphify.extractors": types.ModuleType("graphify.extractors"),
            "graphify.extractors.sql": stand_in,
        }
        with mock.patch.dict(sys.modules, modules):
            return EXTRACTOR.extract_sql_linked(path)

    def test_a_view_does_not_call_itself(self) -> None:
        path = self.write("database/HR/views/EMP_V.sql", 'CREATE VIEW "HR"."EMP_V" ("ID") AS select 1 id from dual;\n')
        own = {"id": "emp_v_node", "label": '"HR"."EMP_V"', "source_file": str(path)}
        result = self.run_linked(path, [own], [])
        self.assertEqual(self.edges(result, "calls"), [])
        self.assertNotIn("HR.EMP_V", [node.get("label") for node in result["nodes"]])

    def test_a_package_body_without_a_mirrored_spec_does_not_call_itself(self) -> None:
        path = self.write(
            "database/HR/packages/HR_API_BODY.sql",
            'CREATE OR REPLACE PACKAGE BODY "HR"."HR_API" AS\n  PROCEDURE p IS BEGIN HR_API.q(1); END;\nEND;\n/\n',
        )
        result = self.run_linked(path, [{"id": "file", "label": path.name, "source_file": str(path)}], [])
        self.assertEqual(self.edges(result, "calls"), [])

    def test_a_body_still_links_to_its_mirrored_spec(self) -> None:
        self.write("database/HR/packages/HR_API_SPEC.sql", 'CREATE PACKAGE "HR"."HR_API" AS END;\n/\n')
        path = self.write("database/HR/packages/HR_API_BODY.sql", 'CREATE PACKAGE BODY "HR"."HR_API" AS END;\n/\n')
        result = self.run_linked(path, [{"id": "file", "label": path.name, "source_file": str(path)}], [])
        self.assertEqual(len(self.edges(result, "calls")), 1)

    def test_a_materialized_view_is_read_through_its_file_and_reads_its_tables(self) -> None:
        # Graphify's SQL parser finds no object in CREATE MATERIALIZED VIEW, so its file stands for it, as for a package.
        self.write("database/HR/tables/EMP.sql", 'CREATE TABLE "HR"."EMP" ("ID" NUMBER);\n')
        path = self.write("database/HR/materialized_views/EMP_MV.sql", 'CREATE MATERIALIZED VIEW "HR"."EMP_MV" ("ID")\n  AS select id from emp;\n')
        reads = [target for _, target in self.edges(self.page("        source {\n          type: sqlQuery\n          sqlQuery:\n            ```sql\n            select id from emp_mv\n            ```\n        }\n"), "reads_from")]
        self.assertEqual(["database_hr_materialized_views_emp_mv"], reads)
        result = self.run_linked(path, [{"id": "file", "label": path.name, "source_file": str(path)}], [])
        self.assertEqual([("file", "database_hr_tables_emp_hr_emp")], self.edges(result, "reads_from"))
        self.assertEqual([], self.edges(result, "calls"))

    def test_a_type_body_links_to_what_it_uses(self) -> None:
        self.write("database/HR/packages/HR_API_SPEC.sql", 'CREATE PACKAGE "HR"."HR_API" AS END;\n/\n')
        path = self.write("database/HR/types/EMP_T_BODY.sql", 'CREATE TYPE BODY "HR"."EMP_T" AS\n  MEMBER PROCEDURE p IS BEGIN HR_API.q(1); END;\nEND;\n/\n')
        result = self.run_linked(path, [{"id": "file", "label": path.name, "source_file": str(path)}], [])
        self.assertEqual([("file", "database_hr_packages_hr_api_spec")], self.edges(result, "calls"))

    def test_dependencies_a_member_already_has_are_not_repeated_on_the_file(self) -> None:
        self.write("database/HR/tables/EMP.sql", 'CREATE TABLE "HR"."EMP" ("ID" NUMBER);\n')
        path = self.write(
            "database/HR/packages/HR_API_BODY.sql",
            'CREATE PACKAGE BODY "HR"."HR_API" AS\n  PROCEDURE p IS BEGIN DELETE FROM emp; END;\nEND;\n/\n',
        )
        nodes = [
            {"id": "file", "label": path.name, "source_file": str(path), "source_location": None},
            {"id": "member", "label": "p()", "source_file": str(path), "source_location": "L2"},
            {"id": "emp", "label": "emp"},
        ]
        result = self.run_linked(path, nodes, [{"source": "member", "target": "emp", "relation": "writes_to"}])
        writes = self.edges(result, "writes_to")
        self.assertEqual([source for source, _ in writes], ["member"], writes)

    def test_two_spellings_of_one_table_make_one_edge(self) -> None:
        self.write("database/HR/tables/EMP.sql", 'CREATE TABLE "HR"."EMP" ("ID" NUMBER);\n')
        path = self.write(
            "database/HR/views/EMP_V.sql", 'CREATE VIEW "HR"."EMP_V" AS select 1 x from emp, hr.emp b;\n'
        )
        nodes = [
            {"id": "view", "label": '"HR"."EMP_V"', "source_file": str(path)},
            {"id": "emp", "label": "emp"},
            {"id": "hr_emp", "label": "hr.emp"},
        ]
        edges = [{"source": "view", "target": target, "relation": "reads_from"} for target in ("emp", "hr_emp")]
        self.assertEqual(len(self.edges(self.run_linked(path, nodes, edges), "reads_from")), 1)

    def test_an_unmirrored_stub_gets_the_id_the_application_side_uses(self) -> None:
        (self.root / "database" / "HR").mkdir(parents=True)
        path = self.write("database/HR/views/V.sql", 'CREATE VIEW "HR"."V" AS select 1 x from erp_orders;\n')
        nodes = [
            {"id": "view", "label": '"HR"."V"', "source_file": str(path)},
            {"id": "erp_orders", "label": "erp_orders"},
        ]
        linked = self.run_linked(path, nodes, [{"source": "view", "target": "erp_orders", "relation": "reads_from"}])
        app = self.page("        source {\n            sqlQuery: select 1 from erp_orders\n        }\n")
        self.assertEqual(
            {target for _, target in self.edges(linked, "reads_from")}, {self.edges(app, "reads_from")[0][1]}
        )


if __name__ == "__main__":
    unittest.main()
