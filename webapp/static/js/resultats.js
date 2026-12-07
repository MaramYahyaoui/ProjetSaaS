"use strict";

/* Attention : ici « $ » est jQuery (requis par DataTables) : on n'y redéfinit pas de raccourci. */
const byId = (id) => document.getElementById(id);
const FILTER_KEYS = ["q", "level", "service", "date_from", "date_to"];
const FILTER_LABELS = { q: "Texte", level: "Niveau", service: "Service", date_from: "Du", date_to: "Au" };
const SORT_KEYS = { 0: "date", 1: "level", 2: "service" }; // index de colonne -> paramètre « sort » de l'API
const DETAIL_ORDER = ["id", "timestamp", "level", "service", "endpoint", "http_method", "status_code",
                      "response_time_ms", "query_duration_ms", "user_id", "client_ip", "feature", "message", "file_id"];

/* Filtres de la recherche, lus dans l'URL (/resultats?q=...&level=...) */
function readFilters(search) {
  const source = new URLSearchParams(search);
  const filters = new URLSearchParams();
  FILTER_KEYS.forEach((key) => {
    const value = (source.get(key) || "").trim();
    if (value) filters.set(key, value);
  });
  return filters;
}

/* Paramètres DataTables (start, length, order) -> paramètres de l'API (page, per_page, sort, order) */
function apiParams(filters, dt) {
  const params = new URLSearchParams(filters);
  params.set("page", Math.floor(dt.start / dt.length) + 1);
  params.set("per_page", dt.length);
  const order = dt.order && dt.order[0];
  if (order && SORT_KEYS[order.column]) {
    params.set("sort", SORT_KEYS[order.column]);
    params.set("order", order.dir);
  }
  return params;
}

const filters = readFilters(location.search);

/* ---------- En-tête : filtres actifs, liens ---------- */

function renderHeader() {
  byId("export-btn").href = `/search/export?${filters}`;
  byId("edit-search").href = `/recherche?${filters}`;
  const badges = FILTER_KEYS.filter((key) => filters.has(key)).map((key) =>
    `<span class="badge text-bg-light border fs-6 fw-normal">${escapeHtml(FILTER_LABELS[key])} : ${escapeHtml(filters.get(key))}</span>`);
  byId("active-filters").innerHTML = badges.length
    ? badges.join("")
    : '<span class="text-muted small">Aucun filtre : tous les logs sont affichés.</span>';
}

/* ---------- Chargement d'une page de résultats ---------- */

function loadPage(dt, callback) {
  api(`/search?${apiParams(filters, dt)}`)
    .then((res) => {
      byId("total-count").textContent = `${formatNumber(res.total)} résultat${res.total > 1 ? "s" : ""}`;
      callback({ draw: dt.draw, recordsTotal: res.total, recordsFiltered: res.total, data: res.items });
    })
    .catch((error) => {
      showMessage("danger", error.message);
      byId("total-count").textContent = "erreur";
      callback({ draw: dt.draw, recordsTotal: 0, recordsFiltered: 0, data: [] });
    });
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

/* ---------- Initialisation du tableau ---------- */

if (typeof document !== "undefined" && typeof $ !== "undefined") {
  document.addEventListener("DOMContentLoaded", () => {
    renderHeader();
    $("#results-table").DataTable({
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
  });
}