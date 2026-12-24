#!/usr/bin/env python3
"""Simulateur de flux de logs en continu, pour tester le temps réel (module H).

Envoie des logs SaaS vers le pipeline Logstash « stream » :
  - HTTP : POST d'un tableau JSON par seconde sur http://localhost:8080   (par défaut)
  - TCP  : une ligne JSON par log sur localhost:5000                       (--mode tcp)

Exemples :
  python3 scripts/simulate_stream.py --rate 20
  python3 scripts/simulate_stream.py --rate 50 --incident-after 20 --incident-duration 40
  python3 scripts/simulate_stream.py --mode tcp --duration 60

Pendant un « incident », les erreurs 5xx explosent (paiements indisponibles, requêtes lentes) :
de quoi déclencher les règles d'alerte en direct. Aucune dépendance : bibliothèque standard uniquement.
"""
import argparse
import json
import math
import random
import socket
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

SERVICES = ["web", "api", "auth", "db", "payment"]
ENDPOINTS = {
    "web": ["/dashboard", "/search", "/upload", "/fichiers"],
    "api": ["/api/v1/orders", "/api/v1/logs", "/api/v1/stats", "/api/v1/files"],
    "auth": ["/api/v1/login", "/api/v1/logout", "/api/v1/token"],
    "db": ["/query/orders", "/query/invoices", "/query/users"],
    "payment": ["/api/v1/payments", "/api/v1/refunds"],
}
FEATURES = ["dashboard", "search", "export_csv", "upload", "alerts", "kibana", "login"]
MESSAGES = {
    "DEBUG": ["Cache miss pour la clé stats:global", "Pool de connexions OK", "Requête préparée en 2 ms"],
    "INFO": ["Requête traitée", "Connexion utilisateur", "Fichier reçu", "Export CSV généré"],
    "WARNING": ["Latence élevée", "Requête SQL lente", "Tentative de connexion échouée", "File d'attente saturée à 80 %"],
    "ERROR": ["Timeout sur l'appel en aval", "HTTP 502 sur le service", "Deadlock détecté", "Échec du paiement"],
    "CRITICAL": ["Paiement indisponible : fournisseur injoignable", "Espace disque inférieur à 5 %", "Base de données injoignable"],
}
NORMAL_LEVELS = (("INFO", 80), ("DEBUG", 6), ("WARNING", 9), ("ERROR", 4), ("CRITICAL", 1))
INCIDENT_LEVELS = (("INFO", 25), ("WARNING", 10), ("ERROR", 50), ("CRITICAL", 15))


def pick(rng, weighted):
    return rng.choices([name for name, _ in weighted], weights=[w for _, w in weighted])[0]


def build_log(rng, incident=False):
    """Un log au format attendu par le mapping Elasticsearch (logs-saas-*)."""
    level = pick(rng, INCIDENT_LEVELS if incident else NORMAL_LEVELS)
    service = rng.choice(["payment", "api"]) if incident and level in ("ERROR", "CRITICAL") else rng.choice(SERVICES)
    if level in ("ERROR", "CRITICAL"):
        status = rng.choice([500, 502, 503, 504])
        response_ms = rng.uniform(3000, 9000) if incident else rng.uniform(800, 4000)
    elif level == "WARNING":
        status = rng.choice([200, 400, 404, 429])
        response_ms = rng.uniform(1500, 3500)
    else:
        status = rng.choice([200, 200, 200, 201, 204, 302])
        response_ms = rng.uniform(20, 400)
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "level": level,
        "service": service,
        "endpoint": rng.choice(ENDPOINTS[service]),
        "http_method": rng.choice(["GET", "GET", "GET", "POST", "PUT"]),
        "status_code": status,
        "response_time_ms": round(response_ms, 1),
        "query_duration_ms": round(rng.uniform(1, 60) if service != "db" else rng.uniform(50, 5000), 1),
        "client_ip": f"10.0.{rng.randint(0, 20)}.{rng.randint(1, 254)}",
        "user_id": f"u_{rng.randint(1, 60):04d}",
        "feature": rng.choice(FEATURES),
        "message": rng.choice(MESSAGES[level]),
    }


def send_http(url, logs):
    request = urllib.request.Request(url, data=json.dumps(logs).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status


def send_tcp(connection, logs):
    connection.sendall("".join(json.dumps(log) + "\n" for log in logs).encode("utf-8"))


def parse_args():
    parser = argparse.ArgumentParser(description="Simulateur de flux de logs vers Logstash")
    parser.add_argument("--mode", choices=["http", "tcp"], default="http")
    parser.add_argument("--url", default="http://localhost:8080", help="entrée HTTP de Logstash")
    parser.add_argument("--host", default="localhost", help="hôte de l'entrée TCP")
    parser.add_argument("--port", type=int, default=5000, help="port de l'entrée TCP")
    parser.add_argument("--rate", type=float, default=20, help="logs par seconde en moyenne (défaut : 20)")
    parser.add_argument("--duration", type=int, default=0, help="durée en secondes (0 = jusqu'à Ctrl+C)")
    parser.add_argument("--incident-after", type=int, default=0, help="déclenche un incident après N secondes")
    parser.add_argument("--incident-duration", type=int, default=30, help="durée de l'incident en secondes")
    parser.add_argument("--seed", type=int, default=None)
    return parser.parse_args()


def main():
    args = parse_args()
    rng = random.Random(args.seed)
    connection = None
    start, sent, failures = time.monotonic(), 0, 0
    print(f"Envoi de ~{args.rate:g} logs/s en {args.mode.upper()} (Ctrl+C pour arrêter)")
    try:
        while True:
            tick = time.monotonic()
            elapsed = tick - start
            if args.duration and elapsed >= args.duration:
                break
            incident = bool(args.incident_after) and args.incident_after <= elapsed < args.incident_after + args.incident_duration
            # le débit oscille doucement (±30 %) pour que les graphiques « vivent »
            count = max(1, round(args.rate * (1 + 0.3 * math.sin(elapsed / 7)) + rng.uniform(-1, 1)))
            logs = [build_log(rng, incident) for _ in range(count)]
            try:
                if args.mode == "http":
                    send_http(args.url, logs)
                else:
                    if connection is None:
                        connection = socket.create_connection((args.host, args.port), timeout=5)
                    send_tcp(connection, logs)
                sent += count
                failures = 0
                errors = sum(1 for log in logs if log["level"] in ("ERROR", "CRITICAL"))
                print(f"{datetime.now().strftime('%H:%M:%S')}  {count:4d} logs  {errors:3d} erreurs"
                      f"{'  [INCIDENT]' if incident else ''}  (total {sent})")
            except (urllib.error.URLError, OSError) as exc:
                failures += 1
                connection = None
                print(f"Envoi impossible ({exc}) - Logstash est-il démarré ? Nouvelle tentative…")
                if failures >= 30:
                    raise SystemExit("Abandon après 30 échecs consécutifs")
            time.sleep(max(0, 1 - (time.monotonic() - tick)))
    except KeyboardInterrupt:
        pass
    finally:
        if connection:
            connection.close()
    print(f"Terminé : {sent} logs envoyés en {time.monotonic() - start:.0f} s")


if __name__ == "__main__":
    main()