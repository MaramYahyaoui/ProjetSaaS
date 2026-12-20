"use strict";

/* Utilitaires partagés par toutes les pages */

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

/* Badge de niveau : le texte est toujours affiché (jamais la couleur seule) */
function levelBadge(level) {
  const known = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"].includes(level);
  return `<span class="lvl lvl-${known ? level.toLowerCase() : "debug"}">${escapeHtml(level)}</span>`;
}

function formatDate(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  return isNaN(date) ? iso : date.toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "medium" });
}

function formatNumber(value) {
  return value === null || value === undefined ? "—" : Number(value).toLocaleString("fr-FR");
}

function formatSize(bytes) {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} o`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1).replace(".", ",")} Ko`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} Mo`;
}

const STATUS_BADGES = {
  queued: ["secondary", "En attente"],
  processing: ["primary", "Ingestion en cours"],
  indexed: ["success", "Indexé"],
  error: ["danger", "Erreur"],
};

function statusBadge(status) {
  const [color, label] = STATUS_BADGES[status] || ["secondary", status];
  return `<span class="badge text-bg-${color}">${escapeHtml(label)}</span>`;
}

/* Appel de l'API : renvoie le JSON, ou lève une Error avec le message {"error": "..."} du serveur */
async function api(path, options = {}) {
  const response = await fetch(path, options);
  let data = null;
  try { data = await response.json(); } catch (e) { /* réponse non JSON */ }
  if (response.status === 401) { // session expirée : retour à la connexion
    location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`;
  }
  if (!response.ok) {
    const error = new Error((data && data.error) || `Erreur ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return data;
}

/* Message flash côté navigateur : type = success | danger | warning | info */
function showMessage(type, text, timeout = 6000) {
  const container = document.getElementById("messages");
  if (!container) return;
  const alert = document.createElement("div");
  alert.className = `alert alert-${type} alert-dismissible fade show`;
  alert.setAttribute("role", "alert");
  alert.textContent = text; // textContent : pas d'injection HTML possible
  const close = document.createElement("button");
  close.type = "button";
  close.className = "btn-close";
  close.setAttribute("data-bs-dismiss", "alert");
  close.setAttribute("aria-label", "Fermer");
  alert.appendChild(close);
  container.appendChild(alert);
  if (timeout) {
    setTimeout(() => { if (alert.isConnected) bootstrap.Alert.getOrCreateInstance(alert).close(); }, timeout);
  }
}

/* Pastille « services » du menu latéral, alimentée par /health.
   Le texte est dans .nav-label : il disparaît quand le menu est réduit à des icônes (tablette). */
async function refreshHealth() {
  const badge = document.getElementById("health-badge");
  if (!badge) return;
  const styles = { healthy: ["success", "Services OK"], degraded: ["warning", "Services dégradés"], down: ["danger", "Services arrêtés"] };
  try {
    const response = await fetch("/health");
    const data = await response.json(); // /health renvoie du JSON même en cas de panne (503)
    const [color, label] = styles[data.status] || ["secondary", "Inconnu"];
    const details = Object.entries(data.services || {}).map(([name, s]) => `${name} : ${s.status}`).join(" · ");
    badge.title = details;
    badge.innerHTML = `<span class="badge text-bg-${color}"><i class="bi bi-circle-fill small"></i><span class="nav-label"> ${label}</span></span>`;
  } catch (e) {
    badge.innerHTML = '<span class="badge text-bg-danger"><i class="bi bi-circle-fill small"></i><span class="nav-label"> Serveur injoignable</span></span>';
  }
}

document.addEventListener("DOMContentLoaded", () => {
  refreshHealth();
  setInterval(refreshHealth, 30000);
});