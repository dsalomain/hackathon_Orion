# Tanà Propre & Sûre

Chaîne numérique bout-en-bout pour la collecte des bacs d'Antananarivo :
données de bacs → algorithme Python (priorisation + tournée optimisée) → backend orchestrateur Flask → robot ESP32 (Wokwi) → tableau de bord Blynk → sécurité EcoTanà.

## Structure

- `backend/app.py` — orchestrateur Flask (missions, état robot, bacs, sécurité, push Blynk). Voir `docs/json-contract.md`.
- `algo/optimizer.py`, `algo/run_mission.py` — priorisation et itinéraires (CLI + notebook Colab).
- `algo/tana_colab_notebook.ipynb` — notebook Colab prêt à exécuter.
- `data/bacs_simules.json`, `data/quartier_graph.json` — données d'entrée dynamiques.
- `robot/wokwi/` — robot simulé (P3).
- `security/` — rapport et preuves (P5).

## Démarrage rapide

Un `Makefile` à la racine automatise les commandes. Tapez `make help` pour voir la liste.

```bash
# 1) Crée .venv si besoin et installe backend/requirements.txt
make install

# 2) Active le venv dans le terminal courant (optionnel pour make)
source ./activate.sh

# 3) Tests algo + backend + bout en bout local
make test

# Tests séparés
make test-algo        # algorithme (optimiseur)
make test-backend     # backend Flask (fichiers temporaires)
make test-e2e         # algo → backend → robot simulé
make test-notebook    # toutes les cellules du notebook Colab
```

Sans `make`, équivalent manuel :

```bash
source ./activate.sh
pip install -r backend/requirements.txt
(cd algo && python3 test_optimizer.py)
(cd backend && python3 test_backend.py)
python3 test_e2e.py
```

## Lancer le backend en conditions réelles

`backend/.env` (créé avec le jeton Blynk du projet) est chargé automatiquement au démarrage.
Les variables d'environnement déjà définies restent prioritaires.

```bash
make run       # lance le backend sur le port 5000 → http://localhost:5000
make debug     # lance Flask en mode débogage (rechargement auto) sur 127.0.0.1:5000
make start     # démarre le backend sur 5000, vérifie /health et le tunnel ngrok
make frontend  # lance l'interface Streamlit sur http://127.0.0.1:8501
make ngrok     # ouvre le tunnel ngrok vers le port 5000 (dans un second terminal)
```

Pour utiliser un autre port : `make run PORT=5001`.

Envoyer une mission depuis l'algorithme :

```bash
make mission URL=https://xxxx.ngrok-free.app
# ou sans make :
python3 algo/run_mission.py --url https://xxxx.ngrok-free.app
```

Générer une mission directement depuis le backend (données courantes) :

```bash
make mission-generate
# ou sans make :
curl -X POST http://localhost:5000/missions/generate \
  -H "Content-Type: application/json" -d '{"robot_id":"ROBOT_01","max_stops":5}'
```

Simuler un bac qui déborde :

```bash
curl -X PATCH http://localhost:5000/bins/BAC_01 \
  -H "Content-Type: application/json" \
  -d '{"fill_level":97,"hours_since_collect":20}'
```

Config : `backend/.env` (ou `backend/.env.example` comme modèle) ; adapter les pins Blynk si besoin.

## Robot Wokwi

1. Créer un projet Wokwi ESP32 et y copier `robot/wokwi/sketch.ino`, `diagram.json` et `libraries.txt` (ArduinoJson).
2. Remplacer `BACKEND_URL` dans `sketch.ino` par l'URL ngrok publique du backend (sans `/` final).
3. Démarrer la simulation : le robot interroge `/missions/next`, signale `MOVING` / `OBSTACLE` / `DONE` et chaque `collection_done`. Le capteur HC-SR04 (distance < 15 cm) déclenche `OBSTACLE`.

## Notebook Colab

`backend/.env` contient le jeton Blynk, chargé par le backend et par le notebook. `algo/tana_colab_notebook.ipynb` contient le jeton ngrok (surchargeables par `NGROK_AUTHTOKEN`, `BLYNK_TOKEN`, `BACKEND_URL`). Il lance les tests, le backend, le tunnel ngrok, la mission, le bac à 95 %, le robot simulé et la relecture Blynk.

