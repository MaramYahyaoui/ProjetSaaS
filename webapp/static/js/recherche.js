"use strict";

const byId = (id) => document.getElementById(id);
const LEVEL_NAMES = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];
const FILTER_LABELS = { level: "Niveau", service: "Service", date_from: "Du", date_to: "Au" };
let historyItems = [];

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

async function runSearch(event) {
  event.preventDefault();
  const params = formParams();
  const from = params.get("date_from");
  const to = params.get("date_to");
  if (from && to && from > to) {
    feedback("danger", "La date de début doit être antérieure ou égale à la date de fin.");
    return;
  }
  feedback("", "");
  setLoading(true);
  try {
    const probe = new URLSearchParams(params);
    probe.set("per_page", "1"); // on ne veut ici que le nombre de résultats
    const data = await api(`/search?${probe}`);
    if (data.total === 0) {
      feedback("warning", "<strong>Aucun résultat</strong> pour cette recherche. Élargissez vos critères.");
    } else {
      feedback("success", `<strong>${formatNumber(data.total)}</strong> résultat${data.total > 1 ? "s" : ""} trouvé${data.total > 1 ? "s" : ""}. `
        + `<a class="alert-link" href="/resultats?${escapeHtml(params.toString())}">Afficher les résultats <i class="bi bi-arrow-right"></i></a>`);
    }
    loadHistory();
  } catch (error) {
    feedback("danger", escapeHtml(error.message));
  } finally {
    setLoading(false);
  }
}

function resetForm() {
  byId("search-form").reset();
  feedback("", "");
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
    if (button) fillForm(historyParams(historyItems[Number(button.dataset.index)]));
  });
  await loadServices();
  fillForm(new URLSearchParams(location.search)); // retour depuis la page de résultats
  loadHistory();
});