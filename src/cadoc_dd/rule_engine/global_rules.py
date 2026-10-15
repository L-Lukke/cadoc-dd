"""Pacotes globais e operadores declarativos sobre metadados da execução."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator

from cadoc_dd.rule_engine.package import ROOT, Package, PackageError, canonical, digest
from cadoc_dd.rule_engine.operators import issue


def build_global_package(manifest, rules, *, contract=None, catalog=None):
    try:
        manifest, rules = deepcopy(manifest), deepcopy(rules)
        contract = deepcopy(contract) if contract is not None else json.loads((ROOT / 'rules/global.schema.json').read_text(encoding='utf-8'))
        Draft202012Validator(contract).validate({'manifest': manifest, 'rules': rules})
        ids = set()
        for rule in rules:
            if rule['operator'] not in GLOBAL_OPERATORS:
                raise PackageError('Operador global não suportado.')
            if rule['id'] in ids or not set(rule['depends_on']).issubset(ids):
                raise PackageError('ID duplicado ou dependência global ausente/fora de ordem.')
            ids.add(rule['id'])
            for check in rule['parameters'].get('checks', []):
                if 'pattern' in check:
                    re.compile(check['pattern'])
        catalog = deepcopy(catalog) if catalog is not None else json.loads((ROOT / 'rules/catalogs/dimensions.json').read_text(encoding='utf-8'))
        snapshot = {'manifest': manifest, 'rules': rules, 'engine_contract': contract, 'dimension_catalog': catalog}
        return Package(manifest, rules, None, snapshot, digest(canonical(snapshot).encode('utf-8')))
    except PackageError:
        raise
    except Exception as exc:
        raise PackageError(f'Pacote global inválido: {str(exc).splitlines()[0]}') from exc


def load_global_package(directory=None):
    if directory is None:
        registry = json.loads((ROOT / 'rules/packages.json').read_text(encoding='utf-8'))
        directory = (ROOT / registry['global']).resolve()
        if not directory.is_relative_to(ROOT / 'rules/releases'):
            raise PackageError('Pacote global deve estar na pasta rules/releases.')
    directory = Path(directory)
    try:
        return build_global_package(json.loads((directory / 'manifest.json').read_text(encoding='utf-8')),
                                    json.loads((directory / 'rules.json').read_text(encoding='utf-8')))
    except (OSError, ValueError) as exc:
        raise PackageError(str(exc)) from exc


def metadata(report, path):
    value = report
    for part in path.split('.'):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


def metadata_digest(ctx, parameters):
    content_path = parameters['content']
    value = ctx.raw if content_path == 'input' else metadata(ctx.report, content_path)
    if value is None:
        return [issue(content_path, 'Conteúdo disponível para hash', 'Ausente')]
    raw = value if content_path == 'input' else canonical(value).encode('utf-8')
    expected = sha256(raw).hexdigest()
    actual = metadata(ctx.report, parameters['recorded'])
    evidence = issue(parameters['recorded'], expected, actual if actual is not None else 'Ausente')
    if actual != expected:
        return [evidence]
    ctx.observations.append(evidence)
    return []


def metadata_check(ctx, parameters):
    failures = []
    for check in parameters['checks']:
        actual = metadata(ctx.report, check['path'])
        if 'pattern' in check:
            expected = check['pattern']
            valid = isinstance(actual, str) and re.fullmatch(expected, actual) is not None
        else:
            expected = metadata(ctx.report, check['equals_path']) if 'equals_path' in check else check['equals']
            valid = actual is not None and expected is not None and type(actual) is type(expected) and actual == expected
        evidence = issue(check['path'], expected, actual if actual is not None else 'Ausente')
        (ctx.observations if valid else failures).append(evidence)
    return failures


GLOBAL_OPERATORS = {'metadata_digest': metadata_digest, 'metadata_check': metadata_check}
