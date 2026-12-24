"use strict";

/* Attention : « $ » est jQuery (requis par DataTables) : on n'y redéfinit pas de raccourci. */
const byId = (id) => document.getElementById(id);
const LEVEL_NAMES = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];
const FILTER_LABELS = { level: "Niveau", service: "Service", date_from: "Du", date_to: "Au" };
const SORT_KEYS = { 0: "date", 1: "level", 2: "service" }; // index de colonne -> paramètre « sort » de l'API
const DETAIL_ORDER = ["id", "timestamp", "level", "service", "endpoint", "http_method", "status_code",
                      "response_time_ms", "query_duration_ms", "user_id", "client_ip", "feature", "message", "file_id"];
let historyItems = [];
let currentFilters = new URLSearchParams(); // filtres de la recherche affichée dans le tableau
let table = null;                           // instance DataTable (créée à la première recherche)
let historyDirty = false;                   // true : recharger l'historique après la prochaine requête

/* ---------- Formulaire <-> paramètres d'URL ---------- */

function formParams() {
  const params = new URLSearchParams();
  const q = byId("q").value.trim();
  if (q) params.set("q", q);
  const levels = LEVEL_NAMES.filter((level) => byId(`level-${level}`).checked);
  if (levels.length) params.set("level", levels.join(","));
  ["service", "date_from", "date_to"].forEach((key) => {
    if (byId(key).value) params.set(key, byId(key).value);
  });
  return params;
}

function setService(value) {
  const select = byId("service");
  if (value && ![...select.options].some((o) => o.value === value)) {
    select.add(new Option(value, value)); // service absent de la liste (ex. relancé depuis l'historique)
  }
  select.value = value;
}

function fillForm(params) {
  byId("q").value = params.get("q") || "";
  const levels = (params.get("level") || "").split(",").map((v) => v.trim().toUpperCase());
  LEVEL_NAMES.forEach((level) => { byId(`level-${level}`).checked = levels.includes(level); });
  setService(params.get("service") || "");
  byId("date_from").value = params.get("date_from") || "";
  byId("date_to").value = params.get("date_to") || "";
}

/* ---------- Recherche ---------- */

function feedback(type, html) {
  byId("search-feedback").innerHTML = html ? `<div class="alert alert-${type} mb-0">${html}</div>` : "";
}

function setLoading(loading) {
  byId("search-btn").disabled = loading;
  byId("search-spinner").classList.toggle("d-none", !loading);
  byId("search-icon").classList.toggle("d-none", loading);
}

/* Paramètres DataTables (start, length, order) -> paramètres de l'API (page, per_page, sort, order) */
function apiParams(dt) {
  const params = new URLSearchParams(currentFilters);
  params.set("page", Math.floor(dt.start / dt.length) + 1);
  params.set("per_page", dt.length);
  const order = dt.order && dt.order[0];
  if (order && SORT_KEYS[order.column]) {
    params.set("sort", SORT_KEYS[order.column]);
    params.set("order", order.dir);
  }
  return params;
}

/* Chargement d'une page de résultats (appelé par DataTables) */
function loadPage(dt, callback) {
  setLoading(true);
  api(`/search?${apiParams(dt)}`)
    .then((res) => {
      byId("total-count").textContent = `${formatNumber(res.total)} résultat${res.total > 1 ? "s" : ""}`;
      callback({ draw: dt.draw, recordsTotal: res.total, recordsFiltered: res.total, data: res.items });
      if (historyDirty) { historyDirty = false; loadHistory(); }
    })
    .catch((error) => {
      feedback("danger", escapeHtml(error.message));
      byId("total-count").textContent = "erreur";
      callback({ draw: dt.draw, recordsTotal: 0, recordsFiltered: 0, data: [] });
    })
    .finally(() => setLoading(false));
}

/* ---------- Détails d'un log (modal) ---------- */

function detailValue(key, value) {
  if (key === "timestamp") return formatDate(value);
  if (value !== null && typeof value === "object") return JSON.stringify(value);
  return value;
}

async function showDetails(id) {
  const body = byId("log-modal-body");
  body.innerHTML = '<div class="text-center text-muted py-4"><div class="spinner-border spinner-border-sm"></div> Chargement…</div>';
  bootstrap.Modal.getOrCreateInstance(byId("log-modal")).show();
  try {
    const log = await api(`/api/v1/logs/${encodeURIComponent(id)}`);
    const keys = [...DETAIL_ORDER.filter((k) => k in log), ...Object.keys(log).filter((k) => !DETAIL_ORDER.includes(k))];
    body.innerHTML = '<dl class="row mb-0">' + keys.map((key) => `
      <dt class="col-sm-4 text-muted fw-normal">${escapeHtml(key)}</dt>
      <dd class="col-sm-8 text-break">${key === "level" ? levelBadge(log[key]) : escapeHtml(detailValue(key, log[key]))}</dd>`).join("") + "</dl>";
  } catch (error) {
    body.innerHTML = `<div class="alert alert-danger mb-0">${escapeHtml(error.message)}</div>`;
  }
}

/* ---------- Tableau de résultats ---------- */

