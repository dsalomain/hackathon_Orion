from blynk_client import update_blynk, PRIORITY_MAP

import json
import math
import os

from datetime import datetime
from pathlib import Path
from threading import RLock

from flask import Flask, jsonify, request
from dotenv import load_dotenv


# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")

DB_CONFIG = Path(
    os.getenv("MISSIONS_DB_PATH", "missions_db.json")
)

if DB_CONFIG.is_absolute():
    DB_PATH = DB_CONFIG
else:
    DB_PATH = BASE_DIR / DB_CONFIG

HOST = os.getenv("FLASK_HOST", "0.0.0.0")
PORT = int(os.getenv("FLASK_PORT", "5000"))
DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"

app = Flask(__name__)

DB_LOCK = RLock()


# ============================================================
# 2. GESTION DE LA BASE JSON
# ============================================================

def empty_database():
    return {
        "missions": [],
        "robot_events": []
    }


def save_database(database):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    temporary_file = DB_PATH.with_suffix(".tmp")

    temporary_file.write_text(
        json.dumps(database, indent=4, ensure_ascii=False),
        encoding="utf-8"
    )

    temporary_file.replace(DB_PATH)


def load_database():
    if not DB_PATH.exists():
        database = empty_database()
        save_database(database)
        return database

    with DB_PATH.open("r", encoding="utf-8") as file:
        database = json.load(file)

    if not isinstance(database, dict):
        raise ValueError("Format de base de données invalide.")

    database.setdefault("missions", [])
    database.setdefault("robot_events", [])

    return database


with DB_LOCK:
    if not DB_PATH.exists():
        save_database(empty_database())


# ============================================================
# 3. FONCTIONS DE VALIDATION
# ============================================================

def valid_timestamp(value):
    if not isinstance(value, str):
        return False

    try:
        timestamp = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        return timestamp.tzinfo is not None

    except ValueError:
        return False


def valid_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def error_response(code, message, status_code):
    return jsonify({
        "error": {
            "code": code,
            "message": message
        }
    }), status_code


def validate_message(data, expected_type, expected_source):
    if not isinstance(data, dict):
        return "Le message doit être un objet JSON."

    if data.get("type") != expected_type:
        return f"Le type attendu est {expected_type}."

    if data.get("source") != expected_source:
        return f"La source attendue est {expected_source}."

    if not valid_timestamp(data.get("timestamp")):
        return "Timestamp ISO8601 invalide."

    if not isinstance(data.get("payload"), dict):
        return "Le payload doit être un objet JSON."

    return None


# ============================================================
# 4. ROUTE : HEALTH CHECK
# ============================================================

@app.route("/health", methods=["GET"])
def health():

    return jsonify({
        "status": "ok",
        "service": "EcoTana Backend",
        "message": "Le serveur Flask fonctionne."
    }), 200


# ============================================================
# 5. ROUTE : CREER UNE MISSION
# ============================================================

@app.route("/missions", methods=["POST"])
def create_mission():

    data = request.get_json(silent=True)

    validation_error = validate_message(
        data,
        "mission_created",
        "colab"
    )

    if validation_error:
        return error_response(
            "INVALID_MESSAGE",
            validation_error,
            400
        )

    payload = data["payload"]

    required_fields = [
        "mission_id",
        "robot_id",
        "priority",
        "stops",
        "route_distance_km",
        "naive_distance_km",
        "gain_percent",
        "status"
    ]

    for field in required_fields:
        if field not in payload:
            return error_response(
                "MISSING_FIELD",
                f"Champ manquant : {field}",
                400
            )

    if not isinstance(payload["mission_id"], str) or not payload["mission_id"].strip():
        return error_response("INVALID_MISSION_ID", "mission_id invalide.", 400)

    if not isinstance(payload["robot_id"], str) or not payload["robot_id"].strip():
        return error_response("INVALID_ROBOT_ID", "robot_id invalide.", 400)

    if payload["priority"] not in ["HIGH", "MEDIUM", "LOW"]:
        return error_response(
            "INVALID_PRIORITY",
            "Priorité invalide.",
            400
        )

    if payload["status"] != "PENDING":
        return error_response(
            "INVALID_STATUS",
            "Une nouvelle mission doit avoir le statut PENDING.",
            400
        )

    if (
        not isinstance(payload["stops"], list)
        or len(payload["stops"]) == 0
        or not all(
            isinstance(stop, str) and stop.strip()
            for stop in payload["stops"]
        )
    ):
        return error_response(
            "INVALID_STOPS",
            "La liste des arrêts est invalide.",
            400
        )

    numeric_fields = [
        "route_distance_km",
        "naive_distance_km",
        "gain_percent"
    ]

    for field in numeric_fields:
        if not valid_number(payload[field]):
            return error_response(
                "INVALID_NUMBER",
                f"Valeur numérique invalide : {field}",
                400
            )

        if payload[field] < 0:
            return error_response(
                "NEGATIVE_VALUE",
                f"La valeur {field} ne peut pas être négative.",
                400
            )

    with DB_LOCK:

        database = load_database()

        for mission in database["missions"]:
            if mission["payload"]["mission_id"] == payload["mission_id"]:
                return error_response(
                    "DUPLICATE_MISSION",
                    "Cette mission existe déjà.",
                    409
                )

        database["missions"].append(data)

        save_database(database)

    update_blynk({
        "V3": PRIORITY_MAP.get(payload["priority"], 1),
        "V6": payload.get("gain_percent", 0),
    })

    return jsonify({
        "message": "Mission enregistrée avec succès.",
        "mission": data
    }), 201


# ============================================================
# 6. ROUTE : CONSULTER LES MISSIONS
# ============================================================

