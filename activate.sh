#!/bin/sh
# Active l'environnement virtuel du projet.
# Usage : source ./activate.sh
# Crée le dossier .venv s'il n'existe pas, puis l'active dans le terminal courant.

# BASH_SOURCE donne le chemin du script même quand il est sourcé.
_TANA_SRC="${BASH_SOURCE:-$0}"
_TANA_ROOT=$(CDPATH= cd -- "$(dirname -- "$_TANA_SRC")" && pwd)
if [ ! -f "$_TANA_ROOT/Makefile" ] && [ -f "./Makefile" ]; then
  _TANA_ROOT=$(pwd)
fi

if [ ! -x "$_TANA_ROOT/.venv/bin/python" ]; then
  echo "→ Création de l'environnement virtuel .venv"
  python3 -m venv "$_TANA_ROOT/.venv"
  "$_TANA_ROOT/.venv/bin/python" -m pip install -q --upgrade pip
fi

. "$_TANA_ROOT/.venv/bin/activate"
# Corrige le chemin si le dossier du projet a été déplacé.
export VIRTUAL_ENV="$_TANA_ROOT/.venv"
export PATH="$VIRTUAL_ENV/bin:$PATH"
hash -r 2>/dev/null || true
echo "✓ Environnement virtuel actif : $(command -v python)"
unset _TANA_ROOT
