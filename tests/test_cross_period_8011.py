"""A001: comparação monetária, compatibilidade, seleção e reprodução das duas entradas."""

from copy import deepcopy
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lxml import etree
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cadoc_dd.application.service import analyze
from cadoc_dd.application.workflow import execute, replay
from cadoc_dd.ingestion.reference import PreviousInput
from cadoc_dd.ingestion.xml_reader import InputError, MAX_BYTES
from cadoc_dd.persistence.store import Store
from cadoc_dd.rule_engine.package import PackageError, build_package, digest, load_package

CURRENT = (ROOT / "examples/8011/8011_valido_202609.xml").read_bytes()
PREVIOUS = (ROOT / "examples/8011/8011_anterior_202608.xml").read_bytes()


def encoded(root):
    return etree.tostring(root, encoding="UTF-8", xml_declaration=True)


def a001(report):
    return next(rule for rule in report["results"] if rule["id"] == "A001")


def cent_difference():
    root = etree.fromstring(PREVIOUS)
    detail = root.find("poupancaPorCnpj")
    aggregate = next(node for node in root.findall("poupancaPorEsfera") if node.get("esfera") == detail.get("esfera"))
    for node in (detail, aggregate):
        node.set("saldoAtual", str(Decimal(node.get("saldoAtual")) - Decimal("0.01")))
        node.set("ajustes", "-0.01")
    return encoded(root)


class CrossPeriodEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package = load_package()

    def evaluate(self, prior=PREVIOUS, current=CURRENT, package=None):
        previous = PreviousInput(prior, "anterior-ação.xml") if prior is not None else None
        report = analyze(current, package=package or self.package, current_period="202610", previous=previous)
        self.assertEqual(report["summary"]["errors"], 0)
        return report

    def test_pair_passes_and_preserves_values_paths_and_hashes(self):
        report = self.evaluate()
        check = a001(report)
        self.assertEqual(check["status"], "passed")
        self.assertEqual(check["comparison_count"], 18)
        self.assertEqual(report["summary"]["not_evaluated"], 4)
        self.assertEqual(report["previous_document"]["file"]["sha256"], digest(PREVIOUS))
        self.assertEqual(report["previous_document"]["selection"], {"mode": "upload", "status": "selected"})
        self.assertTrue(all(r["status"] == "passed" for r in report["previous_document"]["checks"]))
        for item in check["comparisons"]:
            self.assertEqual(Decimal(item["difference"]), 0)
            self.assertTrue(item["path"].endswith("/@saldoAnterior"))
            self.assertTrue(item["previous_path"].endswith("/@saldoAtual"))

    def test_one_cent_generates_two_warnings_and_no_blocking_failure(self):
        report = self.evaluate(cent_difference())
        check = a001(report)
        self.assertEqual((check["status"], check["severity"], check["occurrences"]), ("failed", "warning", 2))
        self.assertEqual([item["difference"] for item in check["evidence"]], ["0.01", "0.01"])
        self.assertEqual(report["summary"]["warnings"], 1)
        self.assertFalse(any(r["severity"] == "error" and r["status"] == "failed" for r in report["results"]))

    def test_tolerance_is_external_and_changes_snapshot(self):
        rules = deepcopy(self.package.rules)
        next(r for r in rules if r["id"] == "A001")["parameters"]["tolerance"] = "0.01"
        package = build_package({**self.package.manifest, "version": "1.1.1"}, rules)
        self.assertNotEqual(package.hash, self.package.hash)
        self.assertEqual(a001(self.evaluate(cent_difference(), package=package))["status"], "passed")

    def test_missing_previous_is_pending(self):
        self.assertEqual(a001(self.evaluate(None))["status"], "not_evaluated")

    def test_identity_period_and_layout_must_match(self):
        for before, after in [(b'cnpj="00000000"', b'cnpj="12345678"'), (b'"8011"', b'"4010"'),
                              (b'"202608"', b'"202609"'), (b'"202608"', b'"202607"'),
                              (b'"202608"', b'"202613"'), (b' saldoAtual="1234567890.12"', b'')]:
            with self.subTest(after=after):
                check = a001(self.evaluate(PREVIOUS.replace(before, after)))
                self.assertEqual(check["status"], "not_evaluated")
                self.assertEqual(check["comparisons"], [])

    def test_year_boundary_and_layout_start(self):
        report = self.evaluate(PREVIOUS.replace(b'"202608"', b'"202512"'), CURRENT.replace(b'"202609"', b'"202601"'))
        self.assertEqual(a001(report)["status"], "passed")
        report = self.evaluate(PREVIOUS.replace(b'"202608"', b'"202103"'), CURRENT.replace(b'"202609"', b'"202104"'))
        self.assertEqual(a001(report)["status"], "not_evaluated")
        self.assertIn("LOCAL8011-VIGENCIA", a001(report)["message"])

    def test_invalid_previous_local_rules_block_comparison(self):
        for before, after, expected in [
            (b'cnpjDevedor="46393500"', b'cnpjDevedor="00394460"', "LOCAL8011-CNPJ-UNICO"),
            (b'saldoAtual="1234567890.12"', b'saldoAtual="1234567890.120"', "LOCAL8011-DECIMAL-SALDOATUAL"),
            (b'saldoAtual="1234567890.12"', b'saldoAtual="1234567890.13"', "E001"),
        ]:
            with self.subTest(expected=expected):
                check = a001(self.evaluate(PREVIOUS.replace(before, after)))
                self.assertEqual(check["status"], "not_evaluated")
                self.assertIn(expected, check["message"])

    def test_changed_key_is_pending_not_zero_balance(self):
        report = self.evaluate(PREVIOUS.replace(b'cnpjDevedor="00394460"', b'cnpjDevedor="12345678"'))
        check = a001(report)
        self.assertEqual(check["status"], "not_evaluated")
        self.assertEqual(check["unmatched_count"], 2)
        self.assertEqual({item["missing_in"] for item in check["unmatched_keys"]}, {"previous", "current"})
        self.assertEqual(check["comparison_count"], 0)

    def test_matching_uses_keys_instead_of_row_order(self):
        root = etree.fromstring(PREVIOUS)
        for tag in ("poupancaPorEsfera", "poupancaPorCnpj"):
            for node in reversed(root.findall(tag)):
                root.append(node)
        self.assertEqual(a001(self.evaluate(encoded(root)))["status"], "passed")

    def test_invalid_xml_dtd_and_size_limits(self):
        dtd = b'<?xml version="1.0"?><!DOCTYPE documento [<!ENTITY x SYSTEM "file:///etc/passwd">]><documento>&x;</documento>'
        for raw in (b"", b"<documento>", dtd, b"\xff\xff"):
            with self.subTest(raw=raw):
                check = a001(self.evaluate(raw))
                self.assertEqual(check["status"], "not_evaluated")
                self.assertNotIn("root:x", check["message"])
        with self.assertRaises(InputError):
            self.evaluate(b" " * (MAX_BYTES + 1))

    def test_comparison_details_are_bounded_without_hiding_late_failure(self):
        current, previous = etree.fromstring(CURRENT), etree.fromstring(PREVIOUS)
        for i in range(110):
            for root in (current, previous):
                node = deepcopy(root.find("poupancaPorCnpj"))
                node.set("cnpjDevedor", str(90000000 + i))
                for field in ("saldoAnterior", "resgates", "aplicacoes", "jurosIncorporados", "ajustes", "saldoAtual"):
                    node.set(field, "0.00")
                root.append(node)
        # A última linha e o total da esfera continuam consistentes internamente.
        previous[-1].set("saldoAtual", "0.01")
        previous[-1].set("ajustes", "0.01")
        aggregate = previous.find("poupancaPorEsfera")
        aggregate.set("saldoAtual", str(Decimal(aggregate.get("saldoAtual")) + Decimal("0.01")))
        aggregate.set("ajustes", "0.01")
        check = a001(self.evaluate(encoded(previous), encoded(current)))
        self.assertEqual(check["status"], "failed")
        self.assertEqual(check["comparison_count"], 128)
        self.assertEqual(len(check["comparisons"]), 100)
        self.assertTrue(check["comparisons_truncated"])
        self.assertEqual(check["occurrences"], 2)
        self.assertIn("90000109", str(check["evidence"]))

    def test_contract_rejects_bad_nested_selectors_and_recursive_dependencies(self):
        for mutation in ("selector", "external", "self", "negative_tolerance"):
            rules = deepcopy(self.package.rules)
            params = next(r for r in rules if r["id"] == "A001")["parameters"]
            if mutation == "selector": params["groups"][0]["selector"] = "count(/documento)"
            if mutation == "external": params["previous_requires"] = ["E002"]
            if mutation == "self": params["previous_requires"] = ["A001"]
            if mutation == "negative_tolerance": params["tolerance"] = "-0.01"
            with self.subTest(mutation=mutation), self.assertRaises(PackageError):
                build_package(self.package.manifest, rules)


class CrossPeriodWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)

    def run_xml(self, raw=CURRENT, **kwargs):
        return execute(self.store, raw, current_period="202610", **kwargs)

    def test_upload_persists_both_files_pdf_values_and_exact_replay(self):
        report = self.run_xml(previous_raw=cent_difference(), previous_name="anterior-ação.xml", filename="atual.xml")
        run_id = report["storage"]["run_id"]
        reopened = Store(self.temp.name)
        self.assertEqual(reopened.artifact(run_id, "previous"), cent_difference())
        self.assertEqual(reopened.report(run_id), report)
        text = "\n".join(p.extract_text() for p in PdfReader(BytesIO(reopened.artifact(run_id, "pdf"))).pages)
        for expected in ("anterior-ação.xml", "atual.xml", "202608", "202609", "0.01", "Comparação entre competências", digest(CURRENT), digest(cent_difference()), "Consistência", "Alerta"):
            self.assertIn(expected, text)
        self.assertNotIn("Escopo e limitações", text)
        self.assertNotIn("Ã", text)
        with patch("cadoc_dd.application.workflow.resolve_previous", side_effect=AssertionError("Não buscar nova entrada")):
            repeated = replay(reopened, run_id)
        self.assertEqual(a001(repeated), a001(report))
        self.assertEqual(repeated["previous_document"], report["previous_document"])

    def test_automatic_selection_deduplicates_identical_content(self):
        self.run_xml(PREVIOUS, filename="primeiro.xml")
        previous = self.run_xml(PREVIOUS, filename="repetido.xml")
        report = self.run_xml()
        self.assertEqual(a001(report)["status"], "passed")
        self.assertEqual(report["previous_document"]["selection"]["run_id"], previous["storage"]["run_id"])

    def test_ambiguous_history_requires_explicit_selection(self):
        first = self.run_xml(PREVIOUS)
        self.run_xml(cent_difference())
        report = self.run_xml()
        self.assertEqual(report["previous_document"]["selection"]["status"], "ambiguous")
        self.assertEqual(a001(report)["status"], "not_evaluated")
        selected = self.run_xml(previous_run_id=first["storage"]["run_id"])
        self.assertEqual(a001(selected)["status"], "passed")
        self.assertEqual(selected["previous_document"]["selection"]["mode"], "history")

    def test_missing_reference_stays_missing_on_replay_after_history_changes(self):
        original = self.run_xml()
        self.run_xml(PREVIOUS)
        repeated = replay(self.store, original["storage"]["run_id"])
        self.assertEqual(repeated["previous_document"], original["previous_document"])
        self.assertEqual(a001(repeated), a001(original))
        self.assertEqual(a001(self.run_xml())["status"], "passed")

    def test_other_reporter_ignored_and_lookup_can_be_disabled(self):
        self.run_xml(PREVIOUS.replace(b'cnpj="00000000"', b'cnpj="12345678"'))
        self.assertEqual(a001(self.run_xml())["status"], "not_evaluated")
        self.run_xml(PREVIOUS)
        report = self.run_xml(previous_mode="none")
        self.assertEqual(a001(report)["status"], "not_evaluated")
        self.assertEqual(report["previous_document"]["selection"]["mode"], "none")

    def test_previous_attachment_is_evaluated_and_must_belong_to_batch(self):
        batch = self.store.create_batch()
        previous = self.store.attach(batch, "anterior.xml", PREVIOUS)
        self.store.attach(batch, "apoio.csv", b"valor\n1")
        report = self.run_xml(batch_id=batch, previous_file_id=previous["id"])
        self.assertEqual(a001(report)["status"], "passed")
        self.assertEqual([a["name"] for a in report["attachments"]], ["apoio.csv"])
        with self.assertRaises(KeyError):
            self.run_xml(previous_file_id=previous["id"])
        with self.assertRaises(InputError):
            self.run_xml(previous_raw=PREVIOUS, previous_run_id=report["storage"]["run_id"])

    def test_failure_rolls_back_reference_and_all_run_artifacts(self):
        with self.store.connect() as db:
            db.execute("CREATE TRIGGER reject_reports BEFORE INSERT ON reports BEGIN SELECT RAISE(ABORT, 'test'); END")
        with self.assertRaises(Exception):
            self.run_xml(previous_raw=PREVIOUS)
        with self.store.connect() as db:
            for table in ("files", "runs", "run_references", "reports", "findings", "check_results"):
                self.assertEqual(db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_tampered_previous_is_rejected_on_download_and_replay(self):
        report = self.run_xml(previous_raw=PREVIOUS)
        run_id = report["storage"]["run_id"]
        with self.store.connect() as db:
            db.execute("UPDATE run_references SET content=? WHERE run_id=?", (b"corrupted", run_id))
        with self.assertRaises(ValueError): self.store.artifact(run_id, "previous")
        with self.assertRaises(ValueError): replay(self.store, run_id)

    def test_legacy_package_remains_available_with_identical_hash(self):
        package = load_package(ROOT / "rules/releases/8011/1.0.0")
        self.assertEqual(package.hash, "78e2fd5fd3919f4490b0307131ee93edd45636c344fb2f1bcfd78802dede997b")
        report = self.run_xml(package=package, previous_raw=PREVIOUS)
        self.assertNotIn("previous_document", report)
        self.assertEqual(a001(report)["status"], "not_evaluated")

    def test_migration_preserves_existing_data(self):
        old = self.run_xml(package=load_package(ROOT / "rules/releases/8011/1.0.0"))
        with self.store.connect() as db:
            db.execute("DROP TABLE run_references")
            db.execute("PRAGMA user_version=1")
        migrated = Store(self.temp.name)
        self.assertEqual(migrated.report(old["storage"]["run_id"]), old)
        with migrated.connect() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(a001(self.run_xml(previous_raw=PREVIOUS))["status"], "passed")


if __name__ == "__main__":
    unittest.main()
