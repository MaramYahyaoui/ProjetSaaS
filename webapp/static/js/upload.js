"use strict";
const MAX_UPLOAD_MB = Number(document.getElementById("upload-config").dataset.maxMb);
const ALLOWED = ["csv", "json", "txt"];

const POLL_MS = 2000;

let selectedFile = null;
let pollTimer = null;
const $ = (id) => document.getElementById(id);



function extensionOf(name) {
  return name.includes(".") ? name.split(".").pop().toLowerCase() : "";
}



/* ---------- Validation côté client ---------- */

function clientValidate(file) {
  const ext = extensionOf(file.name);
  if (!ALLOWED.includes(ext)) return "Format non supporté : utilisez un fichier .csv, .json ou .txt";
  const chosen = $("file-type").value;
  if (chosen !== "auto" && chosen !== ext) {
    return `Le type choisi (${chosen.toUpperCase()}) ne correspond pas à l'extension .${ext}`;
  }
  if (file.size === 0) return "Le fichier est vide";
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) {
    return `Fichier trop volumineux (${formatSize(file.size)}) : maximum ${MAX_UPLOAD_MB} Mo`;
  }
  return null;
}

function showError(text) {
  const box = $("validation-error");
  box.textContent = text || "";
  box.classList.toggle("d-none", !text);
}

/* ---------- Sélection et prévisualisation ---------- */

function reset() {
  selectedFile = null;
  $("file-input").value = "";
  $("file-info").classList.add("d-none");
  $("preview-box").classList.add("d-none");
  $("preview-empty").classList.remove("d-none");
  showError("");
}

async function selectFile(file) {
  reset();
  const problem = clientValidate(file);
  if (problem) { showError(problem); return; }

  selectedFile = file;
  $("file-name").textContent = file.name;
  $("file-size").textContent = `(${formatSize(file.size)})`;
  $("file-info").classList.remove("d-none");

  const form = new FormData();
  form.append("file", file);
  $("preview-empty").textContent = "Validation du fichier…";
  try {
    const data = await api("/upload/preview", { method: "POST", body: form });
    renderPreview(data);
  } catch (error) {
    selectedFile = null;
    $("preview-empty").textContent = "Sélectionnez un fichier pour afficher ses 10 premières lignes avant l'envoi.";
    showError(error.message);
  }
}

function renderPreview(data) {
  const columns = [...new Set(data.preview.flatMap((row) => Object.keys(row)))];
  $("preview-head").innerHTML = columns.map((c) => `<th class="text-nowrap">${escapeHtml(c)}</th>`).join("");
  $("preview-body").innerHTML = data.preview.map((row) =>
    `<tr>${columns.map((c) => `<td class="text-nowrap">${escapeHtml(row[c])}</td>`).join("")}</tr>`).join("");
  $("preview-summary").innerHTML =
    `<i class="bi bi-check-circle text-success"></i> Fichier <strong>${data.type.toUpperCase()}</strong> valide · `
    + `<strong>${formatNumber(data.rows)}</strong> lignes (aperçu des ${data.preview.length} premières)`;
  $("preview-empty").classList.add("d-none");
  $("preview-box").classList.remove("d-none");
}

/* ---------- Envoi avec progression (XHR : fetch n'expose pas la progression d'envoi) ---------- */

