"use strict";

// O backend local preserva arquivos, versões, resultados e PDF no SQLite.
const selected = [];
let analyzing = false;
let nextEntryId = 0;
let previousTargetId = null;
const maxBytes = 25 * 1024 * 1024;
const extensions = { cadoc: ["xml"], auxiliary: ["pdf", "csv", "xlsx", "xml"] };
const $ = (id) => document.getElementById(id);
const views = {
  upload: "Nova análise",
  history: "Histórico",
  dimensions: "Dimensões de qualidade",
  rules: "Catálogo de regras",
  roadmap: "Evolução do projeto",
};

document.querySelectorAll("[data-view]").forEach((button) => {
  button.addEventListener("click", () => {
    const name = button.dataset.view;
    document.querySelectorAll(".view").forEach((view) => { view.hidden = view.id !== `view-${name}`; });
    document.querySelectorAll(".nav-item").forEach((item) => {
      item.classList.toggle("active", item.dataset.view === name);
      if (item.dataset.view === name) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    });
    $("breadcrumb").textContent = views[name];
    $("page-title").textContent = views[name];
    $("main").focus();
    if (name === "history") loadHistory();
  });
});

function formatSize(bytes) {
  if (!bytes) return "0 KB";
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} MB`;
}

function renderFiles() {
  $("file-list").replaceChildren();
  selected.forEach((entry) => {
    const row = document.createElement("li");
    row.className = entry.kind === "cadoc" ? "cadoc-file" : "auxiliary-file";
    row.dataset.entryId = entry.id;
    const header = textElement("div", "", "file-row");
    const badge = document.createElement("span");
    badge.className = "file-badge";
    badge.textContent = entry.file.name.split(".").pop().toUpperCase();
    const info = document.createElement("div");
    info.className = "file-info";
    const name = document.createElement("strong");
    name.textContent = entry.file.name;
    const detail = document.createElement("small");
    const identification = entry.inspection?.document_code ? `CADOC ${entry.inspection.document_code} · ${entry.inspection.period || "Competência não identificada"}` : entry.kind === "cadoc" ? "CADOC" : "Anexo do lote";
    detail.textContent = `${identification} · ${formatSize(entry.file.size)}`;
    info.append(name, detail);
    const remove = document.createElement("button");
    remove.className = "remove-file";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Remover ${entry.file.name}`);
    remove.disabled = analyzing;
    remove.addEventListener("click", () => {
      selected.splice(selected.indexOf(entry), 1);
      if (previousTargetId === entry.id) previousTargetId = null;
      resetResults();
      renderFiles();
      $("file-feedback").textContent = `${entry.file.name} removido da seleção.`;
      const next = $("file-list").querySelector("button");
      (next || $("cadoc-input")).focus();
    });
    header.append(badge, info, remove);
    row.append(header);
    if (entry.kind === "cadoc") renderRequirements(entry, row);
    $("file-list").append(row);
  });
  const cadocs = selected.filter((entry) => entry.kind === "cadoc").length;
  $("file-count").textContent = selected.length;
  $("cadoc-count").textContent = cadocs;
  const supportingFiles = selected.flatMap(entry => Object.values(entry.supporting || {}));
  $("aux-count").textContent = selected.length - cadocs + supportingFiles.length;
  $("total-size").textContent = formatSize([...selected.map(entry => entry.file), ...supportingFiles].reduce((sum, file) => sum + file.size, 0));
  $("empty-files").hidden = selected.length > 0;
  $("clear-files").disabled = analyzing || selected.length === 0;
  $("analyze-button").disabled = analyzing || cadocs === 0 || selected.some(entry => entry.inspectPending);
  $("cadoc-input").disabled = analyzing;
  $("aux-input").disabled = analyzing;
  $("analysis-package").disabled = analyzing;
  $("global-package").disabled = analyzing;
  $("current-period").disabled = analyzing;
}

