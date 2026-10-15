"""Operadores genéricos; campos, fórmulas, limites e fontes vêm do pacote JSON."""

from collections import Counter, defaultdict
from decimal import Decimal, localcontext
import re

from cadoc_dd.validation.xsd import validate_schema
from cadoc_dd.ingestion.periods import normalize_period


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


OPERATORS = {
    "non_empty": non_empty, "xml_parse": xml_parse, "declaration": declaration,
    "xsd": xsd, "attribute_pattern": attribute_pattern, "attribute_set": attribute_set,
    "unique": unique, "period": period, "balance": balance,
    "group_sum": group_sum, "external": external,
}
