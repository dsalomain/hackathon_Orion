# Makefile — Tanà Propre & Sûre
# Automatise l'installation, les tests, le lancement et le débogage du projet.
# Usage : make help

VENV   ?= .venv
PYTHON := $(VENV)/bin/python
# Port fixé à 5000 : la variable d'environnement PORT est ignorée.
# Pour changer : make run PORT=5001
PORT   := 5000
ROBOT_ID ?= ROBOT_01
MAX_STOPS ?= 5
REQUIREMENTS ?= backend/requirements.txt
FRONTEND_REQUIREMENTS ?= frontend/requirements.txt
FRONTEND_PORT ?= 8501
BACKEND_URL ?= http://127.0.0.1:$(PORT)

.DEFAULT_GOAL := help
.PHONY: help venv activate install requirements test test-algo test-backend test-e2e test-notebook \
        run start debug frontend ngrok mission mission-generate bins clean

help: ## Affiche la liste des commandes disponibles
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# --- Installation -----------------------------------------------------------
venv: ## Crée l'environnement virtuel $(VENV) s'il n'existe pas
	@if [ ! -x "$(PYTHON)" ]; then \
	  echo "→ Création de l'environnement virtuel $(VENV)"; \
	  python3 -m venv $(VENV); \
	fi
	@$(PYTHON) -m pip install -q --upgrade pip

activate: venv ## Affiche la commande pour activer le venv (source ./activate.sh)
	@echo "Pour activer le venv dans ce terminal : source ./activate.sh"

install: venv ## Crée le venv si besoin et installe les dépendances backend et frontend
	$(PYTHON) -m pip install -r $(REQUIREMENTS)
	$(PYTHON) -m pip install -r $(FRONTEND_REQUIREMENTS)
	@echo "✓ Dépendances installées dans $(VENV)"

requirements: install ## Alias de install

# --- Tests ------------------------------------------------------------------
test: test-algo test-backend test-e2e ## Lance tous les tests principaux

test-algo: venv ## Tests de l'algorithme (optimiseur)
	cd algo && $(abspath $(PYTHON)) test_optimizer.py

test-backend: venv ## Tests du backend Flask (sans réseau)
	cd backend && $(abspath $(PYTHON)) test_backend.py

test-e2e: venv ## Test de bout en bout local (algo → backend → robot simulé)
	$(PYTHON) test_e2e.py

test-notebook: venv ## Exécute toutes les cellules du notebook Colab
	$(PYTHON) test_notebook.py

test-all: test test-notebook ## Lance les tests principaux et le notebook

# --- Lancement --------------------------------------------------------------
run: venv ## Lance le backend sur le port $(PORT) (sans vérifier ngrok)
	cd backend && PORT=$(PORT) $(abspath $(PYTHON)) app.py

start: venv ## Démarre le backend sur 5000, vérifie /health et le tunnel ngrok
	$(PYTHON) start_backend.py

debug: venv ## Lance le backend en mode débogage Flask (rechargement auto)
	cd backend && PORT=$(PORT) FLASK_APP=app.py FLASK_DEBUG=1 \
	  $(abspath $(PYTHON)) -m flask run --host 127.0.0.1 --port $(PORT) --debug

frontend: venv ## Lance l'interface Streamlit sur http://127.0.0.1:$(FRONTEND_PORT)
	cd frontend && BACKEND_URL=$(BACKEND_URL) \
	  $(abspath $(PYTHON)) -m streamlit run app.py \
	  --server.address 127.0.0.1 --server.port $(FRONTEND_PORT) --server.headless true

ngrok: ## Ouvre le tunnel ngrok vers le port $(PORT)
	ngrok http $(PORT)

mission: venv ## Envoie une mission depuis l'algo (URL=$(URL) pour un backend distant)
	$(PYTHON) algo/run_mission.py --robot-id $(ROBOT_ID) --max-stops $(MAX_STOPS) $(if $(URL),--url $(URL))

mission-generate: venv ## Génère une mission côté backend (défaut http://127.0.0.1:$(PORT))
	curl -sS -X POST $(if $(URL),$(URL),http://127.0.0.1:$(PORT))/missions/generate \
	  -H "Content-Type: application/json" \
	  -d '{"robot_id":"$(ROBOT_ID)","max_stops":$(MAX_STOPS)}'

bins: ## Affiche les niveaux des bacs (défaut http://127.0.0.1:$(PORT))
	curl -sS $(if $(URL),$(URL),http://127.0.0.1:$(PORT))/bins

# --- Nettoyage --------------------------------------------------------------
clean: ## Supprime caches Python et fichiers temporaires
	@find . -path ./$(VENV) -prune -o -type d -name __pycache__ -exec rm -rf {} +
	@rm -f backend/*.tmp data/*.tmp
	@echo "✓ Nettoyage terminé"