function renderRequirements(entry, row) {
  if (entry.inspectPending) {
    row.append(textElement("p", "Identificando CADOC…", "help"));
    return;
  }
  const info = entry.inspection;
  if (!info || info.status !== "identified") {
    row.append(textElement("p", info?.message || "Não foi possível identificar o arquivo.", "document-notice"));
    if (!info || info.status === "error") {
      const retry = textElement("button", "Tentar identificar novamente", "text-button");
      retry.disabled = analyzing;
      retry.addEventListener("click", () => inspectEntry(entry));
      row.append(retry);
    }
    return;
  }
  const heading = textElement("p", `CADOC ${info.document_code} identificado · Competência ${info.period || "—"} · Remetente ${info.reporter || "—"}`, "cadoc-identified");
  row.append(heading);
  if (!info.requirements.length) return;
  const missing = info.requirements.filter(r => !r.optional && !entry.supporting[r.id] && !(r.automated && entry.previous.mode === "history" && entry.previous.runId));
  const notice = textElement("div", "", "document-notice");
  notice.setAttribute("role", "status");
  notice.append(textElement("strong", missing.length ? `Para completar a análise do CADOC ${info.document_code}, associe os documentos indicados abaixo.` : "Documentos selecionados. A revisão dos anexos continua necessária."));
  notice.append(textElement("p", "Você pode analisar sem todos os documentos. As verificações sem evidência ou de revisão manual continuarão pendentes."));
  row.append(notice);
  const grid = textElement("div", "", "supporting-grid");
  for (const requirement of info.requirements) {
    const field = textElement("div", "", "supporting-field");
    field.dataset.requirement = requirement.id;
    const inputId = `support-${entry.id}-${requirement.id}`;
    const title = textElement("label", requirement.label, "supporting-title");
    title.htmlFor = inputId;
    field.append(title, textElement("span", requirement.automated ? "Usado na análise" : "Revisão manual", `supporting-tag ${requirement.automated ? "automated" : "manual"}`));
    if (requirement.optional) field.append(textElement("small", "Se aplicável", "help"));
    if (requirement.expected_period) field.append(textElement("small", `Competência esperada: ${requirement.expected_period}`, "help"));
    if (requirement.description) field.append(textElement("small", requirement.description, "help"));
    const input = document.createElement("input");
    input.type = "file"; input.id = inputId; input.accept = requirement.accept.join(",");
    input.className = "file-input"; input.disabled = analyzing;
    const selectFile = textElement("label", entry.supporting[requirement.id] ? "Substituir arquivo" : "Selecionar arquivo", "button secondary file-button");
    selectFile.htmlFor = inputId;
    const controls = textElement("div", "", "supporting-actions");
    controls.append(selectFile, input);
    input.addEventListener("change", () => {
      const file = input.files[0];
      if (!file || analyzing) return;
      if (file.size > maxBytes || !requirement.accept.includes(`.${file.name.split(".").pop().toLowerCase()}`)) {
        $("file-feedback").textContent = `${requirement.label}: selecione ${requirement.accept.join(", ")} de até 25 MB.`;
        input.value = ""; return;
      }
      entry.supporting[requirement.id] = file;
      if (requirement.automated) entry.previous = { mode: "upload", runId: "", name: "" };
      resetResults(); renderFiles();
    });
    if (entry.supporting[requirement.id]) {
      field.append(textElement("p", `${entry.supporting[requirement.id].name} · ${formatSize(entry.supporting[requirement.id].size)}`, "supporting-filename"));
      const remove = textElement("button", "Remover", "text-button");
      remove.disabled = analyzing;
      remove.setAttribute("aria-label", `Remover ${requirement.label} de ${entry.file.name}`);
      remove.addEventListener("click", () => {
        delete entry.supporting[requirement.id];
        if (requirement.automated) entry.previous.mode = "auto";
        resetResults(); renderFiles();
      });
      controls.append(remove);
    }
    field.append(controls, textElement("small", `${requirement.accept.join(", ")} · até 25 MB`, "help"));
    if (requirement.automated) renderPreviousControls(entry, requirement, field);
    grid.append(field);
  }
  row.append(grid);
}

function renderPreviousControls(entry, requirement, field) {
  const mode = document.createElement("select");
  mode.className = "previous-mode";
  mode.setAttribute("aria-label", `Origem do documento anterior de ${entry.file.name}`);
  for (const [value, label] of [["auto", "Buscar no histórico"], ["upload", "Usar XML selecionado"], ["history", "Selecionar execução do histórico"], ["none", "Sem documento anterior"]]) {
    const option = textElement("option", label); option.value = value; mode.append(option);
  }
  mode.value = entry.previous.mode; mode.disabled = analyzing;
  mode.addEventListener("change", () => {
    entry.previous.mode = mode.value;
    if (mode.value !== "upload") delete entry.supporting[requirement.id];
    resetResults(); renderFiles();
  });
  field.append(mode);
  if (entry.previous.mode === "history") {
    const input = document.createElement("input");
    input.className = "previous-run-id"; input.value = entry.previous.runId;
    input.placeholder = "ID da execução"; input.disabled = analyzing;
    input.setAttribute("aria-label", `ID da execução anterior de ${entry.file.name}`);
    input.addEventListener("input", () => { entry.previous.runId = input.value.trim(); entry.previous.name = ""; resetResults(); });
    const choose = textElement("button", "Escolher no histórico", "text-button");
    choose.disabled = analyzing;
    choose.addEventListener("click", () => { previousTargetId = entry.id; document.querySelector('[data-view="history"]').click(); });
    field.append(input, choose);
    if (entry.previous.name) field.append(textElement("p", entry.previous.name, "previous-choice help"));
  }
}

