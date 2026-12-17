"""CLI : calcule la mission et l'affiche (ou l'envoie au backend).

Usage :
    python run_mission.py                                # dry-run, print JSON
    python run_mission.py --url https://xxx.ngrok.app    # POST au backend
    python run_mission.py --max-stops 5 --robot-id ROBOT_01
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from optimizer import (  # noqa: E402
    DEFAULT_BINS_PATH, DEFAULT_GRAPH_PATH, MAX_STOPS,
    run, send_mission,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", help="Backend base URL (ex: https://xxxx.ngrok-free.app)")
    ap.add_argument("--mission-id", default=None, help="Identifiant de mission (auto si absent)")
    ap.add_argument("--robot-id", default="ROBOT_01")
    ap.add_argument("--max-stops", type=int, default=MAX_STOPS)
    ap.add_argument("--bins", default=str(DEFAULT_BINS_PATH), help="Fichier JSON des bacs")
    ap.add_argument("--graph", default=str(DEFAULT_GRAPH_PATH), help="Fichier JSON du graphe")
    args = ap.parse_args()

    mission = run(
        mission_id=args.mission_id,
        robot_id=args.robot_id,
        bins_path=args.bins,
        graph_path=args.graph,
        max_stops=args.max_stops,
    )
    print(json.dumps(mission, indent=2, ensure_ascii=False))

    if not args.url:
        log.info("Dry-run (pas de --url) — mission non envoyée.")
        return 0
    try:
        resp = send_mission(mission, args.url)
        log.info("POST /missions → %s", resp)
        return 0
    except Exception as exc:
        log.error("Échec de l'envoi : %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
