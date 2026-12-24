"use strict";

/* Alertes visuelles en temps réel, sur toutes les pages : notification bureau, badge sur l'onglet,
   son (désactivable) et clignotement du menu. Ouvre aussi la connexion WebSocket partagée (window.liveSocket). */
(function () {
  if (!document.body.dataset.role || typeof io === "undefined") return; // visiteur non connecté, ou Socket.IO indisponible

  const KEYS = { notif: "lm.notifications", sound: "lm.sound" };
  const store = {
    get(key) { try { return localStorage.getItem(key); } catch (e) { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* stockage indisponible */ } },
  };
  const baseTitle = document.title;
  let unseen = 0;
  let audio = null;

  const socket = io({ reconnectionDelayMax: 5000 }); // reconnexion automatique, délai plafonné à 5 s
  window.liveSocket = socket;

  /* ----- badge sur l'onglet : compteur dans le titre + pastille rouge sur l'icône ----- */
  const favicon = document.getElementById("favicon");

  function drawFavicon() {
    if (!favicon) return;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 64;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.fillStyle = "#1d3a9e";
    ctx.beginPath(); ctx.arc(32, 32, 30, 0, Math.PI * 2); ctx.fill();
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 6; ctx.lineJoin = "round"; ctx.lineCap = "round";
    ctx.beginPath(); ctx.moveTo(10, 34); ctx.lineTo(22, 34); ctx.lineTo(28, 18); ctx.lineTo(37, 48); ctx.lineTo(43, 34); ctx.lineTo(54, 34); ctx.stroke();
    if (unseen > 0) {
      ctx.fillStyle = "#dc3545"; ctx.beginPath(); ctx.arc(48, 16, 16, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "#fff"; ctx.font = "bold 20px sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
      ctx.fillText(unseen > 9 ? "9+" : String(unseen), 48, 17);
    }
    favicon.href = canvas.toDataURL("image/png");
  }

  function updateBadge() {
    document.title = unseen ? `(${unseen}) ${baseTitle}` : baseTitle;
    drawFavicon();
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && unseen) { unseen = 0; updateBadge(); }
  });

  /* ----- clignotement de la barre de navigation ----- */
  function flashNav() {
    document.querySelectorAll(".sidebar-col, .mobile-bar").forEach((el) => {
      el.classList.remove("flash-alert");
      void el.offsetWidth; // relance l'animation
      el.classList.add("flash-alert");
    });
  }

  /* ----- son d'alerte (deux bips, désactivable) ----- */
  function beep() {
    if (store.get(KEYS.sound) !== "on") return;
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      [0, 0.22].forEach((delay) => {
        const osc = audio.createOscillator();
        const gain = audio.createGain();
        osc.frequency.value = 880;
        osc.connect(gain); gain.connect(audio.destination);
        const t = audio.currentTime + delay;
        gain.gain.setValueAtTime(0.0001, t);
        gain.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.18);
        osc.start(t); osc.stop(t + 0.2);
      });
    } catch (e) { /* son indisponible : sans conséquence */ }
  }

  /* ----- notification bureau (API Notification du navigateur) ----- */
  function desktopNotify(alert) {
    if (store.get(KEYS.notif) !== "on" || !("Notification" in window) || Notification.permission !== "granted") return;
    const notification = new Notification(`Alerte ${alert.severity} · ${alert.rule_name}`, {
      body: alert.message, tag: alert.alert_id, requireInteraction: alert.severity === "critical",
    });
    notification.onclick = () => { window.focus(); location.href = "/alertes"; notification.close(); };
  }

  socket.on("alert", (alert) => {
    const color = alert.severity === "critical" || alert.severity === "high" ? "danger" : "warning";
    showMessage(color, `Alerte ${alert.severity} : ${alert.rule_name} — ${alert.message}`, 20000);
    flashNav();
    beep();
    desktopNotify(alert);
    if (document.hidden) { unseen += 1; updateBadge(); }
    if (typeof refreshAll === "function") refreshAll(); // page Alertes : liste mise à jour sans recharger
  });

  /* ----- boutons du menu : notifications bureau et son ----- */
  const buttons = { notif: document.getElementById("toggle-notif"), sound: document.getElementById("toggle-sound") };

  function paint() {
    const notifOn = store.get(KEYS.notif) === "on" && "Notification" in window && Notification.permission === "granted";
    const soundOn = store.get(KEYS.sound) === "on";
    [[buttons.notif, notifOn, "bi-bell-fill", "bi-bell"], [buttons.sound, soundOn, "bi-volume-up-fill", "bi-volume-mute"]].forEach(([button, on, iconOn, iconOff]) => {
      if (!button) return;
      button.classList.toggle("btn-primary", on);
      button.classList.toggle("btn-outline-secondary", !on);
      button.setAttribute("aria-pressed", String(on));
      button.firstElementChild.className = `bi ${on ? iconOn : iconOff}`;
    });
  }

  if (buttons.notif) {
    buttons.notif.addEventListener("click", async () => {
      if (!("Notification" in window)) { showMessage("warning", "Ce navigateur ne gère pas les notifications bureau."); return; }
      if (store.get(KEYS.notif) === "on") { store.set(KEYS.notif, "off"); paint(); return; }
      const permission = Notification.permission === "default" ? await Notification.requestPermission() : Notification.permission;
      if (permission === "granted") { store.set(KEYS.notif, "on"); showMessage("success", "Notifications bureau activées."); }
      else showMessage("warning", "Notifications refusées : autorisez-les dans les réglages du navigateur.");
      paint();
    });
  }
  if (buttons.sound) {
    buttons.sound.addEventListener("click", () => {
      const on = store.get(KEYS.sound) !== "on";
      store.set(KEYS.sound, on ? "on" : "off");
      paint();
      if (on) beep(); // aperçu du son (le geste de l'utilisateur autorise l'audio)
    });
  }

  paint();
  drawFavicon();
})();