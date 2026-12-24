"use strict";

const byId = (id) => document.getElementById(id);
const IS_ADMIN = document.body.dataset.role === "admin"; // les règles ne sont modifiables que par un admin

const SEVERITY = { low: ["secondary", "Low"], medium: ["warning", "Medium"], high: ["danger", "High"], critical: ["dark", "Critical"] };
const STATUS = { active: ["danger", "Active"], acknowledged: ["info", "Acquittée"], snoozed: ["secondary", "En pause"], resolved: ["success", "Résolue"] };

function badge(map, key) {
  const [color, label] = map[key] || ["secondary", key];
  return `<span class="badge text-bg-${color}">${escapeHtml(label)}</span>`;
}

function conditionText(c) {
  if (c.type === "threshold") return `Logs ${c.operator} ${c.value}`;
  if (c.type === "pattern") return `« ${c.regex} » ≥ ${c.min_matches}`;
  if (c.type === "silence") return "Aucun log reçu";
  return "Anomalie";
}

/* ---------- Chargement ---------- */

async function loadStats() {
  try {
    const s = await api("/api/v1/alerts/stats?days=30");
    byId("k-active").textContent = formatNumber(s.active);
    byId("k-total").textContent = formatNumber(s.total);
    byId("k-mttr").textContent = s.mttr_minutes != null ? `${String(s.mttr_minutes).replace(".", ",")} min` : "—";
  } catch (error) { /* les compteurs restent à « — » */ }
}

async function loadAlerts() {
  const body = byId("alerts-body");
  const status = byId("a-status").value;
  try {
    const data = await api(`/api/v1/alerts?per_page=50${status ? `&status=${status}` : ""}`);
    if (!data.items.length) {
      body.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-4">Aucune alerte</td></tr>';
      return;
    }
    body.innerHTML = data.items.map((a) => {
      const actions = [];
      if (a.status === "active") actions.push(`<button class="btn btn-outline-primary btn-sm" data-action="acknowledge" data-id="${escapeHtml(a.alert_id)}">Acknowledge</button>`);
      if (a.status === "active" || a.status === "acknowledged") {
        actions.push(`
          <div class="btn-group">
            <button class="btn btn-outline-secondary btn-sm dropdown-toggle" data-bs-toggle="dropdown" aria-expanded="false">Snooze</button>
            <ul class="dropdown-menu">
              ${[[15, "15 min"], [60, "1 heure"], [240, "4 heures"], [1440, "24 heures"]].map(([m, l]) =>
                `<li><button class="dropdown-item" data-action="snooze" data-minutes="${m}" data-id="${escapeHtml(a.alert_id)}">${l}</button></li>`).join("")}
            </ul>
          </div>`);
      }
      if (a.status !== "resolved") actions.push(`<button class="btn btn-outline-success btn-sm" data-action="resolve" data-id="${escapeHtml(a.alert_id)}">Résoudre</button>`);
      return `
        <tr>
          <td class="text-break"><strong>${escapeHtml(a.rule_name)}</strong><div class="small text-muted">${escapeHtml(a.message)}</div></td>
          <td>${badge(SEVERITY, a.severity)}</td>
          <td>${badge(STATUS, a.status)}</td>
          <td class="text-nowrap">${escapeHtml(formatDate(a.triggered_at))}</td>
          <td class="text-end"><div class="d-inline-flex flex-wrap gap-1 justify-content-end">${actions.join("")}</div></td>
        </tr>`;
    }).join("");
  } catch (error) {
    body.innerHTML = `<tr><td colspan="5" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
  }
}

let rules = [];

async function loadRules() {
  const body = byId("rules-body");
  try {
    rules = (await api("/api/v1/alerts/rules?per_page=100")).items;
    byId("k-rules").textContent = formatNumber(rules.filter((r) => r.enabled).length);
    if (!rules.length) {
      body.innerHTML = '<tr><td colspan="6" class="text-center text-muted py-4">Aucune règle : crée la première avec « Nouvelle règle »</td></tr>';
      return;
    }
    body.innerHTML = rules.map((r) => `
      <tr>
        <td class="text-break"><strong>${escapeHtml(r.name)}</strong>${r.description ? `<div class="small text-muted">${escapeHtml(r.description)}</div>` : ""}</td>
        <td>${escapeHtml(conditionText(r.condition))}${r.filters && Object.keys(r.filters).length ? `<div class="small text-muted">${Object.entries(r.filters).map(([k, v]) => `${escapeHtml(k)} = ${escapeHtml(v)}`).join(", ")}</div>` : ""}</td>
        <td>${escapeHtml(r.window)}</td>
        <td>${badge(SEVERITY, r.severity)}</td>
        <td><div class="form-check form-switch"><input class="form-check-input" type="checkbox" role="switch" data-toggle="${escapeHtml(r.rule_id)}" aria-label="Activer la règle ${escapeHtml(r.name)}" ${r.enabled ? "checked" : ""} ${IS_ADMIN ? "" : "disabled"}></div></td>
        <td class="text-end text-nowrap">
          <button class="btn btn-outline-primary btn-sm" data-rule-action="evaluate" data-id="${escapeHtml(r.rule_id)}">Évaluer</button>
          <button class="btn btn-outline-danger btn-sm admin-only" data-rule-action="delete" data-id="${escapeHtml(r.rule_id)}" aria-label="Supprimer la règle"><i class="bi bi-trash"></i></button>
        </td>
      </tr>`).join("");
  } catch (error) {
    body.innerHTML = `<tr><td colspan="6" class="text-center text-danger py-4">${escapeHtml(error.message)}</td></tr>`;
  }
}

function refreshAll() { loadStats(); loadAlerts(); loadRules(); }

/* ---------- Actions sur les alertes ---------- */

async function alertAction(id, action, minutes) {
  try {
    await api(`/api/v1/alerts/${encodeURIComponent(id)}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(minutes ? { minutes } : {}),
    });
    loadStats();
    loadAlerts();
  } catch (error) {
    showMessage("danger", error.message);
  }
}

