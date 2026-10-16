"""Operadores genéricos; campos, fórmulas, limites e fontes vêm do pacote JSON."""

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import re

from cadoc_dd.validation.xsd import validate_schema
from cadoc_dd.ingestion.periods import normalize_period
from cadoc_dd.ingestion.reference import previous_period


class NotEvaluated(ValueError):
    pass


def issue(path, expected, observed, **extra):
    return {"path": path, "expected": str(expected), "observed": str(observed), **extra}


def nodes(ctx, selector):
    found = ctx.document.tree.xpath(selector)
    if not isinstance(found, list) or not found:
        raise NotEvaluated(f"Sem registros para {selector}.")
    return found


def path_of(ctx, node, attribute=None):
    path = ctx.document.tree.getpath(node)
    return f"{path}/@{attribute}" if attribute else path


def required_value(node, attribute):
    value = node.get(attribute)
    if value is None:
        raise NotEvaluated(f"Atributo {attribute} ausente.")
    return value


def non_empty(ctx, p):
    return [] if ctx.raw.strip() else [issue("/", "Arquivo não vazio", "Vazio")]


def xml_parse(ctx, p):
    return [] if ctx.document else [issue("/", "XML bem formado, sem DTD", ctx.parse_error)]


def declaration(ctx, p):
    actual = ctx.document.declaration.get(p["attribute"])
    allowed = p["allowed"]
    return [] if actual and actual.upper() in [v.upper() for v in allowed] else [issue("/xml-declaration", allowed, actual or "Ausente")]


def xsd(ctx, p):
    return validate_schema(ctx.package.schema, ctx.document.tree)


def attribute_pattern(ctx, p):
    failures = []
    for node in nodes(ctx, p["selector"]):
        value = node.get(p["attribute"], "")
        if not re.fullmatch(p["pattern"], value):
            failures.append(issue(path_of(ctx, node, p["attribute"]), p["description"], "Valor fora do formato"))
    return failures


def attribute_set(ctx, p):
    entries = nodes(ctx, p["selector"])
    actual = [n.get(p["attribute"]) for n in entries]
    expected = p["values"]
    return [] if Counter(actual) == Counter(expected) else [issue(p["selector"], "Uma ocorrência de cada valor: " + ", ".join(expected), "Conjunto ausente, repetido ou inválido")]


def unique(ctx, p):
    failures, seen = [], set()
    for node in nodes(ctx, p["selector"]):
        key = tuple(required_value(node, a) for a in p["attributes"])
        if key in seen:
            failures.append(issue(path_of(ctx, node), "Chave única", "Chave repetida"))
        seen.add(key)
    return failures


def period(ctx, p):
    failures = []
    for node in nodes(ctx, p["selector"]):
        actual = required_value(node, p["attribute"])
        try:
            comparable = normalize_period(actual, p.get("format", "YYYYMM"))
        except ValueError as exc:
            raise NotEvaluated("Competência inválida; comparação não executada.") from exc
        limit = ctx.current_period if p["limit"] == "$current_period" else p["limit"]
        valid = comparable >= limit if p["comparison"] == "gte" else comparable <= limit
        if not valid:
            failures.append(issue(path_of(ctx, node, p["attribute"]), f"{p['comparison']} {limit}", actual))
    return failures


def balance(ctx, p):
    failures = []
    with localcontext() as context:
        context.prec = 80
        for node in nodes(ctx, p["selector"]):
            expected = sum((Decimal(required_value(node, term["attribute"])) * Decimal(term["coefficient"]) for term in p["terms"]), Decimal(0))
            actual = Decimal(required_value(node, p["target"]))
            if abs(actual - expected) > Decimal(p["tolerance"]):
                failures.append(issue(path_of(ctx, node, p["target"]), expected, actual, difference=str(actual - expected)))
    return failures


