"""Contrato da CLI: persistência, exportação e proteção de arquivos existentes."""

import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def test_cli_previous_xml_and_history_selection(self):
        with TemporaryDirectory() as directory:
            args = [sys.executable, str(ROOT / "scripts/analyze.py"), str(ROOT / "examples/8011/8011_valido_202609.xml"), "--data-dir", directory, "--current-period", "202610"]
            for extra, expected in [(["--previous-xml", str(ROOT / "examples/8011/8011_anterior_202608.xml")], "passed"), (["--no-previous"], "not_evaluated")]:
                with self.subTest(extra=extra):
                    process = subprocess.run(args + extra, capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(process.returncode, 3, process.stderr)
                    report = json.loads(process.stdout)
                    self.assertEqual(next(r for r in report["results"] if r["id"] == "A001")["status"], expected)
            previous_args = [*args[:2], str(ROOT / "examples/8011/8011_anterior_202608.xml"), *args[3:]]
            previous_process = subprocess.run(previous_args, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(previous_process.returncode, 3, previous_process.stderr)
            previous_id = json.loads(previous_process.stdout)["storage"]["run_id"]
            process = subprocess.run(args + ["--previous-run", previous_id], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(process.returncode, 3, process.stderr)
            report = json.loads(process.stdout)
            self.assertEqual(next(r for r in report["results"] if r["id"] == "A001")["status"], "passed")
            self.assertEqual(report["previous_document"]["selection"]["run_id"], previous_id)
            invalid = subprocess.run(args + ["--previous-xml", str(ROOT / "examples/8011/missing.xml")], capture_output=True, text=True)
            self.assertEqual(invalid.returncode, 2)

    def test_cli_4010_automatic_and_explicit_package(self):
        with TemporaryDirectory() as directory:
            args = [sys.executable, str(ROOT / "scripts/analyze.py"), str(ROOT / "examples/4010/4010_valido_202609.xml"), "--data-dir", directory, "--current-period", "202610"]
            for extra in [[], ["--package", str(ROOT / "rules/releases/4010/1.0.0")]]:
                with self.subTest(extra=extra):
                    process = subprocess.run(args + extra, capture_output=True, text=True, encoding="utf-8")
                    self.assertEqual(process.returncode, 3, process.stderr)
                    report = json.loads(process.stdout)
                    self.assertEqual(report["package"]["id"], "cadoc-4010-v1")
                    self.assertEqual(report["summary"]["failed"], 0)
                    self.assertEqual(report["summaries"]["global"]["passed"], 6)
                    self.assertEqual(report["provenance"]["entry_point"], "cli")

    def test_cli_saves_database_pdf_json_and_does_not_overwrite(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            args = [sys.executable, str(ROOT / "scripts/analyze.py"), str(ROOT / "tests/fixtures/8011/exemplo_8011_v01.xml"), "--current-period", "202610", "--data-dir", str(root / "data"), "--output", str(root / "result.json"), "--pdf", str(root / "result.pdf")]
            process = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(process.returncode, 3, process.stderr)
            report = json.loads((root / "result.json").read_text())
            self.assertEqual(report["conclusion"], "outside_package_scope")
            self.assertTrue((root / "result.pdf").read_bytes().startswith(b"%PDF"))
            repeat = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(repeat.returncode, 2)
            with sqlite3.connect(root / "data/db/cadoc_dd.sqlite3") as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 1)

    def test_missing_file_reports_error(self):
        process = subprocess.run([sys.executable, str(ROOT / "scripts/analyze.py"), "/tmp/cadoc-does-not-exist-2396.xml"], capture_output=True, text=True)
        self.assertEqual(process.returncode, 2)
        self.assertNotIn("Traceback", process.stderr)


if __name__ == "__main__":
    unittest.main()
