"""PDF gerado somente a partir do resultado, sem reexecutar regras."""

from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

TEMPLATE_VERSION = "1.2.1"
STATUS = {"passed": "Sem achados", "failed": "Inconsistência", "not_evaluated": "Não avaliada", "error": "Erro de execução"}
SEVERITY = {"error": "Bloqueante", "warning": "Alerta"}
CONCLUSIONS = {"pending_evidence": "Evidências pendentes", "inconsistencies": "Inconsistências encontradas", "outside_package_scope": "Competência fora da cobertura", "unsupported_document": "Documento não suportado", "execution_error": "Erro de execução", "warnings": "Alertas", "passed_in_scope": "Aprovado no escopo avaliado"}


def create_pdf(report):
    output = BytesIO()
    styles = getSampleStyleSheet()
    body = ParagraphStyle("ReportBody", parent=styles["BodyText"], fontName="Helvetica", fontSize=9, leading=13, spaceAfter=6, alignment=TA_LEFT, splitLongWords=True)
    small = ParagraphStyle("ReportSmall", parent=body, fontSize=7, leading=10)
    story = []

    def p(text, style=body):
        # Dados do XML e regras nunca são interpretados como markup do ReportLab.
        return Paragraph(escape(str(text)).replace("\n", "<br/>"), style)

    def title(text):
        story.append(p(text, styles["Heading2"]))

    def table(rows, widths):
        grid = Table([[p(cell, small) for cell in row] for row in rows], colWidths=widths, repeatRows=1)
        grid.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7eee9")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("GRID", (0, 0), (-1, -1), .3, colors.HexColor("#d1d9d3")), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        story.append(grid)
        story.append(Spacer(1, 10))

    story.append(p("CADOC DD — Relatório de validação", styles["Title"]))
    story.append(p(CONCLUSIONS.get(report["conclusion"], report["conclusion"]), styles["Heading2"]))
    info, package, storage = report["file"], report["package"], report.get("storage", {})
    for label, value in [("Arquivo", info["name"]), ("Lote", storage.get("batch_id", "—")), ("Execução", storage.get("run_id", "—")), ("Executado em UTC", report["executed_at"]), ("CADOC / competência / leiaute identificado", f"{info.get('document_code') or 'não identificado'} / {info.get('period') or 'não identificada'} / {report.get('layout') or 'não identificado no escopo'}"), ("Pacote / estado", f"{package['id']} v{package['version']} / {package['status']}"), ("Motor / template", f"{report['engine_version']} / {TEMPLATE_VERSION}"), ("Competência corrente usada", report["context"]["current_period"])]:
        story.append(p(f"{label}: {value}"))
    if storage.get("replay_of"):
        story.append(p("Reexecução de: " + storage["replay_of"]))
    if report.get("global_package"):
        global_package = report["global_package"]
        story.append(p(f"Regras globais: {global_package['id']} v{global_package['version']} / {global_package['status']}"))
        story.append(p(f"Origem do relatório: {report['provenance']['report_origin']} | Canal: {report['provenance']['entry_point']}"))
    if report.get("review"):
        review = report["review"]
        story.append(p(f"Revisão local: {review['reviewer']} | Justificativa: {review['reason']}"))
    summary = report["summary"]
    story.append(p(f"Regras: {summary['rules']}; sem achados: {summary['passed']}; com inconsistência: {summary['failed']}; não avaliadas: {summary['not_evaluated']}; erros técnicos: {summary['errors']}; alertas: {summary['warnings']}."))
    if report.get("summaries"):
        story.append(p(f"Composição: {report['summaries']['cadoc']['rules']} regras do CADOC e {report['summaries']['global']['rules']} regras globais."))
    title("Cobertura das 12 dimensões")
    rows = [["Dimensão", "Regras", "Resultado das verificações"]]
    for item in report["coverage"]:
        state = "; ".join(f"{STATUS.get(k, k)}: {v}" for k, v in item["counts"].items()) or "Não avaliada — sem regras neste pacote"
        rows.append([item["name"], item["rules"], state])
    table(rows, [115, 40, 350])
    title("Resultados das verificações")
    story.append(p("O resultado indica a situação da verificação. O impacto se aplica apenas quando há inconsistência; regras sem achados ou não avaliadas não contam como falhas.", small))
    dimension_names = {item["id"]: item["name"] for item in report["coverage"]}
    table([["Regra / versão", "Dimensão", "Resultado", "Impacto se falhar", "Ocorrências"]] + [
        [f"{r['id']} / {r['version']}", dimension_names.get(r["dimension"], r["dimension"]),
         STATUS[r["status"]], SEVERITY[r["severity"]], r["occurrences"]]
        for r in report["results"]
    ], [180, 90, 85, 90, 60])
    observations = [r for r in report["results"] if r.get("observations")]
    if observations:
        title("Evidências dos controles globais")
        for rule in observations:
            story.append(p(f"{rule['id']} — {rule['title']} ({STATUS[rule['status']]})"))
            for observation in rule["observations"]:
                story.append(p(f"{observation['path']}: {observation['observed']}", small))
    title("Achados e pendências")
    pending = [r for r in report["results"] if r["status"] != "passed"]
    if not pending:
        story.append(p("Nenhum achado no escopo executado."))
    for rule in pending:
        title(f"{rule['id']} — {rule['title']}")
        story.append(p(f"{STATUS[rule['status']]} | Impacto se falhar: {SEVERITY[rule['severity']]} | {rule['dimension']} | DAMA: {rule['dama_area']}"))
        story.append(p(rule["message"]))
        for evidence in rule["evidence"]:
            story.append(p(f"Local: {evidence['path']}\nEsperado: {evidence['expected']}\nObservado: {evidence['observed']}" + (f"\nDiferença: {evidence['difference']}" if "difference" in evidence else ""), small))
        if rule["evidence_truncated"]:
            story.append(p(f"Detalhamento limitado a {len(rule['evidence'])} de {rule['occurrences']} ocorrências; quantidade total preservada."))
        for source in rule["sources"]:
            story.append(p(f"Fonte: {source['file']} | {source['location']}", small))
    title("Documentos auxiliares")
    for attachment in report.get("attachments", []):
        story.append(p(f"{attachment['name']} | {attachment['size']} bytes | SHA-256 {attachment['sha256']} | Anexado, não avaliado.", small))
    if not report.get("attachments"):
        story.append(p("Nenhum documento auxiliar associado no instante da execução."))
    title("Rastreabilidade")
    for label, value in [("XML SHA-256", info["sha256"]), ("Pacote SHA-256", package["sha256"]), ("XSD SHA-256", package["snapshot"]["manifest"]["xsd"]["sha256"])]:
        story.append(p(f"{label}: {value}", small))
    if report.get("global_package"):
        story.append(p(f"Pacote global SHA-256: {report['global_package']['sha256']}", small))
    story.append(p("O JSON da execução contém o snapshot completo das regras, do contrato, do XSD e do catálogo. Este PDF foi gerado a partir do mesmo resultado persistido.", small))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.drawString(45, 25, "CADOC DD | Uso interno | " + storage.get("run_id", ""))
        canvas.drawRightString(A4[0] - 45, 25, f"Página {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(output, pagesize=A4, rightMargin=45, leftMargin=45, topMargin=40, bottomMargin=45, title=f"CADOC DD — Validação {package['snapshot']['manifest']['cadoc']}", author="CADOC DD")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
