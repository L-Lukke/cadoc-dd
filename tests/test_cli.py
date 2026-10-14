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
