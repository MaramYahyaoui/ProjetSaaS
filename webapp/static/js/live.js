"use strict";

const byId = (id) => document.getElementById(id);
const LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"];
const MAX_LINES = 500;    // lignes affichées : buffer circulaire du DOM
const MAX_BUFFER = 2000;  // logs gardés en mémoire pour pouvoir re-filtrer
const CHART_POINTS = 60;  // une minute d'historique, un point par seconde

const buffer = [];
const services = new Set();
let paused = false;
let waiting = 0;
let droppedTotal = 0;
let chart = null;

/* ---------- Indicateur de connexion ---------- */

const BADGES = {
  connecting: ["secondary", "bi-hourglass-split", "Connexion…"],
  connected: ["success", "bi-broadcast", "Connecté"],
  reconnecting: ["warning", "bi-arrow-repeat", "Reconnexion…"],
  disconnected: ["danger", "bi-wifi-off", "Déconnecté"],
};

function setBadge(state) {
  const [color, icon, label] = BADGES[state];
  const badge = byId("conn-badge");
  badge.className = `badge text-bg-${color}`;
  badge.innerHTML = `<i class="bi ${icon}"></i> ${label}`; // chaînes statiques uniquement
}

/* ---------- Flux de logs ---------- */

function span(className, text) {
  const el = document.createElement("span");
  el.className = className;
  el.textContent = text; // textContent : un message de log ne peut pas injecter de HTML
  return el;
}

function timeOf(ev) {
  const date = new Date(ev["@timestamp"]);
  return Number.isNaN(date.getTime()) ? "--:--:--" : date.toLocaleTimeString("fr-FR");
}

function lineFor(ev) {
  const row = document.createElement("div");
  row.className = `log-line lvl-${LEVELS.includes(ev.level) ? ev.level : "OTHER"}`;
  row.append(span("log-time", timeOf(ev)), span("log-level", ev.level || "?"),
             span("log-service", ev.service || "-"), span("log-msg", ev.message || ""));
  return row;
}

function matches(ev) {
  const level = byId("f-level").value;
  const service = byId("f-service").value;
  return (!level || ev.level === level) && (!service || ev.service === service);
}

function updateInfo() {
  const shown = byId("log-box").childElementCount;
  const wait = paused ? ` · ⏸ en pause : ${waiting} nouveau${waiting > 1 ? "x" : ""} log${waiting > 1 ? "s" : ""}` : "";
  byId("buffer-info").textContent = `${shown} affiché${shown > 1 ? "s" : ""} · ${buffer.length} en mémoire (max ${MAX_BUFFER})${wait}`;
  byId("dropped-info").textContent = droppedTotal ? `${droppedTotal} logs ignorés (flux trop rapide pour l'affichage)` : "";
}

function renderAll() {
  const box = byId("log-box");
  box.replaceChildren(...buffer.filter(matches).slice(-MAX_LINES).map(lineFor));
  if (byId("f-scroll").checked) box.scrollTop = box.scrollHeight;
  updateInfo();
}

function addServiceOption(name) {
  const option = new Option(name, name);
  const select = byId("f-service");
  const index = [...select.options].findIndex((o, i) => i > 0 && o.value > name);
  select.add(option, index === -1 ? null : index);
}

function addEvents(items) {
  const box = byId("log-box");
  const fragment = document.createDocumentFragment();
  let shown = 0;
  for (const ev of items) {
    buffer.push(ev);
    if (ev.service && !services.has(ev.service)) { services.add(ev.service); addServiceOption(ev.service); }
    if (!matches(ev)) continue;
    if (paused) { waiting += 1; continue; }
    fragment.appendChild(lineFor(ev));
    shown += 1;
  }
  if (buffer.length > MAX_BUFFER) buffer.splice(0, buffer.length - MAX_BUFFER);
  if (shown) {
    box.appendChild(fragment);
    while (box.childElementCount > MAX_LINES) box.firstElementChild.remove(); // buffer circulaire
    if (byId("f-scroll").checked) box.scrollTop = box.scrollHeight;
  }
  updateInfo();
}