## Créer les datastreams Blynk V3 à V6

Le jeton Blynk du device est déjà dans `backend/.env`. Il faut créer les 4 datastreams dans le template « Tana Propre Sure » (Template ID `TMPL2Nq9YsBCY`).

| Pin | Type | Nom (label) | Alias | Valeur envoyée |
|-----|------|-------------|-------|----------------|
| V3 | String | `Mission_Priority` | Priorité mission | `HIGH`, `MEDIUM` ou `LOW` |
| V4 | String | `Robot_State` | État robot | `MOVING`, `OBSTACLE` ou `DONE` |
| V5 | Double | `Mission_Progress` | Progression mission | 0 à 100 (min 0, max 100) |
| V6 | Double | `Route_Gain` | Gain itinéraire | pourcentage, ex. `19.6` |

### Étape 1 — Créer les datastreams

1. Ouvrir <https://blynk.cloud/console> et se connecter.
2. Aller dans **Developer Zone** → **Templates** → choisir « Tana Propre Sure ».
3. Ouvrir l'onglet **Datastreams**.
4. Cliquer sur **+ New Datastream** → **Virtual Pin**.
5. Créer le premier datastream :
   - Virtual Pin : `V3`
   - Data Type : `String`
   - Name : `Mission_Priority`
   - Alias : `Priorité mission`
   - Cliquer sur **Save**.
6. Répéter avec **+ New Datastream** → **Virtual Pin** pour :
   - `V4` : Type `String`, Name `Robot_State`, Alias `État robot`.
   - `V5` : Type `Double`, Name `Mission_Progress`, Alias `Progression mission`, Min `0`, Max `100`.
   - `V6` : Type `Double`, Name `Route_Gain`, Alias `Gain itinéraire`.
7. Vérifier que les 4 lignes `V3`, `V4`, `V5` et `V6` apparaissent dans la liste des datastreams.

### Étape 2 — Vérifier que les valeurs arrivent

Le backend doit tourner sur le port 5000 (`make start` ou `make run`).

1. Envoyer une mission pour publier `V3` (priorité) et `V6` (gain) :

```bash
curl -X POST http://127.0.0.1:5000/missions/generate \
  -H "Content-Type: application/json" \
  -d '{"robot_id":"ROBOT_01","max_stops":5}'
```

2. Envoyer un état robot pour publier `V4` (état) et `V5` (progression) :

```bash
curl -X POST http://127.0.0.1:5000/robot/status \
  -H "Content-Type: application/json" \
  -d '{"type":"robot_position","source":"robot","payload":{"robot_id":"ROBOT_01","current_target":"BAC_01","state":"MOVING","progress_percent":50}}'
```

3. Lire les valeurs avec l'API externe Blynk (le jeton est lu depuis `backend/.env`, ne pas l'afficher) :

```bash
TOKEN=$(grep '^BLYNK_TOKEN=' backend/.env | cut -d= -f2-)
for pin in V3 V4 V5 V6; do
  printf "%s = " "$pin"
  curl -s "https://blynk.cloud/external/api/get?token=$TOKEN&$pin"
  echo
done
```

Résultat attendu : `V3 = LOW` (ou `MEDIUM`/`HIGH`), `V4 = MOVING`, `V5 = 50`, `V6 = gain de la mission` (ex. `19.6`).

4. Vérifier aussi dans Blynk Console : **Devices** → device « Tana Propre Sure » (device `1111729`) → tableau de bord avec des widgets **Value Display** liés à `V3`, `V4`, `V5` et `V6`.

5. Contrôler le journal du backend : aucune ligne `Blynk push rejected` ne doit apparaître.

```bash
grep -i "blynk push rejected" /tmp/tana_backend_5000.log
```

Si une ligne `Blynk push rejected` apparaît, vérifier que le pin existe dans le template, que le type correspond (String pour V3/V4, Double pour V5/V6) et que le device est bien lié au template.

## Contrat JSON

Toutes les routes et enveloppes sont dans `docs/json-contract.md`.
Les réglages de l'optimiseur (`FILL_WEIGHT`, `STALENESS_WEIGHT`, `MAX_STOPS`) sont configurables par variables d'environnement ou par appel API.
