"""Motor puro; a camada de workflow persiste e gera o PDF."""

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import re
from types import SimpleNamespace
from uuid import uuid4

from cadoc_dd.ingestion.xml_reader import InputError, MAX_BYTES, read_xml
from cadoc_dd.ingestion.periods import normalize_period
from cadoc_dd.ingestion.reference import PreviousInput
from cadoc_dd.rule_engine.operators import NotEvaluated, OPERATORS
from cadoc_dd.rule_engine.package import PackageError, digest, select_package
from cadoc_dd.rule_engine.global_rules import GLOBAL_OPERATORS, load_global_package

ENGINE_VERSION = "1.3.0"
MAX_EVIDENCE_PER_RULE = 100


@dataclass
class Context:
    raw: bytes
    document: object
    parse_error: str | None
    package: object
    current_period: str
    report: dict = field(default_factory=dict)
    observations: list = field(default_factory=list)
    previous: object = None
    previous_checks: dict = field(default_factory=dict)
    comparisons: list = field(default_factory=list)
    comparison_count: int = 0
    unmatched_keys: list = field(default_factory=list)
    unmatched_count: int = 0


def evaluate_rules(ctx, package, scope, operators):
    results, by_id = [], {}
    for rule in package.rules:
        result = {key: rule[key] for key in ("id", "version", "title", "severity", "dimension", "dama_area", "sources")}
        result.update(scope=scope, package_id=package.manifest["id"], package_version=package.manifest["version"],
                      status="passed", message=rule["message"], occurrences=0, evidence=[])
        ctx.observations = []
        ctx.comparisons, ctx.unmatched_keys = [], []
        ctx.comparison_count = ctx.unmatched_count = 0
        blocked = [rid for rid in rule["depends_on"] if by_id[rid]["status"] != "passed"]
        if blocked:
            result.update(status="not_evaluated", message="Pré-requisitos não atendidos: " + ", ".join(blocked))
        else:
            try:
                operator = operators.get(rule["operator"])
                if operator is None:
                    raise PackageError(f"Operador não suportado: {rule['operator']}")
                evidence = operator(ctx, rule["parameters"])
                if evidence:
                    result.update(status="failed", occurrences=len(evidence), evidence=evidence[:MAX_EVIDENCE_PER_RULE])
            except NotEvaluated as exc:
                result.update(status="not_evaluated", message=str(exc))
            except PackageError:
                raise
            except Exception:
                result.update(status="error", message="Erro de execução da regra; nenhuma aprovação foi atribuída.")
        if scope == "global":
            result["observations"] = ctx.observations
        if rule["operator"] == "previous_balance":
            result.update(comparisons=ctx.comparisons, comparison_count=ctx.comparison_count,
                          comparisons_truncated=ctx.comparison_count > len(ctx.comparisons),
                          unmatched_keys=ctx.unmatched_keys, unmatched_count=ctx.unmatched_count,
                          unmatched_truncated=ctx.unmatched_count > len(ctx.unmatched_keys))
        result["evidence_truncated"] = result["occurrences"] > len(result["evidence"])
        results.append(result)
        by_id[rule["id"]] = result
    return results


def summarize(results):
    counts = Counter(r["status"] for r in results)
    return {"rules": len(results), "passed": counts["passed"], "failed": counts["failed"], "not_evaluated": counts["not_evaluated"], "errors": counts["error"], "warnings": sum(r["status"] == "failed" and r["severity"] == "warning" for r in results)}