async function inspectEntry(entry) {
  const generation = (entry.inspectGeneration || 0) + 1;
  entry.inspectGeneration = generation;
  entry.inspectPending = true;
  renderFiles();
  try {
    const inspection = await getJSON("/api/inspect", { method: "POST", headers: { "Content-Type": "application/xml", "X-CADOC-Request": "1", "X-Package-Hash": $("analysis-package").value }, body: entry.file });
    if (!selected.includes(entry) || generation !== entry.inspectGeneration) return;
    entry.inspection = inspection;
    const allowed = new Set(inspection.requirements.map(r => r.id));
    for (const id of Object.keys(entry.supporting)) if (!allowed.has(id)) delete entry.supporting[id];
  } catch (error) {
    if (!selected.includes(entry) || generation !== entry.inspectGeneration) return;
    entry.inspection = { status: "error", message: error.message, requirements: [] };
  } finally {
    if (selected.includes(entry) && generation === entry.inspectGeneration) {
      entry.inspectPending = false;
      renderFiles();
    }
  }
}

function refreshIdentifications() {
  resetResults();
  for (const entry of selected.filter(e => e.kind === "cadoc")) inspectEntry(entry);
}

function addFiles(files, kind) {
  if (analyzing) return;
  resetResults();
  const messages = [];
  let added = 0;
  for (const file of files) {
    const extension = file.name.split(".").pop().toLowerCase();
    if (!extensions[kind].includes(extension)) {
      messages.push(`${file.name}: formato não aceito nesta seleção.`);
    } else if (file.size > maxBytes) {
      messages.push(`${file.name}: selecione um arquivo de até 25 MB.`);
    } else if (selected.some((entry) => entry.kind === kind && entry.file.name === file.name && entry.file.size === file.size && entry.file.lastModified === file.lastModified)) {
      messages.push(`${file.name}: já está nesta seleção.`);
    } else {
      const entry = { id: ++nextEntryId, file, kind, supporting: {}, previous: { mode: "auto", runId: "", name: "" } };
      selected.push(entry);
      if (kind === "cadoc") inspectEntry(entry);
      added++;
    }
  }
  renderFiles();
  $("file-feedback").textContent = [`${added} arquivo(s) adicionado(s). Nenhuma análise foi executada.`, ...messages].join("\n");
}

for (const [prefix, kind] of [["cadoc", "cadoc"], ["aux", "auxiliary"]]) {
  const input = $(`${prefix}-input`);
  const zone = $(`${prefix}-drop`);
  input.addEventListener("change", () => { addFiles(input.files, kind); input.value = ""; });
  for (const event of ["dragenter", "dragover"]) zone.addEventListener(event, (e) => { e.preventDefault(); zone.classList.add("dragover"); });
  zone.addEventListener("dragleave", (e) => { if (!zone.contains(e.relatedTarget)) zone.classList.remove("dragover"); });
  zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("dragover"); addFiles(e.dataTransfer.files, kind); });
}
// Impede que um arquivo solto fora das áreas substitua a página.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());
$("clear-files").addEventListener("click", () => {
  selected.length = 0;
  previousTargetId = null;
  resetResults(); renderFiles();
  $("file-feedback").textContent = "Seleção limpa.";
  $("cadoc-input").focus();
});

function selectPreviousRun(run) {
  if (analyzing) return;
  const candidates = selected.filter(e => e.inspection?.requirements.some(r => r.automated));
  const entry = candidates.find(e => e.id === previousTargetId) || (candidates.length === 1 ? candidates[0] : null);
  document.querySelector('[data-view="upload"]').click();
  if (!entry) {
    $("file-feedback").textContent = "Escolha o CADOC de destino e use ‘Escolher no histórico’ no campo do documento anterior.";
    return;
  }
  const requirement = entry.inspection.requirements.find(r => r.automated);
  delete entry.supporting[requirement.id];
  entry.previous = { mode: "history", runId: run.id, name: run.name };
  resetResults(); renderFiles();
}

function resetResults() {
  $("analysis-results").replaceChildren();
  $("analysis-results").hidden = true;
}

