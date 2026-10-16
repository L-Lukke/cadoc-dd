"""Identificação sem execução e associação de documentos ao CADOC correto."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cadoc_dd.application.supporting_documents import inspect_document, requirements_for
from cadoc_dd.application.workflow import execute, replay
from cadoc_dd.ingestion.xml_reader import InputError
from cadoc_dd.persistence.store import Store
from cadoc_dd.rule_engine.package import builtin_packages, build_package, load_package

XML8011 = (ROOT / "examples/8011/8011_valido_202609.xml").read_bytes()
PREVIOUS = (ROOT / "examples/8011/8011_anterior_202608.xml").read_bytes()
XML4010 = (ROOT / "examples/4010/4010_valido_202609.xml").read_bytes()


class SupportingDocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packages, _ = builtin_packages()

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.batch = self.store.create_batch()

    def test_identification_and_requirements_follow_content_and_rules(self):
        for code, xml, count in [("8011", XML8011, 6), ("4010", XML4010, 13)]:
            with self.subTest(code=code):
                result = inspect_document(xml, self.packages)
                self.assertEqual(result["document_code"], code)
                self.assertEqual(result["status"], "identified")
                self.assertEqual(len(result["requirements"]), count)
                covered = {rid for item in result["requirements"] for rid in item["rule_ids"]}
                expected = {r["id"] for r in self.packages[code].rules if r["operator"] in ("external", "previous_balance")}
                self.assertEqual(covered, expected)
                self.assertEqual(result["requirements_catalog"]["version"], "1.0.0")
        previous = next(r for r in inspect_document(XML8011, self.packages)["requirements"] if r["id"] == "previous-xml")
        self.assertTrue(previous["automated"])
        self.assertEqual(previous["accept"], [".xml"])
        self.assertEqual(previous["expected_period"], "202608")

    def test_invalid_unsupported_and_wrong_package_do_not_invent_requirements(self):
        cases = [(b"<documento>", None, "invalid"),
                 (b'<!DOCTYPE documento><documento/>', None, "invalid"),
                 (XML8011.replace(b'"8011"', b'"9999"'), None, "unsupported"),
                 (XML8011, self.packages["4010"], "package_mismatch")]
        for raw, package, expected in cases:
            with self.subTest(expected=expected):
                result = inspect_document(raw, self.packages, package)
                self.assertEqual(result["status"], expected)
                self.assertEqual(result["requirements"], [])

    def test_non_utf8_inputs_identified_by_same_reader_as_engine(self):
        text = XML8011.decode()
        for declaration, codec in [("UTF-16", "utf-16"), ("ISO-8859-1", "latin-1"), ("EBCDIC-CP-US", "cp037")]:
            raw = text.replace('encoding="UTF-8"', f'encoding="{declaration}"').encode(codec)
            with self.subTest(codec=codec):
                self.assertEqual(inspect_document(raw, self.packages)["document_code"], "8011")

    def test_legacy_package_does_not_claim_automatic_comparison(self):
        package = load_package(ROOT / "rules/releases/8011/1.0.0")
        previous = next(r for r in requirements_for(package)["items"] if r["id"] == "previous-xml")
        self.assertFalse(previous["automated"])

    def test_added_external_rules_get_a_manual_document_field(self):
        package = self.packages["8011"]
        rules = deepcopy(package.rules)
        extra = deepcopy(next(r for r in rules if r["operator"] == "external"))
        extra.update(id="INTERNA-EVIDENCIA", title="Cadastro interno")
        rules.append(extra)
        changed = build_package({**package.manifest, "version": "1.2.0"}, rules)
        item = next(i for i in requirements_for(changed)["items"] if i["id"] == "rule-INTERNA-EVIDENCIA")
        self.assertEqual(item["label"], "Cadastro interno")
        self.assertFalse(item["automated"])

    def test_same_batch_does_not_mix_supporting_documents(self):
        receita = self.store.attach(self.batch, "receita.csv", b"cnpj\n00000000")
        cosif = self.store.attach(self.batch, "cosif.csv", b"conta\n1000000000")
        previous = self.store.attach(self.batch, "anterior.xml", PREVIOUS)
        report8011 = execute(self.store, XML8011, batch_id=self.batch, current_period="202610",
                             attachment_ids=[receita["id"], previous["id"]],
                             supporting_files={"cnpj-register": receita["id"], "previous-xml": previous["id"]})
        report4010 = execute(self.store, XML4010, batch_id=self.batch, current_period="202610",
                             attachment_ids=[cosif["id"]], supporting_files={"cosif": cosif["id"]})
        self.assertEqual([a["name"] for a in report8011["attachments"]], ["receita.csv"])
        self.assertEqual([a["name"] for a in report4010["attachments"]], ["cosif.csv"])
        self.assertEqual(next(r for r in report8011["results"] if r["id"] == "A001")["status"], "passed")
        self.assertEqual(next(r for r in report8011["results"] if r["id"] == "E002")["status"], "not_evaluated")
        self.assertEqual(next(r for r in report4010["results"] if r["id"] == "LOCAL4010-COSIF")["status"], "not_evaluated")
        run_id = report8011["storage"]["run_id"]
        pdf = PdfReader(BytesIO(self.store.artifact(run_id, "pdf")))
        text = "\n".join(page.extract_text() for page in pdf.pages)
        self.assertIn("Cadastro de CNPJs da Receita Federal", text)
        self.assertIn("receita.csv", text)
        self.assertNotIn("cosif.csv", text)
        repeated = replay(self.store, run_id)
        self.assertEqual(repeated["attachments"], report8011["attachments"])

    def test_bad_associations_and_wrong_batch_are_rejected(self):
        file = self.store.attach(self.batch, "base.csv", b"valor\n1")
        other = self.store.attach(self.store.create_batch(), "outra.csv", b"valor\n2")
        cases = [dict(attachment_ids=[other["id"]]), dict(attachment_ids="invalid"),
                 dict(attachment_ids=[file["id"]], supporting_files={"cosif": file["id"]}),
                 dict(attachment_ids=[], supporting_files={"cnpj-register": file["id"]}),
                 dict(attachment_ids=[file["id"]], supporting_files={"previous-xml": file["id"]}),
                 dict(attachment_ids=[file["id"]], supporting_files={"cnpj-register": file["id"], "operations": file["id"]})]
        for kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(InputError):
                execute(self.store, XML8011, batch_id=self.batch, **kwargs)
        self.assertEqual(self.store.history(), [])


if __name__ == "__main__":
    unittest.main()