@app.route("/missions", methods=["GET"])
def get_missions():

    with DB_LOCK:
        database = load_database()

    return jsonify({
        "count": len(database["missions"]),
        "missions": database["missions"]
    }), 200


# ============================================================
# 7. ROUTE : RECUPERER LA PROCHAINE MISSION
# ============================================================

@app.route("/missions/next", methods=["GET"])
def get_next_mission():

    with DB_LOCK:
        database = load_database()

        for mission in database["missions"]:

            if mission["payload"]["status"] == "PENDING":

                return jsonify(mission), 200

    return error_response(
        "NO_PENDING_MISSION",
        "Aucune mission en attente.",
        404
    )


# ============================================================
# 8. ROUTE : RECEVOIR LES EVENEMENTS DU ROBOT
# ============================================================

@app.route("/robot/events", methods=["POST"])
def robot_events():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return error_response("INVALID_JSON", "JSON invalide.", 400)

    event_type = data.get("type")

    allowed_events = [
        "mission_received",
        "robot_position",
        "collection_done"
    ]

    if event_type not in allowed_events:
        return error_response(
            "INVALID_EVENT",
            "Type d'événement non autorisé.",
            400
        )

    validation_error = validate_message(
        data,
        event_type,
        "robot"
    )

    if validation_error:
        return error_response(
            "INVALID_MESSAGE",
            validation_error,
            400
        )

    payload = data["payload"]

    mission_id = payload.get("mission_id")
    robot_id = payload.get("robot_id")

    if not isinstance(mission_id, str) or not mission_id.strip():
        return error_response("INVALID_MISSION_ID", "mission_id invalide.", 400)

    if not isinstance(robot_id, str) or not robot_id.strip():
        return error_response("INVALID_ROBOT_ID", "robot_id invalide.", 400)

    if event_type == "mission_received":
        if payload.get("status") != "ACCEPTED":
            return error_response(
                "INVALID_STATUS",
                "Le statut doit être ACCEPTED.",
                400
            )

    elif event_type == "robot_position":

        if not isinstance(payload.get("current_target"), str):
            return error_response(
                "INVALID_TARGET",
                "current_target invalide.",
                400
            )

        if not isinstance(payload.get("state"), str):
            return error_response(
                "INVALID_STATE",
                "state invalide.",
                400
            )

        progress = payload.get("progress_percent")

        if not valid_number(progress) or not 0 <= progress <= 100:
            return error_response(
                "INVALID_PROGRESS",
                "progress_percent doit être entre 0 et 100.",
                400
            )

    elif event_type == "collection_done":

        if not isinstance(payload.get("bin_id"), str):
            return error_response(
                "INVALID_BIN",
                "bin_id invalide.",
                400
            )

        fill_level = payload.get("fill_level_after")

        if not valid_number(fill_level) or not 0 <= fill_level <= 100:
            return error_response(
                "INVALID_FILL_LEVEL",
                "fill_level_after doit être entre 0 et 100.",
                400
            )

    with DB_LOCK:

        database = load_database()

        mission = next(
            (
                item for item in database["missions"]
                if item["payload"]["mission_id"] == mission_id
            ),
            None
        )

        if mission is None:
            return error_response(
                "MISSION_NOT_FOUND",
                "Mission introuvable.",
                404
            )

        mission_payload = mission["payload"]

        if mission_payload["robot_id"] != robot_id:
            return error_response(
                "ROBOT_MISMATCH",
                "Ce robot n'est pas associé à cette mission.",
                403
            )

        if event_type == "mission_received":

            mission_payload["status"] = "ACCEPTED"

        elif event_type == "robot_position":

            if mission_payload["status"] != "ACCEPTED":
                return error_response(
                    "MISSION_NOT_ACCEPTED",
                    "La mission doit d'abord être acceptée.",
                    409
                )

        elif event_type == "collection_done":

            if mission_payload["status"] != "ACCEPTED":
                return error_response(
                    "MISSION_NOT_ACCEPTED",
                    "La mission doit d'abord être acceptée.",
                    409
                )

            if payload["bin_id"] not in mission_payload["stops"]:
                return error_response(
                    "UNKNOWN_BIN",
                    "Ce bac ne fait pas partie de la mission.",
                    400
                )

        database["robot_events"].append(data)

        if event_type == "collection_done":

            collected_bins = {
                event["payload"]["bin_id"]
                for event in database["robot_events"]
                if (
                    event["type"] == "collection_done"
                    and event["payload"]["mission_id"] == mission_id
                )
            }

            all_stops = set(mission_payload["stops"])

            if all_stops.issubset(collected_bins):
                mission_payload["status"] = "COMPLETED"

        save_database(database)

    if event_type == "mission_received":
        update_blynk({
            "V4": payload.get("status", "ACCEPTED"),
        })
    elif event_type == "robot_position":
        update_blynk({
            "V4": payload.get("state", "IDLE"),
            "V5": payload.get("progress_percent", 0),
        })
    elif event_type == "collection_done":
        update_blynk({
            "V4": "COLLECTED",
            "V5": 100,
        })

    return jsonify({
        "message": "Événement du robot enregistré.",
        "event_type": event_type,
        "mission_id": mission_id
    }), 201


# ============================================================
# 9. LANCEMENT DU SERVEUR
# ============================================================

if __name__ == "__main__":

    print("=" * 50)
    print("TANA PROPRE & SURE - BACKEND")
    print("=" * 50)
    print(f"Serveur : http://{HOST}:{PORT}")
    print(f"Base de données : {DB_PATH}")
    print("=" * 50)

    app.run(
        host=HOST,
        port=PORT,
        debug=DEBUG,
        use_reloader=False
    )