function textElement(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

const conclusions = {
  inconsistencies: "Inconsistências encontradas",
  pending_evidence: "Evidências pendentes",
  outside_package_scope: "Competência fora da cobertura do pacote",
  execution_error: "Erro de execução",
  unsupported_document: "Documento não suportado",
  warnings: "Alertas encontrados",
  passed_in_scope: "Aprovado no escopo avaliado",
};
const statuses = { passed: "Sem achados", failed: "Inconsistência", not_evaluated: "Não avaliada", error: "Erro de execução" };
const severities = { error: "Bloqueante", warning: "Alerta" };

function linkButton(label, href) {
  const link = textElement("a", label, "button secondary");
  link.href = href;
  return link;
}

function showReport(file, report, target = $("analysis-results"), selectedEntry = null) {
  const card = document.createElement("article");
  card.className = "card result-card";
  card.append(textElement("h2", file.name), textElement("p", conclusions[report.conclusion] || report.conclusion, "result-conclusion"));
  const summary = report.summary;
  card.append(textElement("p", `${summary.passed} sem achados · ${summary.failed} com inconsistência · ${summary.not_evaluated} não avaliadas · ${summary.errors} erros de execução`, "help"));
  card.append(textElement("p", `CADOC ${report.package.snapshot.manifest.cadoc} · Regras v${report.package.version} (${report.package.status}) · ${report.executed_at} · Execução ${report.storage.run_id}`, "help"));
  if (report.global_package) {
    card.append(textElement("p", `Globais v${report.global_package.version} · ${report.summaries.global.passed} sem achados · Origem do relatório: ${report.provenance.report_origin}`, "help"));
  }
  if (report.applicability !== "in_scope") {
    card.append(textElement("p", "Leiaute não identificado dentro da cobertura deste pacote. Os resultados são diagnósticos.", "notice"));
  }
  const coverage = document.createElement("details");
  coverage.append(textElement("summary", "Cobertura das dimensões"));
  for (const dimension of report.coverage) {
    coverage.append(textElement("p", `${dimension.name}: ${dimension.rules} regra(s) · ${dimension.rules ? "cobertura parcial" : "não avaliada"}`, "help"));
  }
  card.append(coverage);
  const reference = report.previous_document;
  if (reference) {
    const section = textElement("section", "", "reference-result");
    section.append(textElement("h3", "Documento anterior"));
    if (reference.file) {
      const prior = reference.file;
      section.append(textElement("p", `${prior.name} · CADOC ${prior.document_code || "—"} · ${prior.period || "—"} · Remetente ${prior.reporter || "—"}`));
      section.append(textElement("p", `SHA-256: ${prior.sha256}`, "result-evidence"));
      if (reference.selection.run_id) section.append(textElement("p", `Execução de origem: ${reference.selection.run_id}`, "help"));
    } else {
      section.append(textElement("p", reference.selection.reason));
      for (const run of reference.selection.candidates || []) {
        const choose = textElement("button", `Usar ${run.name} · ${run.id.slice(0, 8)}`, "button secondary");
        choose.addEventListener("click", () => { previousTargetId = selectedEntry?.id || null; selectPreviousRun(run); });
        section.append(choose);
      }
    }
    for (const result of report.results.filter(r => "comparisons" in r)) {
      section.append(textElement("p", `${result.id} · ${statuses[result.status]} · ${result.message}`));
      if (result.comparisons.length) {
        const details = document.createElement("details");
        details.append(textElement("summary", `Valores comparados (${result.comparisons.length} de ${result.comparison_count})`));
        for (const comparison of result.comparisons) {
          details.append(textElement("p", `${Object.entries(comparison.key).map(([k, v]) => `${k}: ${v}`).join(" · ")} — ${statuses[comparison.status]}\nAnterior (${comparison.previous_path}): ${comparison.expected}\nAtual (${comparison.path}): ${comparison.observed}\nDiferença (atual − anterior): ${comparison.difference}`, "result-evidence"));
        }
        section.append(details);
      }
      if (result.unmatched_count) {
        const details = document.createElement("details");
        details.append(textElement("summary", `Chaves sem correspondência (${result.unmatched_keys.length} de ${result.unmatched_count})`));
        for (const entry of result.unmatched_keys) details.append(textElement("p", `${entry.group} · ${Object.entries(entry.key).map(([k, v]) => `${k}: ${v}`).join(" · ")} · Ausente no arquivo ${entry.missing_in === "previous" ? "anterior" : "atual"}`, "result-evidence"));
        section.append(details);
      }
    }
    card.append(section);
  }
  if (report.attachments?.length) {
    const attachments = document.createElement("details");
    attachments.append(textElement("summary", `Documentos auxiliares (${report.attachments.length})`));
    for (const attachment of report.attachments) attachments.append(textElement("p", `${attachment.document_label ? `${attachment.document_label}: ` : ""}${attachment.name} · Anexado, não avaliado`, "help"));
    card.append(attachments);
  }
  const filters = document.createElement("div");
  filters.className = "result-filters";
  function filter(label, options) {
    const field = document.createElement("label");
    field.append(document.createTextNode(label));
    const select = document.createElement("select");
    for (const [value, text] of options) {
      const option = textElement("option", text); option.value = value; select.append(option);
    }
    field.append(select); filters.append(field); return select;
  }
  const scopeFilter = filter("Conjunto de regras", [["", "Todos"], ["global", "Globais"], ["cadoc", "CADOC"]]);
  const dimensionFilter = filter("Dimensão", [["", "Todas"], ...report.coverage.map(d => [d.id, d.name])]);
  const severityFilter = filter("Impacto se falhar", [["", "Todos"], ...Object.entries(severities)]);
  const statusFilter = filter("Estado", [["issues", "Achados e pendências"], ["", "Todos"], ...Object.entries(statuses)]);
  const list = document.createElement("div");
  function refresh() {
    list.replaceChildren();
    const results = report.results.filter(r => (!scopeFilter.value || (r.scope || "cadoc") === scopeFilter.value) && (!dimensionFilter.value || r.dimension === dimensionFilter.value) && (!severityFilter.value || r.severity === severityFilter.value) && (!statusFilter.value || (statusFilter.value === "issues" ? r.status !== "passed" : r.status === statusFilter.value)));
    for (const result of results) {
      const item = document.createElement("details");
      item.className = "result-rule";
      item.append(textElement("summary", `${result.id} · ${statuses[result.status]} · ${result.title}`));
      item.append(textElement("p", `${result.dimension} · Impacto se falhar: ${severities[result.severity]} · ${result.message}`));
      for (const evidence of result.evidence) {
        item.append(textElement("p", `${evidence.path} — esperado: ${evidence.expected}; observado: ${evidence.observed}${evidence.difference ? `; diferença: ${evidence.difference}` : ""}`, "result-evidence"));
      }
      for (const observation of result.observations || []) {
        item.append(textElement("p", `${observation.path}: ${observation.observed}`, "result-evidence"));
      }
      if (result.evidence_truncated) item.append(textElement("p", `Exibidas ${result.evidence.length} de ${result.occurrences} ocorrências.`));
      item.append(textElement("small", result.sources.map(source => `${source.file} · ${source.location}`).join("; ")));
      list.append(item);
    }
    if (!results.length) list.append(textElement("p", "Nenhuma regra neste filtro.", "help"));
  }
  [scopeFilter, dimensionFilter, severityFilter, statusFilter].forEach(f => f.addEventListener("change", refresh));
  card.append(filters, list);
  refresh();
  const actions = document.createElement("div");
  actions.className = "action-row";
  const root = `/api/runs/${report.storage.run_id}`;
  actions.append(linkButton("Baixar PDF", `${root}/pdf`), linkButton("Baixar JSON", `${root}/json`), linkButton("XML original", `${root}/xml`));
  if (reference?.file) actions.append(linkButton("XML anterior", `${root}/previous`));
  card.append(actions);
  target.append(card);
}

async function getJSON(path, options) {
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `Falha HTTP ${response.status}.`);
  return value;
}
function postJSON(path, value) {
  return getJSON(path, { method: "POST", headers: { "Content-Type": "application/json", "X-CADOC-Request": "1" }, body: JSON.stringify(value) });
}