function sendFile(file) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const form = new FormData();
    form.append("file", file);
    xhr.open("POST", "/upload");
    xhr.upload.onprogress = (event) => {
      if (!event.lengthComputable) return;
      const pct = Math.round((100 * event.loaded) / event.total);
      const bar = $("upload-bar");
      bar.style.width = `${pct}%`;
      bar.textContent = `${pct} %`;
    };
    xhr.onload = () => {
      let body = null;
      try { body = JSON.parse(xhr.responseText); } catch (e) { /* réponse non JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else reject(new Error((body && body.error) || `Erreur ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error("Connexion au serveur impossible"));
    xhr.send(form);
  });
}

async function submit() {
  if (!selectedFile) return;
  $("submit-btn").disabled = true;
  $("cancel-btn").disabled = true;
  $("progress-card").classList.remove("d-none");
  const bar = $("upload-bar");
  bar.className = "progress-bar progress-bar-striped progress-bar-animated";
  bar.style.width = "0%";
  bar.textContent = "0 %";
  $("ingest-status").textContent = "Envoi en cours…";

  try {
    const result = await sendFile(selectedFile);
    bar.classList.remove("progress-bar-animated");
    bar.classList.add("bg-success");
    bar.textContent = "100 %";
    showMessage("success", `« ${result.filename} » envoyé (${formatNumber(result.rows)} lignes). Ingestion en cours…`);
    reset();
    loadRecent();
    followIngestion(result.file_id);
  } catch (error) {
    bar.classList.remove("progress-bar-animated");
    bar.classList.add("bg-danger");
    $("ingest-status").textContent = "";
    showMessage("danger", `Échec de l'upload : ${error.message}`, 0);
  } finally {
    $("submit-btn").disabled = false;
    $("cancel-btn").disabled = false;
  }
}

/* ---------- Suivi de l'ingestion et liste récente ---------- */

function followIngestion(fileId) {
  clearInterval(pollTimer);
  const tick = async () => {
    try {
      const doc = await api(`/api/v1/files/${encodeURIComponent(fileId)}`);
      const done = doc.status === "indexed" || doc.status === "error";
      $("ingest-status").innerHTML = `Ingestion : ${statusBadge(doc.status)} `
        + (doc.logs_count != null ? `${formatNumber(doc.logs_count)} / ${formatNumber(doc.rows_validated)} logs indexés` : "")
        + (doc.error ? ` — ${escapeHtml(doc.error)}` : "");
      loadRecent();
      if (done) {
        clearInterval(pollTimer);
        showMessage(doc.status === "indexed" ? "success" : "danger",
          doc.status === "indexed" ? `Ingestion terminée : ${formatNumber(doc.logs_count)} logs indexés.` : `Ingestion en erreur : ${doc.error || "inconnue"}`);
      }
    } catch (error) { /* on réessaie au prochain tick */ }
  };
  tick();
  pollTimer = setInterval(tick, POLL_MS);
}

async function loadRecent() {
  const body = $("recent-files");
  try {
    const data = await api("/api/v1/files?per_page=10");
    if (!data.items.length) {
      body.innerHTML = '<tr><td colspan="5" class="text-center text-muted py-4">Aucun fichier uploadé pour le moment</td></tr>';
      return;
    }
    body.innerHTML = data.items.map((f) => `
      <tr>
        <td class="text-break">${escapeHtml(f.filename)}<div class="small text-muted">${escapeHtml(f.file_id)}</div></td>
        <td class="text-nowrap">${escapeHtml(formatDate(f.uploaded_at))}</td>
        <td class="text-end text-nowrap">${formatSize(f.size_bytes)}</td>
        <td>${statusBadge(f.status)}${f.error ? `<div class="small text-danger">${escapeHtml(f.error)}</div>` : ""}</td>
        <td class="text-end">${f.logs_count != null ? formatNumber(f.logs_count) : "—"}</td>
      </tr>`).join("");
  } catch (error) {
    body.innerHTML = '<tr><td colspan="5" class="text-center text-danger py-4">Impossible de charger la liste des fichiers</td></tr>';
  }
}

/* ---------- Événements ---------- */

document.addEventListener("DOMContentLoaded", () => {
  const zone = $("drop-zone");
  const input = $("file-input");

  zone.addEventListener("click", () => input.click());
  zone.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => { if (input.files[0]) selectFile(input.files[0]); });

  ["dragenter", "dragover"].forEach((name) => zone.addEventListener(name, (e) => { e.preventDefault(); zone.classList.add("dragover"); }));
  ["dragleave", "drop"].forEach((name) => zone.addEventListener(name, (e) => { e.preventDefault(); zone.classList.remove("dragover"); }));
  zone.addEventListener("drop", (e) => {
    const files = e.dataTransfer.files;
    if (files.length > 1) { showError("Un seul fichier à la fois"); return; }
    if (files[0]) selectFile(files[0]);
  });
  // un fichier lâché à côté de la zone ne doit pas faire quitter la page
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  $("file-type").addEventListener("change", () => { if (selectedFile) selectFile(selectedFile); });
  $("clear-file").addEventListener("click", reset);
  $("cancel-btn").addEventListener("click", reset);
  $("submit-btn").addEventListener("click", submit);
  $("reload-files").addEventListener("click", loadRecent);

  loadRecent();
  setInterval(loadRecent, 10000);
});