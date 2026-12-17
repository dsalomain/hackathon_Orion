"""Backend orchestrateur — Tanà Propre & Sûre.

Endpoints :
  GET  /                        — informations du service
  GET  /health                  — liveness
  POST /missions                — crée une mission (Colab / algo)
  GET  /missions                — liste des missions
  GET  /missions/<mission_id>   — détail d'une mission
  GET  /missions/next           — le robot récupère sa prochaine mission PENDING
  POST /missions/generate       — calcule et crée une mission depuis les bacs courants
  POST /robot/status            — le robot rapporte son état (position, collecte, etc.)
  GET  /robot/state             — dernier état connu d'un robot
  GET  /bins                    — niveaux de remplissage courants
  PATCH /bins/<bin_id>          — met à jour un bac (remplissage, ancienneté, lieu)
  POST /bins/<bin_id>/collect   — remet un bac à zéro (collecte manuelle)
  POST /security/status         — enregistre un événement sécurité (P5)
  GET  /security/status         — liste des événements sécurité
  GET  /state                   — dump complet de la base

Contrat détaillé : docs/json-contract.md
"""
from __future__ import annotations

import importlib.util
import json
import logging
import os
import queue
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from flask import Flask, jsonify, request

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration (surchargeable via variables d'environnement)
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent


def _load_dotenv(path: Path) -> None:
    """Charge un fichier .env simple (KEY=VALUE) sans écraser l'environnement."""
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        logger.warning("Lecture de %s impossible : %s", path, exc)
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv(BASE_DIR / ".env")

DB_FILE = Path(os.environ.get("MISSIONS_DB", str(BASE_DIR / "missions_db.json")))
BINS_FILE = Path(os.environ.get("BINS_FILE", str(ROOT_DIR / "data" / "bacs_simules.json")))
GRAPH_FILE = Path(os.environ.get("GRAPH_FILE", str(ROOT_DIR / "data" / "quartier_graph.json")))

BLYNK_TOKEN = os.environ.get("BLYNK_TOKEN", "")
BLYNK_URL = os.environ.get("BLYNK_URL", "https://blynk.cloud/external/api/update")
BLYNK_TIMEOUT = 3

PIN_PRIORITY    = os.environ.get("BLYNK_PIN_PRIORITY",    "V3")
PIN_ROBOT_STATE = os.environ.get("BLYNK_PIN_ROBOT_STATE", "V4")
PIN_PROGRESS    = os.environ.get("BLYNK_PIN_PROGRESS",    "V5")
PIN_GAIN        = os.environ.get("BLYNK_PIN_GAIN",        "V6")

API_KEY = os.environ.get("API_KEY", "")

SERVICE_NAME = "tana-propre-sure-backend"
VERSION = "1.1.0"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Stockage JSON (thread-safe, écriture atomique)
# ---------------------------------------------------------------------------
_db_lock = threading.Lock()
_bins_lock = threading.Lock()


def _empty_db() -> dict[str, Any]:
    return {"missions": [], "robot_state": {}, "security_events": []}


def _load_db() -> dict[str, Any]:
    if not DB_FILE.exists():
        return _empty_db()
    try:
        with open(DB_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _empty_db()
        data.setdefault("missions", [])
        data.setdefault("robot_state", {})
        data.setdefault("security_events", [])
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.error("DB load failed (%s): %s", DB_FILE, exc)
        return _empty_db()


def _save_db(db: dict[str, Any]) -> None:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = DB_FILE.with_suffix(DB_FILE.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    tmp.replace(DB_FILE)


def _load_bins() -> list[dict[str, Any]]:
    if not BINS_FILE.exists():
        return []
    with open(BINS_FILE, encoding="utf-8") as f:
        raw = json.load(f)
    items = raw["bins"] if isinstance(raw, dict) and "bins" in raw else raw
    if not isinstance(items, list):
        raise ValueError("Format de bacs invalide")
    return items


def _save_bins(items: list[dict[str, Any]]) -> None:
    BINS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = BINS_FILE.with_suffix(BINS_FILE.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"bins": items}, f, ensure_ascii=False, indent=2)
    tmp.replace(BINS_FILE)


# ---------------------------------------------------------------------------
# Blynk (silencieux si non configuré — parfait pour les tests locaux)
# ---------------------------------------------------------------------------
_blynk_lock = threading.Lock()
_blynk_rejected_pins: set[str] = set()
_blynk_queue: "queue.Queue[tuple[str, Any]]" = queue.Queue(maxsize=200)
_blynk_worker_started = False
_blynk_session = requests.Session()


def _push_blynk_sync(pin: str, value: Any) -> None:
    """Envoie une valeur à Blynk. Chaque pin refusé n'est signalé qu'une fois."""
    try:
        resp = _blynk_session.get(
            BLYNK_URL,
            params={"token": BLYNK_TOKEN, pin: str(value)},
            timeout=BLYNK_TIMEOUT,
        )
    except requests.RequestException as exc:
        logger.warning("Blynk push failed (pin=%s value=%s): %s", pin, value, exc)
        return
    if resp.status_code >= 400:
        with _blynk_lock:
            first_failure = pin not in _blynk_rejected_pins
            _blynk_rejected_pins.add(pin)
        if first_failure:
            logger.warning(
                "Blynk push rejected (pin=%s status=%s): %s — "
                "créer ce datastream dans le template Blynk",
                pin, resp.status_code, resp.text[:200],
            )
        else:
            logger.debug("Blynk pin %s still rejected (status=%s)", pin, resp.status_code)
    else:
        with _blynk_lock:
            _blynk_rejected_pins.discard(pin)


def _blynk_worker() -> None:
    while True:
        pin, value = _blynk_queue.get()
        try:
            _push_blynk_sync(pin, value)
        finally:
            _blynk_queue.task_done()


def _push_blynk(pin: str, value: Any) -> None:
    """Met un push Blynk en file sans bloquer la réponse HTTP du backend."""
    if not BLYNK_TOKEN:
        return
    global _blynk_worker_started
    with _blynk_lock:
        if not _blynk_worker_started:
            threading.Thread(target=_blynk_worker, name="blynk-pusher", daemon=True).start()
            _blynk_worker_started = True
    try:
        _blynk_queue.put_nowait((pin, value))
    except queue.Full:
        logger.debug("Blynk queue full; drop pin=%s", pin)


# ---------------------------------------------------------------------------
# Optimiseur (import paresseux pour ne pas bloquer si networkx manque aux tests)
# ---------------------------------------------------------------------------
def _load_optimizer():
    """Charge algo/optimizer.py par son chemin (résolution Pylance et runtime)."""
    module = sys.modules.get("optimizer")
    if module is not None:
        return module
    optimizer_path = ROOT_DIR / "algo" / "optimizer.py"
    if not optimizer_path.exists():
        raise FileNotFoundError(f"Optimiseur introuvable : {optimizer_path}")
    spec = importlib.util.spec_from_file_location("optimizer", optimizer_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Impossible de charger l'optimiseur : {optimizer_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["optimizer"] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop("optimizer", None)
        raise
    return module


# ---------------------------------------------------------------------------
# Helpers de validation
# ---------------------------------------------------------------------------
def _envelope_payload(data: Any) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    payload = data.get("payload")
    if not isinstance(payload, dict):
        return None
    return payload


def _clean_number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else float(value)


def _store_mission(payload: dict[str, Any]) -> tuple[dict[str, Any], int]:
    """Valide et stocke une mission. Retourne (corps, code HTTP)."""
    mission_id = payload.get("mission_id")
    if not isinstance(mission_id, str) or not mission_id.strip():
        return {"error": "Missing mission_id"}, 400

    stored = dict(payload)
    stored["mission_id"] = mission_id.strip()
    stored.setdefault("robot_id", "ROBOT_01")
    stored.setdefault("priority", "MEDIUM")
    stored.setdefault("stops", [])
    stored.setdefault("status", "PENDING")
    stored.setdefault("received_at", _now_iso())

    with _db_lock:
        db = _load_db()
        if any(m.get("mission_id") == stored["mission_id"] for m in db["missions"]):
            return {"status": "duplicate", "mission_id": stored["mission_id"]}, 200
        db["missions"].append(stored)
        _save_db(db)

    _push_blynk(PIN_PRIORITY, stored.get("priority", "N/A"))
    _push_blynk(PIN_GAIN, stored.get("gain_percent", 0))
    logger.info(
        "Mission %s stored (priority=%s, stops=%s, gain=%s%%)",
        stored["mission_id"], stored.get("priority"), stored.get("stops"),
        stored.get("gain_percent"),
    )
    return {"status": "ok", "mission_id": stored["mission_id"]}, 201


def _find_mission(db: dict[str, Any], mission_id: str | None) -> dict[str, Any] | None:
    if not mission_id:
        return None
    return next((m for m in db["missions"] if m.get("mission_id") == mission_id), None)


def _mark_bin_collected(bin_id: str) -> tuple[dict[str, Any] | None, str | None]:
    """Remet un bac à zéro dans BINS_FILE. Retourne (bac, code_erreur)."""
    with _bins_lock:
        try:
            items = _load_bins()
        except (json.JSONDecodeError, OSError, ValueError):
            return None, "bins_unavailable"
        for item in items:
            if item.get("bin_id") == bin_id:
                item["fill_level"] = 0
                item["hours_since_collect"] = 0
                try:
                    _save_bins(items)
                except OSError:
                    return None, "bins_save_failed"
                return item, None
    return None, "bin_not_found"


# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------
app = Flask(__name__)


@app.before_request
def _api_key_guard():
    """Clé API optionnelle : activée seulement si API_KEY est défini."""
    if not API_KEY or request.method == "OPTIONS":
        return None
    if request.path in ("/", "/health"):
        return None
    supplied = request.headers.get("X-API-Key") or request.args.get("api_key", "")
    if supplied != API_KEY:
        return jsonify({"error": "unauthorized", "message": "Clé API invalide ou manquante."}), 401
    return None


@app.after_request
def _cors_headers(resp):
    resp.headers.setdefault("Access-Control-Allow-Origin", "*")
    resp.headers.setdefault("Access-Control-Allow-Headers", "Content-Type, X-API-Key")
    resp.headers.setdefault("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
    return resp


@app.errorhandler(404)
def _not_found(_err):
    return jsonify({"error": "not_found", "path": request.path}), 404


@app.errorhandler(405)
def _method_not_allowed(_err):
    return jsonify({"error": "method_not_allowed", "path": request.path}), 405


@app.get("/")
def index():
    return jsonify({
        "service": SERVICE_NAME,
        "version": VERSION,
        "contract": "docs/json-contract.md",
        "endpoints": [
            "GET /health", "POST /missions", "GET /missions", "GET /missions/<id>",
            "GET /missions/next", "POST /missions/generate",
            "POST /robot/status", "GET /robot/state",
            "GET /bins", "PATCH /bins/<id>", "POST /bins/<id>/collect",
            "POST /security/status", "GET /security/status", "GET /state",
        ],
    }), 200


@app.get("/health")
def health():
    with _db_lock:
        db = _load_db()
    return jsonify({
        "status": "ok",
        "service": SERVICE_NAME,
        "version": VERSION,
        "time": _now_iso(),
        "blynk_configured": bool(BLYNK_TOKEN),
        "missions": len(db["missions"]),
    }), 200


# --- Missions --------------------------------------------------------------
@app.post("/missions")
def create_mission():
    """Reçoit une mission (enveloppe {type, timestamp, source, payload})."""
    data = request.get_json(silent=True)
    payload = _envelope_payload(data)
    if payload is None:
        return jsonify({"error": "Invalid envelope: expected {payload: {...}}"}), 400
    body, code = _store_mission(payload)
    return jsonify(body), code


@app.post("/missions/generate")
def generate_mission():
    """Calcule une mission depuis les bacs et le graphe courants, puis la crée."""
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict):
        return jsonify({"error": "Invalid JSON body"}), 400

    robot_id = str(body.get("robot_id") or "ROBOT_01")
    mission_id = body.get("mission_id")
    if mission_id is not None and not isinstance(mission_id, str):
        return jsonify({"error": "mission_id must be a string"}), 400

    try:
        max_stops = int(body.get("max_stops", 5))
        fill_weight = float(body.get("fill_weight", 0.7))
        staleness_weight = float(body.get("staleness_weight", 0.3))
    except (TypeError, ValueError):
        return jsonify({
            "error": "max_stops, fill_weight and staleness_weight must be numbers"
        }), 400
    if max_stops < 1:
        return jsonify({"error": "max_stops must be >= 1"}), 400

    try:
        optimizer = _load_optimizer()
    except Exception as exc:
        logger.exception("Optimizer import failed")
        return jsonify({"error": "optimizer_unavailable", "message": str(exc)}), 503

    with _bins_lock:
        try:
            bins_raw = _load_bins()
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            return jsonify({"error": "bins_unavailable", "message": str(exc)}), 500

    try:
        graph, depot = optimizer.load_graph(GRAPH_FILE)
        bins = optimizer.parse_bins(bins_raw)
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        return jsonify({"error": "data_invalid", "message": str(exc)}), 500
    if not bins:
        return jsonify({"error": "no_bins", "message": "Aucun bac dans BINS_FILE"}), 409

    if not mission_id:
        mission_id = optimizer.new_mission_id()
        with _db_lock:
            existing = {m.get("mission_id") for m in _load_db()["missions"]}
        base, suffix = mission_id, 1
        while mission_id in existing:
            mission_id = f"{base}_{suffix}"
            suffix += 1

    mission = optimizer.plan_mission(
        bins=bins, graph=graph, depot=depot,
        mission_id=mission_id, robot_id=robot_id,
        max_stops=max_stops, fill_weight=fill_weight,
        staleness_weight=staleness_weight, source="backend",
    )
    result, code = _store_mission(mission["payload"])
    if code != 201:
        return jsonify(result), code
    return jsonify(mission), 201


@app.get("/missions")
def list_missions():
    with _db_lock:
        return jsonify(_load_db()["missions"]), 200


@app.get("/missions/next")
def next_mission():
    """Le robot poll ici. Renvoie la 1ère mission PENDING pour ce robot."""
    robot_id = request.args.get("robot_id", "ROBOT_01")
    with _db_lock:
        db = _load_db()
        for m in db["missions"]:
            if m.get("robot_id") == robot_id and m.get("status") == "PENDING":
                m["status"] = "SENT"
                _save_db(db)
                logger.info("Mission %s dispatched to %s", m["mission_id"], robot_id)
                return jsonify(m), 200
    return "", 204


@app.get("/missions/<mission_id>")
def get_mission(mission_id: str):
    with _db_lock:
        mission = _find_mission(_load_db(), mission_id)
    if mission is None:
        return jsonify({"error": "mission_not_found", "mission_id": mission_id}), 404
    return jsonify(mission), 200


# --- Robot -----------------------------------------------------------------
@app.post("/robot/status")
def robot_status():
    """Le robot rapporte son état : position, mission reçue, collecte, erreur."""
    data = request.get_json(silent=True)
    payload = _envelope_payload(data)
    if payload is None:
        return jsonify({"error": "Invalid envelope"}), 400

    robot_id = payload.get("robot_id")
    if not robot_id:
        return jsonify({"error": "Missing robot_id"}), 400

    event_type = data.get("type") or "robot_position"
    mission_id = payload.get("mission_id")
    state = payload.get("state") or payload.get("status") or ""
    progress = payload.get("progress_percent")
    now = _now_iso()

    with _db_lock:
        db = _load_db()
        previous = db["robot_state"].get(robot_id, {})
        merged = {**previous, **payload}
        merged["robot_id"] = robot_id
        merged["state"] = state or previous.get("state", "")
        merged["last_update"] = now
        if progress is not None:
            merged["progress_percent"] = progress
        db["robot_state"][robot_id] = merged

        final_done = False
        mission = _find_mission(db, mission_id)
        if mission is not None:
            stops = mission.get("stops") or []
            if (event_type == "mission_received" or state == "ACCEPTED") and mission.get("status") != "DONE":
                mission["status"] = "ACCEPTED"
            if event_type == "collection_done":
                collected = mission.setdefault("collected", [])
                bin_id = payload.get("bin_id")
                if bin_id and bin_id not in collected:
                    collected.append(bin_id)
                if not stops or bin_id == stops[-1] or set(stops).issubset(set(collected)):
                    mission["status"] = "DONE"
                    final_done = True
                elif mission.get("status") != "DONE":
                    mission["status"] = "RUNNING"
            elif state == "DONE":
                mission["status"] = "DONE"
                final_done = True
        if final_done:
            merged["progress_percent"] = 100
            merged["state"] = "DONE"
        _save_db(db)

    if event_type == "collection_done" and payload.get("bin_id"):
        _mark_bin_collected(str(payload["bin_id"]))

    merged_state = merged.get("state", "")
    _push_blynk(PIN_ROBOT_STATE, merged_state)
    _push_blynk(PIN_PROGRESS, merged.get("progress_percent", 0))
    logger.info(
        "Robot %s event=%s state=%s progress=%s%%",
        robot_id, event_type, merged_state, merged.get("progress_percent", 0),
    )
    return jsonify({"status": "ok", "state": state}), 200


@app.get("/robot/state")
def robot_state():
    robot_id = request.args.get("robot_id", "ROBOT_01")
    with _db_lock:
        state = _load_db()["robot_state"].get(robot_id, {})
    return jsonify(state), 200


# --- Bacs ------------------------------------------------------------------
@app.get("/bins")
def get_bins():
    with _bins_lock:
        try:
            items = _load_bins()
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            return jsonify({"error": "bins_unavailable", "message": str(exc)}), 500
    return jsonify({"bins": items}), 200


@app.patch("/bins/<bin_id>")
def update_bin(bin_id: str):
    """Met à jour remplissage / ancienneté / lieu d'un bac."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON body"}), 400

    updates: dict[str, Any] = {}
    if "fill_level" in data:
        try:
            fill = float(data["fill_level"])
        except (TypeError, ValueError):
            return jsonify({"error": "fill_level must be a number"}), 400
        if not (0 <= fill <= 100):
            return jsonify({"error": "fill_level must be between 0 and 100"}), 400
        updates["fill_level"] = _clean_number(fill)
    if "hours_since_collect" in data:
        try:
            hours = float(data["hours_since_collect"])
        except (TypeError, ValueError):
            return jsonify({"error": "hours_since_collect must be a number"}), 400
        if hours < 0:
            return jsonify({"error": "hours_since_collect must be >= 0"}), 400
        updates["hours_since_collect"] = _clean_number(hours)
    if "location" in data:
        if not isinstance(data["location"], str):
            return jsonify({"error": "location must be a string"}), 400
        updates["location"] = data["location"]

    if not updates:
        return jsonify({"error": "No updatable fields (fill_level, hours_since_collect, location)"}), 400

    with _bins_lock:
        try:
            items = _load_bins()
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            return jsonify({"error": "bins_unavailable", "message": str(exc)}), 500
        for item in items:
            if item.get("bin_id") == bin_id:
                item.update(updates)
                try:
                    _save_bins(items)
                except OSError as exc:
                    return jsonify({"error": "bins_save_failed", "message": str(exc)}), 500
                return jsonify(item), 200
    return jsonify({"error": "bin_not_found", "bin_id": bin_id}), 404


@app.post("/bins/<bin_id>/collect")
def collect_bin(bin_id: str):
    """Simule la collecte d'un bac : remplissage et ancienneté remis à zéro."""
    item, error = _mark_bin_collected(bin_id)
    if error == "bin_not_found":
        return jsonify({"error": error, "bin_id": bin_id}), 404
    if error == "bins_unavailable":
        return jsonify({"error": error}), 500
    if error == "bins_save_failed":
        return jsonify({"error": error}), 500
    return jsonify(item), 200


# --- Sécurité (compatibilité P5) -------------------------------------------
@app.post("/security/status")
def add_security_event():
    data = request.get_json(silent=True)
    payload = _envelope_payload(data)
    if payload is None:
        return jsonify({"error": "Invalid envelope"}), 400
    event = {
        "type": data.get("type", "security_status"),
        "timestamp": data.get("timestamp") or _now_iso(),
        "source": data.get("source", "security"),
        "payload": payload,
        "received_at": _now_iso(),
    }
    with _db_lock:
        db = _load_db()
        db["security_events"].append(event)
        _save_db(db)
        count = len(db["security_events"])
    return jsonify({"status": "ok", "count": count}), 201


@app.get("/security/status")
def list_security_events():
    with _db_lock:
        events = _load_db()["security_events"]
    return jsonify(events), 200


@app.get("/state")
def dump_state():
    with _db_lock:
        return jsonify(_load_db()), 200


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
