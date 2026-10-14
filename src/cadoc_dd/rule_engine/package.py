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

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PACKAGE = ROOT / "rules/releases/8011/1.0.0"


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
    try:
        manifest, rules = deepcopy(manifest), deepcopy(rules)
        contract = contract or json.loads((ROOT / "rules/engine.schema.json").read_text())
        Draft202012Validator(contract).validate({"manifest": manifest, "rules": rules})
        ids = set()
        probe = etree.XML(b'<documento><poupancaPorEsfera/><poupancaPorCnpj/></documento>').getroottree()
        for rule in rules:
            if rule["id"] in ids:
                raise PackageError(f"ID de regra duplicado: {rule['id']}")
            if not set(rule["depends_on"]).issubset(ids):
                raise PackageError(f"Dependência ausente ou fora de ordem: {rule['id']}")
            ids.add(rule["id"])
            for key in ("selector", "detail_selector"):
                if key in rule["parameters"]:
                    selector = rule["parameters"][key]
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
        catalog = catalog or json.loads((ROOT / "rules/catalogs/dimensions.json").read_text())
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
        return build_package(json.loads((directory / "manifest.json").read_text()),
                             json.loads((directory / "rules.json").read_text()))
    except (OSError, ValueError) as exc:
        raise PackageError(str(exc)) from exc


def from_snapshot(snapshot):
    return build_package(snapshot["manifest"], snapshot["rules"],
                         contract=snapshot["engine_contract"],
                         xsd_raw=base64.b64decode(snapshot["xsd_base64"], validate=True),
                         catalog=snapshot["dimension_catalog"])
