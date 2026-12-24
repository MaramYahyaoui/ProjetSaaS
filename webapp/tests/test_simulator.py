import importlib.util
import random
from pathlib import Path

SPEC = importlib.util.spec_from_file_location("simulate_stream", Path(__file__).resolve().parents[2] / "scripts" / "simulate_stream.py")
sim = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sim)

FIELDS = {"timestamp", "level", "service", "endpoint", "http_method", "status_code", "response_time_ms",
          "query_duration_ms", "client_ip", "user_id", "feature", "message"}


def test_log_conforme_au_mapping():
    rng = random.Random(1)
    for _ in range(200):
        log = sim.build_log(rng)
        assert set(log) == FIELDS
        assert log["level"] in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
        assert log["timestamp"].endswith("Z")
        assert isinstance(log["status_code"], int) and isinstance(log["response_time_ms"], float)
        assert len(log["client_ip"].split(".")) == 4


def test_incident_fait_exploser_les_erreurs():
    rng = random.Random(2)
    def error_ratio(incident):
        logs = [sim.build_log(rng, incident) for _ in range(2000)]
        return sum(1 for l in logs if l["level"] in ("ERROR", "CRITICAL")) / len(logs)
    assert error_ratio(False) < 0.10
    assert error_ratio(True) > 0.50