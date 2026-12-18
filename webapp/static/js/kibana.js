(function () {
  const frame = document.getElementById("kibana-frame");
  const base = frame.dataset.kibanaUrl || "http://localhost:5601";
  const loading = document.getElementById("kibana-loading");
  const errorBox = document.getElementById("kibana-error");

  // Même ID que celui défini dans Kibana (Saved objects → dashboard → Inspect)
  const DASHBOARD_ID = "4411f22c-6b41-44e0-8401-a0a7873cc849";
  const time = "_g=(refreshInterval:(pause:!f,value:30000),time:(from:now-24h,to:now))";

  frame.addEventListener("load", () => {
    loading.classList.add("d-none");
    frame.classList.remove("d-none");
  });

  // L'iframe ne signale pas une erreur si Kibana est arrêté : on teste d'abord
  fetch(base + "/api/status", { mode: "no-cors" })
    .then(() => { frame.src = `${base}/app/dashboards#/view/${DASHBOARD_ID}?embed=true&${time}`; })
    .catch(() => { loading.classList.add("d-none"); errorBox.classList.remove("d-none"); });
})();