$("analyze-button").addEventListener("click", async () => {
  if (analyzing || selected.some(entry => entry.inspectPending) || !$("current-period").reportValidity()) return;
  const cadocs = selected.filter(entry => entry.kind === "cadoc");
  for (const entry of cadocs) {
    const previous = entry.inspection?.requirements.find(r => r.automated);
    if (previous && entry.previous.mode === "upload" && !entry.supporting[previous.id]) {
      $("file-feedback").textContent = `${entry.file.name}: selecione o XML anterior ou escolha outra origem.`; return;
    }
    if (previous && entry.previous.mode === "history" && !entry.previous.runId) {
      $("file-feedback").textContent = `${entry.file.name}: selecione a execução anterior no histórico.`; return;
    }
  }
  analyzing = true;
  resetResults(); renderFiles();
  $("analysis-results").hidden = false;
  const auxiliaries = selected.filter(entry => entry.kind === "auxiliary");
  let completed = 0;
  try {
    const batch = await postJSON("/api/batches", { label: `Lote de ${cadocs.length} CADOC(s)` });
    const uploadAttachment = file => getJSON(`/api/batches/${batch.id}/attachments`, { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-CADOC-Request": "1", "X-File-Name": encodeURIComponent(file.name) }, body: file });
    const commonIds = [];
    for (const { file } of auxiliaries) {
      commonIds.push((await uploadAttachment(file)).id);
    }
    for (const [index, entry] of cadocs.entries()) {
      const { file } = entry;
      $("file-feedback").textContent = `Analisando ${index + 1} de ${cadocs.length}: ${file.name}`;
      try {
        const supportingFiles = {};
        for (const [requirementId, attachment] of Object.entries(entry.supporting)) supportingFiles[requirementId] = (await uploadAttachment(attachment)).id;
        const headers = { "Content-Type": "application/xml", "X-CADOC-Request": "1", "X-File-Name": encodeURIComponent(file.name), "X-Batch-ID": batch.id, "X-Package-Hash": $("analysis-package").value, "X-Global-Package-Hash": $("global-package").value };
        if ($("current-period").value) headers["X-Current-Period"] = $("current-period").value;
        headers["X-Attachment-IDs"] = JSON.stringify([...commonIds, ...Object.values(supportingFiles)]);
        headers["X-Supporting-Files"] = JSON.stringify(supportingFiles);
        if (entry.inspection?.requirements.some(r => r.automated)) {
          if (entry.previous.mode === "history") headers["X-Previous-Run-ID"] = entry.previous.runId;
          if (entry.previous.mode === "none") headers["X-Previous-Mode"] = "none";
        }
        const report = await getJSON("/api/analyze", { method: "POST", headers, body: file });
        showReport(file, report, $("analysis-results"), entry);
        completed++;
      } catch (error) {
        $("analysis-results").append(textElement("p", `${file.name}: ${error.message}`, "notice"));
      }
    }
    $("file-feedback").textContent = `${completed} de ${cadocs.length} análise(s) salva(s).`;
  } catch (error) {
    $("file-feedback").textContent = `Falha ao preparar o lote: ${error.message}`;
  } finally {
    analyzing = false; renderFiles();
  }
});

let historyOffset = 0;
async function loadHistory(more = false) {
  try {
    if (!more) { historyOffset = 0; $("history-list").replaceChildren(); }
    const response = await getJSON(`/api/runs?offset=${historyOffset}`);
    for (const run of response.items) {
      const row = document.createElement("article"); row.className = "history-row";
      row.append(textElement("strong", run.name), textElement("p", `${run.executed_at} · ${conclusions[run.conclusion] || run.conclusion}`));
      const actions = document.createElement("div"); actions.className = "action-row";
      const open = textElement("button", "Abrir resultado", "button secondary");
      open.addEventListener("click", async () => {
        try {
          const report = await getJSON(`/api/runs/${run.id}`);
          $("history-detail").replaceChildren();
          showReport(report.file, report, $("history-detail"));
        } catch (error) { $("history-detail").textContent = error.message; }
      });
      const repeat = textElement("button", "Reexecutar mesma versão", "button secondary");
      repeat.addEventListener("click", async () => {
        repeat.disabled = true;
        try {
          const report = await postJSON(`/api/runs/${run.id}/replay`, {});
          $("history-detail").replaceChildren(); showReport(report.file, report, $("history-detail"));
          await loadHistory();
        } catch (error) { $("history-detail").textContent = error.message; }
        finally { repeat.disabled = false; }
      });
      actions.append(open, linkButton("PDF", `/api/runs/${run.id}/pdf`), repeat);
      const previous = textElement("button", "Usar como anterior", "button secondary");
      previous.addEventListener("click", () => selectPreviousRun(run));
      actions.append(previous);
      row.append(actions); $("history-list").append(row);
    }
    historyOffset += response.items.length;
    $("more-history").hidden = response.items.length < 100;
    if (!historyOffset) $("history-list").textContent = "Nenhuma análise salva.";
  } catch (error) { $("history-list").textContent = error.message; }
}
$("refresh-history").addEventListener("click", () => loadHistory());
$("more-history").addEventListener("click", () => loadHistory(true));

let draft = null;
let inheritedIds = new Set();
let ruleContract;
const examples = {
  attribute_pattern: { selector: "/documento", attribute: "cnpj", pattern: "[0-9]{8}", description: "Raiz numérica de 8 posições" },
  attribute_set: { selector: "/documento/poupancaPorEsfera", attribute: "esfera", values: ["govFederal", "govEstaduais", "govMunicipais", "empFederais", "empEstaduais", "empMunicipais"] },
  unique: { selector: "/documento/poupancaPorCnpj", attributes: ["cnpjDevedor"] },
  period: { selector: "/documento", attribute: "dataBase", comparison: "gte", limit: "202104" },
  balance: { selector: "/documento/poupancaPorCnpj", target: "saldoAtual", terms: [{ attribute: "saldoAnterior", coefficient: "1" }, { attribute: "resgates", coefficient: "-1" }, { attribute: "aplicacoes", coefficient: "1" }, { attribute: "jurosIncorporados", coefficient: "1" }, { attribute: "ajustes", coefficient: "1" }], tolerance: "0" },
  group_sum: { selector: "/documento/poupancaPorEsfera", detail_selector: "/documento/poupancaPorCnpj", key: "esfera", attribute: "saldoAtual", tolerance: "0" },
  external: { reason: "Informar a evidência necessária." },
};

function parameterExample(operator) {
  const inherited = draft?.payload.rules.find(r => inheritedIds.has(r.id) && r.operator === operator
    && (operator !== "attribute_pattern" || r.parameters.attribute === "cnpj"));
  return inherited?.parameters || examples[operator] || {};
}

async function loadPackages() {
  const response = await getJSON("/api/packages");
  for (const id of ["analysis-package", "global-package", "draft-parent"]) {
    const previous = $(id).value;
    $(id).replaceChildren();
    if (id === "analysis-package") {
      const automatic = textElement("option", "Automática por CADOC · pacotes padrão");
      automatic.value = ""; $(id).append(automatic);
    }
    for (const item of response.items.filter(p => id === "draft-parent" || (id === "global-package" ? p.scope === "global" : p.scope !== "global"))) {
      const option = textElement("option", `${item.scope === "global" ? "Globais" : `${item.cadoc} · ${item.layout}`} · v${item.version} · ${item.status === "reviewed" ? "revisada" : "desenvolvimento"}`);
      option.value = item.hash; $(id).append(option);
    }
    $(id).value = response.items.some(p => p.hash === previous) ? previous : (id === "analysis-package" ? "" : id === "global-package" ? response.default_global : response.default);
  }
  $("package-list").replaceChildren();
  for (const item of response.items) $("package-list").append(textElement("div", `${item.scope === "global" ? "Globais" : `${item.cadoc} · ${item.layout}`} · v${item.version} · ${item.status} · ${item.reviewer ? `Revisor: ${item.reviewer}` : "Sem revisão local registrada"}`, "package-row"));
  updatePackageLabel();
  refreshIdentifications();
}
function updatePackageLabel() {
  $("package-label").textContent = $("analysis-package").selectedOptions[0]?.textContent || "Indisponível";
}
$("analysis-package").addEventListener("change", () => { updatePackageLabel(); refreshIdentifications(); });

async function loadDrafts() {
  const response = await getJSON("/api/drafts");
  $("draft-select").replaceChildren(textElement("option", "Selecione"));
  $("draft-select").firstChild.value = "";
  for (const item of response.items) {
    const option = textElement("option", `${item.payload.manifest.scope === "global" ? "Globais" : item.payload.manifest.cadoc} · v${item.payload.manifest.version} · ${item.published_hash ? "publicada" : `rascunho r${item.revision}`}`);
    option.value = item.id; $("draft-select").append(option);
  }
  if (draft) $("draft-select").value = draft.id;
}
async function openDraft(id) {
  if (!id) { $("draft-editor").hidden = true; return; }
  draft = await getJSON(`/api/drafts/${id}`);
  const parent = await getJSON(`/api/packages/${draft.parent_hash}`);
  inheritedIds = new Set(parent.rules.map(r => r.id));
  ruleContract = parent.engine_contract;
  $("rule-operator").replaceChildren();
  for (const operator of ruleContract.properties.rules.items.properties.operator.enum) {
    const option = textElement("option", operator); option.value = operator; $("rule-operator").append(option);
  }
  renderDraft();
}
function renderDraft(selectedRule = "") {
  $("draft-editor").hidden = false;
  $("draft-heading").textContent = `${draft.payload.manifest.scope === "global" ? "Regras globais" : `CADOC ${draft.payload.manifest.cadoc}`} · Versão ${draft.payload.manifest.version}`;
  $("draft-state").textContent = draft.published_hash ? "Publicada. Para alterar, crie outra versão." : `Rascunho r${draft.revision} · ${inheritedIds.size} regras herdadas bloqueadas`;
  $("rule-select").replaceChildren();
  const add = textElement("option", "Nova regra adicional"); add.value = ""; $("rule-select").append(add);
  for (const rule of draft.payload.rules) {
    const option = textElement("option", `${rule.id}${inheritedIds.has(rule.id) ? " (herdada)" : " (adicional)"}`);
    option.value = rule.id; $("rule-select").append(option);
  }
  $("rule-select").value = selectedRule;
  $("rule-preview").textContent = JSON.stringify(draft.payload, null, 2);
  const additions = draft.payload.rules.filter(r => !inheritedIds.has(r.id));
  $("review-summary").textContent = `${inheritedIds.size} regras herdadas preservadas. ${additions.length} adicionais: ${additions.map(r => r.id).join(", ") || "nenhuma"}. Confira o pacote completo antes de publicar.`;
  $("review-form").hidden = Boolean(draft.published_hash);
  $("review-confirm").checked = false;
  editRule();
}
function editRule() {
  const id = $("rule-select").value;
  const rule = draft.payload.rules.find(r => r.id === id);
  $("rule-form").reset();
  $("rule-fields").disabled = Boolean(draft.published_hash) || inheritedIds.has(id);
  $("remove-rule").hidden = !rule || inheritedIds.has(id) || Boolean(draft.published_hash);
  $("new-rule-id").readOnly = Boolean(rule);
  $("new-rule-id").value = rule?.id || "";
  $("new-rule-version").value = rule?.version || "1.0.0";
  $("rule-title").value = rule?.title || "";
  $("rule-dimension").value = rule?.dimension || "consistencia";
  $("rule-severity").value = rule?.severity || "error";
  const defaultOperator = draft.payload.manifest.scope === "global" ? "metadata_check" : "attribute_pattern";
  $("rule-operator").value = rule?.operator || defaultOperator;
  $("rule-dependencies").value = rule?.depends_on.join(",") ?? draft.payload.rules.filter(r => r.operator === "xsd").map(r => r.id).join(",");
  $("rule-parameters").value = JSON.stringify(rule?.parameters || parameterExample(defaultOperator), null, 2);
  $("rule-message").value = rule?.message || "";
  $("rule-source").value = rule?.sources[0]?.file || "";
  $("rule-location").value = rule?.sources[0]?.location || "";
}
$("rule-select").addEventListener("change", editRule);
$("rule-operator").addEventListener("change", () => { $("rule-parameters").value = JSON.stringify(parameterExample($("rule-operator").value), null, 2); });
$("draft-select").addEventListener("change", () => openDraft($("draft-select").value).catch(error => { $("rules-feedback").textContent = error.message; }));

$("create-draft-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    draft = await postJSON("/api/drafts", { parent_hash: $("draft-parent").value, version: $("draft-version").value });
    await loadDrafts(); await openDraft(draft.id);
    $("rules-feedback").textContent = draft.export_warning || "Rascunho criado.";
  } catch (error) { $("rules-feedback").textContent = error.message; }
});