function initTable() {
  table = $("#results-table").DataTable({
    serverSide: true,
    processing: true,
    searching: false,
    lengthChange: false,
    autoWidth: false,
    pageLength: 50,
    order: [[0, "desc"]],
    ajax: loadPage,
    columns: [
      { data: "timestamp", render: (d, type) => (type === "display" ? `<span class="text-nowrap">${escapeHtml(formatDate(d))}</span>` : d) },
      { data: "level", render: (d, type) => (type === "display" ? levelBadge(d) : d) },
      { data: "service", render: (d, type) => (type === "display" ? escapeHtml(d) : d) },
      { data: "message", orderable: false,
        render: (d, type) => (type === "display" ? `<span class="log-message d-inline-block text-truncate align-middle" title="${escapeHtml(d)}">${escapeHtml(d)}</span>` : d) },
      { data: "id", orderable: false, className: "text-end",
        render: (d, type) => (type === "display"
          ? `<button type="button" class="btn btn-sm btn-outline-primary" data-id="${escapeHtml(d)}"><i class="bi bi-eye"></i> Détails</button>` : d) },
    ],
    language: {
      processing: "Chargement…",
      info: "Logs _START_ à _END_ sur _TOTAL_",
      infoEmpty: "Aucun résultat",
      zeroRecords: "Aucun log ne correspond à votre recherche",
      emptyTable: "Aucun log ne correspond à votre recherche",
      paginate: { first: "«", previous: "Précédent", next: "Suivant", last: "»" },
    },
  });
  $("#results-table tbody").on("click", "button[data-id]", (event) => showDetails(event.currentTarget.dataset.id));
}

function runSearch(event) {
  if (event) event.preventDefault();
  const params = formParams();
  const from = params.get("date_from");
  const to = params.get("date_to");
  if (from && to && from > to) {
    feedback("danger", "La date de début doit être antérieure ou égale à la date de fin.");
    return;
  }
  feedback("", "");
  currentFilters = params;
  history.replaceState(null, "", params.toString() ? `/recherche?${params}` : "/recherche");
  byId("export-btn").href = `/search/export?${params}`;
  byId("results-section").classList.remove("d-none");
  historyDirty = true;
  if (table) table.ajax.reload(); // revient à la page 1
  else initTable();
  byId("results-section").scrollIntoView({ behavior: "smooth", block: "start" });
}

function resetForm() {
  byId("search-form").reset();
  feedback("", "");
  history.replaceState(null, "", "/recherche");
  byId("results-section").classList.add("d-none");
}

/* ---------- Historique des recherches (MongoDB) ---------- */

function historyParams(item) {
  const params = new URLSearchParams(item.filters || {});
  if (item.query) params.set("q", item.query);
  return params;
}

function describeSearch(item) {
  const parts = [];
  if (item.query) parts.push(`<strong>« ${escapeHtml(item.query)} »</strong>`);
  Object.entries(item.filters || {}).forEach(([key, value]) => {
    parts.push(`<span class="badge text-bg-light border">${escapeHtml(FILTER_LABELS[key] || key)} : ${escapeHtml(value)}</span>`);
  });
  return parts.join(" ");
}

async function loadHistory() {
  const list = byId("history-list");
  try {
    const data = await api("/api/v1/searches?per_page=8");
    historyItems = data.items;
  } catch (error) {
    list.innerHTML = '<div class="list-group-item text-danger small">Historique indisponible</div>';
    return;
  }
  if (!historyItems.length) {
    list.innerHTML = '<div class="list-group-item text-muted small">Aucune recherche pour le moment</div>';
    return;
  }
  list.innerHTML = historyItems.map((item, index) => `
    <button type="button" class="list-group-item list-group-item-action" data-index="${index}">
      <div>${describeSearch(item)}</div>
      <div class="small text-muted">${formatNumber(item.results_count)} résultats · ${escapeHtml(formatDate(item.executed_at))}</div>
    </button>`).join("");
}

async function clearHistory() {
  if (!historyItems.length || !confirm("Effacer tout l'historique des recherches ?")) return;
  try {
    await api("/api/v1/searches", { method: "DELETE" });
    loadHistory();
  } catch (error) {
    showMessage("danger", error.message);
  }
}

/* ---------- Initialisation ---------- */

async function loadServices() {
  try {
    const data = await api("/api/v1/services");
    data.items.forEach((name) => byId("service").add(new Option(name, name)));
  } catch (error) {
    showMessage("warning", "Liste des services indisponible : saisie impossible pour ce filtre.");
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  byId("search-form").addEventListener("submit", runSearch);
  byId("reset-btn").addEventListener("click", resetForm);
  byId("clear-history").addEventListener("click", clearHistory);
  byId("history-list").addEventListener("click", (event) => {
    const button = event.target.closest("[data-index]");
    if (!button) return;
    fillForm(historyParams(historyItems[Number(button.dataset.index)]));
    runSearch(); // relance directement la recherche
  });
  await loadServices();
  fillForm(new URLSearchParams(location.search));
  loadHistory();
  if ([...new URLSearchParams(location.search)].length) runSearch(); // F5 ou lien avec filtres dans l'URL
});