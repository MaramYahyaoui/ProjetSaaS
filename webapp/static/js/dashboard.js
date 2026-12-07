"use strict";

const REFRESH_MS = 30000;
const LEVEL_HEX = { DEBUG: "#6c757d", INFO: "#0dcaf0", WARNING: "#ffc107", ERROR: "#dc3545", CRITICAL: "#212529" };

let timelineChart = null;
let levelChart = null;
let timer = null;

function setText(id, value) {
  document.getElementById(id).textContent = value;
}

/* ---------- Indicateurs et répartition par niveau ---------- */

async function loadStats() {
  const stats = await api("/api/v1/stats");
  setText("kpi-total", formatNumber(stats.total_logs));
  setText("kpi-today", formatNumber(stats.logs_today));
  setText("kpi-errors", formatNumber(stats.error_logs));
  setText("kpi-files", formatNumber(stats.files_uploaded));
  const rate = stats.total_logs ? (100 * stats.error_logs / stats.total_logs).toFixed(1).replace(".", ",") : "0";
  setText("kpi-error-rate", `${rate} % du total`);
  renderLevels(stats.by_level || {});
}

function renderLevels(byLevel) {
  const labels = Object.keys(byLevel);
  const values = labels.map((level) => byLevel[level]);
  const colors = labels.map((level) => LEVEL_HEX[level] || "#adb5bd");
  if (levelChart) {
    levelChart.data.labels = labels;
    levelChart.data.datasets[0].data = values;
    levelChart.data.datasets[0].backgroundColor = colors;
    levelChart.update();
    return;
  }
  levelChart = new Chart(document.getElementById("level-chart"), {
    type: "doughnut",
    data: { labels, datasets: [{ data: values, backgroundColor: colors }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } },
  });
}

/* ---------- Évolution des logs par heure ---------- */

async function loadTimeline() {
  const data = await api("/api/v1/stats/timeline?hours=24");
  const buckets = data.buckets || [];
  const labels = buckets.map((b) => new Date(b.time).toLocaleString("fr-FR",
    { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }));
  const totals = buckets.map((b) => b.total);
  const errors = buckets.map((b) => b.errors);
  setText("timeline-range", data.end ? `(24 h jusqu'au ${formatDate(data.end)})` : "(aucune donnée)");

  if (timelineChart) {
    timelineChart.data.labels = labels;
    timelineChart.data.datasets[0].data = totals;
    timelineChart.data.datasets[1].data = errors;
    timelineChart.update();
    return;
  }
  timelineChart = new Chart(document.getElementById("timeline-chart"), {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "Logs", data: totals, borderColor: "#0d6efd", backgroundColor: "rgba(13,110,253,.12)", fill: true, tension: 0.3 },
        { label: "Erreurs", data: errors, borderColor: "#dc3545", backgroundColor: "rgba(220,53,69,.12)", tension: 0.3 },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
    },
  });
}

/* ---------- Derniers logs ---------- */

async function loadLatest() {
  const body = document.getElementById("latest-logs");
  let data;
  try {
    data = await api("/api/v1/logs?per_page=10");
  } catch (error) {
    body.innerHTML = '<tr><td colspan="4" class="text-center text-danger py-4">Impossible de charger les logs</td></tr>';
    throw error;
  }
  if (!data.items.length) {
    body.innerHTML = '<tr><td colspan="4" class="text-center text-muted py-4">Aucun log indexé pour le moment</td></tr>';
    return;
  }
  body.innerHTML = data.items.map((log) => `
    <tr>
      <td class="text-nowrap">${escapeHtml(formatDate(log.timestamp))}</td>
      <td>${levelBadge(log.level)}</td>
      <td>${escapeHtml(log.service)}</td>
      <td class="log-message text-truncate" title="${escapeHtml(log.message)}">${escapeHtml(log.message)}</td>
    </tr>`).join("");
}
/* ---------- Fichiers uploadés (métadonnées MongoDB) ---------- */

async function loadFiles() {
  const body = document.getElementById("files-table");
  let data;
  try {
    data = await api("/api/v1/files?per_page=10");
  } catch (error) {
    body.innerHTML = '<tr><td colspan="7" class="text-center text-danger py-4">Impossible de charger les fichiers</td></tr>';
    throw error;
  }
  if (!data.items.length) {
    body.innerHTML = '<tr><td colspan="7" class="text-center text-muted py-4">Aucun fichier uploadé pour le moment</td></tr>';
    return;
  }
  body.innerHTML = data.items.map((f) => `
    <tr>
      <td class="text-break">${escapeHtml(f.filename)}<div class="small text-muted">${escapeHtml(f.file_id)}</div></td>
      <td><span class="badge text-bg-light border">${escapeHtml((f.type || "").toUpperCase())}</span></td>
      <td class="text-end text-nowrap">${formatSize(f.size_bytes)}</td>
      <td class="text-nowrap">${escapeHtml(formatDate(f.uploaded_at))}</td>
      <td class="text-nowrap">${escapeHtml(formatDate(f.indexed_at))}</td>
      <td>${statusBadge(f.status)}${f.error ? `<div class="small text-danger">${escapeHtml(f.error)}</div>` : ""}</td>
      <td class="text-end text-nowrap">${formatNumber(f.logs_count)} <span class="text-muted small">/ ${formatNumber(f.rows_validated)}</span></td>
    </tr>`).join("");
}
/* ---------- Chargement et actualisation ---------- */

async function refreshAll() {
  const jobs = [["statistiques", loadStats], ["évolution", loadTimeline], ["derniers logs", loadLatest], ["fichiers", loadFiles]];
  const results = await Promise.allSettled(jobs.map(([, load]) => load()));
  const failed = jobs.filter((_, index) => results[index].status === "rejected").map(([name]) => name);
  if (failed.includes("statistiques")) {
    ["kpi-total", "kpi-today", "kpi-errors", "kpi-files"].forEach((id) => setText(id, "—"));
  }
  if (failed.length) {
    showMessage("warning", `Données indisponibles : ${failed.join(", ")}. Vérifiez l'état des services.`);
  }
  setText("last-update", `Mis à jour à ${new Date().toLocaleTimeString("fr-FR")}`);
}

function scheduleRefresh() {
  clearInterval(timer);
  if (document.getElementById("auto-refresh").checked) {
    timer = setInterval(refreshAll, REFRESH_MS);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  refreshAll();
  scheduleRefresh();
  document.getElementById("auto-refresh").addEventListener("change", scheduleRefresh);
  document.getElementById("refresh-btn").addEventListener("click", refreshAll);
});