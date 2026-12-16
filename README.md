# Tanà Propre & Sûre — Orion Hackathon

Jumeau numérique d'un quartier d'Antananarivo : optimisation de la collecte des déchets (algorithmique), robot de collecte virtuel (Wokwi), tableau de bord IoT (Blynk) et sécurisation de la plateforme EcoTanà.

**Plan technique complet (architecture, contrat JSON, planning 23h, guide par module) :**
https://claude.ai/artifact/PcLgJaNRtcWbFVKTFnqN9j

## Points de contrôle (CP1 → CP7)

- [ ] CP1 — Colab produit un JSON de mission valide en local (T+8)
- [ ] CP2 — Le backend répond correctement à `/missions` (POST) et `/missions/next` (GET) via curl (T+9)
- [ ] CP3 — Colab POST réellement vers le backend via ngrok, mission visible dans `/missions/next` (T+10)
- [ ] CP4 — Le robot Wokwi récupère une vraie mission et logue sa progression (T+12)
- [ ] CP5 — Le backend pousse les données vers Blynk, dashboard mis à jour en direct (T+14)
- [ ] CP6 — Chaîne complète rejouée sans intervention, 3 essais consécutifs réussis (T+15)
- [ ] CP7 — Faille démontrée sur EcoTanà + correction + re-test documentés (T+16)

## Structure du dépôt

```
docs/        documentation technique (contrat JSON, architecture)
backend/     orchestrateur Flask (point central, tourne en continu)
algo/        notebook Colab + script d'optimisation
robot/wokwi/ projet Wokwi (ESP32, firmware)
security/    rapport de vulnérabilités EcoTanà, preuves avant/après
data/        jeux de données simulées (bacs, graphe du quartier)
presentation/ slides, pitch, budget
```
# hackathon_Orion
17ec053495afdb681685dfe92265eef6366c4e82
