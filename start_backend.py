#!/usr/bin/env python3
"""Démarre le backend sur le port 5000 et vérifie la chaîne locale + ngrok.

Usage : python3 start_backend.py
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
BACKEND_DIR = ROOT / "backend"
PORT = 5000
LOCAL_URL = f"http://127.0.0.1:{PORT}"
SERVICE_NAME = "tana-propre-sure-backend"
NGROK_API_PORTS = (4040, 4041)
LOG_FILE = Path("/tmp/tana_backend_5000.log")

_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def port_is_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def fetch_health() -> dict | None:
    try:
        with _opener.open(f"{LOCAL_URL}/health", timeout=2) as resp:
            if resp.status != 200:
                return None
            data = json.load(resp)
            return data if isinstance(data, dict) else None
    except (OSError, ValueError, urllib.error.URLError):
        return None


def health_is_ours(info: dict | None) -> bool:
    return isinstance(info, dict) and info.get("service") == SERVICE_NAME


def pick_python() -> str:
    venv_python = ROOT / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python)
    return sys.executable


def start_backend() -> subprocess.Popen | None:
    env = os.environ.copy()
    env["PORT"] = str(PORT)
    env["PYTHONUNBUFFERED"] = "1"
    log_handle = open(LOG_FILE, "w", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            [pick_python(), "app.py"],
            cwd=str(BACKEND_DIR),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as exc:
        log_handle.close()
        print(f"✗ Impossible de lancer le backend : {exc}")
        return None
    finally:
        log_handle.close()
    return proc


def show_log_tail(lines: int = 15) -> None:
    if not LOG_FILE.exists():
        return
    content = LOG_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    if content:
        print(f"Dernières lignes de {LOG_FILE} :")
        for line in content[-lines:]:
            print("  " + line)


def wait_for_health(proc: subprocess.Popen | None) -> bool:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            print(f"✗ Le backend s'est arrêté (code {proc.returncode}).")
            show_log_tail()
            return False
        info = fetch_health()
        if health_is_ours(info):
            assert info is not None
            print(
                f"✓ /health OK sur {LOCAL_URL} : version {info.get('version')} "
                f"| missions {info.get('missions')}"
            )
            return True
        time.sleep(0.3)
    print(f"✗ /health ne répond pas sur {LOCAL_URL} après 15 secondes.")
    show_log_tail()
    return False


def tunnel_targets_port_5000(addr: str) -> bool:
    raw = (addr or "").strip()
    if not raw:
        return False
    parsed = urlparse(raw if "://" in raw else f"http://{raw}")
    return parsed.port == PORT


def fetch_ngrok_tunnels() -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for api_port in NGROK_API_PORTS:
        try:
            with _opener.open(
                f"http://127.0.0.1:{api_port}/api/tunnels", timeout=1.5
            ) as resp:
                data = json.load(resp)
        except (OSError, ValueError, urllib.error.URLError):
            continue
        for tunnel in data.get("tunnels", []):
            if not isinstance(tunnel, dict):
                continue
            addr = str(tunnel.get("config", {}).get("addr", ""))
            public_url = str(tunnel.get("public_url", ""))
            key = (addr, public_url)
            if key not in seen:
                seen.add(key)
                found.append(key)
    return found


def check_ngrok() -> bool:
    tunnels = fetch_ngrok_tunnels()
    if not tunnels:
        print("✗ ngrok ne pointe pas vers le port 5000 : aucun agent ngrok détecté.")
        print("  Démarrez le tunnel puis relancez ce script : ngrok http 5000")
        return False

    print("Tunnels ngrok détectés :")
    for addr, public_url in tunnels:
        mark = "✓" if tunnel_targets_port_5000(addr) else "✗"
        print(f"  {mark} {addr or '(adresse inconnue)'} -> {public_url or '(URL inconnue)'}")

    pointing_to_5000 = [
        (addr, public_url) for addr, public_url in tunnels if tunnel_targets_port_5000(addr)
    ]
    if not pointing_to_5000:
        print("✗ ngrok ne pointe pas vers le port 5000.")
        print("  Arrêtez ngrok puis relancez-le avec : ngrok http 5000")
        return False

    for _addr, public_url in pointing_to_5000:
        if public_url:
            print(f"✓ ngrok pointe vers le port 5000 : {public_url}")
    if len(pointing_to_5000) != len(tunnels):
        print("⚠ Attention : un autre tunnel ngrok ne pointe pas vers le port 5000.")
    return True


def main() -> int:
    print(f"=== Démarrage backend Tanà Propre & Sûre (port {PORT}) ===")

    if port_is_open(PORT):
        info = fetch_health()
        if health_is_ours(info):
            assert info is not None
            print(
                f"ℹ Le port {PORT} est déjà occupé par le backend Tanà Propre & Sûre "
                f"(version {info.get('version')}). Il est réutilisé."
            )
        else:
            print(f"✗ Le port {PORT} est occupé par un autre service.")
            print("  Libérez le port 5000 (ou arrêtez l'autre service), puis relancez ce script.")
            return 1
    else:
        proc = start_backend()
        if proc is None:
            return 1
        print(f"✓ Backend lancé sur le port {PORT} (PID {proc.pid}, journal {LOG_FILE}).")
        if not wait_for_health(proc):
            return 1

    if not health_is_ours(fetch_health()):
        print(f"✗ /health n'est pas valide sur {LOCAL_URL}.")
        return 1

    if not check_ngrok():
        return 1

    print("✓ Tout est prêt : backend sur 5000 et tunnel ngrok correct.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
