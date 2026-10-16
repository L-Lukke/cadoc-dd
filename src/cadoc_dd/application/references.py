"""Seleção explícita ou não ambígua do documento anterior no histórico local."""

from pathlib import Path

from cadoc_dd.ingestion.reference import PreviousInput, previous_period
from cadoc_dd.ingestion.xml_reader import InputError, MAX_BYTES, read_xml


def resolve_previous(store, raw, package, *, batch_id, mode="auto", previous_raw=None,
                     previous_name="anterior.xml", run_id=None, file_id=None):
    if mode not in {"auto", "none"}:
        raise InputError("Seleção do documento anterior deve ser auto ou none.")
    explicit = sum(value is not None for value in (previous_raw, run_id, file_id))
    if explicit > 1 or (explicit and mode == "none"):
        raise InputError("Selecione apenas uma origem para o documento anterior.")
    cross_rules = [r for r in package.rules if r["operator"] == "previous_balance"]
    if not cross_rules:
        return None
    if mode == "none":
        return PreviousInput(selection={"mode": "none", "status": "missing", "reason": "Documento anterior não selecionado."})
    if file_id is not None:
        attachment = store.attachment(batch_id, file_id)
        if Path(attachment["name"]).suffix.lower() != ".xml":
            raise InputError("O documento anterior deve ser um arquivo XML.")
        previous_raw, previous_name = attachment["content"], attachment["name"]
    if previous_raw is not None:
        if len(previous_raw) > MAX_BYTES:
            raise InputError("Documento anterior acima de 25 MB.")
        return PreviousInput(previous_raw, previous_name, {"mode": "upload", "status": "selected", "file_id": file_id})
    if run_id is not None:
        report = store.report(run_id)
        return PreviousInput(store.artifact(run_id, "xml"), report["file"]["name"],
                             {"mode": "history", "status": "selected", "run_id": run_id})
    p = cross_rules[0]["parameters"]
    try:
        root = read_xml(raw).tree.getroot()
        period = previous_period(root.get(p["period_attribute"]), p["period_format"])
        if p["period_format"] == "YYYY-MM":
            period = period[:4] + "-" + period[4:]
    except (InputError, UnicodeError, ValueError, TypeError):
        return PreviousInput(selection={"mode": "auto", "status": "missing", "reason": "Não foi possível identificar a competência para buscar o documento anterior."})
    candidates, seen = [], set()
    selected_raw = None
    for candidate in store.reference_candidates(root.get("codigoDocumento"), period):
        if candidate["sha256"] in seen:
            continue
        seen.add(candidate["sha256"])
        candidate_raw = store.artifact(candidate["id"], "xml")
        try:
            candidate_root = read_xml(candidate_raw).tree.getroot()
        except (InputError, UnicodeError):
            continue
        if all(root.get(attribute) is not None and root.get(attribute) == candidate_root.get(attribute)
               for attribute in p["identity_attributes"]):
            candidates.append(candidate)
            if len(candidates) == 1:
                selected_raw = candidate_raw
    if len(candidates) == 1:
        candidate = candidates[0]
        return PreviousInput(selected_raw, candidate["name"], {"mode": "auto", "status": "selected", "run_id": candidate["id"]})
    if candidates:
        return PreviousInput(selection={"mode": "auto", "status": "ambiguous", "candidate_count": len(candidates),
                             "candidates": candidates[:100], "reason": "Há versões diferentes do documento anterior no histórico. Selecione uma execução ou envie o XML."})
    return PreviousInput(selection={"mode": "auto", "status": "missing", "reason": "Documento da competência anterior não encontrado no histórico."})
