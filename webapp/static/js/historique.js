"use strict";

const state = { page: 1, perPage: 20, pages: 1, items: [] };
const byId = (id) => document.getElementById(id);

function searchParams(item) {
  const params = new URLSearchParams(item.filters || {});
  if (item.query) params.set("q", item.query);
  return params;
}

function filtersHtml(item) {
  const entries = Object.entries(item.filters || {});
  if (!entries.length) return '<span class="text-muted">—</span>';
  return entries.map(([key, value]) =>
    `<span class="badge text-bg-light border">${escapeHtml(key)} : ${escapeHtml(value)}</span>`).join(" ");
}

function render() {
  const text = byId("h-filter").value.trim().toLowerCase();
  const rows = state.items.filter((item) => !text
    || (item.query || "").toLowerCase().includes(text)
    || JSON.stringify(item.filters || {}).toLowerCase().includes(text));

  byId("h-body").innerHTML = rows.length ? rows.map((item) => `
    <tr>
      <td class="text-nowrap">${escapeHtml(formatDate(item.executed_at))}</td>
      <td>${item.query ? `<strong>${escapeHtml(item.query)}</strong>` : '<span class="text-muted">(sans texte)</span>'}</td>
      <td>${filtersHtml(item)}</td>
      <td class="text-end">${formatNumber(item.results_count)}</td>
      <td class="text-end">
        <a class="btn btn-outline-primary btn-sm" href="/resultats?${escapeHtml(searchParams(item).toString())}">
          <i class="bi bi-arrow-repeat"></i> Relancer
        </a>
      </td>
    </tr>`).join("")
    : '<tr><td colspan="5" class="text-center text-muted py-4">Aucune recherche à afficher</td></tr>';
}

async function loadHistory() {
  byId("h-body").innerHTML = '<tr><td colspan="5" class="text-center text-muted py-4">Chargement…</td></tr>';
  try {
    const data = await api(`/api/v1/searches?page=${state.page}&per_page=${state.perPage}`);
    state.items = data.items;
    state.pages = Math.max(Math.ceil(data.total / data.per_page), 1);
    byId("h-summary").textContent = `${formatNumber(data.total)} recherche${data.total > 1 ? "s" : ""}`;
    byId("h-page").textContent = `Page ${data.page} sur ${state.pages}`;
    byId("h-prev").disabled = data.page <= 1;
    byId("h-next").disabled = data.page >= state.pages;
    render();
  } catch (error) {
    byId("h-body").innerHTML = `<tr><td colspan="5" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
  }
}

async function clearHistory() {
  if (!state.items.length || !confirm("Effacer tout l'historique des recherches ?")) return;
  try {
    await api("/api/v1/searches", { method: "DELETE" });
    state.page = 1;
    loadHistory();
  } catch (error) {
    showMessage("danger", error.message);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  byId("h-filter").addEventListener("input", render);
  byId("h-clear").addEventListener("click", clearHistory);
  byId("h-prev").addEventListener("click", () => { if (state.page > 1) { state.page -= 1; loadHistory(); } });
  byId("h-next").addEventListener("click", () => { if (state.page < state.pages) { state.page += 1; loadHistory(); } });
  loadHistory();
});