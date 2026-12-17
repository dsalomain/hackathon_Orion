"""Mission optimizer — Tanà Propre & Sûre.

Étapes :
  1. Priorisation des bacs (score = fill x 0.7 + ancienneté x 0.3)
  2. Itinéraire optimisé (plus proche voisin) vs itinéraire naïf (ordre de priorité)
  3. Construction de l'enveloppe JSON conforme au contrat (docs/json-contract.md)
  4. (optionnel) POST vers le backend

Toutes les constantes sont surchargeables par variables d'environnement.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import networkx as nx
import requests

logger = logging.getLogger(__name__)

# --- Paramètres (surchargeables par l'environnement ou par appel) ---
try:
    FILL_WEIGHT = float(os.environ.get("FILL_WEIGHT", 0.7))
    STALENESS_WEIGHT = float(os.environ.get("STALENESS_WEIGHT", 0.3))
    MAX_STOPS = int(os.environ.get("MAX_STOPS", 5))
    HIGH_PRIORITY_THRESHOLD = float(os.environ.get("HIGH_PRIORITY_THRESHOLD", 90))
    MEDIUM_PRIORITY_THRESHOLD = float(os.environ.get("MEDIUM_PRIORITY_THRESHOLD", 60))
except ValueError as exc:  # configuration invalide
    raise RuntimeError(f"Paramètre d'environnement invalide : {exc}") from exc

_DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_BINS_PATH = Path(os.environ.get("BINS_FILE", str(_DEFAULT_DATA_DIR / "bacs_simules.json")))
DEFAULT_GRAPH_PATH = Path(os.environ.get("GRAPH_FILE", str(_DEFAULT_DATA_DIR / "quartier_graph.json")))



# Modèle

@dataclass
class Bin:
    bin_id: str
    fill_level: float
    hours_since_collect: float = 0.0
    location: str = ""

    @property
    def score(self) -> float:
        return bin_score(self)

    def to_dict(self) -> dict[str, Any]:
        return {
            "bin_id": self.bin_id,
            "fill_level": self.fill_level,
            "hours_since_collect": self.hours_since_collect,
            "location": self.location,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Bin":
        if not isinstance(d, dict) or "bin_id" not in d or "fill_level" not in d:
            raise ValueError(f"Bac invalide (bin_id et fill_level requis) : {d!r}")
        fill = max(0.0, min(100.0, float(d["fill_level"])))
        hours = max(0.0, float(d.get("hours_since_collect", 0)))
        return cls(
            bin_id=str(d["bin_id"]),
            fill_level=fill,
            hours_since_collect=hours,
            location=str(d.get("location", "")),
        )


def bin_score(
    b: Bin,
    fill_weight: float = FILL_WEIGHT,
    staleness_weight: float = STALENESS_WEIGHT,
) -> float:
    """Score de priorité d'un bac. Pondérations configurables."""
    return b.fill_level * fill_weight + b.hours_since_collect * staleness_weight


# I/O

def parse_bins(items: list[dict[str, Any]]) -> list[Bin]:
    if not isinstance(items, list):
        raise ValueError("Liste de bacs attendue")
    return [Bin.from_dict(b) for b in items]


def load_bins(path: str | Path = DEFAULT_BINS_PATH) -> list[Bin]:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    items = raw["bins"] if isinstance(raw, dict) and "bins" in raw else raw
    return parse_bins(items)


def save_bins(bins: list[Bin], path: str | Path = DEFAULT_BINS_PATH) -> None:
    """Écriture atomique de la liste des bacs."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"bins": [b.to_dict() for b in bins]}, f, ensure_ascii=False, indent=2)
    tmp.replace(target)


def load_graph(path: str | Path = DEFAULT_GRAPH_PATH) -> tuple[nx.Graph, str]:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    edges = raw.get("edges") if isinstance(raw, dict) else None
    depot = raw.get("depot", "DEPOT") if isinstance(raw, dict) else "DEPOT"
    if not isinstance(edges, list):
        raise ValueError(f"Graphe invalide (clé 'edges' requise) dans {path}")
    g = nx.Graph()
    for edge in edges:
        if not isinstance(edge, (list, tuple)) or len(edge) != 3:
            raise ValueError(f"Arête invalide : {edge!r}")
        a, b, w = edge
        weight = float(w)
        if weight < 0:
            raise ValueError(f"Poids négatif sur l'arête {a}–{b}")
        g.add_edge(str(a), str(b), weight=weight)
    if depot not in g:
        g.add_node(str(depot))
    return g, str(depot)


# Priorisation

def prioritize(
    bins: list[Bin],
    fill_weight: float = FILL_WEIGHT,
    staleness_weight: float = STALENESS_WEIGHT,
) -> list[Bin]:
    return sorted(
        bins,
        key=lambda b: bin_score(b, fill_weight, staleness_weight),
        reverse=True,
    )


def compute_priority(bins: list[Bin]) -> str:
    if not bins:
        return "LOW"
    top = bins[0].fill_level
    if top >= HIGH_PRIORITY_THRESHOLD:
        return "HIGH"
    if top >= MEDIUM_PRIORITY_THRESHOLD:
        return "MEDIUM"
    return "LOW"


# Itinéraires

def _dist(graph: nx.Graph, a: str, b: str) -> float:
    if a not in graph or b not in graph:
        logger.warning("Nœud absent du graphe (%s, %s) ; distance = +inf", a, b)
        return float("inf")
    try:
        return nx.shortest_path_length(graph, a, b, weight="weight")
    except nx.NetworkXNoPath:
        logger.warning("Aucun chemin entre %s et %s ; distance = +inf", a, b)
        return float("inf")


def _cached_distance(graph: nx.Graph):
    """Mémorise les distances d'un même calcul d'itinéraire (graphe non orienté)."""
    cache: dict[tuple[str, str], float] = {}

    def distance(a: str, b: str) -> float:
        key = (a, b) if a <= b else (b, a)
        if key not in cache:
            cache[key] = _dist(graph, a, b)
        return cache[key]

    return distance


def _valid_targets(graph: nx.Graph, bins: list[Bin], max_stops: int) -> list[str]:
    limit = max(1, int(max_stops))
    targets: list[str] = []
    for b in bins[:limit]:
        if b.bin_id in graph:
            targets.append(b.bin_id)
        else:
            logger.warning("Bac %s absent du graphe ; ignoré", b.bin_id)
    return targets


def build_optimized_route(
    graph: nx.Graph, depot: str, bins: list[Bin], max_stops: int = MAX_STOPS
) -> tuple[list[str], float]:
    """Plus proche voisin depuis le dépôt sur les `max_stops` bacs prioritaires."""
    targets = _valid_targets(graph, bins, max_stops)
    distance = _cached_distance(graph)
    route: list[str] = [depot]
    current = depot
    total = 0.0
    remaining = list(targets)

    while remaining:
        distances = {n: distance(current, n) for n in remaining}
        nxt = min(remaining, key=distances.__getitem__)
        total += distances[nxt]
        route.append(nxt)
        current = nxt
        remaining.remove(nxt)
    return route, total


def build_naive_route(
    graph: nx.Graph, depot: str, bins: list[Bin], max_stops: int = MAX_STOPS
) -> tuple[list[str], float]:
    """Route naïve : suit l'ordre de priorité sans réordonnancement."""
    targets = _valid_targets(graph, bins, max_stops)
    distance = _cached_distance(graph)
    route = [depot] + targets
    total = sum(distance(a, b) for a, b in zip(route, route[1:]))
    return route, total


