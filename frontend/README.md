# Frontend — Tanà Propre & Sûre

Interface Streamlit pour suivre les bacs, les missions, l'itinéraire et le robot.

## Lancer

```bash
make install     # installe backend/requirements.txt et frontend/requirements.txt
make run         # lance le backend sur le port 5000 (dans un terminal)
make frontend    # lance l'interface sur http://127.0.0.1:8501 (dans un autre terminal)
```

L'URL du backend se règle dans la barre latérale ou avec `BACKEND_URL`.
Pour changer le port : `make frontend FRONTEND_PORT=8502`.

## Contenu

- `app.py` — onglets : vue d'ensemble, bacs, missions, itinéraire, robot et sécurité.
- `requirements.txt` — streamlit, plotly, pandas, requests.
