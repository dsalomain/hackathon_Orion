# Contrat de communication JSON — Tanà Propre & Sûre

Tous les modules (Colab, backend, robot, sécurité) échangent des messages qui suivent cette enveloppe commune.

## Enveloppe commune

```json
{
  "type": "mission_created | mission_received | robot_position | collection_done | error | security_status",
  "timestamp": "ISO8601",
  "source": "colab | robot | backend | security",
  "payload": { }
}
```

## Mission créée (Colab → Backend)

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
    "route_distance_km": 2.4,
    "naive_distance_km": 3.6,
    "gain_percent": 33.3,
    "status": "PENDING"
  }
}
```

## Mission reçue (Robot → Backend)

```json
{
  "type": "mission_received",
  "timestamp": "...",
  "source": "robot",
  "payload": { "mission_id": "MISSION_001", "robot_id": "ROBOT_01", "status": "ACCEPTED" }
}
```

## Position du robot (Robot → Backend)

```json
{
  "type": "robot_position",
  "timestamp": "...",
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

## Collecte terminée (Robot → Backend)

```json
{
  "type": "collection_done",
  "timestamp": "...",
  "source": "robot",
  "payload": {
    "robot_id": "ROBOT_01",
    "mission_id": "MISSION_001",
    "bin_id": "BAC_03",
    "fill_level_after": 0
  }
}
```

## Erreur (Backend → tous)

```json
{
  "type": "error",
  "timestamp": "...",
  "source": "backend",
  "payload": {
    "error_code": "MISSION_TIMEOUT",
    "message": "Robot muet depuis 30s",
    "mission_id": "MISSION_001"
  }
}
```

## État sécurité (Sécurité → rapport)

```json
{
  "type": "security_status",
  "timestamp": "...",
  "source": "security",
  "payload": {
    "target": "EcoTanà",
    "vulnerability": "SQL Injection - formulaire login",
    "cvss_score": 8.6,
    "owasp_category": "A03:2021 - Injection",
    "status": "FIXED",
    "evidence": "sqlmap confirme le parametre injectable avant correction ; bloque apres requetes preparees"
  }
}
```