def analyze(raw: bytes, *, filename="documento.xml", package=None, current_period=None, global_package=None, entry_point="engine", previous=None):
    if len(raw) > MAX_BYTES:
        raise InputError("Arquivo acima de 25 MB.")
    package = package or select_package(raw)
    global_package = global_package or load_global_package()
    if package.manifest.get("scope") == "global" or global_package.manifest.get("scope") != "global":
        raise PackageError("Pacote incompatível com a seleção CADOC/global.")
    if {r["id"] for r in package.rules} & {r["id"] for r in global_package.rules}:
        raise PackageError("IDs de regras globais e do CADOC não podem coincidir.")
    current_period = current_period or date.today().strftime("%Y%m")
    if not re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", current_period):
        raise InputError("Competência corrente deve usar AAAAMM com mês válido.")
    document, parse_error = None, None
    try:
        document = read_xml(raw)
    except (InputError, UnicodeError) as exc:
        parse_error = str(exc) if isinstance(exc, InputError) else "Codificação inválida."
    ctx = Context(raw, document, parse_error, package, current_period)
    metadata = {}
    if document:
        root = document.tree.getroot()
        metadata = {"root": root.tag, "period": root.get("dataBase"), "document_code": root.get("codigoDocumento"), "reporter": root.get("cnpj")}
    report = {
        "engine_version": ENGINE_VERSION,
        "execution_id": uuid4().hex,
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "provenance": {"report_origin": "CADOC DD", "entry_point": entry_point},
        "file": {"name": filename, "bytes": len(raw), "sha256": digest(raw), **metadata},
        "context": {"current_period": current_period},
        "package": {"id": package.manifest["id"], "version": package.manifest["version"], "status": package.manifest["status"], "sha256": package.hash, "snapshot": package.snapshot},
        "global_package": {"id": global_package.manifest["id"], "version": global_package.manifest["version"], "status": global_package.manifest["status"], "sha256": global_package.hash, "snapshot": global_package.snapshot},
    }
    ctx.report = report
    cross_rules = [rule for rule in package.rules if rule["operator"] == "previous_balance"]
    if cross_rules:
        previous = previous or PreviousInput()
        reference_info = {"selection": previous.selection, "file": None, "checks": []}
        report["previous_document"] = reference_info
        if previous.raw is not None:
            if len(previous.raw) > MAX_BYTES:
                raise InputError("Documento anterior acima de 25 MB.")
            reference_info["file"] = {"name": previous.filename, "bytes": len(previous.raw), "sha256": digest(previous.raw)}
            prior_document, prior_error = None, None
            try:
                prior_document = read_xml(previous.raw)
            except (InputError, UnicodeError) as exc:
                prior_error = str(exc) if isinstance(exc, InputError) else "Codificação inválida."
                reference_info["parse_error"] = "Documento anterior: " + prior_error
            if prior_document:
                root = prior_document.tree.getroot()
                reference_info["file"].update(period=root.get("dataBase"), document_code=root.get("codigoDocumento"), reporter=root.get("cnpj"))
            reference = Context(previous.raw, prior_document, prior_error, package, current_period)
            required = {rid for rule in cross_rules for rid in rule["parameters"]["previous_requires"]}
            by_id = {rule["id"]: rule for rule in package.rules}
            pending = list(required)
            while pending:
                for rid in by_id[pending.pop()]["depends_on"]:
                    if rid not in required:
                        required.add(rid)
                        pending.append(rid)
            prior_package = SimpleNamespace(manifest=package.manifest, rules=[rule for rule in package.rules if rule["id"] in required])
            checks = evaluate_rules(reference, prior_package, "cadoc", OPERATORS)
            reference_info["checks"] = checks
            ctx.previous, ctx.previous_checks = reference, {r["id"]: r["status"] for r in checks}
    cadoc_results = evaluate_rules(ctx, package, "cadoc", OPERATORS)
    global_results = evaluate_rules(ctx, global_package, "global", GLOBAL_OPERATORS)
    results = cadoc_results + global_results
    by_id = {r["id"]: r for r in results}
    counts = Counter(result["status"] for result in results)
    failures = sum(r["status"] == "failed" and r["severity"] == "error" for r in results)
    warnings = sum(r["status"] == "failed" and r["severity"] == "warning" for r in results)
    conclusion = "execution_error" if counts["error"] else "inconsistencies" if failures else "pending_evidence" if counts["not_evaluated"] else "warnings" if warnings else "passed_in_scope"
    applicability = "undetermined"
    if document:
        if metadata["root"] == "documento" and metadata["document_code"] == package.manifest["cadoc"]:
            try:
                period = normalize_period(metadata["period"], package.manifest.get("period_format", "YYYYMM"))
            except ValueError:
                period = None
            if period is not None:
                applicability = "in_scope" if period >= package.manifest["layout_valid_from"] else "outside_package_scope"
                if applicability == "outside_package_scope" and not counts["error"]:
                    conclusion = "outside_package_scope"
    if document and metadata.get("document_code") != package.manifest["cadoc"]:
        applicability = "unsupported_document"
        conclusion = "unsupported_document"
    coverage = []
    for dimension in package.snapshot["dimension_catalog"]["dimensions"]:
        checks = [r for r in results if r["dimension"] == dimension["id"]]
        coverage.append({"id": dimension["id"], "name": dimension["name"],
                         "rules": len(checks), "counts": dict(Counter(r["status"] for r in checks)),
                         "status": "partial" if checks else "not_evaluated"})
    xsd_checks = [r["id"] for r in package.rules if r["operator"] == "xsd"]
    identified_layout = applicability == "in_scope" and bool(xsd_checks) and all(by_id[rid]["status"] == "passed" for rid in xsd_checks)
    report.update(applicability=applicability, layout=package.manifest["layout"] if identified_layout else None,
                  coverage=coverage, conclusion=conclusion, summary=summarize(results), results=results,
                  summaries={"cadoc": summarize(cadoc_results), "global": summarize(global_results)})
    return report
