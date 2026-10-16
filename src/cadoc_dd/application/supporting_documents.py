"""Identificação do XML e associação de documentos de apoio por análise."""

from copy import deepcopy
import json
from pathlib import Path

from cadoc_dd.ingestion.reference import previous_period
from cadoc_dd.ingestion.xml_reader import InputError, read_xml
from cadoc_dd.rule_engine.package import ROOT, PackageError, digest


def requirements_for(package):
    registry = json.loads((ROOT / "rules/packages.json").read_text(encoding="utf-8"))
    path = (ROOT / registry["supporting_documents"]).resolve()
    if not path.is_relative_to(ROOT / "rules/catalogs"):
        raise PackageError("Catálogo de documentos deve estar em rules/catalogs.")
    raw = path.read_bytes()
    catalog = json.loads(raw)
    rules = {r["id"]: r for r in package.rules if r["operator"] in {"external", "previous_balance"}}
    requirements, covered = [], set()
    for definition in catalog["cadocs"].get(package.manifest.get("cadoc"), []):
        ids = [rid for rid in definition["rule_ids"] if rid in rules]
        if not ids:
            continue
        entry = deepcopy(definition)
        entry["rule_ids"] = ids
        entry["automated"] = entry["role"] == "previous" and any(rules[rid]["operator"] == "previous_balance" for rid in ids)
        requirements.append(entry)
        covered.update(ids)
    for rid, rule in rules.items():
        if rid not in covered:
            requirements.append({"id": "rule-" + rid, "label": rule["title"], "description": rule["parameters"].get("reason", ""),
                                 "rule_ids": [rid], "accept": [".xml", ".pdf", ".csv", ".xlsx"],
                                 "role": "manual", "optional": False, "automated": False})
    return {"id": catalog["id"], "version": catalog["version"], "sha256": digest(raw), "items": requirements}


def inspect_document(raw, packages, package=None):
    """Somente identifica e lista dependências; não grava nem aprova o documento."""
    try:
        root = read_xml(raw).tree.getroot()
    except (InputError, UnicodeError) as exc:
        return {"status": "invalid", "message": str(exc) if isinstance(exc, InputError) else "Codificação inválida.", "requirements": []}
    code = root.get("codigoDocumento")
    result = {"document_code": code, "period": root.get("dataBase"), "reporter": root.get("cnpj"), "requirements": []}
    if root.tag != "documento" or code not in packages:
        return {**result, "status": "unsupported", "message": f"CADOC {code or 'não identificado'} sem pacote de validação disponível."}
    package = package or packages[code]
    if package.manifest.get("cadoc") != code:
        return {**result, "status": "package_mismatch", "message": "O pacote selecionado não corresponde a este CADOC. Use a seleção automática ou escolha o pacote correspondente."}
    catalog = requirements_for(package)
    result.update(status="identified", package={"id": package.manifest["id"], "version": package.manifest["version"], "sha256": package.hash},
                  requirements=catalog.pop("items"), requirements_catalog=catalog)
    for entry in result["requirements"]:
        if entry["role"] == "previous":
            try:
                entry["expected_period"] = previous_period(root.get("dataBase"), package.manifest.get("period_format", "YYYYMM"))
            except (TypeError, ValueError):
                pass
    return result


def associate_attachments(store, batch_id, package, attachment_ids=None, supporting_files=None):
    available = {a["id"]: a for a in store.attachments(batch_id)}
    if attachment_ids is None:
        attachment_ids = list(available)
    if (not isinstance(attachment_ids, list) or any(not isinstance(i, str) for i in attachment_ids)
            or len(attachment_ids) != len(set(attachment_ids))):
        raise InputError("Lista de anexos inválida.")
    if not set(attachment_ids).issubset(available):
        raise InputError("Um dos anexos não pertence ao lote informado.")
    selected = {i: available[i] for i in attachment_ids}
    previous_file_id = None
    if supporting_files is not None:
        if not isinstance(supporting_files, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in supporting_files.items()):
            raise InputError("Associação de documentos inválida.")
        if len(set(supporting_files.values())) != len(supporting_files):
            raise InputError("Cada campo deve ter seu próprio anexo.")
        catalog = requirements_for(package)
        definitions = {item["id"]: item for item in catalog.pop("items")}
        for requirement_id, file_id in supporting_files.items():
            if requirement_id not in definitions or file_id not in selected:
                raise InputError("Documento de apoio não corresponde ao pacote ou à seleção de anexos.")
            definition = definitions[requirement_id]
            item = selected[file_id]
            if Path(item["name"]).suffix.lower() not in definition["accept"]:
                raise InputError("Formato incompatível com " + definition["label"] + ".")
            item.update(document_type=requirement_id, document_label=definition["label"], rule_ids=definition["rule_ids"],
                        requirements_catalog=catalog, status="not_evaluated")
            if definition["automated"]:
                previous_file_id = file_id
    return list(selected.values()), previous_file_id
