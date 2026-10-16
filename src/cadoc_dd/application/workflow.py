"""Fluxo completo: análise, PDF e persistência atômica dos artefatos."""

from cadoc_dd.application.service import ENGINE_VERSION, analyze
from cadoc_dd.application.references import resolve_previous
from cadoc_dd.application.supporting_documents import associate_attachments
from cadoc_dd.ingestion.xml_reader import InputError
from cadoc_dd.ingestion.reference import PreviousInput
from cadoc_dd.persistence.store import new_id
from cadoc_dd.reporting.pdf import TEMPLATE_VERSION, create_pdf
from cadoc_dd.rule_engine.package import digest, select_package


def execute(store, raw, *, filename="documento.xml", package=None, current_period=None, batch_id=None, replay_of=None, attachments=None, global_package=None, entry_point="engine",
            previous_raw=None, previous_name="anterior.xml", previous_run_id=None, previous_file_id=None, previous_mode="auto", previous_input=None,
            attachment_ids=None, supporting_files=None):
    package = package or select_package(raw)
    batch_id = batch_id or store.create_batch()
    if attachments is None:
        attachments, typed_previous_id = associate_attachments(store, batch_id, package, attachment_ids, supporting_files)
        if typed_previous_id:
            if previous_input is not None or previous_raw is not None or previous_run_id or previous_file_id or previous_mode == "none":
                raise InputError("Selecione apenas uma origem para o documento anterior.")
            previous_file_id = typed_previous_id
    previous = previous_input if previous_input is not None else resolve_previous(
        store, raw, package, batch_id=batch_id, mode=previous_mode, previous_raw=previous_raw,
        previous_name=previous_name, run_id=previous_run_id, file_id=previous_file_id)
    report = analyze(raw, filename=filename, package=package, current_period=current_period, global_package=global_package, entry_point=entry_point, previous=previous)
    report["storage"] = {"run_id": report["execution_id"], "file_id": new_id(), "batch_id": batch_id, "replay_of": replay_of}
    report["pdf_template_version"] = TEMPLATE_VERSION
    report["attachments"] = attachments
    if previous and previous.selection.get("file_id"):
        report["attachments"] = [a for a in report["attachments"] if a["id"] != previous.selection["file_id"]]
    report["review"] = next((p for p in store.packages() if p["hash"] == package.hash and p["reviewer"]), None)
    pdf = create_pdf(report)
    store.save_run(report, raw, pdf, package, previous_raw=previous.raw if previous and "previous_document" in report else None)
    return report


def replay(store, run_id):
    original = store.report(run_id)
    if original["engine_version"] != ENGINE_VERSION:
        raise ValueError("Versão do motor diferente da execução original; reprodução exata indisponível.")
    package = store.package(original["package"]["sha256"])
    reference = original.get("previous_document")
    previous = PreviousInput()
    if reference:
        previous.selection = reference["selection"]
        if reference["file"]:
            previous.raw = store.artifact(run_id, "previous")
            previous.filename = reference["file"]["name"]
            if reference["file"]["sha256"] != digest(previous.raw):
                raise ValueError("Documento anterior difere do resultado original.")
    return execute(store, store.artifact(run_id, "xml"), filename=original["file"]["name"],
                   package=package, current_period=original["context"]["current_period"],
                   batch_id=original["storage"]["batch_id"], replay_of=run_id, attachments=original["attachments"],
                   global_package=store.package(original["global_package"]["sha256"]), entry_point="replay", previous_input=previous)
