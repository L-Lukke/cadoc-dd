"""Regras do 4010 derivadas do PDF e XSD fornecidos, sem presumir dados externos."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from cadoc_dd.application.service import analyze
from cadoc_dd.application.workflow import execute, replay
from cadoc_dd.persistence.store import Store
from cadoc_dd.rule_engine.catalog import Catalog
from cadoc_dd.rule_engine.package import build_package, load_package, from_snapshot, PackageError, digest

XML = (ROOT / "examples/4010/4010_valido_202609.xml").read_bytes()


class Engine4010Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package = load_package(ROOT / "rules/releases/4010/1.0.0")

    def run_xml(self, raw=XML):
        report = analyze(raw, package=self.package, current_period="202610")
        self.assertEqual(report["summary"]["errors"], 0)
        return report, {rule["id"].removeprefix("LOCAL4010-"): rule for rule in report["results"]}

    def test_example_and_automatic_selection(self):
        report = analyze(XML, current_period="202610")
        self.assertEqual(report["file"]["period"], "2026-09")
        self.assertEqual(report["layout"], "v1")
        self.assertEqual(report["applicability"], "in_scope")
        self.assertEqual(report["package"]["id"], "cadoc-4010-v1")
        self.assertEqual(report["summaries"]["cadoc"], {"rules": 22, "passed": 14, "failed": 0, "not_evaluated": 8, "errors": 0, "warnings": 0})
        self.assertEqual(report["conclusion"], "pending_evidence")

    def test_alphanumeric_cnpj_and_substitution_are_locally_accepted(self):
        report, rules = self.run_xml(XML.replace(b'99999999', b'AB12cd34').replace(b'tipoRemessa="I"', b'tipoRemessa="S"'))
        self.assertEqual(report["summary"]["failed"], 0)
        self.assertEqual(rules["HISTORICO-REMESSA"]["status"], "not_evaluated")

    def test_period_boundaries_and_future(self):
        for period, expected in [('2025-01', 'pending_evidence'), ('2024-12', 'outside_package_scope'), ('2026-10', 'pending_evidence'), ('2026-11', 'inconsistencies'), ('202601', 'inconsistencies'), ('2026-13', 'inconsistencies'), ('2026-09Z', 'inconsistencies')]:
            with self.subTest(period=period):
                report, rules = self.run_xml(XML.replace(b'2026-09', period.encode()))
                self.assertEqual(report['conclusion'], expected)
                if period == '2024-12':
                    self.assertEqual(rules['VIGENCIA']['status'], 'failed')
                if period == '2026-11':
                    self.assertEqual(rules['COMPETENCIA-FUTURA']['status'], 'failed')

    def test_document_4016_is_not_claimed_as_supported(self):
        report, _ = self.run_xml(XML.replace(b'codigoDocumento="4010"', b'codigoDocumento="4016"'))
        self.assertEqual(report['conclusion'], 'unsupported_document')
        self.assertIsNone(report['layout'])
        automatic = analyze(XML.replace(b'codigoDocumento="4010"', b'codigoDocumento="4016"'))
        self.assertEqual(automatic['conclusion'], 'unsupported_document')

    def test_account_codes_must_have_ten_digits_without_padding(self):
        for code in ['10000000', '10000000090', '100000000A', ' 1000000009', '+1000000009']:
            with self.subTest(code=code):
                _, rules = self.run_xml(XML.replace(b'1000000009', code.encode()))
                self.assertEqual(rules['CONTA']['status'], 'failed')

    def test_duplicate_accounts_fail_key_and_explicit_rule(self):
        _, rules = self.run_xml(XML.replace(b'1100000002', b'1000000009'))
        self.assertEqual(rules['XSD']['status'], 'failed')
        self.assertEqual(rules['CONTA-UNICA']['status'], 'failed')

    def test_balance_strict_intersection(self):
        for value in ['0.00', '0.01', '9999999999999999.99']:
            with self.subTest(value=value):
                report, _ = self.run_xml(XML.replace(b'99.99', value.encode()))
                self.assertEqual(report['summary']['failed'], 0)
        for value in ['-0.01', '+1.00', '1', '1.0', '1.000', '1,00', '1e2', '10000000000000000.00', ' 1.00']:
            with self.subTest(value=value):
                _, rules = self.run_xml(XML.replace(b'99.99', value.encode()))
                self.assertEqual(rules['SALDO']['status'], 'failed')
        _, rules = self.run_xml(XML.replace(b'99.99', b'-0.01'))
        self.assertEqual(rules['XSD']['status'], 'passed')
        self.assertEqual(rules['SALDO']['status'], 'failed')

    def test_missing_fields_empty_accounts_and_unknown_tags(self):
        for old, new in [(b' tipoRemessa="I"', b''), (b'tipoRemessa="I"', b'tipoRemessa="X"'), (b' cnpj="99999999"', b''), (b'saldo="99.99"', b''), (b'<contas>', b'<contas><extra/>'), (b'documento', b'outro')]:
            with self.subTest(old=old, new=new):
                report, rules = self.run_xml(XML.replace(old, new))
                self.assertEqual(report['conclusion'], 'inconsistencies')
                self.assertEqual(rules['XSD']['status'], 'failed')
        empty = XML[:XML.index(b'<contas>')] + b'<contas/></documento>'
        report, rules = self.run_xml(empty)
        self.assertEqual(rules['XSD']['status'], 'failed')
        self.assertEqual(report['conclusion'], 'inconsistencies')

    def test_utf8_declaration_required_and_unsafe_xml_rejected(self):
        for raw in [XML.replace(b'UTF-8', b'ISO-8859-1'), XML[XML.index(b'\n') + 1:]]:
            _, rules = self.run_xml(raw)
            self.assertEqual(rules['ENCODING']['status'], 'failed')
        _, rules = self.run_xml(XML.replace(b'<documento ', b'<!DOCTYPE documento [<!ENTITY x SYSTEM "file:///etc/passwd">]><documento ', 1))
        self.assertEqual(rules['XML']['status'], 'failed')

    def test_snapshot_and_source_hashes(self):
        self.assertEqual(from_snapshot(self.package.snapshot).hash, self.package.hash)
        for source in self.package.manifest['sources']:
            self.assertEqual(digest((ROOT / source['path']).read_bytes()), source['sha256'])
        self.assertEqual(load_package(ROOT / 'rules/releases/8011/1.0.0').hash, '78e2fd5fd3919f4490b0307131ee93edd45636c344fb2f1bcfd78802dede997b')
        invalid = deepcopy(self.package.rules)
        next(r for r in invalid if r['operator'] == 'period')['parameters']['format'] = 'DD-MM-YYYY'
        with self.assertRaises(PackageError):
            build_package(self.package.manifest, invalid)

    def test_pdf_history_replay_and_rule_publication(self):
        with TemporaryDirectory() as directory:
            store = Store(directory)
            catalog = Catalog(store)
            report = execute(store, XML, filename='validação-4010.xml', current_period='202610')
            run_id = report['storage']['run_id']
            reopened = Store(directory)
            pdf = PdfReader(BytesIO(reopened.artifact(run_id, 'pdf')))
            text = '\n'.join(page.extract_text() for page in pdf.pages)
            for expected in ['cadoc-4010-v1', '2026-09', 'validação-4010.xml', 'LOCAL4010-COSIF']:
                self.assertIn(expected, text)
            self.assertIn('4010', pdf.metadata.title)
            self.assertIn('Impacto se falhar', text)
            self.assertIn('Bloqueante', text)
            self.assertIn('com inconsistência: 0', text)
            self.assertIn('erros técnicos: 0', text)
            self.assertNotRegex(text, r'\berror\b')
            self.assertNotIn('8011', text)
            self.assertNotIn('Ã', text)
            repeated = replay(reopened, run_id)
            self.assertEqual([{k: v for k, v in r.items() if k != 'observations'} for r in report['results']],
                             [{k: v for k, v in r.items() if k != 'observations'} for r in repeated['results']])
            self.assertEqual(report['package'], repeated['package'])
            draft = catalog.create(self.package.hash, '1.1.0')
            addition = deepcopy(draft['payload']['rules'][6])
            addition.update(id='TESTE-4010-CNPJ', title='Condição sintética de teste')
            addition['parameters'].update(pattern='12345678')
            draft['payload']['rules'].append(addition)
            draft = catalog.save(draft['id'], draft['revision'], draft['payload'])
            published = catalog.publish(draft['id'], draft['revision'], 'Revisor fictício', 'Teste local', True)
            result = execute(store, XML, package=store.package(published['hash']), current_period='202610')
            self.assertEqual(result['summary']['failed'], 1)
            self.assertEqual(result['package']['snapshot']['manifest']['cadoc'], '4010')


if __name__ == '__main__':
    unittest.main()
