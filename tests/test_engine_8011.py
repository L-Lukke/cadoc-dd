"""Casos de domínio, conflitos entre fontes e fronteiras de segurança do 8011."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cadoc_dd.application.service import analyze
from cadoc_dd.ingestion.xml_reader import InputError, MAX_BYTES, read_xml
from cadoc_dd.rule_engine.package import DEFAULT_PACKAGE, PackageError, load_package

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = (ROOT / "tests/fixtures/8011/exemplo_8011_v01.xml").read_bytes()
# A amostra original é preservada; somente o caso sintético usa competência coberta.
VALID = ORIGINAL.replace(b'"201903"', b'"202104"')


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package = load_package()

    def analyze(self, raw=VALID):
        result = analyze(raw, package=self.package, current_period="202610")
        self.assertEqual(result["summary"]["errors"], 0)
        return result, {r["id"]: r for r in result["results"]}

    def test_reference_example_is_outside_scope_but_balances_match(self):
        result, rules = self.analyze(ORIGINAL)
        self.assertEqual(result["conclusion"], "outside_package_scope")
        self.assertEqual(rules["LOCAL8011-VIGENCIA"]["status"], "failed")
        for code in ["VCRD4004", "E001", "E013", "E014", "E015", "E016", "E017", "E018"]:
            self.assertEqual(rules[code]["status"], "passed", code)

    def test_local_success_does_not_approve_external_checks(self):
        result, rules = self.analyze()
        self.assertEqual(result["conclusion"], "pending_evidence")
        self.assertEqual(result["summaries"]["cadoc"], {"rules":31,"passed":26,"failed":0,"not_evaluated":5,"errors":0,"warnings":0})
        self.assertEqual(rules["A001"]["severity"], "warning")
        self.assertEqual(result["file"]["sha256"], sha256(VALID).hexdigest())
        self.assertIn("rules", result["package"]["snapshot"])

    def test_one_cent_fails_balance_and_group_total_without_tolerance(self):
        _, rules = self.analyze(VALID.replace(b'saldoAtual="725109512.9"', b'saldoAtual="725109512.91"'))
        self.assertEqual(rules["E001"]["occurrences"], 1)
        self.assertEqual(rules["E018"]["occurrences"], 1)
        self.assertEqual(rules["E001"]["evidence"][0]["difference"], "0.01")
        self.assertIn("poupancaPorCnpj[1]", rules["E001"]["evidence"][0]["path"])

    def test_each_aggregation_uses_its_own_field(self):
        for code, field, value in [("E013", "saldoAnterior", "717283945.05"), ("E014", "resgates", "71728.39"), ("E015", "aplicacoes", "717283.95"), ("E016", "jurosIncorporados", "7172839.45"), ("E017", "ajustes", "7172.84")]:
            with self.subTest(code=code):
                _, rules = self.analyze(VALID.replace(f'{field}="{value}"'.encode(), f'{field}="0"'.encode()))
                self.assertEqual(rules[code]["status"], "failed")

    def test_cnpj_numeric_restriction_is_stricter_than_xsd(self):
        _, rules = self.analyze(VALID.replace(b'cnpj="00000000"', b'cnpj="ABCD1234"'))
        self.assertEqual(rules["VCRD4004"]["status"], "passed")
        self.assertEqual(rules["LOCAL8011-CNPJ-REMETENTE"]["status"], "failed")

    def test_cnpj_devedor_rejects_letters_and_wrong_length(self):
        for value in ("ABCD1234", "003944600", "0394460"):
            with self.subTest(value=value):
                _, rules = self.analyze(VALID.replace(b'cnpjDevedor="00394460"', f'cnpjDevedor="{value}"'.encode()))
                self.assertTrue(any(rules[k]["status"] == "failed" for k in ["VCRD4004", "LOCAL8011-CNPJ-DEVEDOR"]))

    def test_xsd_19_total_digits_overrides_spreadsheet_mask(self):
        _, rules = self.analyze(VALID.replace(b'ajustes="7172.84"', b'ajustes="1234567890123456789.12"'))
        self.assertEqual(rules["VCRD4004"]["status"], "failed")
        self.assertEqual(rules["E001"]["status"], "not_evaluated")

    def test_max_two_fraction_digits_even_when_xsd_normalizes_zero(self):
        _, rules = self.analyze(VALID.replace(b'ajustes="7172.84"', b'ajustes="7172.840"'))
        self.assertEqual(rules["LOCAL8011-DECIMAL-AJUSTES"]["status"], "failed")

    def test_negative_adjustments_and_exact_decimal_arithmetic(self):
        raw = VALID.replace(b'ajustes="7172.84"', b'ajustes="-7172.84"').replace(b'saldoAtual="725109512.9"', b'saldoAtual="725095167.22"')
        raw = raw.replace(b'ajustes="12345.67"', b'ajustes="-2000.01"').replace(b'saldoAtual="1248037025.8"', b'saldoAtual="1248022680.12"')
        _, rules = self.analyze(raw)
        for code in ["VCRD4004", "E001", "E017", "E018"]:
            self.assertEqual(rules[code]["status"], "passed", code)

    def test_duplicate_esfera_not_caught_by_count_only(self):
        raw = VALID.replace(b'esfera="govEstaduais"', b'esfera="govFederal"', 1)
        _, rules = self.analyze(raw)
        self.assertEqual(rules["VCRD4004"]["status"], "passed")
        self.assertEqual(rules["LOCAL8011-ESFERAS"]["status"], "failed")
        self.assertEqual(rules["E013"]["status"], "not_evaluated")

    def test_duplicate_cnpj_prevents_ambiguous_aggregations(self):
        _, rules = self.analyze(VALID.replace(b'cnpjDevedor="46393500"', b'cnpjDevedor="00394460"'))
        self.assertEqual(rules["LOCAL8011-CNPJ-UNICO"]["status"], "failed")
        self.assertEqual(rules["E013"]["status"], "not_evaluated")

    def test_missing_attribute_blocks_arithmetic(self):
        _, rules = self.analyze(VALID.replace(b' ajustes="7172.84"', b''))
        self.assertEqual(rules["VCRD4004"]["status"], "failed")
        self.assertEqual(rules["E001"]["status"], "not_evaluated")

    def test_document_code_and_future_period(self):
        _, rules = self.analyze(VALID.replace(b'"8011"', b'"8012"'))
        self.assertEqual(rules["VCRD0003"]["status"], "failed")
        self.assertEqual(rules["E001"]["status"], "not_evaluated")
        _, rules = self.analyze(VALID.replace(b'"202104"', b'"202611"'))
        self.assertEqual(rules["VCRD3002"]["status"], "failed")

    def test_invalid_month(self):
        _, rules = self.analyze(VALID.replace(b'"202104"', b'"202113"'))
        self.assertEqual(rules["VCRD1004"]["status"], "failed")
        self.assertEqual(rules["VCRD3002"]["status"], "not_evaluated")

    def test_declaration_is_required(self):
        _, rules = self.analyze(VALID.split(b'?>', 1)[1])
        self.assertEqual(rules["VCRD0028"]["status"], "failed")
        self.assertEqual(rules["VCRD0002"]["status"], "failed")

    def test_dictionary_encoding_list_overrides_literal_example(self):
        for name, codec in [("UTF-8", "utf-8"), ("UTF-16", "utf-16"), ("ISO-8859-1", "latin-1"), ("US-ASCII", "ascii"), ("EBCDIC-CP-US", "cp037")]:
            with self.subTest(encoding=name):
                raw = VALID.decode().replace('encoding="UTF-8"', f'encoding="{name}"').encode(codec)
                _, rules = self.analyze(raw)
                self.assertEqual(rules["VCRD0001"]["status"], "passed")
                self.assertEqual(rules["VCRD0002"]["status"], "passed")
                self.assertEqual(rules["E001"]["status"], "passed")

    def test_unsupported_but_parseable_encoding(self):
        _, rules = self.analyze(VALID.replace(b'UTF-8', b'windows-1252'))
        self.assertEqual(rules["VCRD0002"]["status"], "failed")

    def test_empty_and_malformed_xml(self):
        _, rules = self.analyze(b'')
        self.assertEqual(rules["VCRD1005"]["status"], "failed")
        _, rules = self.analyze(b'<documento>')
        self.assertEqual(rules["VCRD0001"]["status"], "failed")
        self.assertEqual(rules["E001"]["status"], "not_evaluated")

    def test_dtd_entities_and_utf16_do_not_read_external_resources(self):
        text = '<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE documento [<!ENTITY x SYSTEM "file:///etc/passwd">]><documento>&x;</documento>'
        for raw in [text.encode(), text.replace('UTF-8', 'UTF-16').encode('utf-16')]:
            _, rules = self.analyze(raw)
            self.assertEqual(rules["VCRD0001"]["status"], "failed")
            self.assertNotIn("root:", json.dumps(rules))

    def test_size_limit(self):
        with self.assertRaises(InputError):
            analyze(b' ' * (MAX_BYTES + 1), package=self.package)

    def test_invalid_current_period(self):
        with self.assertRaises(InputError):
            analyze(VALID, package=self.package, current_period="202600")

    def test_unknown_operator_invalid_parameter_and_duplicate_ids_are_rejected(self):
        for mutation in ["operator", "parameter", "duplicate", "hash"]:
            with self.subTest(mutation=mutation), TemporaryDirectory() as tmp:
                manifest = deepcopy(self.package.manifest)
                rules = deepcopy(self.package.rules)
                if mutation == "operator": rules[0]["operator"] = "eval"
                if mutation == "parameter": rules[0]["parameters"] = {"python": "bad"}
                if mutation == "duplicate": rules.append(rules[0])
                if mutation == "hash": manifest["xsd"]["sha256"] = "0" * 64
                Path(tmp, "manifest.json").write_text(json.dumps(manifest))
                Path(tmp, "rules.json").write_text(json.dumps(rules))
                with self.assertRaises(PackageError): load_package(tmp)

    def test_changed_external_rule_changes_execution(self):
        with TemporaryDirectory() as tmp:
            rules = deepcopy(self.package.rules)
            next(r for r in rules if r["id"] == "E001")["parameters"]["tolerance"] = "1"
            Path(tmp, "manifest.json").write_text(json.dumps(self.package.manifest))
            Path(tmp, "rules.json").write_text(json.dumps(rules))
            package = load_package(tmp)
            result = analyze(VALID.replace(b'saldoAtual="725109512.9"', b'saldoAtual="725109512.91"'), package=package)
            self.assertEqual(next(r for r in result["results"] if r["id"]=="E001")["status"], "passed")
            self.assertNotEqual(package.hash, self.package.hash)


if __name__ == "__main__":
    unittest.main()
