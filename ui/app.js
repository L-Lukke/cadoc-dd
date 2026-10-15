"use strict";

// O backend local preserva arquivos, versões, resultados e PDF no SQLite.
const selected = [];
let analyzing = false;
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
    row.className = "file-row";
    const badge = document.createElement("span");
    badge.className = "file-badge";
    badge.textContent = entry.file.name.split(".").pop().toUpperCase();
    const info = document.createElement("div");
    info.className = "file-info";
    const name = document.createElement("strong");
    name.textContent = entry.file.name;
    const detail = document.createElement("small");
    detail.textContent = `${entry.kind === "cadoc" ? "CADOC" : "Auxiliar"} · ${formatSize(entry.file.size)} · Selecionado`;
    info.append(name, detail);
    const remove = document.createElement("button");
    remove.className = "remove-file";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Remover ${entry.file.name}`);
    remove.disabled = analyzing;
    remove.addEventListener("click", () => {
      selected.splice(selected.indexOf(entry), 1);
      resetResults();
      renderFiles();
      $("file-feedback").textContent = `${entry.file.name} removido da seleção.`;
      const next = $("file-list").querySelector("button");
      (next || $("cadoc-input")).focus();
    });
    row.append(badge, info, remove);
    $("file-list").append(row);
  });
  const cadocs = selected.filter((entry) => entry.kind === "cadoc").length;
  $("file-count").textContent = selected.length;
  $("cadoc-count").textContent = cadocs;
  $("aux-count").textContent = selected.length - cadocs;
  $("total-size").textContent = formatSize(selected.reduce((sum, entry) => sum + entry.file.size, 0));
  $("empty-files").hidden = selected.length > 0;
  $("clear-files").disabled = analyzing || selected.length === 0;
  $("analyze-button").disabled = analyzing || cadocs === 0;
  $("cadoc-input").disabled = analyzing;
  $("aux-input").disabled = analyzing;
  $("analysis-package").disabled = analyzing;
  $("global-package").disabled = analyzing;
  $("current-period").disabled = analyzing;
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
      selected.push({ file, kind });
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
$("clear-files").addEventListener("click", () => { selected.length = 0; resetResults(); renderFiles(); $("file-feedback").textContent = "Seleção limpa."; $("cadoc-input").focus(); });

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
  pending_evidence: "Sem inconsistências locais; evidências pendentes",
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

function showReport(file, report, target = $("analysis-results")) {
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
  if (analyzing || !$("current-period").reportValidity()) return;
  analyzing = true;
  resetResults(); renderFiles();
  $("analysis-results").hidden = false;
  const cadocs = selected.filter(entry => entry.kind === "cadoc");
  const auxiliaries = selected.filter(entry => entry.kind === "auxiliary");
  let completed = 0;
  try {
    const batch = await postJSON("/api/batches", { label: `Lote de ${cadocs.length} CADOC(s)` });
    for (const { file } of auxiliaries) {
      await getJSON(`/api/batches/${batch.id}/attachments`, { method: "POST", headers: { "Content-Type": "application/octet-stream", "X-CADOC-Request": "1", "X-File-Name": encodeURIComponent(file.name) }, body: file });
    }
    for (const [index, { file }] of cadocs.entries()) {
      $("file-feedback").textContent = `Analisando ${index + 1} de ${cadocs.length}: ${file.name}`;
      try {
        const headers = { "Content-Type": "application/xml", "X-CADOC-Request": "1", "X-File-Name": encodeURIComponent(file.name), "X-Batch-ID": batch.id, "X-Package-Hash": $("analysis-package").value, "X-Global-Package-Hash": $("global-package").value };
        if ($("current-period").value) headers["X-Current-Period"] = $("current-period").value;
        const report = await getJSON("/api/analyze", { method: "POST", headers, body: file });
        showReport(file, report);
        completed++;
      } catch (error) {
        $("analysis-results").append(textElement("p", `${file.name}: ${error.message}`, "notice"));
      }
    }
    $("file-feedback").textContent = `${completed} de ${cadocs.length} análise(s) salva(s). ${auxiliaries.length} auxiliar(es) anexado(s), sem avaliação.`;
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
      const automatic = textElement("option", "Automática por CADOC · pacotes iniciais v1.0.0");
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
}
function updatePackageLabel() {
  $("package-label").textContent = $("analysis-package").selectedOptions[0]?.textContent || "Indisponível";
}
$("analysis-package").addEventListener("change", updatePackageLabel);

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
