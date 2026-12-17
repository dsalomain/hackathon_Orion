"""Exécute réellement toutes les cellules du notebook Colab, de bout en bout.

Le notebook est lu depuis algo/tana_colab_notebook.ipynb, puis chaque cellule
de code est exécutée dans l'ordre, avec des fichiers de données temporaires et
un port de test. Un backend Flask réel est démarré puis arrêté par le notebook.

Exécuter depuis la racine du dépôt : python3 test_notebook.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parent
NB_PATH = ROOT / "algo" / "tana_colab_notebook.ipynb"
TMP = Path(tempfile.mkdtemp(prefix="tana_notebook_"))
PORT = 5077


def load_cells() -> list[str]:
    nb = json.loads(NB_PATH.read_text(encoding="utf-8"))
    assert nb.get("nbformat") == 4, "Format notebook invalide"
    assert len(nb["cells"]) >= 10, "Notebook incomplet"
    texts: list[str] = []
    for i, cell in enumerate(nb["cells"]):
        assert cell.get("cell_type") in ("code", "markdown"), f"Cellule {i} invalide"
        src = cell.get("source", [])
        text = "".join(src) if isinstance(src, list) else str(src)
        assert text.strip(), f"Cellule {i} vide"
        if cell["cell_type"] == "code":
            texts.append(text)
    return texts


def check_required_content(texts: list[str]) -> None:
    all_code = "\n".join(texts)
    required = [
        "test_optimizer.py",
        "test_backend.py",
        "test_e2e.py",
        "app.py",
        "ngrok",
        "NGROK_AUTHTOKEN",
        "BLYNK_TEMPLATE_ID",
        "BLYNK_AUTH_TOKEN",
        "/missions",
        "/missions/generate",
        "/bins/BAC_01",
        "/robot/status",
        "PATCH",
    ]
    for item in required:
        assert item in all_code, f"Contenu manquant dans le notebook : {item}"
    print("  ✓ contenu du notebook complet")


def run_cells(texts: list[str]) -> None:
    shutil.copyfile(ROOT / "data" / "bacs_simules.json", TMP / "bacs_simules.json")
    env_backup = dict(os.environ)
    os.environ.update({
        "PROJECT_ROOT": str(ROOT),
        "PORT": str(PORT),
        "MISSIONS_DB": str(TMP / "missions_db.json"),
        "BINS_FILE": str(TMP / "bacs_simules.json"),
        "GRAPH_FILE": str(ROOT / "data" / "quartier_graph.json"),
        "BACKEND_URL": "",
        "BLYNK_TOKEN": "faux-jeton-blynk-test",
        "BLYNK_AUTH_TOKEN": "faux-jeton-blynk-test",
        "BLYNK_URL": "",
        "NGROK_AUTHTOKEN": "",
    })
    os.chdir(ROOT)
    namespace: dict = {"__name__": "__main__"}
    try:
        real_get = requests.get

        def offline_get(url, *args, **kwargs):
            if "blynk.cloud" in str(url) or "ngrok" in str(url):
                raise requests.ConnectionError("Réseau désactivé pendant les tests")
            return real_get(url, *args, **kwargs)

        with mock.patch.object(requests, "get", side_effect=offline_get):
            for index, text in enumerate(texts, start=1):
                lines = []
                for line in text.splitlines():
                    stripped = line.lstrip()
                    if stripped.startswith("!") or stripped.startswith("%"):
                        continue  # commandes magiques ignorées
                    lines.append(line)
                code = "\n".join(lines)
                try:
                    compiled = compile(code, f"<cellule {index}>", "exec")
                    exec(compiled, namespace)
                except Exception as exc:  # noqa: BLE001
                    print(f"✗ Échec cellule {index} : {exc}")
                    raise
        assert namespace.get("PUBLIC_URL") in ("", None), "PUBLIC_URL inattendu"
        backend_proc = namespace.get("backend_proc")
        assert backend_proc is None or backend_proc.poll() is not None, "Backend non arrêté"
        db = json.loads((TMP / "missions_db.json").read_text(encoding="utf-8"))
        assert db["missions"], "Aucune mission stockée"
        assert db["robot_state"]["ROBOT_01"]["progress_percent"] == 100
        print("  ✓ notebook exécuté de bout en bout")
    finally:
        backend_proc = namespace.get("backend_proc")
        if backend_proc is not None and backend_proc.poll() is None:
            backend_proc.kill()
        os.chdir(ROOT)
        os.environ.clear()
        os.environ.update(env_backup)


if __name__ == "__main__":
    print("Running notebook tests…")
    cells = load_cells()
    check_required_content(cells)
    run_cells(cells)
    shutil.rmtree(TMP, ignore_errors=True)
    print(f"NOTEBOOK OK ✓ ({len(cells)} cellules code exécutées)")
