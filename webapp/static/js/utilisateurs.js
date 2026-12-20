"use strict";

const byId = (id) => document.getElementById(id);
const ROLE_LABELS = { user: "Utilisateur", admin: "Administrateur" };
let me = null;

function userRow(u) {
  const self = u.id === me.id;
  const roles = Object.entries(ROLE_LABELS)
    .map(([value, label]) => `<option value="${value}" ${u.role === value ? "selected" : ""}>${label}</option>`).join("");
  return `<tr>
    <td>${escapeHtml(u.name)} ${self ? '<span class="badge text-bg-light border">vous</span>' : ""}</td>
    <td>${escapeHtml(u.email)}</td>
    <td><select class="form-select form-select-sm" data-id="${escapeHtml(u.id)}" data-field="role" ${self ? "disabled" : ""}>${roles}</select></td>
    <td><div class="form-check form-switch"><input class="form-check-input" type="checkbox" data-id="${escapeHtml(u.id)}" data-field="active" aria-label="Compte actif" ${u.active ? "checked" : ""} ${self ? "disabled" : ""}></div></td>
    <td class="small text-muted">${escapeHtml(formatDate(u.last_login))}</td>
  </tr>`;
}

async function loadUsers() {
  try {
    const data = await api("/api/v1/users");
    byId("users-body").innerHTML = data.items.map(userRow).join("");
  } catch (error) {
    showMessage("danger", error.message);
  }
}

async function updateUser(id, changes) {
  try {
    await api(`/api/v1/users/${encodeURIComponent(id)}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes),
    });
    showMessage("success", "Utilisateur mis à jour.");
  } catch (error) {
    showMessage("danger", error.message);
  }
  loadUsers();
}

async function createUser(event) {
  event.preventDefault();
  const body = {
    name: byId("u-name").value, email: byId("u-email").value,
    password: byId("u-password").value, role: byId("u-role").value,
  };
  try {
    await api("/api/v1/users", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    byId("user-form").reset();
    showMessage("success", "Compte créé.");
    loadUsers();
  } catch (error) {
    showMessage("danger", error.message);
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  byId("user-form").addEventListener("submit", createUser);
  byId("users-body").addEventListener("change", (event) => {
    const el = event.target;
    if (!el.dataset.id) return;
    updateUser(el.dataset.id, { [el.dataset.field]: el.type === "checkbox" ? el.checked : el.value });
  });
  try {
    me = await api("/api/v1/auth/me");
    loadUsers();
  } catch (error) {
    showMessage("danger", error.message);
  }
});