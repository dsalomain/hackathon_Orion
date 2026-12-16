import os
import urllib.parse
import urllib.request

BLYNK_BASE = "https://blynk.cloud/external/api"
PRIORITY_MAP = {"LOW": 1, "MEDIUM": 2, "HIGH": 3}


def update_blynk(pins: dict) -> bool:
    """Met à jour plusieurs virtual pins Blynk en un seul appel batch."""
    token = os.getenv("BLYNK_TOKEN")
    if not token:
        print("[BLYNK] BLYNK_TOKEN absent -> mise à jour ignorée")
        return False

    params = {"token": token}
    for pin, value in pins.items():
        if value is not None:
            params[pin] = str(value)

    url = f"{BLYNK_BASE}/batch/update?{urllib.parse.urlencode(params)}"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            ok = resp.status == 200
            print(f"[BLYNK] update {list(pins.keys())} -> HTTP {resp.status}")
            return ok
    except Exception as exc:
        # On n'affiche jamais le token dans les logs
        print(f"[BLYNK] erreur update {list(pins.keys())}: {type(exc).__name__}")
        return False
