"""Tests backend via Flask test client — exécuter : python test_backend.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_TMPDIR = Path(tempfile.mkdtemp(prefix="tana_backend_"))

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

# DB, bacs et graphe de test AVANT l'import de app
# Tests hors réseau : faux jeton Blynk, aucun appel réel (push désactivé ci-dessous).
os.environ["BLYNK_TOKEN"] = "faux-jeton-blynk-test"
os.environ["BLYNK_AUTH_TOKEN"] = "faux-jeton-blynk-test"
os.environ["MISSIONS_DB"] = str(_TMPDIR / "test_db.json")
os.environ["BINS_FILE"] = str(_TMPDIR / "bins.json")
os.environ["GRAPH_FILE"] = str(ROOT / "data" / "quartier_graph.json")

from app import _empty_db, _save_db, app  # noqa: E402

setattr(sys.modules["app"], "_push_blynk", lambda *args, **kwargs: None)


def _write_bins():
    Path(os.environ["BINS_FILE"]).write_text(json.dumps(FIXTURE_BINS), encoding="utf-8")


def _reset():
    _save_db(_empty_db())
    _write_bins()


_write_bins()


def test_health():
    r = app.test_client().get("/health")
    assert r.status_code == 200 and r.get_json()["status"] == "ok"
    assert r.get_json()["service"] == "tana-propre-sure-backend"
    print("  ✓ /health")


def test_create_mission():
    _reset()
    c = app.test_client()
    r = c.post("/missions", json={
        "type": "mission_created", "source": "colab",
        "payload": {
            "mission_id": "M_001", "robot_id": "ROBOT_01", "priority": "HIGH",
            "stops": ["BAC_01", "BAC_03"], "route_distance_km": 1.5,
            "naive_distance_km": 2.0, "gain_percent": 25.0, "status": "PENDING",
        },
    })
    assert r.status_code == 201, r.get_data(as_text=True)
    assert r.get_json() == {"status": "ok", "mission_id": "M_001"}
    print("  ✓ POST /missions")


def test_duplicate_mission():
    _reset()
    c = app.test_client()
    body = {"payload": {"mission_id": "M_DUP", "robot_id": "ROBOT_01", "status": "PENDING"}}
    assert c.post("/missions", json=body).status_code == 201
    r2 = c.post("/missions", json=body)
    assert r2.status_code == 200 and r2.get_json()["status"] == "duplicate"
    print("  ✓ doublon rejeté")


def test_next_mission():
    _reset()
    c = app.test_client()
    c.post("/missions", json={"payload": {
        "mission_id": "M_NEXT", "robot_id": "ROBOT_01", "status": "PENDING", "stops": ["BAC_01"],
    }})
    r = c.get("/missions/next?robot_id=ROBOT_01")
    assert r.status_code == 200 and r.get_json()["status"] == "SENT"
    assert c.get("/missions/next?robot_id=ROBOT_01").status_code == 204
    print("  ✓ GET /missions/next")


def test_robot_status_marks_done():
    _reset()
    c = app.test_client()
    c.post("/missions", json={"payload": {
        "mission_id": "M_ST", "robot_id": "ROBOT_01", "status": "PENDING",
    }})
    c.get("/missions/next?robot_id=ROBOT_01")
    r = c.post("/robot/status", json={
        "type": "robot_position", "source": "robot",
        "payload": {"robot_id": "ROBOT_01", "mission_id": "M_ST",
                    "state": "DONE", "progress_percent": 100},
    })
    assert r.status_code == 200
    assert c.get("/missions").get_json()[0]["status"] == "DONE"
    assert "ROBOT_01" in c.get("/state").get_json()["robot_state"]
    print("  ✓ POST /robot/status (mission DONE)")


def test_invalid_envelope():
    _reset()
    r = app.test_client().post("/missions", json={"foo": "bar"})
    assert r.status_code == 400
    print("  ✓ enveloppe invalide rejetée")


def test_robot_lifecycle_and_collection():
    _reset()
    c = app.test_client()
    c.post("/missions", json={"payload": {
        "mission_id": "M_LIFE", "robot_id": "ROBOT_01", "status": "PENDING",
        "stops": ["BAC_01", "BAC_02"],
    }})
    assert c.get("/missions/next?robot_id=ROBOT_01").status_code == 200

    r = c.post("/robot/status", json={
        "type": "mission_received", "source": "robot",
        "payload": {"mission_id": "M_LIFE", "robot_id": "ROBOT_01", "status": "ACCEPTED"},
    })
    assert r.status_code == 200
    assert c.get("/missions/M_LIFE").get_json()["status"] == "ACCEPTED"

    r = c.post("/robot/status", json={
        "type": "robot_position", "source": "robot",
        "payload": {"robot_id": "ROBOT_01", "mission_id": "M_LIFE",
                    "current_target": "BAC_01", "state": "MOVING", "progress_percent": 50},
    })
    assert r.status_code == 200
    state = c.get("/robot/state?robot_id=ROBOT_01").get_json()
    assert state["progress_percent"] == 50 and state["state"] == "MOVING"

    r = c.post("/robot/status", json={
        "type": "collection_done", "source": "robot",
        "payload": {"robot_id": "ROBOT_01", "mission_id": "M_LIFE",
                    "bin_id": "BAC_01", "fill_level_after": 0},
    })
    assert r.status_code == 200
    assert c.get("/missions/M_LIFE").get_json()["status"] == "RUNNING"

    r = c.post("/robot/status", json={
        "type": "collection_done", "source": "robot",
        "payload": {"robot_id": "ROBOT_01", "mission_id": "M_LIFE",
                    "bin_id": "BAC_02", "fill_level_after": 0},
    })
    assert r.status_code == 200
    mission = c.get("/missions/M_LIFE").get_json()
    assert mission["status"] == "DONE" and mission["collected"] == ["BAC_01", "BAC_02"]
    assert c.get("/robot/state?robot_id=ROBOT_01").get_json()["progress_percent"] == 100

    bins = {b["bin_id"]: b for b in c.get("/bins").get_json()["bins"]}
    assert bins["BAC_01"]["fill_level"] == 0 and bins["BAC_02"]["fill_level"] == 0
    print("  ✓ cycle robot complet + bacs remis à zéro")


def test_bins_endpoints():
    _reset()
    c = app.test_client()
    bins = c.get("/bins").get_json()["bins"]
    assert len(bins) == 8

    r = c.patch("/bins/BAC_02", json={"fill_level": 97, "hours_since_collect": 20})
    assert r.status_code == 200
    updated = r.get_json()
    assert updated["fill_level"] == 97 and updated["hours_since_collect"] == 20

    assert c.patch("/bins/BAC_02", json={"fill_level": 150}).status_code == 400
    assert c.patch("/bins/BAC_02", json={"fill_level": -1}).status_code == 400
    assert c.patch("/bins/BAC_02", json={}).status_code == 400
    assert c.patch("/bins/BAC_999", json={"fill_level": 10}).status_code == 404

    r = c.post("/bins/BAC_02/collect")
    assert r.status_code == 200
    collected = r.get_json()
    assert collected["fill_level"] == 0 and collected["hours_since_collect"] == 0
    print("  ✓ /bins GET/PATCH/collect")


def test_generate_mission():
    _reset()
    c = app.test_client()
    r = c.post("/missions/generate", json={"robot_id": "ROBOT_01", "max_stops": 4})
    assert r.status_code == 201, r.get_data(as_text=True)
    body = r.get_json()
    assert body["type"] == "mission_created" and body["source"] == "backend"
    p = body["payload"]
    assert p["mission_id"].startswith("MISSION_")
    assert p["status"] == "PENDING" and p["priority"] == "HIGH"
    assert len(p["stops"]) == 4 and len(p["stops_detail"]) == 4
    assert p["gain_percent"] >= 0 and p["route_distance_km"] <= p["naive_distance_km"]

    stored = c.get("/missions").get_json()
    assert any(m["mission_id"] == p["mission_id"] for m in stored)

    nxt = c.get("/missions/next?robot_id=ROBOT_01")
    assert nxt.status_code == 200 and nxt.get_json()["mission_id"] == p["mission_id"]

    # Un second appel génère un nouvel identifiant unique
    r2 = c.post("/missions/generate", json={})
    assert r2.status_code == 201
    assert r2.get_json()["payload"]["mission_id"] != p["mission_id"]
    print("  ✓ POST /missions/generate")


def test_generate_mission_custom_weights():
    _reset()
    c = app.test_client()
    # Ancienneté seule : BAC_05 (14h) doit être sélectionné en priorité
    r = c.post("/missions/generate", json={"fill_weight": 0, "staleness_weight": 1, "max_stops": 1})
    assert r.status_code == 201
    assert r.get_json()["payload"]["stops"] == ["BAC_05"]
    # Remplissage seul : BAC_01 (95%) doit être sélectionné en priorité
    r = c.post("/missions/generate", json={"fill_weight": 1, "staleness_weight": 0, "max_stops": 1})
    assert r.status_code == 201
    assert r.get_json()["payload"]["stops"] == ["BAC_01"]
    assert c.post("/missions/generate", json={"max_stops": 0}).status_code == 400
    print("  ✓ POST /missions/generate (pondérations dynamiques)")


def test_security_status():
    _reset()
    c = app.test_client()
    r = c.post("/security/status", json={
        "type": "security_status", "source": "security",
        "payload": {
            "target": "EcoTanà", "vulnerability": "SQL Injection - formulaire login",
            "cvss_score": 8.6, "owasp_category": "A03:2021 - Injection",
            "status": "FIXED", "evidence": "sqlmap avant/après",
        },
    })
    assert r.status_code == 201 and r.get_json()["count"] == 1
    events = c.get("/security/status").get_json()
    assert len(events) == 1 and events[0]["payload"]["status"] == "FIXED"
    assert c.post("/security/status", json={"foo": "bar"}).status_code == 400
    print("  ✓ /security/status POST/GET")


def test_unknown_route_json():
    _reset()
    c = app.test_client()
    r = c.get("/does-not-exist")
    assert r.status_code == 404 and r.get_json()["error"] == "not_found"
    print("  ✓ 404 JSON")


if __name__ == "__main__":
    print("Running backend tests…")
    test_health()
    test_create_mission()
    test_duplicate_mission()
    test_next_mission()
    test_robot_status_marks_done()
    test_invalid_envelope()
    test_robot_lifecycle_and_collection()
    test_bins_endpoints()
    test_generate_mission()
    test_generate_mission_custom_weights()
    test_security_status()
    test_unknown_route_json()
    print("ALL TESTS PASSED ✓")
