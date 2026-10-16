"""Contratos e snapshots autossuficientes de pacotes declarativos."""

import base64
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator
from lxml import etree
from cadoc_dd.validation.xsd import compile_schema
from cadoc_dd.ingestion.xml_reader import InputError, read_xml
from cadoc_dd.rule_engine.operators import OPERATORS

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PACKAGE = ROOT / "rules/releases/8011/1.1.0"
CONTRACTS = {"2.0.0": "engine.schema.json", "3.0.0": "engine-v3.schema.json", "4.0.0": "engine-v4.schema.json"}


class PackageError(ValueError):
    pass


def digest(raw):
    return sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@dataclass
class Package:
    manifest: dict
    rules: list
    schema: object
    snapshot: dict
    hash: str


def build_package(manifest, rules, *, contract=None, xsd_raw=None, catalog=None):
    """Valida antes da execução; pode reconstruir somente a partir do snapshot."""
    if manifest.get("scope") == "global":
        from cadoc_dd.rule_engine.global_rules import build_global_package
        return build_global_package(manifest, rules, contract=contract, catalog=catalog)
    try:
        manifest, rules = deepcopy(manifest), deepcopy(rules)
        contract = contract or json.loads((ROOT / "rules" / CONTRACTS[manifest["schema_version"]]).read_text(encoding="utf-8"))
        Draft202012Validator(contract).validate({"manifest": manifest, "rules": rules})
        ids = set()
        probe = etree.XML(b'<documento><poupancaPorEsfera/><poupancaPorCnpj/></documento>').getroottree()
        for rule in rules:
            if rule["operator"] not in OPERATORS:
                raise PackageError(f"Operador não suportado: {rule['operator']}")
            if rule["id"] in ids:
                raise PackageError(f"ID de regra duplicado: {rule['id']}")
            if not set(rule["depends_on"]).issubset(ids):
                raise PackageError(f"Dependência ausente ou fora de ordem: {rule['id']}")
            if rule["operator"] == "previous_balance":
                required = set(rule["parameters"]["previous_requires"])
                if not required.issubset(ids):
                    raise PackageError("Pré-requisito do documento anterior ausente ou fora de ordem.")
                by_id = {r["id"]: r for r in rules if r["id"] in ids}
                pending = list(required)
                while pending:
                    item = by_id[pending.pop()]
                    if item["operator"] in {"previous_balance", "external"}:
                        raise PackageError("Pré-requisitos do documento anterior devem ser verificações locais.")
                    for dependency in item["depends_on"]:
                        if dependency not in required:
                            required.add(dependency)
                            pending.append(dependency)
            ids.add(rule["id"])
            parameter_sets = [rule["parameters"], *rule["parameters"].get("groups", [])]
            for parameters in parameter_sets:
                for key in ("selector", "detail_selector"):
                    if key not in parameters:
                        continue
                    selector = parameters[key]
                    if re.search(r"(?:^|/)\s*@|attribute::|namespace::|\b(?:text|comment|processing-instruction)\s*\(", selector):
                        raise PackageError("Seletores devem retornar elementos, não atributos ou texto.")
                    expression = etree.XPath(selector, regexp=False)
                    selected = expression(probe)
                    if not isinstance(selected, list) or any(not isinstance(n, etree._Element) for n in selected):
                        raise PackageError("Seletores devem retornar elementos XML.")
            if "pattern" in rule["parameters"]:
                re.compile(rule["parameters"]["pattern"])
        if xsd_raw is None:
            schema_path = (ROOT / manifest["xsd"]["path"]).resolve()
            if not schema_path.is_relative_to(ROOT / "schemas"):
                raise PackageError("XSD deve estar na pasta schemas do projeto.")
            xsd_raw = schema_path.read_bytes()
        if digest(xsd_raw) != manifest["xsd"]["sha256"]:
            raise PackageError("Hash do XSD difere do manifesto.")
        schema = compile_schema(xsd_raw)
        catalog = catalog or json.loads((ROOT / "rules/catalogs/dimensions.json").read_text(encoding="utf-8"))
        snapshot = {"manifest": manifest, "rules": rules, "engine_contract": contract,
                    "xsd_base64": base64.b64encode(xsd_raw).decode(), "dimension_catalog": catalog}
        return Package(manifest, rules, schema, snapshot, digest(canonical(snapshot).encode()))
    except PackageError:
        raise
    except Exception as exc:
        raise PackageError(f"Pacote inválido: {str(exc).splitlines()[0]}") from exc


def load_package(directory=DEFAULT_PACKAGE):
    try:
        directory = Path(directory)
        return build_package(json.loads((directory / "manifest.json").read_text(encoding="utf-8")),
                             json.loads((directory / "rules.json").read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise PackageError(str(exc)) from exc


def from_snapshot(snapshot):
    if snapshot["manifest"].get("scope") == "global":
        return build_package(snapshot["manifest"], snapshot["rules"], contract=snapshot["engine_contract"],
                             catalog=snapshot["dimension_catalog"])
    return build_package(snapshot["manifest"], snapshot["rules"],
                         contract=snapshot["engine_contract"],
                         xsd_raw=base64.b64decode(snapshot["xsd_base64"], validate=True),
                         catalog=snapshot["dimension_catalog"])


def builtin_packages():
    """Pacotes padrão por documento, cadastrados fora do código."""
    registry = json.loads((ROOT / "rules/packages.json").read_text(encoding="utf-8"))
    packages = {}
    for code, relative in registry["packages"].items():
        directory = (ROOT / relative).resolve()
        if not directory.is_relative_to(ROOT / "rules/releases"):
            raise PackageError("Pacotes devem estar na pasta rules/releases.")
        package = load_package(directory)
        if package.manifest["cadoc"] != code:
            raise PackageError("CADOC do pacote difere do registro.")
        packages[code] = package
    if registry["default"] not in packages:
        raise PackageError("Pacote padrão não cadastrado.")
    return packages, registry["default"]


def select_package(raw, packages=None, default=None):
    if packages is None:
        packages, default = builtin_packages()
    try:
        document = read_xml(raw)
        code = document.tree.getroot().get("codigoDocumento")
    except (InputError, UnicodeError):
        code = None
    # Mantém um diagnóstico persistível para XML inválido ou documento desconhecido.
    return packages.get(code, packages[default])
