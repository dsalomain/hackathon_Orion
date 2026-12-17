"""Interface Streamlit — Tanà Propre & Sûre.

Tableau de bord du backend : bacs, missions, itinéraire et état robot.
Lancement : make frontend  (ou streamlit run frontend/app.py)
Variable d'environnement : BACKEND_URL (défaut http://127.0.0.1:5000)
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
GRAPH_FILE = ROOT_DIR / "data" / "quartier_graph.json"

DEFAULT_BACKEND = os.environ.get("BACKEND_URL", "http://127.0.0.1:5000")
FILL_WEIGHT = 0.7
STALENESS_WEIGHT = 0.3

st.set_page_config(page_title="Tanà Propre & Sûre", page_icon="🗑️", layout="wide")


# ---------------------------------------------------------------------------
# Accès au backend
# ---------------------------------------------------------------------------
def api_get(base: str, path: str) -> tuple[Any, str | None]:
    try:
        resp = requests.get(f"{base}{path}", timeout=5)
        resp.raise_for_status()
        if resp.status_code == 204 or not resp.content:
            return None, None
        return resp.json(), None
    except requests.RequestException as exc:
        return None, str(exc)


def api_post(base: str, path: str, body: dict | None = None) -> tuple[Any, str | None]:
    try:
        resp = requests.post(f"{base}{path}", json=body or {}, timeout=30)
        if resp.status_code >= 400:
            return None, f"HTTP {resp.status_code} : {resp.text[:200]}"
        return resp.json(), None
    except requests.RequestException as exc:
        return None, str(exc)


def api_patch(base: str, path: str, body: dict) -> tuple[Any, str | None]:
    try:
        resp = requests.patch(f"{base}{path}", json=body, timeout=5)
        if resp.status_code >= 400:
            return None, f"HTTP {resp.status_code} : {resp.text[:200]}"
        return resp.json(), None
    except requests.RequestException as exc:
        return None, str(exc)


def load_graph() -> tuple[list[tuple[str, str, float]], str]:
    try:
        raw = json.loads(GRAPH_FILE.read_text(encoding="utf-8"))
        edges = [(str(a), str(b), float(w)) for a, b, w in raw.get("edges", [])]
        return edges, str(raw.get("depot", "DEPOT"))
    except (OSError, ValueError, TypeError):
        return [], "DEPOT"


# ---------------------------------------------------------------------------
# Barre latérale
# ---------------------------------------------------------------------------
st.sidebar.title("Tanà Propre & Sûre")
st.sidebar.caption("Collecte intelligente des bacs d'Antananarivo")

backend_url = st.sidebar.text_input("URL du backend", DEFAULT_BACKEND).rstrip("/")
if st.sidebar.button("Actualiser", width="stretch", type="primary"):
    st.rerun()

bins_resp, bins_err = api_get(backend_url, "/bins")
missions_resp, missions_err = api_get(backend_url, "/missions")
robot_resp, _ = api_get(backend_url, "/robot/state?robot_id=ROBOT_01")
security_resp, _ = api_get(backend_url, "/security/status")

if bins_err:
    st.error(
        f"Backend injoignable sur {backend_url} ({bins_err}).\n\n"
        "Démarrez-le avec `make run` ou `make start`."
    )
    st.stop()

health, _ = api_get(backend_url, "/health")
if isinstance(health, dict):
    st.sidebar.success(f"Backend connecté — v{health.get('version', '?')}")
    st.sidebar.caption(
        f"Blynk : {'configuré' if health.get('blynk_configured') else 'non configuré'} · "
        f"{health.get('missions', 0)} mission(s) stockée(s)"
    )
service_info, _ = api_get(backend_url, "/")
with st.sidebar.expander("Informations du service (GET /)"):
    if isinstance(service_info, dict):
        st.json(service_info)
    else:
        st.caption("Indisponible.")

bins = bins_resp.get("bins", []) if isinstance(bins_resp, dict) else []
missions = missions_resp if isinstance(missions_resp, list) else []
robot_state = robot_resp if isinstance(robot_resp, dict) else {}
security_events = security_resp if isinstance(security_resp, list) else []

df_bins = pd.DataFrame(bins)
if not df_bins.empty:
    df_bins["score"] = (
        df_bins["fill_level"].astype(float) * FILL_WEIGHT
        + df_bins["hours_since_collect"].astype(float) * STALENESS_WEIGHT
    ).round(1)

# ---------------------------------------------------------------------------
# En-tête
# ---------------------------------------------------------------------------
st.title("Tableau de bord de collecte")
st.caption(f"Backend : {backend_url}")

full_bins = int((df_bins["fill_level"] >= 80).sum()) if not df_bins.empty else 0
pending = sum(1 for m in missions if m.get("status") == "PENDING")
col1, col2, col3, col4 = st.columns(4)
col1.metric("Bacs suivis", len(df_bins))
col2.metric("Bacs ≥ 80 %", full_bins)
col3.metric("Missions en attente", pending)
col4.metric("État robot", robot_state.get("state") or "—")

tab_overview, tab_bins, tab_missions, tab_route, tab_robot = st.tabs(
    ["Vue d'ensemble", "Bacs", "Missions", "Itinéraire", "Robot & sécurité"]
)

# ---------------------------------------------------------------------------
# Vue d'ensemble
# ---------------------------------------------------------------------------
with tab_overview:
    if df_bins.empty:
        st.info("Aucun bac dans le backend.")
    else:
        left, right = st.columns([3, 2])
        with left:
            st.subheader("Niveau de remplissage par bac")
            fig = px.bar(
                df_bins.sort_values("fill_level", ascending=False),
                x="bin_id",
                y="fill_level",
                color="fill_level",
                color_continuous_scale=["#2ecc71", "#f1c40f", "#e74c3c"],
                range_color=[0, 100],
                labels={"bin_id": "Bac", "fill_level": "Remplissage (%)"},
                hover_data=["location", "hours_since_collect", "score"],
            )
            fig.update_layout(yaxis_range=[0, 105], coloraxis_showscale=False)
            st.plotly_chart(fig, width="stretch")
        with right:
            st.subheader("Priorité des bacs")
            top = df_bins.sort_values("score", ascending=False)[
                ["bin_id", "location", "fill_level", "hours_since_collect", "score"]
            ]
            st.dataframe(top, width="stretch", hide_index=True)
            st.caption("Score = remplissage × 0,7 + ancienneté × 0,3")

        st.subheader("Dernières missions")
        if missions:
            df_m = pd.DataFrame(missions)
            cols = [c for c in ["mission_id", "robot_id", "priority", "status", "gain_percent", "route_distance_km"] if c in df_m.columns]
            st.dataframe(df_m[cols].iloc[::-1], width="stretch", hide_index=True)
        else:
            st.info("Aucune mission enregistrée.")

# ---------------------------------------------------------------------------
# Bacs : mise à jour et collecte
# ---------------------------------------------------------------------------
with tab_bins:
    st.subheader("Modifier un bac")
    if not bins:
        st.info("Aucun bac dans le backend.")
    else:
        bin_ids = [b["bin_id"] for b in bins]
        c1, c2, c3, c4 = st.columns([1, 1, 1, 1])
        selected = c1.selectbox("Bac", bin_ids)
        row = next((b for b in bins if b["bin_id"] == selected), {})
        fill = c2.slider("Remplissage (%)", 0, 100, int(row.get("fill_level", 0)), key=f"fill_{selected}")
        hours = c3.number_input("Heures depuis collecte", 0.0, 720.0, float(row.get("hours_since_collect", 0)), step=1.0, key=f"hours_{selected}")
        if c4.button("Enregistrer", width="stretch"):
            _, err = api_patch(backend_url, f"/bins/{selected}", {"fill_level": fill, "hours_since_collect": hours})
            if err:
                st.error(err)
            else:
                st.success(f"{selected} mis à jour.")
                st.rerun()
        if st.button(f"Marquer {selected} comme collecté"):
            _, err = api_post(backend_url, f"/bins/{selected}/collect")
            if err:
                st.error(err)
            else:
                st.success(f"{selected} remis à zéro.")
                st.rerun()

    st.subheader("Tous les bacs")
    if not df_bins.empty:
        st.dataframe(df_bins, width="stretch", hide_index=True)

# ---------------------------------------------------------------------------
# Missions : liste, détail, génération
# ---------------------------------------------------------------------------
with tab_missions:
    st.subheader("Générer une mission")
    with st.form("generate_mission"):
        g1, g2, g3 = st.columns(3)
        robot_id = g1.text_input("Robot", "ROBOT_01")
        max_stops = g2.number_input("Nombre d'arrêts", 1, 10, 5)
        gain_note = g3.empty()
        gain_note.caption("Priorité : remplissage 0,7 + ancienneté 0,3")
        submitted = st.form_submit_button("Calculer et envoyer", type="primary")
    if submitted:
        result, err = api_post(
            backend_url,
            "/missions/generate",
            {"robot_id": robot_id, "max_stops": int(max_stops)},
        )
        if err:
            st.error(err)
        else:
            payload = result.get("payload", result) if isinstance(result, dict) else {}
            st.success(
                f"Mission {payload.get('mission_id')} créée — priorité {payload.get('priority')} — "
                f"arrêts : {', '.join(payload.get('stops', []))} — "
                f"gain {payload.get('gain_percent', 0)} %"
            )
            st.rerun()

    st.subheader("Envoyer une mission JSON (POST /missions)")
    st.caption("Pour une mission calculée par l'algorithme ou le notebook Colab.")
    default_envelope = json.dumps(
        {
            "type": "mission_created",
            "timestamp": "2026-01-01T00:00:00Z",
            "source": "interface",
            "payload": {
                "mission_id": "MISSION_UI_001",
                "robot_id": "ROBOT_01",
                "priority": "MEDIUM",
                "stops": ["BAC_01", "BAC_02"],
                "gain_percent": 0,
                "status": "PENDING",
            },
        },
        ensure_ascii=False,
        indent=2,
    )
    with st.expander("Coller une enveloppe JSON"):
        raw_envelope = st.text_area("Enveloppe JSON", default_envelope, height=220, key="mission_envelope")
        if st.button("Envoyer la mission", key="send_raw_mission"):
            try:
                parsed = json.loads(raw_envelope)
            except json.JSONDecodeError as exc:
                st.error(f"JSON invalide : {exc}")
            else:
                result, err = api_post(backend_url, "/missions", parsed)
                if err:
                    st.error(err)
                else:
                    st.success(f"Réponse : {result}")
                    st.rerun()

    c_lookup, c_next = st.columns(2)
    with c_lookup:
        st.subheader("Chercher une mission (GET /missions/<id>)")
        lookup_id = st.text_input("Identifiant de mission", key="lookup_mission_id")
        if st.button("Chercher", key="lookup_mission_btn") and lookup_id.strip():
            found, err = api_get(backend_url, f"/missions/{lookup_id.strip()}")
            if err:
                st.warning(f"Introuvable ou erreur : {err}")
            else:
                st.json(found)
    with c_next:
        st.subheader("Prochaine mission du robot (GET /missions/next)")
        robot_choices = sorted({m.get("robot_id", "ROBOT_01") for m in missions} | {"ROBOT_01"})
        next_robot = st.selectbox("Robot", robot_choices, key="next_robot")
        if st.button("Récupérer la mission", key="next_mission_btn"):
            try:
                resp = requests.get(f"{backend_url}/missions/next", params={"robot_id": next_robot}, timeout=5)
                resp.raise_for_status()
                if resp.status_code == 204 or not resp.content:
                    st.info(f"Aucune mission PENDING pour {next_robot}.")
                else:
                    mission = resp.json()
                    st.success(f"Mission {mission.get('mission_id')} envoyée (statut SENT).")
                    st.json(mission)
            except requests.RequestException as exc:
                st.error(str(exc))

    st.subheader("Liste des missions")
    if not missions:
        st.info("Aucune mission. Cliquez sur « Calculer et envoyer ».")
    else:
        for m in reversed(missions):
            title = f"{m.get('mission_id')} — {m.get('status')} — priorité {m.get('priority')}"
            with st.expander(title):
                st.write(f"Robot : {m.get('robot_id')}")
                st.write(f"Arrêts : {', '.join(m.get('stops', [])) or '—'}")
                st.write(f"Distance optimisée : {m.get('route_distance_km', '—')} km")
                st.write(f"Distance naïve : {m.get('naive_distance_km', '—')} km")
                st.write(f"Gain : {m.get('gain_percent', 0)} %")
                detail = m.get("stops_detail") or []
                if detail:
                    st.dataframe(pd.DataFrame(detail), width="stretch", hide_index=True)

# ---------------------------------------------------------------------------
# Itinéraire : graphe du quartier + tournée de la dernière mission
# ---------------------------------------------------------------------------
with tab_route:
    st.subheader("Carte du quartier et itinéraire")
    edges, depot = load_graph()
    if not edges:
        st.info("Graphe introuvable (data/quartier_graph.json).")
    else:
        nodes: dict[str, tuple[float, float]] = {}
        # Disposition en cercle autour du dépôt (pas de coordonnées GPS dans le graphe).
        leaves = sorted({n for e in edges for n in e[:2]} - {depot})
        nodes[depot] = (0.0, 0.0)
        for i, name in enumerate(leaves):
            angle = 2 * math.pi * i / max(len(leaves), 1)
            nodes[name] = (math.cos(angle), math.sin(angle))

        ex, ey = [], []
        for a, b, _ in edges:
            ex += [nodes[a][0], nodes[b][0], None]
            ey += [nodes[a][1], nodes[b][1], None]

        fig = go.Figure()
        fig.add_trace(go.Scatter(x=ex, y=ey, mode="lines", line=dict(color="#b0b0b0", width=1), hoverinfo="skip", name="Rues"))
        fig.add_trace(go.Scatter(
            x=[nodes[n][0] for n in nodes], y=[nodes[n][1] for n in nodes],
            mode="markers+text", text=list(nodes.keys()), textposition="top center",
            marker=dict(size=14, color="#3498db"), name="Points",
        ))

        last_mission = next((m for m in reversed(missions) if m.get("stops")), None)
        if last_mission:
            stops = list(last_mission.get("stops", []))
            route = [depot] + [s for s in stops if s in nodes]
            if len(route) >= 2:
                rx = [nodes[n][0] for n in route]
                ry = [nodes[n][1] for n in route]
                fig.add_trace(go.Scatter(
                    x=rx, y=ry, mode="lines+markers",
                    line=dict(color="#e74c3c", width=4),
                    marker=dict(size=16, color="#e74c3c"),
                    name=f"Mission {last_mission.get('mission_id')}",
                ))
            st.caption(
                f"Itinéraire de la mission {last_mission.get('mission_id')} : "
                f"{' → '.join(route)} ({last_mission.get('route_distance_km', '—')} km, "
                f"gain {last_mission.get('gain_percent', 0)} %)"
            )
        else:
            st.caption("Aucune mission avec arrêts : le graphe est affiché seul.")

        fig.update_layout(showlegend=True, height=560, xaxis_visible=False, yaxis_visible=False, margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, width="stretch")

        if last_mission and last_mission.get("stops_detail"):
            st.subheader("Détail des arrêts")
            st.dataframe(pd.DataFrame(last_mission["stops_detail"]), width="stretch", hide_index=True)

# ---------------------------------------------------------------------------
# Robot & sécurité
# ---------------------------------------------------------------------------
with tab_robot:
    left, right = st.columns(2)
    with left:
        st.subheader("État du robot (GET /robot/state)")
        robot_choices = sorted({m.get("robot_id", "ROBOT_01") for m in missions} | {"ROBOT_01"})
        state_robot = st.selectbox("Robot", robot_choices, key="state_robot")
        state_resp, _ = api_get(backend_url, f"/robot/state?robot_id={state_robot}")
        if isinstance(state_resp, dict) and state_resp:
            st.json(state_resp)
        else:
            st.info("Aucun état robot reçu. Le robot n'a pas encore parlé au backend.")

        st.subheader("Simuler un événement robot (POST /robot/status)")
        with st.form("robot_status_form"):
            r_robot = st.text_input("Robot", "ROBOT_01")
            r_type = st.selectbox(
                "Type", ["robot_position", "mission_received", "collection_done"], key="r_type"
            )
            mission_ids = [""] + [m.get("mission_id", "") for m in missions]
            r_mission = st.selectbox("Mission", mission_ids, key="r_mission")
            r_state = st.selectbox(
                "État", ["", "MOVING", "OBSTACLE", "ACCEPTED", "DONE"], key="r_state"
            )
            r_progress = st.number_input("Progression (%)", 0, 100, 0, step=5, key="r_progress")
            bin_ids = [""] + [b.get("bin_id", "") for b in bins]
            r_bin = st.selectbox("Bac (pour collection_done)", bin_ids, key="r_bin")
            sent_status = st.form_submit_button("Envoyer l'état")
        if sent_status:
            payload: dict[str, Any] = {"robot_id": r_robot}
            if r_mission:
                payload["mission_id"] = r_mission
            if r_state:
                payload["state"] = r_state
            if r_progress:
                payload["progress_percent"] = int(r_progress)
            if r_bin and r_type == "collection_done":
                payload["bin_id"] = r_bin
            envelope = {"type": r_type, "source": "interface", "payload": payload}
            _, err = api_post(backend_url, "/robot/status", envelope)
            if err:
                st.error(err)
            else:
                st.success("État robot enregistré.")
                st.rerun()

    with right:
        st.subheader("Événements sécurité (GET /security/status)")
        if security_events:
            st.dataframe(pd.DataFrame(security_events), width="stretch", hide_index=True)
        else:
            st.info("Aucun événement sécurité.")

        st.subheader("Ajouter un événement sécurité (POST /security/status)")
        with st.form("security_form"):
            s_type = st.text_input("Type", "security_status")
            s_source = st.text_input("Source", "interface")
            s_zone = st.text_input("Zone", "Analakely")
            s_message = st.text_input("Message", "Incident signalé")
            s_level = st.selectbox("Niveau", ["LOW", "MEDIUM", "HIGH"], index=1)
            sent_security = st.form_submit_button("Enregistrer l'événement")
        if sent_security:
            envelope = {
                "type": s_type,
                "source": s_source,
                "payload": {
                    "zone": s_zone,
                    "message": s_message,
                    "level": s_level,
                },
            }
            _, err = api_post(backend_url, "/security/status", envelope)
            if err:
                st.error(err)
            else:
                st.success("Événement sécurité enregistré.")
                st.rerun()

    st.subheader("Données brutes du backend (GET /state)")
    with st.expander("Afficher tout l'état (missions, robot, sécurité)"):
        full_state, err = api_get(backend_url, "/state")
        if err:
            st.error(err)
        elif full_state is not None:
            st.json(full_state)
