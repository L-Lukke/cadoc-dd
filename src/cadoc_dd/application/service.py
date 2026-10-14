"""Motor puro; a camada de workflow persiste e gera o PDF."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
import re

from cadoc_dd.ingestion.xml_reader import InputError, MAX_BYTES, read_xml
from cadoc_dd.rule_engine.operators import NotEvaluated, OPERATORS
from cadoc_dd.rule_engine.package import PackageError, digest, load_package

ENGINE_VERSION = "1.0.0"
MAX_EVIDENCE_PER_RULE = 100


@dataclass
class Context:
    raw: bytes
    document: object
    parse_error: str | None
    package: object
    current_period: str


def analyze(raw: bytes, *, filename="documento.xml", package=None, current_period=None):
    if len(raw) > MAX_BYTES:
        raise InputError("Arquivo acima de 25 MB.")
    package = package or load_package()
    current_period = current_period or date.today().strftime("%Y%m")
    if not re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", current_period):
        raise InputError("Competência corrente deve usar AAAAMM com mês válido.")
    document, parse_error = None, None
    try:
        document = read_xml(raw)
    except (InputError, UnicodeError) as exc:
        parse_error = str(exc) if isinstance(exc, InputError) else "Codificação inválida."
    ctx = Context(raw, document, parse_error, package, current_period)
    results, by_id = [], {}
    for rule in package.rules:
        result = {key: rule[key] for key in ("id", "version", "title", "severity", "dimension", "dama_area", "sources")}
        result.update(status="passed", message=rule["message"], occurrences=0, evidence=[])
        blocked = [rid for rid in rule["depends_on"] if by_id[rid]["status"] != "passed"]
        if blocked:
            result.update(status="not_evaluated", message="Pré-requisitos não atendidos: " + ", ".join(blocked))
        else:
            try:
                operator = OPERATORS.get(rule["operator"])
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
        result["evidence_truncated"] = result["occurrences"] > len(result["evidence"])
        results.append(result)
        by_id[rule["id"]] = result
    counts = Counter(result["status"] for result in results)
    failures = sum(r["status"] == "failed" and r["severity"] == "error" for r in results)
    warnings = sum(r["status"] == "failed" and r["severity"] == "warning" for r in results)
    conclusion = "execution_error" if counts["error"] else "inconsistencies" if failures else "pending_evidence" if counts["not_evaluated"] else "warnings" if warnings else "passed_in_scope"
    metadata = {}
    applicability = "undetermined"
    if document:
        metadata = {"root": document.tree.getroot().tag, "period": document.tree.getroot().get("dataBase"), "document_code": document.tree.getroot().get("codigoDocumento")}
        if metadata["root"] == "documento" and metadata["document_code"] == package.manifest["cadoc"]:
            period = metadata["period"] or ""
            if re.fullmatch(r"[0-9]{4}(0[1-9]|1[0-2])", period):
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
    return {
        "engine_version": ENGINE_VERSION,
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "file": {"name": filename, "bytes": len(raw), "sha256": digest(raw), **metadata},
        "context": {"current_period": current_period},
        "applicability": applicability,
        "layout": package.manifest["layout"] if identified_layout else None,
        "coverage": coverage,
        "package": {"id": package.manifest["id"], "version": package.manifest["version"], "status": package.manifest["status"], "sha256": package.hash, "snapshot": package.snapshot},
        "conclusion": conclusion,
        "summary": {"rules": len(results), "passed": counts["passed"], "failed": counts["failed"], "not_evaluated": counts["not_evaluated"], "errors": counts["error"], "warnings": warnings},
        "results": results,
    }