function togglePause() {
  paused = !paused;
  const button = byId("btn-pause");
  button.innerHTML = paused ? '<i class="bi bi-play-fill"></i> Reprendre' : '<i class="bi bi-pause-fill"></i> Pause';
  button.classList.toggle("btn-warning", paused);
  button.classList.toggle("btn-outline-primary", !paused);
  if (!paused) { waiting = 0; renderAll(); } else updateInfo();
}

/* ---------- Compteurs et graphique animé ---------- */

function initChart() {
  if (typeof Chart === "undefined") return;
  chart = new Chart(byId("live-chart"), {
    type: "line",
    data: {
      labels: [],
      datasets: [
        { label: "Logs / s", data: [], borderColor: "#1d3a9e", backgroundColor: "rgba(29,58,158,.12)", fill: true, tension: 0.35, pointRadius: 0 },
        { label: "Erreurs / s", data: [], borderColor: "#c62828", tension: 0.35, pointRadius: 0 },
      ],
    },
    options: {
      maintainAspectRatio: false,
      animation: { duration: 700, easing: "easeOutQuart" }, // transition douce entre deux secondes
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } }, x: { ticks: { maxTicksLimit: 6 } } },
      plugins: { legend: { position: "bottom" } },
    },
  });
}

function onMetrics(m) {
  byId("m-logs").textContent = String(m.logs_per_s).replace(".", ",");
  byId("m-errors").textContent = formatNumber(m.errors_per_min);
  byId("m-requests").textContent = formatNumber(m.requests_per_min);
  byId("m-users").textContent = formatNumber(m.active_users);
  byId("m-clients").textContent = `vus sur 5 min · ${m.connected_users} connecté${m.connected_users > 1 ? "s" : ""} (${m.clients} onglet${m.clients > 1 ? "s" : ""})`;
  byId("conn-rate").textContent = `${String(m.logs_per_s).replace(".", ",")} logs/s · ${m.errors_per_min} erreurs/min`;
  if (!chart) return;
  chart.data.labels.push(new Date(m.ts).toLocaleTimeString("fr-FR"));
  chart.data.datasets[0].data.push(m.per_second);
  chart.data.datasets[1].data.push(m.errors_per_second);
  if (chart.data.labels.length > CHART_POINTS) {
    chart.data.labels.shift();
    chart.data.datasets.forEach((dataset) => dataset.data.shift());
  }
  chart.update();
}

/* ---------- Initialisation ---------- */

document.addEventListener("DOMContentLoaded", () => {
  initChart();
  byId("btn-pause").addEventListener("click", togglePause);
  byId("btn-clear").addEventListener("click", () => { buffer.length = 0; waiting = 0; droppedTotal = 0; renderAll(); });
  ["f-level", "f-service"].forEach((id) => byId(id).addEventListener("change", () => { if (!paused) renderAll(); }));
  byId("f-scroll").addEventListener("change", () => { if (byId("f-scroll").checked) byId("log-box").scrollTop = byId("log-box").scrollHeight; });

  const socket = window.liveSocket; // connexion partagée avec les alertes (alerts-live.js)
  if (!socket) { setBadge("disconnected"); showMessage("danger", "Connexion temps réel indisponible (bibliothèque Socket.IO non chargée)."); return; }
  const subscribe = () => { setBadge("connected"); socket.emit("subscribe"); };
  socket.on("connect", subscribe); // aussi appelé après chaque reconnexion automatique
  socket.on("disconnect", () => setBadge("disconnected"));
  socket.on("connect_error", () => setBadge(socket.active ? "reconnecting" : "disconnected"));
  socket.io.on("reconnect_attempt", () => setBadge("reconnecting"));
  socket.on("logs", (batch) => { droppedTotal += batch.dropped || 0; addEvents(batch.items || []); });
  socket.on("metrics", onMetrics);
  if (socket.connected) subscribe(); else setBadge("connecting");
});