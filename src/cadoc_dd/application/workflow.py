"""Fluxo completo: análise, PDF e persistência atômica dos artefatos."""

from cadoc_dd.application.service import ENGINE_VERSION, analyze
from cadoc_dd.persistence.store import new_id
from cadoc_dd.reporting.pdf import TEMPLATE_VERSION, create_pdf
from cadoc_dd.rule_engine.package import select_package


def execute(store, raw, *, filename="documento.xml", package=None, current_period=None, batch_id=None, replay_of=None, attachments=None, global_package=None, entry_point="engine"):
    package = package or select_package(raw)
    batch_id = batch_id or store.create_batch()
    report = analyze(raw, filename=filename, package=package, current_period=current_period, global_package=global_package, entry_point=entry_point)
    report["storage"] = {"run_id": report["execution_id"], "file_id": new_id(), "batch_id": batch_id, "replay_of": replay_of}
    report["pdf_template_version"] = TEMPLATE_VERSION
    report["attachments"] = store.attachments(batch_id) if attachments is None else attachments
    report["review"] = next((p for p in store.packages() if p["hash"] == package.hash and p["reviewer"]), None)
    pdf = create_pdf(report)
    store.save_run(report, raw, pdf, package)
    return report


def replay(store, run_id):
    original = store.report(run_id)
    if original["engine_version"] != ENGINE_VERSION:
        raise ValueError("Versão do motor diferente da execução original; reprodução exata indisponível.")
    package = store.package(original["package"]["sha256"])
    return execute(store, store.artifact(run_id, "xml"), filename=original["file"]["name"],
                   package=package, current_period=original["context"]["current_period"],
                   batch_id=original["storage"]["batch_id"], replay_of=run_id, attachments=original["attachments"],
                   global_package=store.package(original["global_package"]["sha256"]), entry_point="replay")