$("rule-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const selectedId = $("rule-select").value;
    const rule = { id: $("new-rule-id").value, version: $("new-rule-version").value, title: $("rule-title").value, dimension: $("rule-dimension").value, severity: $("rule-severity").value, dama_area: "Data Quality Management", operator: $("rule-operator").value, parameters: JSON.parse($("rule-parameters").value), depends_on: $("rule-dependencies").value.split(",").map(s => s.trim()).filter(Boolean), sources: [{ file: $("rule-source").value, location: $("rule-location").value }], message: $("rule-message").value };
    const payload = structuredClone(draft.payload);
    if (selectedId) payload.rules = payload.rules.map(r => r.id === selectedId ? rule : r);
    else payload.rules.push(rule);
    draft = await postJSON(`/api/drafts/${draft.id}`, { revision: draft.revision, payload });
    renderDraft(rule.id); await loadDrafts();
    $("rules-feedback").textContent = draft.export_warning || "Regra salva e contrato validado.";
  } catch (error) { $("rules-feedback").textContent = error.message; }
});
$("remove-rule").addEventListener("click", async () => {
  try {
    const payload = structuredClone(draft.payload);
    payload.rules = payload.rules.filter(r => r.id !== $("rule-select").value);
    draft = await postJSON(`/api/drafts/${draft.id}`, { revision: draft.revision, payload });
    renderDraft(); await loadDrafts();
    $("rules-feedback").textContent = "Regra adicional removida do rascunho.";
  } catch (error) { $("rules-feedback").textContent = error.message; }
});
$("review-form").addEventListener("submit", async event => {
  event.preventDefault();
  try {
    const published = await postJSON(`/api/drafts/${draft.id}/publish`, { revision: draft.revision, reviewer: $("reviewer").value, reason: $("review-reason").value, confirmed: $("review-confirm").checked });
    await loadPackages(); await loadDrafts(); await openDraft(draft.id);
    $(draft.payload.manifest.scope === "global" ? "global-package" : "analysis-package").value = published.hash; updatePackageLabel();
    refreshIdentifications();
    $("rules-feedback").textContent = published.export_warning || "Versão revisada publicada. Disponível para novas análises.";
  } catch (error) { $("rules-feedback").textContent = error.message; }
});