# Construction & envoi de mission

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def new_mission_id(prefix: str = "MISSION") -> str:
    return f"{prefix}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}"


def _stops_detail(stops: list[str], prioritized_bins: list[Bin]) -> list[dict[str, Any]]:
    by_id = {b.bin_id: b for b in prioritized_bins}
    detail: list[dict[str, Any]] = []
    for bin_id in stops:
        b = by_id.get(bin_id)
        if b is None:
            detail.append({"bin_id": bin_id})
            continue
        detail.append({
            "bin_id": b.bin_id,
            "fill_level": b.fill_level,
            "hours_since_collect": b.hours_since_collect,
            "location": b.location,
            "score": round(b.score, 2),
        })
    return detail


def build_mission(
    mission_id: str | None,
    robot_id: str,
    prioritized_bins: list[Bin],
    opt_route: list[str],
    opt_distance: float,
    naive_distance: float,
    source: str = "colab",
) -> dict[str, Any]:
    mission_id = str(mission_id).strip() if mission_id else ""
    if not mission_id:
        mission_id = new_mission_id()

    gain = (
        round((naive_distance - opt_distance) / naive_distance * 100, 1)
        if naive_distance > 0 and naive_distance != float("inf")
        else 0.0
    )
    stops = opt_route[1:]  # on retire le dépôt
    return {
        "type": "mission_created",
        "timestamp": _now_iso(),
        "source": source,
        "payload": {
            "mission_id": mission_id,
            "robot_id": robot_id,
            "priority": compute_priority(prioritized_bins),
            "stops": stops,
            "stops_detail": _stops_detail(stops, prioritized_bins),
            "route_distance_km": round(opt_distance, 2),
            "naive_distance_km": round(naive_distance, 2),
            "gain_percent": gain,
            "status": "PENDING",
        },
    }


def plan_mission(
    bins: list[Bin],
    graph: nx.Graph,
    depot: str,
    mission_id: str | None = None,
    robot_id: str = "ROBOT_01",
    max_stops: int = MAX_STOPS,
    fill_weight: float = FILL_WEIGHT,
    staleness_weight: float = STALENESS_WEIGHT,
    source: str = "colab",
) -> dict[str, Any]:
    """Pipeline complet à partir de bacs et d'un graphe déjà chargés."""
    prioritized = prioritize(bins, fill_weight=fill_weight, staleness_weight=staleness_weight)
    opt_route, opt_dist = build_optimized_route(graph, depot, prioritized, max_stops=max_stops)
    _, naive_dist = build_naive_route(graph, depot, prioritized, max_stops=max_stops)
    return build_mission(
        mission_id, robot_id, prioritized, opt_route, opt_dist, naive_dist, source=source
    )


def send_mission(mission: dict[str, Any], backend_url: str, timeout: int = 5) -> dict[str, Any]:
    url = f"{backend_url.rstrip('/')}/missions"
    resp = requests.post(url, json=mission, timeout=timeout)
    resp.raise_for_status()
    return resp.json() if resp.content else {}


# Pipeline complet (pratique pour un notebook / un script / le backend)
def run(
    backend_url: str | None = None,
    mission_id: str | None = None,
    robot_id: str = "ROBOT_01",
    bins_path: str | Path = DEFAULT_BINS_PATH,
    graph_path: str | Path = DEFAULT_GRAPH_PATH,
    max_stops: int = MAX_STOPS,
    source: str = "colab",
) -> dict[str, Any]:
    bins = load_bins(bins_path)
    graph, depot = load_graph(graph_path)
    mission = plan_mission(
        bins, graph, depot,
        mission_id=mission_id, robot_id=robot_id,
        max_stops=max_stops, source=source,
    )

    if backend_url:
        send_mission(mission, backend_url)
        logger.info("Mission %s posted to %s", mission["payload"]["mission_id"], backend_url)
    return mission