def group_sum(ctx, p):
    failures = []
    with localcontext() as context:
        context.prec = 80
        totals = defaultdict(Decimal)
        for node in nodes(ctx, p["detail_selector"]):
            totals[required_value(node, p["key"])] += Decimal(required_value(node, p["attribute"]))
        for node in nodes(ctx, p["selector"]):
            expected = totals[required_value(node, p["key"])]
            actual = Decimal(required_value(node, p["attribute"]))
            if abs(actual - expected) > Decimal(p["tolerance"]):
                failures.append(issue(path_of(ctx, node, p["attribute"]), expected, actual, difference=str(actual - expected)))
    return failures


def external(ctx, p):
    raise NotEvaluated(p["reason"])


def previous_balance(ctx, p):
    reference = ctx.previous
    if reference is None or reference.document is None:
        raise NotEvaluated(ctx.report["previous_document"].get("parse_error") or
                           ctx.report["previous_document"]["selection"].get("reason") or
                           "Documento anterior indisponível para comparação.")
    current_root = ctx.document.tree.getroot()
    previous_root = reference.document.tree.getroot()
    for attribute in p["identity_attributes"]:
        if required_value(current_root, attribute) != required_value(previous_root, attribute):
            raise NotEvaluated(f"Documento anterior incompatível: {attribute} diferente.")
    try:
        expected_period = previous_period(required_value(current_root, p["period_attribute"]), p["period_format"])
        actual_period = normalize_period(required_value(previous_root, p["period_attribute"]), p["period_format"])
    except ValueError as exc:
        raise NotEvaluated("Competência inválida no par de documentos.") from exc
    if expected_period != actual_period:
        raise NotEvaluated(f"Competência anterior esperada: {expected_period}; informada: {actual_period}.")
    blocked = [rid for rid in p["previous_requires"] if ctx.previous_checks.get(rid) != "passed"]
    if blocked:
        raise NotEvaluated("Documento anterior não atende aos pré-requisitos: " + ", ".join(blocked))

    pairs, missing = [], 0
    for group in p["groups"]:
        def index(context):
            entries = {}
            for node in nodes(context, group["selector"]):
                key = tuple(required_value(node, attribute) for attribute in group["keys"])
                if key in entries:
                    raise NotEvaluated("Chaves duplicadas impedem a comparação entre competências.")
                entries[key] = node
            return entries

        current, previous = index(ctx), index(reference)
        for key in sorted(current.keys() ^ previous.keys()):
            missing += 1
            if len(ctx.unmatched_keys) < 100:
                ctx.unmatched_keys.append({"group": group["selector"], "key": dict(zip(group["keys"], key)),
                                           "missing_in": "previous" if key in current else "current"})
        pairs.append((group, current, previous))
    ctx.unmatched_count = missing
    if missing:
        raise NotEvaluated(f"Chaves sem correspondência entre competências: {missing}. Saldos ausentes não são considerados zero.")

    failures = []
    with localcontext() as context:
        context.prec = 80
        for group, current, previous in pairs:
            for key, node in current.items():
                actual = Decimal(required_value(node, p["current_attribute"]))
                expected = Decimal(required_value(previous[key], p["previous_attribute"]))
                difference = actual - expected
                failed = abs(difference) > Decimal(p["tolerance"])
                comparison = issue(path_of(ctx, node, p["current_attribute"]), expected, actual,
                                   previous_path=path_of(reference, previous[key], p["previous_attribute"]),
                                   key=dict(zip(group["keys"], key)), difference=str(difference),
                                   status="failed" if failed else "passed")
                ctx.comparison_count += 1
                if len(ctx.comparisons) < 100:
                    ctx.comparisons.append(comparison)
                if failed:
                    failures.append(comparison)
    return failures


OPERATORS = {
    "non_empty": non_empty, "xml_parse": xml_parse, "declaration": declaration,
    "xsd": xsd, "attribute_pattern": attribute_pattern, "attribute_set": attribute_set,
    "unique": unique, "period": period, "balance": balance,
    "group_sum": group_sum, "external": external, "previous_balance": previous_balance,
}