/* ---------- Actions sur les règles ---------- */

async function evaluateRule(id) {
  const out = await api(`/api/v1/alerts/rules/${encodeURIComponent(id)}/evaluate`, { method: "POST" });
  return out;
}

async function evaluateOne(id) {
  try {
    const out = await evaluateRule(id);
    if (out.alert) showMessage("warning", `Alerte déclenchée : ${out.alert.message}`);
    else if (out.skipped) showMessage("info", `Règle ignorée (${out.skipped}).`);
    else showMessage("success", `Pas d'alerte : ${out.evaluation.message}`);
    loadStats();
    loadAlerts();
    loadRules();
  } catch (error) {
    showMessage("danger", error.message);
  }
}

async function evaluateAll() {
  const active = rules.filter((r) => r.enabled);
  if (!active.length) { showMessage("info", "Aucune règle active à évaluer."); return; }
  let created = 0;
  for (const rule of active) {
    try {
      const out = await evaluateRule(rule.rule_id);
      if (out.alert) created += 1;
    } catch (error) {
      showMessage("danger", `${rule.name} : ${error.message}`);
    }
  }
  showMessage(created ? "warning" : "success", `${active.length} règle(s) évaluée(s), ${created} alerte(s) déclenchée(s).`);
  refreshAll();
}

async function toggleRule(id, enabled) {
  try {
    await api(`/api/v1/alerts/rules/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled }),
    });
    loadRules();
  } catch (error) {
    showMessage("danger", error.message);
    loadRules();
  }
}

async function deleteRule(id) {
  if (!confirm("Supprimer cette règle ?")) return;
  try {
    await api(`/api/v1/alerts/rules/${encodeURIComponent(id)}`, { method: "DELETE" });
    loadRules();
  } catch (error) {
    showMessage("danger", error.message);
  }
}

/* ---------- Formulaire « Nouvelle règle » ---------- */

function buildRule() {
  const type = byId("r-type").value;
  const condition = { type };
  if (type === "threshold") {
    if (byId("r-value").value === "") throw new Error("Renseigne le seuil.");
    condition.operator = byId("r-op").value;
    condition.value = Number(byId("r-value").value);
  } else if (type === "pattern") {
    condition.regex = byId("r-regex").value.trim();
    condition.min_matches = Number(byId("r-min").value || 1);
  }
  const filters = {};
  if (byId("r-level").value) filters.level = byId("r-level").value;
  if (byId("r-service").value.trim()) filters.service = byId("r-service").value.trim();
  return {
    name: byId("r-name").value.trim(),
    description: byId("r-description").value.trim(),
    condition,
    window: byId("r-window").value,
    severity: byId("r-severity").value,
    filters,
  };
}

function showFormError(text) {
  const box = byId("r-error");
  box.textContent = text;
  box.classList.toggle("d-none", !text);
}

async function testRule() {
  showFormError("");
  const box = byId("r-test");
  box.classList.add("d-none");
  try {
    const out = await api("/api/v1/alerts/rules/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildRule()),
    });
    const ev = out.evaluation;
    box.textContent = `${ev.triggered ? "La règle se déclencherait" : "La règle ne se déclencherait pas"} : ${ev.message}`;
    box.classList.remove("d-none");
  } catch (error) {
    showFormError(error.message);
  }
}

async function saveRule() {
  showFormError("");
  try {
    await api("/api/v1/alerts/rules", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(buildRule()),
    });
    bootstrap.Modal.getInstance(byId("rule-modal")).hide();
    showMessage("success", "Règle créée.");
    loadRules();
  } catch (error) {
    showFormError(error.message);
  }
}

function syncConditionFields() {
  const type = byId("r-type").value;
  byId("r-threshold").classList.toggle("d-none", type !== "threshold");
  byId("r-pattern").classList.toggle("d-none", type !== "pattern");
}

/* ---------- Initialisation ---------- */

document.addEventListener("DOMContentLoaded", () => {
  byId("a-refresh").addEventListener("click", refreshAll);
  byId("a-evaluate").addEventListener("click", evaluateAll);
  byId("a-status").addEventListener("change", loadAlerts);

  byId("a-new").addEventListener("click", () => {
    showFormError("");
    byId("r-test").classList.add("d-none");
    bootstrap.Modal.getOrCreateInstance(byId("rule-modal")).show();
  });
  byId("r-type").addEventListener("change", syncConditionFields);
  byId("r-test-btn").addEventListener("click", testRule);
  byId("r-save").addEventListener("click", saveRule);

  byId("alerts-body").addEventListener("click", (event) => {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    alertAction(button.dataset.id, button.dataset.action, button.dataset.minutes ? Number(button.dataset.minutes) : null);
  });

  byId("rules-body").addEventListener("click", (event) => {
    const button = event.target.closest("[data-rule-action]");
    if (!button) return;
    if (button.dataset.ruleAction === "evaluate") evaluateOne(button.dataset.id);
    if (button.dataset.ruleAction === "delete") deleteRule(button.dataset.id);
  });
  byId("rules-body").addEventListener("change", (event) => {
    const toggle = event.target.closest("[data-toggle]");
    if (toggle) toggleRule(toggle.dataset.toggle, toggle.checked);
  });

  refreshAll();
});