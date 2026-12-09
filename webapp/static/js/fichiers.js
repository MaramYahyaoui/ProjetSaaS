"use strict";

const state = { page: 1, perPage: 10, sort: "uploaded_at", order: "desc", pages: 1 };
const byId = (id) => document.getElementById(id);

function buildQuery() {
  const params = new URLSearchParams({
    page: state.page, per_page: state.perPage, sort: state.sort, order: state.order,
  });
  if (byId("f-status").value) params.set("status", byId("f-status").value);
  if (byId("f-from").value) params.set("date_from", byId("f-from").value);
  if (byId("f-to").value) params.set("date_to", byId("f-to").value);
  return params.toString();
}

function render(data) {
  const body = byId("files-body");
  state.pages = Math.max(Math.ceil(data.total / data.per_page), 1);

  if (!data.items.length) {
    body.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4">Aucun fichier ne correspond aux filtres</td></tr>';
  } else {
    body.innerHTML = data.items.map((f) => `
      <tr>
        <td class="text-break">${escapeHtml(f.filename)}<div class="small text-muted">${escapeHtml(f.file_id)}</div></td>
        <td><span class="badge text-bg-light border">${escapeHtml((f.type || "").toUpperCase())}</span></td>
        <td class="text-nowrap">${escapeHtml(formatDate(f.uploaded_at))}</td>
        <td class="text-end text-nowrap">${formatSize(f.size_bytes)}</td>
        <td>${statusBadge(f.status)}${f.error ? `<div class="small text-danger">${escapeHtml(f.error)}</div>` : ""}</td>
        <td class="text-end">${f.logs_count != null ? formatNumber(f.logs_count) : "—"}</td>
      </tr>`).join("");
  }

  byId("f-summary").textContent = `${formatNumber(data.total)} fichier${data.total > 1 ? "s" : ""}`;
  byId("f-page").textContent = `Page ${data.page} sur ${state.pages}`;
  byId("f-prev").disabled = data.page <= 1;
  byId("f-next").disabled = data.page >= state.pages;

  document.querySelectorAll("[data-sort]").forEach((button) => {
    const icon = button.querySelector(".sort-icon");
    icon.textContent = button.dataset.sort === state.sort ? (state.order === "asc" ? "▲" : "▼") : "";
  });
}

async function loadFiles() {
  const from = byId("f-from").value;
  const to = byId("f-to").value;
  if (from && to && from > to) {
    showMessage("warning", "La date de début doit être antérieure à la date de fin.");
    return;
  }
  byId("files-body").innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4">Chargement…</td></tr>';
  try {
    render(await api(`/api/v1/files?${buildQuery()}`));
  } catch (error) {
    byId("files-body").innerHTML = `<tr><td colspan="6" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  byId("f-filter").addEventListener("click", () => { state.page = 1; loadFiles(); });
  byId("f-refresh").addEventListener("click", loadFiles);
  byId("f-reset").addEventListener("click", () => {
    byId("f-status").value = "";
    byId("f-from").value = "";
    byId("f-to").value = "";
    Object.assign(state, { page: 1, sort: "uploaded_at", order: "desc" });
    loadFiles();
  });
  byId("f-prev").addEventListener("click", () => { if (state.page > 1) { state.page -= 1; loadFiles(); } });
  byId("f-next").addEventListener("click", () => { if (state.page < state.pages) { state.page += 1; loadFiles(); } });

  document.querySelectorAll("[data-sort]").forEach((button) => {
    button.addEventListener("click", () => {
      const field = button.dataset.sort;
      state.order = state.sort === field && state.order === "desc" ? "asc" : "desc";
      state.sort = field;
      state.page = 1;
      loadFiles();
    });
  });

  loadFiles();
});