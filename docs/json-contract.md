# Contrat JSON — Tanà Propre & Sûre

Tous les messages partagent la même enveloppe :

```json
{
  "type": "mission_created | mission_received | robot_position | collection_done | error | security_status",
  "timestamp": "ISO8601 (UTC, ex: 2026-12-16T08:30:00Z)",
  "source": "colab | backend | robot | security",
  "payload": {}
}
```

## Endpoints du backend

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/health` | Liveness + infos service |
| POST | `/missions` | Crée une mission (enveloppe `mission_created`) |
| GET | `/missions` | Liste les missions |
| GET | `/missions/<mission_id>` | Détail d'une mission |
| GET | `/missions/next?robot_id=ROBOT_01` | Le robot prend la prochaine mission `PENDING` ; réponse `204` si aucune |
| POST | `/missions/generate` | Calcule et crée une mission depuis les bacs et le graphe courants |
| POST | `/robot/status` | Le robot envoie position / collecte / erreur |
| GET | `/robot/state?robot_id=ROBOT_01` | Dernier état connu du robot |
| GET | `/bins` | Niveaux de remplissage courants |
| PATCH | `/bins/<bin_id>` | Met à jour `fill_level` (0-100), `hours_since_collect` (>=0), `location` |
| POST | `/bins/<bin_id>/collect` | Remet un bac à zéro |
| POST | `/security/status` | Enregistre un événement sécurité (P5) |
| GET | `/security/status` | Liste les événements sécurité |
| GET | `/state` | Dump complet de la base |

Codes HTTP : `201` créé, `200` ok / doublon (`{"status":"duplicate"}`), `204` aucune mission, `400` requête invalide, `401` clé API invalide (si `API_KEY` est défini), `404` introuvable, `409` aucun bac, `500`/`503` erreur données/optimiseur.

Si `API_KEY` est défini dans l'environnement, envoyer l'en-tête `X-API-Key: <clé>` (sauf `/` et `/health`).
CORS est ouvert (`*`) pour permettre les appels depuis Colab, le dashboard et les outils d'équipe.

## Mission créée (Colab/backend → backend)

```json
{
  "type": "mission_created",
  "timestamp": "2026-12-16T08:30:00Z",
  "source": "colab",
  "payload": {
    "mission_id": "MISSION_001",
    "robot_id": "ROBOT_01",
    "priority": "HIGH",
    "stops": ["BAC_01", "BAC_03", "BAC_05"],
    "stops_detail": [
      {"bin_id": "BAC_01", "fill_level": 95, "hours_since_collect": 12, "location": "Analakely", "score": 70.1}
    ],
    "route_distance_km": 2.4,
    "naive_distance_km": 3.6,
    "gain_percent": 33.3,
    "status": "PENDING"
  }
}
```

`POST /missions/generate` renvoie la même enveloppe avec `source: "backend"` et un `mission_id` auto unique.
Champs acceptés par le body (optionnels) : `robot_id`, `mission_id`, `max_stops`, `fill_weight`, `staleness_weight`.

## Mission reçue (robot → backend)

```json
{
  "type": "mission_received",
  "timestamp": "2026-12-16T08:30:10Z",
  "source": "robot",
  "payload": {"mission_id": "MISSION_001", "robot_id": "ROBOT_01", "status": "ACCEPTED"}
}
```

Envoi : `POST /robot/status`. La mission passe à `ACCEPTED`.

## Position du robot (robot → backend)

```json
{
  "type": "robot_position",
  "timestamp": "2026-12-16T08:30:20Z",
  "source": "robot",
  "payload": {
    "robot_id": "ROBOT_01",
    "mission_id": "MISSION_001",
    "current_target": "BAC_03",
    "state": "MOVING",
    "progress_percent": 45
  }
}
```

États : `MOVING`, `COLLECTING`, `OBSTACLE`, `DONE`, `ERROR`. `robot_position` met à jour `robot_state` et Blynk (V4, V5).

## Collecte terminée (robot → backend)

```json
{
  "type": "collection_done",
  "timestamp": "2026-12-16T08:30:30Z",
  "source": "robot",
  "payload": {
    "robot_id": "ROBOT_01",
    "mission_id": "MISSION_001",
    "bin_id": "BAC_03",
    "fill_level_after": 0
  }
}
```

Envoi : `POST /robot/status`. Effets :
- le bac est ajouté à `payload.collected` de la mission et remis à zéro dans le fichier des bacs ;
- la mission passe à `RUNNING` ;
- quand tous les `stops` sont collectés (ou sur `state: "DONE"`), la mission passe à `DONE` et `progress_percent` est forcé à `100`.

## Erreur (backend → tous)

```json
{
  "type": "error",
  "timestamp": "2026-12-16T08:30:40Z",
  "source": "backend",
  "payload": {"error_code": "MISSION_TIMEOUT", "message": "Robot muet depuis 30s", "mission_id": "MISSION_001"}
}
```

Les erreurs HTTP utilisent le format `{"error": "code_court", "message": "..."}`.

## État sécurité (sécurité → backend/doc)

```json
{
  "type": "security_status",
  "timestamp": "2026-12-16T08:30:50Z",
  "source": "security",
  "payload": {
    "target": "EcoTanà",
    "vulnerability": "SQL Injection - formulaire login",
    "cvss_score": 8.6,
    "owasp_category": "A03:2021 - Injection",
    "status": "FIXED",
    "evidence": "sqlmap confirme le paramètre injectable avant correction ; bloqué après requêtes préparées"
  }
}
```

Envoi : `POST /security/status`. Stocké dans `security_events`.

## Variables d'environnement

`PORT`, `MISSIONS_DB`, `BINS_FILE`, `GRAPH_FILE`, `BLYNK_TOKEN`, `BLYNK_AUTH_TOKEN`, `BLYNK_TEMPLATE_ID`, `BLYNK_TEMPLATE_NAME`, `BLYNK_URL`, `BLYNK_PIN_PRIORITY`, `BLYNK_PIN_ROBOT_STATE`, `BLYNK_PIN_PROGRESS`, `BLYNK_PIN_GAIN`, `API_KEY`, `LOG_LEVEL`.
Côté algo : `FILL_WEIGHT`, `STALENESS_WEIGHT`, `MAX_STOPS`, `HIGH_PRIORITY_THRESHOLD`, `MEDIUM_PRIORITY_THRESHOLD`, `BINS_FILE`, `GRAPH_FILE`.
