"""Critérios do nível 1: persistência, relatório, reprodução e cadastro de regras."""

from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cadoc_dd.application.workflow import execute, replay
from cadoc_dd.persistence.store import Store, ConflictError
from cadoc_dd.rule_engine.catalog import Catalog
from cadoc_dd.rule_engine.package import PackageError, build_package, digest

XML = (ROOT / "tests/fixtures/8011/exemplo_8011_v01.xml").read_bytes().replace(b'"201903"', b'"202104"')


class LevelOneTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.catalog = Catalog(self.store)

    def run_xml(self, raw=XML, **kwargs):
        return execute(self.store, raw, current_period="202610", **kwargs)

    def test_complete_flow_survives_restart_and_pdf_is_readable(self):
        report = self.run_xml(filename="ação-8011.xml")
        run_id = report["storage"]["run_id"]
        reopened = Store(self.temp.name)
        self.assertEqual(reopened.report(run_id), report)
        self.assertEqual(reopened.artifact(run_id, "xml"), XML)
        pdf = PdfReader(BytesIO(reopened.artifact(run_id, "pdf")))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        for required in ["ação-8011.xml", "E001", "VCRD0005", "Não avaliada", "Acessibilidade", "Rastreabilidade", report["file"]["sha256"], "DAMA"]:
            self.assertIn(required, text)
        self.assertGreaterEqual(len(pdf.pages), 2)
        with reopened.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM check_results").fetchone()[0], 37)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_pdf_preserves_accents_with_non_utf8_system_default(self):
        original_read_text = Path.read_text

        def read_with_legacy_default(path, encoding=None, errors=None, **kwargs):
            return original_read_text(path, encoding=encoding or "cp1252", errors=errors, **kwargs)

        with patch.object(Path, "read_text", read_with_legacy_default):
            report = self.run_xml(filename="validação-8011.xml")
        pdf = PdfReader(BytesIO(self.store.artifact(report["storage"]["run_id"], "pdf")))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        for expected in ["Relatório de validação", "Acurácia", "Completude", "Não avaliada"]:
            self.assertIn(expected, text)
        self.assertNotIn("Ã", text)
        self.assertNotIn("Â", text)

    def test_pdf_escapes_markup_and_includes_difference(self):
        report = self.run_xml(XML.replace(b'saldoAtual="725109512.9"', b'saldoAtual="725109512.91"'), filename="<img src='file:///etc/passwd'>.xml")
        pdf = PdfReader(BytesIO(self.store.artifact(report["storage"]["run_id"], "pdf")))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        self.assertIn("0.01", text)
        self.assertIn("<img", text)
        self.assertNotIn("root:x:", text)
        with self.store.connect() as db:
            self.assertGreater(db.execute("SELECT COUNT(*) FROM findings").fetchone()[0], 0)

    def test_replay_uses_snapshot_and_does_not_replace_run(self):
        original = self.run_xml()
        with patch("cadoc_dd.rule_engine.package.load_package", side_effect=AssertionError("Não ler regra atual")):
            copy = replay(self.store, original["storage"]["run_id"])
        self.assertEqual([{k: v for k, v in r.items() if k != "observations"} for r in copy["results"]],
                         [{k: v for k, v in r.items() if k != "observations"} for r in original["results"]])
        self.assertEqual(copy["context"], original["context"])
        self.assertEqual(copy["package"], original["package"])
        self.assertNotEqual(copy["storage"]["run_id"], original["storage"]["run_id"])
        self.assertEqual(len(self.store.history()), 2)

    def test_pdf_failure_does_not_store_partial_run(self):
        with patch("cadoc_dd.application.workflow.create_pdf", side_effect=RuntimeError("disk")):
            with self.assertRaises(RuntimeError): self.run_xml()
        self.assertEqual(self.store.history(), [])
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM files").fetchone()[0], 0)

    def test_database_failure_rolls_back_all_artifacts(self):
        with self.store.connect() as db:
            db.execute("CREATE TRIGGER reject_reports BEFORE INSERT ON reports BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        with self.assertRaises(Exception): self.run_xml()
        with self.store.connect() as db:
            for table in ["files", "runs", "check_results", "findings", "reports"]:
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_auxiliary_files_are_preserved_but_not_approved(self):
        batch = self.store.create_batch()
        self.store.attach(batch, "apoio.csv", b"conta,valor\n1,10")
        report = self.run_xml(batch_id=batch)
        self.assertEqual(len(report["attachments"]), 1)
        self.assertEqual(report["summary"]["not_evaluated"], 5)

    def test_unknown_document_and_old_period_never_approved(self):
        report = self.run_xml(XML.replace(b'"8011"', b'"9999"'))
        self.assertEqual(report["conclusion"], "unsupported_document")
        self.assertIsNone(report["layout"])
        report = self.run_xml(XML.replace(b'"202104"', b'"201903"'))
        self.assertEqual(report["conclusion"], "outside_package_scope")
        self.assertIsNone(report["layout"])

    def test_concurrent_runs_have_separate_ids(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            reports = list(pool.map(lambda _: self.run_xml(), range(3)))
        self.assertEqual(len({r["storage"]["run_id"] for r in reports}), 3)
        self.assertEqual(len(self.store.history()), 3)

    def test_registered_version_is_immutable(self):
        parent = self.catalog.initial
        rules = deepcopy(parent.rules)
        rules[0]["title"] = "mudou"
        with self.assertRaises(ConflictError):
            self.store.register_package(build_package(parent.manifest, rules))

    def test_rule_configuration_revision_publication_and_execution(self):
        draft = self.catalog.create(self.catalog.initial.hash, "1.2.0")
        rule = deepcopy(next(r for r in draft["payload"]["rules"] if r["id"] == "LOCAL8011-CNPJ-REMETENTE"))
        rule.update(id="INTERNA-CNPJ", title="Teste de restrição adicional")
        rule["parameters"]["pattern"] = "12345678"
        payload = deepcopy(draft["payload"]); payload["rules"].append(rule)
        draft = self.catalog.save(draft["id"], draft["revision"], payload)
        published = self.catalog.publish(draft["id"], draft["revision"], "Revisor de teste", "Caso sintético", True)
        package = self.store.package(published["hash"])
        result = self.run_xml(package=package)
        self.assertEqual(result["summaries"]["cadoc"]["rules"], 32)
        self.assertEqual(result["conclusion"], "inconsistencies")
        self.assertEqual(result["review"]["reviewer"], "Revisor de teste")
        self.assertTrue((self.store.data_dir / "rules/releases" / package.hash / "rules.json").exists())
        with self.assertRaises(ConflictError): self.catalog.save(draft["id"], draft["revision"], payload)

    def test_weaker_or_removed_inherited_rules_are_rejected(self):
        draft = self.catalog.create(self.catalog.initial.hash, "1.2.0")
        for change in ["remove", "tolerance", "severity"]:
            payload = deepcopy(draft["payload"])
            rule = next(r for r in payload["rules"] if r["id"] == "E001")
            if change == "remove": payload["rules"].remove(rule)
            if change == "tolerance": rule["parameters"]["tolerance"] = "1"
            if change == "severity": rule["severity"] = "warning"
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.catalog.save(draft["id"], draft["revision"], payload)

    def test_missing_review_and_stale_revision_are_rejected(self):
        draft = self.catalog.create(self.catalog.initial.hash, "1.2.0")
        with self.assertRaises(ValueError): self.catalog.publish(draft["id"], 1, "", "", False)
        self.catalog.save(draft["id"], 1, draft["payload"])
        with self.assertRaises(ConflictError): self.catalog.save(draft["id"], 1, draft["payload"])
        with self.assertRaises(ConflictError): self.catalog.publish(draft["id"], 1, "test", "test", True)

    def test_duplicate_version_publication_is_rejected_without_overwriting_review(self):
        first = self.catalog.create(self.catalog.initial.hash, "1.2.0")
        second = self.catalog.create(self.catalog.initial.hash, "1.2.0")
        published = self.catalog.publish(first["id"], 1, "Revisor original", "Teste", True)
        with self.assertRaises(ConflictError):
            self.catalog.publish(second["id"], 1, "Outro revisor", "Teste", True)
        self.assertEqual(next(p for p in self.store.packages() if p["hash"] == published["hash"])["reviewer"], "Revisor original")

    def test_json_export_failure_does_not_lose_publication(self):
        draft = self.catalog.create(self.catalog.initial.hash, "1.2.0")
        with patch.object(self.catalog, "export_package", side_effect=OSError("disk full")):
            published = self.catalog.publish(draft["id"], 1, "Revisor teste", "Teste", True)
        self.assertIn("export_warning", published)
        self.assertEqual(self.store.package(published["hash"]).manifest["status"], "reviewed")

    def test_invalid_selectors_and_contract_are_rejected_before_publication(self):
        draft = self.catalog.create(self.catalog.initial.hash, "1.2.0")
        for selector in ["count(/documento)", "unknown(/documento)", "/documento/@cnpj"]:
            payload = deepcopy(draft["payload"])
            rule = deepcopy(payload["rules"][4]); rule["id"] = "TESTE"
            rule["parameters"]["selector"] = selector
            payload["rules"].append(rule)
            with self.subTest(selector=selector), self.assertRaises(PackageError):
                self.catalog.save(draft["id"], 1, payload)

    def test_tampered_artifact_is_detected(self):
        report = self.run_xml(); run_id = report["storage"]["run_id"]
        with self.store.connect() as db:
            db.execute("UPDATE reports SET content=? WHERE run_id=?", (b"changed", run_id))
        with self.assertRaises(ValueError): self.store.artifact(run_id, "pdf")


if __name__ == "__main__":
    unittest.main()
