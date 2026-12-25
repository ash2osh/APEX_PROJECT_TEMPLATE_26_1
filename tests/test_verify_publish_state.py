import json
import os
import subprocess
import _test_subprocess_safety  # noqa: F401
import tempfile
import unittest
import sys
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / "scripts" / "verify_publish_state.py"


class VerifyPublishStateTests(unittest.TestCase):
    def make_fixture(self, root: Path) -> tuple[Path, Path, Path, Path, Path]:
        source = root / "source"
        exported = root / "exported"
        (source / ".apex").mkdir(parents=True)
        (source / "deployments").mkdir()
        (exported / ".apex").mkdir(parents=True)
        (source / "application.apx").write_bytes(b"application {}\n")
        (source / ".apex" / "apexlang.json").write_bytes(b'{"version":1}\n')
        (source / "deployments" / "dev.json").write_text("{}\n", encoding="utf-8")
        (exported / "application.apx").write_bytes(b"application {}\n")
        (exported / ".apex" / "apexlang.json").write_bytes(b'{"version":1}\n')
        marker = source / "apex-team-export.json"
        marker.write_text(
            json.dumps(
                {
                    "applicationId": 100,
                    "applicationPresent": True,
                    "builderLastUpdatedOn": "2026-09-26T08:00:00",
                    "version": "Release 1.0",
                }
            ) + "\n",
            encoding="utf-8",
        )
        before = root / "before.txt"
        after = root / "after.txt"
        before.write_text("2026-09-26T09:30:00|2026-09-26T09:30:03|Release 1.0\n", encoding="utf-8")
        after.write_text("2026-09-26T09:30:00|2026-09-26T09:30:04|Release 1.0\n", encoding="utf-8")
        return source, exported, before, after, marker

    def run_verifier(self, source: Path, exported: Path, before: Path, after: Path, *, record: bool = True):
        return subprocess.run(
            [
                sys.executable, str(VERIFIER), "100", str(source), str(exported), str(before), str(after),
                "--repo-root", str(source.parent), *(["--record-baseline"] if record else []),
            ],
            text=True,
            capture_output=True,
            check=False,
        )

    def test_exact_reexport_advances_marker_to_verified_live_revision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))

            result = self.run_verifier(source, exported, before, after)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            self.assertEqual(marker["applicationId"], 100)
            self.assertEqual(marker["builderLastUpdatedOn"], "2026-09-26T09:30:00")
            self.assertIs(marker["applicationPresent"], True)
            self.assertEqual(marker["version"], "Release 1.0")

    # An APEXlang import leaves last_updated_on NULL (APEX skips its audit
    # columns while importing), so this is the normal post-publish state.
    def test_imported_app_without_builder_timestamp_advances_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            before.write_text("NO_TIMESTAMP|2026-09-26T09:30:03|Release 1.0\n", encoding="utf-8")
            after.write_text("NO_TIMESTAMP|2026-09-26T09:30:04|Release 1.0\n", encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            self.assertEqual(
                marker,
                {
                    "applicationId": 100,
                    "applicationPresent": True,
                    "builderLastUpdatedOn": None,
                    "version": "Release 1.0",
                },
            )

    def test_absent_app_after_import_does_not_advance_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            before.write_text("NOT_FOUND|2026-09-26T09:30:03|\n", encoding="utf-8")
            after.write_text("NOT_FOUND|2026-09-26T09:30:04|\n", encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not visible", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_intervening_import_does_not_advance_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            before.write_text("NO_TIMESTAMP|2026-09-26T09:30:03|V2 [ASHARIF-2026-09-26r001]\n", encoding="utf-8")
            after.write_text("NO_TIMESTAMP|2026-09-26T09:30:04|V2 [BOB-2026-09-26r001]\n", encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("changed while", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_source_mismatch_does_not_advance_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            (exported / "application.apx").write_bytes(b"application { changed }\n")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("do not match", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_a_different_live_publish_tag_says_a_teammates_import_replaced_this_one(self) -> None:
        # Two developers who publish within one import's duration both pass the
        # drift check; the later import wins and the earlier one fails here.
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            (source / "application.apx").write_text('app X (\n    version: "Release 1.0 [ALICE-2026-10-01r007]"\n)\n', encoding="utf-8")
            (exported / "application.apx").write_text('app X (\n    version: "Release 1.0 [BOB-2026-10-01r007]"\n)\n', encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("do not match", result.stderr)
            self.assertIn("[BOB-2026-10-01r007]", result.stderr)
            self.assertIn("[ALICE-2026-10-01r007]", result.stderr)
            self.assertIn("a teammate's import replaced yours", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_a_mismatch_with_the_same_publish_tag_does_not_blame_a_teammate(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, _ = self.make_fixture(Path(temporary))
            same = 'app X (\n    version: "Release 1.0 [ALICE-2026-10-01r007]"\n)\n'
            (source / "application.apx").write_text(same, encoding="utf-8")
            (exported / "application.apx").write_text(same.replace("app X", "app Y"), encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("do not match", result.stderr)
            self.assertNotIn("teammate", result.stderr)

    def test_intervening_builder_revision_does_not_advance_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            after.write_text("2026-09-26T09:31:00|2026-09-26T09:31:02|Release 1.0\n", encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("changed while", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_ambiguous_one_second_revision_does_not_advance_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            before.write_text("2026-09-26T09:30:03|2026-09-26T09:30:03|Release 1.0\n", encoding="utf-8")
            after.write_text("2026-09-26T09:30:03|2026-09-26T09:30:04|Release 1.0\n", encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("same database second", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_future_revision_does_not_advance_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            before.write_text("2026-09-26T09:30:08|2026-09-26T09:30:06|Release 1.0\n", encoding="utf-8")
            after.write_text("2026-09-26T09:30:08|2026-09-26T09:30:07|Release 1.0\n", encoding="utf-8")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("later than the database-time observation", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    # SQLcl's starter application (apex generate) ships supporting-objects/deinstall-script.sql
    # with no content, and APEX leaves an empty script out of an export.
    DEINSTALL = Path("supporting-objects") / "deinstall-script.sql"

    # Seen live 2026-12-24: such an app could not be deployed where its automation is new or was switched off.
    def write_automation(self, root: Path, status: str, code: str = "null;") -> None:
        path = root / "shared-components/automations/nightly-orders.apx"
        path.parent.mkdir(parents=True, exist_ok=True)
        line = f"        scheduleStatus: {status}\n" if status else ""
        path.write_bytes((
            "automation nightly-orders (\n    name: Nightly\n    execution {\n        scheduleExpression: FREQ=DAILY\n"
            f"{line}    }}\n    action note (\n        name: {code}\n    )\n)\n"
        ).encode())

    def test_an_automation_that_is_disabled_on_the_target_is_a_notice(self) -> None:
        for source_status, live_status, text in (
            ("active", "", "is active in the source but disabled on the target"),
            ("", "active", "is disabled in the source but active on the target"),
        ):
            with self.subTest(source=source_status), tempfile.TemporaryDirectory() as temporary:
                source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
                self.write_automation(source, source_status)
                self.write_automation(exported, live_status)
                checked = self.run_verifier(source, exported, before, after, record=False)
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                self.assertIn("NOTICE: automation nightly-orders " + text, checked.stdout)

                result = self.run_verifier(source, exported, before, after)

                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertNotIn("NOTICE", result.stdout)  # said by the first check of a DEV publish
                self.assertIn("2026-09-26T09:30:00", marker_path.read_text(encoding="utf-8"))

    # A Windows pipe is cp1252 by default. The import has succeeded by then, so the check must not fail on a name.
    def test_a_name_the_console_cannot_show_does_not_fail_the_check(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, mock.patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            source, exported, before, after, _ = self.make_fixture(Path(temporary))
            for root, status in ((source, "active"), (exported, "")):
                self.write_automation(root, status)
                automation = root / "shared-components/automations/nightly-orders.apx"
                automation.rename(automation.with_name("\u062a\u0646\u0628\u064a\u0647.apx"))
            result = self.run_verifier(source, exported, before, after, record=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("NOTICE: automation \\u062a", result.stdout)

    def test_another_change_in_an_automation_still_stops_the_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            self.write_automation(source, "active")
            self.write_automation(exported, "", code="delete_all;")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("shared-components/automations/nightly-orders.apx", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_an_empty_deinstall_script_that_the_export_leaves_out_does_not_stop_the_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            (source / self.DEINSTALL).parent.mkdir()
            (source / self.DEINSTALL).write_bytes(b"")

            result = self.run_verifier(source, exported, before, after)

            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(marker_path.read_text(encoding="utf-8"))["builderLastUpdatedOn"], "2026-09-26T09:30:00")

    def test_a_deinstall_script_with_content_must_come_back_in_the_re_export(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            (source / self.DEINSTALL).parent.mkdir()
            (source / self.DEINSTALL).write_bytes(b"DROP TABLE T;\n")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing from re-export: supporting-objects/deinstall-script.sql", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_any_other_file_missing_from_the_re_export_still_stops_the_baseline_even_when_empty(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            (source / "pages").mkdir()
            (source / "pages" / "p00002-empty.apx").write_bytes(b"")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing from re-export: pages/p00002-empty.apx", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_a_deinstall_script_only_in_the_re_export_still_stops_the_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source, exported, before, after, marker_path = self.make_fixture(Path(temporary))
            original_marker = marker_path.read_bytes()
            (exported / self.DEINSTALL).parent.mkdir()
            (exported / self.DEINSTALL).write_bytes(b"")

            result = self.run_verifier(source, exported, before, after)

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unexpected in re-export: supporting-objects/deinstall-script.sql", result.stderr)
            self.assertEqual(marker_path.read_bytes(), original_marker)

    def test_publish_tag_ignores_fenced_version_line(self) -> None:
        with mock.patch.object(sys, "path", [str(ROOT / "scripts"), *sys.path]):
            from verify_publish_state import publish_tag

        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "application.apx"
            app.write_text(
                'app SAMPLE (\n'
                '    source: ```\n'
                '    version: "1.0 [FAKE-2026-01-01r001]"\n'
                '    ```\n'
                '    version: "1.0 [REAL-2026-12-25r001]"\n'
                ')\n',
                encoding="utf-8",
            )
            self.assertEqual(publish_tag(app), "[REAL-2026-12-25r001]")


if __name__ == "__main__":
    unittest.main()