async function initialize() {
  try {
    const [catalog, contract] = await Promise.all([getJSON("/rules/catalogs/dimensions.json"), getJSON("/rules/engine.schema.json")]);
    ruleContract = contract;
    // Rótulos de apresentação; preserva o catálogo usado nos snapshots das análises.
    const dimensionTags = {
      acessibilidade: ["human", "single"],
      acuracia: ["partial", "cross"],
      adaptabilidade: ["human", "single"],
      clareza: ["human", "single"],
      comparabilidade: ["automated", "cross"],
      completude: ["automated", "single"],
      confiabilidade: ["partial", "cross"],
      consistencia: ["automated", "cross"],
      integridade: ["partial", "single"],
      rastreabilidade: ["partial", "cross"],
      relevancia: ["human", "single"],
      tempestividade: ["partial", "cross"],
    };
    const tagLabels = { automated: "Automatizada", partial: "Parcial", human: "Humana", single: "Monolítica", cross: "Cruzada" };
    for (const dimension of catalog.dimensions) {
      const card = document.createElement("article"); card.className = "card dimension-card";
      const [automation, scope] = dimensionTags[dimension.id] || ["partial", "single"];
      const tags = document.createElement("div"); tags.className = "dimension-tags";
      const automationTag = textElement("span", tagLabels[automation], `dimension-tag dimension-tag-${automation}`);
      automationTag.title = `Grau de automação: ${tagLabels[automation]}`;
      const scopeTag = textElement("span", tagLabels[scope], `dimension-tag dimension-tag-${scope}`);
      scopeTag.title = scope === "single" ? "Avaliação de uma fonte isolada" : "Avaliação por cruzamento de fontes ou períodos";
      tags.append(automationTag, scopeTag);
      card.append(textElement("h2", dimension.name), textElement("p", dimension.planned_evidence), tags);
      $("dimensions-grid").append(card);
      const option = textElement("option", dimension.name); option.value = dimension.id; $("rule-dimension").append(option);
    }
    for (const operator of ruleContract.properties.rules.items.properties.operator.enum) {
      const option = textElement("option", operator); option.value = operator; $("rule-operator").append(option);
    }
    await loadPackages(); await loadDrafts();
  } catch (error) {
    $("package-label").textContent = "Catálogo indisponível";
    $("rules-feedback").textContent = error.message;
    $("file-feedback").textContent = error.message;
  }
}
initialize();
