"""Controles globais: evidências, falhas, configuração, persistência e reexecução."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from cadoc_dd.application.service import analyze, evaluate_rules
from cadoc_dd.application.workflow import execute, replay
from cadoc_dd.persistence.store import Store, ConflictError
from cadoc_dd.rule_engine.catalog import Catalog
from cadoc_dd.rule_engine.global_rules import GLOBAL_OPERATORS, build_global_package, load_global_package
from cadoc_dd.rule_engine.package import PackageError, load_package

XML4010 = (ROOT / 'examples/4010/4010_valido_202609.xml').read_bytes()
XML8011 = (ROOT / 'tests/fixtures/8011/exemplo_8011_v01.xml').read_bytes().replace(b'201903', b'202104')


class GlobalRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package = load_global_package()

    def evaluate(self, report, raw=XML4010):
        ctx = SimpleNamespace(raw=raw, report=report, observations=[])
        return {r['id']: r for r in evaluate_rules(ctx, self.package, 'global', GLOBAL_OPERATORS)}

    def test_global_checks_apply_to_both_cadocs_with_positive_evidence(self):
        for raw, local_count in [(XML4010, 22), (XML8011, 31)]:
            with self.subTest(local_count=local_count):
                report = analyze(raw, current_period='202610')
                self.assertEqual(report['summary']['rules'], local_count + 6)
                self.assertEqual(report['summaries']['global']['passed'], 6)
                self.assertEqual(report['summary']['failed'], 0)
                checks = [r for r in report['results'] if r['scope'] == 'global']
                self.assertEqual(len(checks), 6)
                for check in checks:
                    self.assertTrue(check['observations'])
                    self.assertEqual(check['occurrences'], 0)
                    self.assertEqual(check['evidence'], [])
                coverage = {d['id']: d for d in report['coverage']}
                self.assertEqual(coverage['integridade']['counts']['passed'], 3)
                self.assertEqual(coverage['integridade']['status'], 'partial')
                self.assertGreaterEqual(coverage['rastreabilidade']['counts']['passed'], 3)
                self.assertEqual(report['provenance']['report_origin'], 'CADOC DD')

    def test_hash_comparison_detects_changed_bytes(self):
        report = analyze(XML4010, current_period='202610')
        check = self.evaluate(report, XML4010 + b'\n')['GLOBAL-ARQUIVO-HASH']
        self.assertEqual(check['status'], 'failed')
        self.assertEqual(check['observations'], [])
        self.assertNotEqual(check['evidence'][0]['observed'], check['evidence'][0]['expected'])

    def test_missing_or_wrong_metadata_does_not_pass(self):
        original = analyze(XML4010, current_period='202610')
        mutations = [
            ('file', 'sha256', None, 'GLOBAL-ARQUIVO-HASH'),
            ('package', 'version', '99.0.0', 'GLOBAL-VERSOES'),
            ('global_package', 'id', None, 'GLOBAL-VERSOES'),
            ('provenance', 'report_origin', 'Outra plataforma', 'GLOBAL-ORIGEM'),
            ('provenance', 'entry_point', 'unknown', 'GLOBAL-ORIGEM'),
            ('file', 'name', '   ', 'GLOBAL-EXECUCAO'),
        ]
        for container, key, value, rule_id in mutations:
            with self.subTest(rule=rule_id, key=key):
                report = deepcopy(original)
                if value is None:
                    del report[container][key]
                else:
                    report[container][key] = value
                check = self.evaluate(report)[rule_id]
                self.assertEqual(check['status'], 'failed')
                self.assertGreater(check['occurrences'], 0)
        for path, rule_id in [('package', 'GLOBAL-PACOTE-HASH'), ('global_package', 'GLOBAL-REGRAS-GLOBAIS-HASH')]:
            report = deepcopy(original)
            report[path]['snapshot']['rules'][0]['title'] = 'Alterado'
            self.assertEqual(self.evaluate(report)[rule_id]['status'], 'failed')
        original['execution_id'] = ''
        self.assertEqual(self.evaluate(original)['GLOBAL-EXECUCAO']['status'], 'failed')

    def test_hash_success_does_not_approve_invalid_xml_or_unknown_document(self):
        for raw, conclusion in [(b'<documento>', 'inconsistencies'), (b'', 'inconsistencies'), (b'<documento codigoDocumento="9999"/>', 'unsupported_document')]:
            report = analyze(raw, current_period='202610')
            self.assertEqual(report['summaries']['global']['passed'], 6)
            self.assertEqual(report['conclusion'], conclusion)

    def test_invalid_global_contracts_are_rejected(self):
        for kind in ['operator', 'duplicate', 'dependency', 'pattern', 'parameter']:
            with self.subTest(kind=kind):
                rules = deepcopy(self.package.rules)
                if kind == 'operator': rules[0]['operator'] = 'exec'
                if kind == 'duplicate': rules.append(rules[0])
                if kind == 'dependency': rules[0]['depends_on'] = ['GLOBAL-MISSING']
                if kind == 'pattern': rules[3]['parameters']['checks'][0]['pattern'] = '['
                if kind == 'parameter': rules[0]['parameters']['recorded'] = '/etc/passwd'
                with self.assertRaises(PackageError):
                    build_global_package(self.package.manifest, rules)
        with self.assertRaises(PackageError):
            analyze(XML4010, global_package=load_package())
        with self.assertRaises(PackageError):
            analyze(XML4010, package=self.package)

    def test_external_rule_change_changes_result(self):
        rules = deepcopy(self.package.rules)
        origin = next(r for r in rules if r['id'] == 'GLOBAL-ORIGEM')
        origin['parameters']['checks'][0]['equals'] = 'Outra plataforma'
        origin['severity'] = 'warning'
        changed = build_global_package({**self.package.manifest, 'version': '1.1.0'}, rules)
        report = analyze(XML4010, global_package=changed, current_period='202610')
        self.assertEqual(report['summaries']['global']['failed'], 1)
        self.assertEqual(report['summary']['warnings'], 1)
        self.assertNotEqual(report['global_package']['sha256'], self.package.hash)

    def test_global_failure_changes_conclusion(self):
        report = analyze(XML4010, current_period='202610', entry_point='invalid')
        self.assertEqual(report['conclusion'], 'inconsistencies')
        self.assertEqual(report['summary']['failed'], 1)
        self.assertEqual(report['summaries']['cadoc']['failed'], 0)

    def test_additional_rule_can_read_document_identification(self):
        rules = deepcopy(self.package.rules)
        rules[-1]['parameters']['checks'].append({'path': 'file.document_code', 'pattern': '[0-9]{4}'})
        package = build_global_package({**self.package.manifest, 'version': '1.1.0'}, rules)
        for raw in [XML4010, XML8011]:
            report = analyze(raw, global_package=package, current_period='202610')
            self.assertEqual(report['summaries']['global']['passed'], 6)

    def test_global_package_is_versioned_persisted_and_replayed(self):
        with TemporaryDirectory() as directory:
            store = Store(directory)
            Catalog(store)
            first = execute(store, XML4010, current_period='202610', entry_point='gui')
            run_id = first['storage']['run_id']
            with patch('cadoc_dd.application.service.load_global_package', side_effect=AssertionError('Ler snapshot')):
                second = replay(Store(directory), run_id)
            self.assertEqual(first['global_package'], second['global_package'])
            self.assertEqual(first['summaries'], second['summaries'])
            self.assertEqual(first['provenance']['entry_point'], 'gui')
            self.assertEqual(second['provenance']['entry_point'], 'replay')
            self.assertNotEqual(first['execution_id'], second['execution_id'])
            self.assertEqual(first['execution_id'], first['storage']['run_id'])
            observation = next(r for r in second['results'] if r['id'] == 'GLOBAL-EXECUCAO')['observations'][0]
            self.assertEqual(observation['observed'], second['execution_id'])
            self.assertEqual(store.report(run_id), first)
            self.assertEqual(store.package(first['global_package']['sha256']).snapshot, self.package.snapshot)
            pdf = PdfReader(BytesIO(store.artifact(run_id, 'pdf')))
            text = '\n'.join(page.extract_text() for page in pdf.pages)
            for expected in ['Regras globais', 'Origem do relatório: CADOC DD', 'GLOBAL-ARQUIVO-HASH', first['global_package']['sha256']]:
                self.assertIn(expected, text)
            self.assertNotIn('Escopo e limitações', text)
            with store.connect() as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM findings WHERE run_id=? AND rule_id LIKE ?', (run_id, 'GLOBAL-%')).fetchone()[0], 0)
            altered = deepcopy(self.package.rules)
            altered[0]['title'] = 'Alteração'
            with self.assertRaises(ConflictError):
                store.register_package(build_global_package(self.package.manifest, altered))

    def test_global_draft_can_add_rules_without_removing_inherited_rules(self):
        with TemporaryDirectory() as directory:
            store = Store(directory)
            catalog = Catalog(store)
            draft = catalog.create(self.package.hash, '1.1.0')
            bad = deepcopy(draft['payload'])
            bad['rules'].pop()
            with self.assertRaises(ValueError):
                catalog.save(draft['id'], draft['revision'], bad)
            extra = deepcopy(self.package.rules[-1])
            extra.update(id='GLOBAL-TESTE-NOME', title='Nome de arquivo de teste')
            extra['parameters'] = {'checks': [{'path': 'file.name', 'equals': 'permitido.xml'}]}
            draft['payload']['rules'].append(extra)
            draft = catalog.save(draft['id'], draft['revision'], draft['payload'])
            result = catalog.publish(draft['id'], draft['revision'], 'Revisor fictício', 'Teste', True)
            package = store.package(result['hash'])
            for raw in [XML4010, XML8011]:
                report = execute(store, raw, current_period='202610', global_package=package, filename='diferente.xml')
                self.assertEqual(report['summaries']['global']['failed'], 1)
                self.assertEqual(report['conclusion'], 'inconsistencies')
                self.assertEqual(report['global_package']['version'], '1.1.0')


if __name__ == '__main__':
    unittest.main()
