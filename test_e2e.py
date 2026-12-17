"""Test end-to-end local : algo → backend Flask → robot simulé.

Aucun réseau, aucun ngrok : tout tourne en mémoire avec des fichiers temporaires.
Exécuter depuis la racine du dépôt : python test_e2e.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent

_TMP = Path(tempfile.mkdtemp(prefix="tana_e2e_"))
_BINS = _TMP / "bacs_simules.json"
_GRAPH = ROOT / "data" / "quartier_graph.json"

FIXTURE_BINS = {"bins": [
    {"bin_id": "BAC_01", "fill_level": 95, "hours_since_collect": 12, "location": "Analakely"},
    {"bin_id": "BAC_02", "fill_level": 45, "hours_since_collect": 6, "location": "Tsaralalàna"},
    {"bin_id": "BAC_03", "fill_level": 88, "hours_since_collect": 10, "location": "Behoririka"},
    {"bin_id": "BAC_04", "fill_level": 30, "hours_since_collect": 4, "location": "Ambohipo"},
    {"bin_id": "BAC_05", "fill_level": 92, "hours_since_collect": 14, "location": "Isotry"},
    {"bin_id": "BAC_06", "fill_level": 20, "hours_since_collect": 3, "location": "Anosibe"},
    {"bin_id": "BAC_07", "fill_level": 78, "hours_since_collect": 8, "location": "Manakambahiny"},
    {"bin_id": "BAC_08", "fill_level": 60, "hours_since_collect": 5, "location": "Ambatonakanga"},
]}

# Tests hors réseau : faux jeton Blynk, aucun appel réel (push désactivé ci-dessous).
os.environ["BLYNK_TOKEN"] = "faux-jeton-blynk-test"
os.environ["BLYNK_AUTH_TOKEN"] = "faux-jeton-blynk-test"
os.environ["MISSIONS_DB"] = str(_TMP / "missions_db.json")
os.environ["BINS_FILE"] = str(_BINS)
os.environ["GRAPH_FILE"] = str(_GRAPH)

def _load_module(name: str, path: Path) -> Any:
    """Charge un module Python par son chemin (résolution Pylance et runtime)."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Impossible de charger le module : {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    return module


app_module = _load_module("app", ROOT / "backend" / "app.py")
app_module._push_blynk = lambda *args, **kwargs: None
optimizer = _load_module("optimizer", ROOT / "algo" / "optimizer.py")
_empty_db = app_module._empty_db
_save_db = app_module._save_db
app = app_module.app


def _write_bins():
    _BINS.write_text(json.dumps(FIXTURE_BINS), encoding="utf-8")


def _reset():
    _save_db(_empty_db())
    _write_bins()
    return app.test_client()


_write_bins()


def test_full_chain():
    c = _reset()
    mission = optimizer.run(
        mission_id="E2E_001", robot_id="ROBOT_01",
        bins_path=_BINS, graph_path=_GRAPH,
    )
    p = mission["payload"]
    assert p["stops"] and p["gain_percent"] >= 0

    r = c.post("/missions", json=mission)
    assert r.status_code == 201, r.get_data(as_text=True)

    # 1. Le robot récupère la mission
    r = c.get("/missions/next?robot_id=ROBOT_01")
    assert r.status_code == 200
    received = r.get_json()
    assert received["mission_id"] == "E2E_001" and received["status"] == "SENT"
    assert c.get("/missions/next?robot_id=ROBOT_01").status_code == 204

    # 2. Le robot accepte
    r = c.post("/robot/status", json={
        "type": "mission_received", "source": "robot",
        "payload": {"mission_id": "E2E_001", "robot_id": "ROBOT_01", "status": "ACCEPTED"},
    })
    assert r.status_code == 200
    assert c.get("/missions/E2E_001").get_json()["status"] == "ACCEPTED"

    # 3. Le robot se déplace et collecte chaque bac
    total = len(p["stops"])
    for i, stop in enumerate(p["stops"], start=1):
        pct = round(100 * i / total)
        assert c.post("/robot/status", json={
            "type": "robot_position", "source": "robot",
            "payload": {"robot_id": "ROBOT_01", "mission_id": "E2E_001",
                        "current_target": stop, "state": "MOVING",
                        "progress_percent": pct},
        }).status_code == 200
        assert c.post("/robot/status", json={
            "type": "collection_done", "source": "robot",
            "payload": {"robot_id": "ROBOT_01", "mission_id": "E2E_001",
                        "bin_id": stop, "fill_level_after": 0},
        }).status_code == 200

    final = c.get("/missions/E2E_001").get_json()
    assert final["status"] == "DONE", final
    assert final["collected"] == p["stops"]

    state = c.get("/robot/state?robot_id=ROBOT_01").get_json()
    assert state["mission_id"] == "E2E_001" and state["progress_percent"] == 100

    # 4. Les bacs collectés sont à zéro dans les données
    bins = {b["bin_id"]: b for b in c.get("/bins").get_json()["bins"]}
    for stop in p["stops"]:
        assert bins[stop]["fill_level"] == 0, bins[stop]
    print(f"  ✓ chaîne complète : {total} bacs collectés, mission DONE")


def test_dynamic_mission_generation():
    c = _reset()
    assert c.patch("/bins/BAC_01", json={"fill_level": 99, "hours_since_collect": 24}).status_code == 200

    r = c.post("/missions/generate", json={"robot_id": "ROBOT_02", "max_stops": 3})
    assert r.status_code == 201, r.get_data(as_text=True)
    mission = r.get_json()
    assert mission["source"] == "backend"
    p = mission["payload"]
    assert p["priority"] == "HIGH" and p["stops"][0] == "BAC_01"
    assert len(p["stops"]) == 3 and p["gain_percent"] >= 0

    r = c.get("/missions/next?robot_id=ROBOT_02")
    assert r.status_code == 200 and r.get_json()["mission_id"] == p["mission_id"]
    print("  ✓ génération dynamique depuis les bacs courants")


def test_security_report_event():
    c = _reset()
    r = c.post("/security/status", json={
        "type": "security_status", "source": "security",
        "payload": {
            "target": "EcoTanà", "vulnerability": "SQL Injection - formulaire login",
            "cvss_score": 8.6, "owasp_category": "A03:2021 - Injection",
            "status": "FIXED", "evidence": "sqlmap avant/après",
        },
    })
    assert r.status_code == 201
    events = c.get("/security/status").get_json()
    assert len(events) == 1 and events[0]["payload"]["status"] == "FIXED"
    print("  ✓ événement sécurité enregistré")


if __name__ == "__main__":
    print("Running end-to-end tests…")
    test_full_chain()
    test_dynamic_mission_generation()
    test_security_report_event()
    print("ALL E2E TESTS PASSED ✓")
