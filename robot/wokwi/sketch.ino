/*
 * Robot virtuel — Tanà Propre & Sûre (Wokwi ESP32)
 * -------------------------------------------------
 * Rôle : récupérer une mission auprès du backend orchestrateur (URL ngrok
 * publique), simuler le déplacement et la collecte, signaler un obstacle
 * (capteur HC-SR04) et rapporter chaque étape selon docs/json-contract.md.
 *
 * Flux :
 *   GET  /missions/next?robot_id=ROBOT_01   -> mission PENDING (200) ou 204
 *   POST /robot/status  (mission_received)  -> ACCEPTED
 *   POST /robot/status  (robot_position)    -> MOVING / OBSTACLE / DONE
 *   POST /robot/status  (collection_done)   -> bac collecté, remplissage 0
 *
 * Le backend pousse ensuite V3–V6 vers Blynk : aucune bibliothèque Blynk
 * n'est nécessaire ici.
 */
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <time.h>

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------
const char* WIFI_SSID     = "Wokwi-GUEST";
const char* WIFI_PASSWORD = "";
const char* ROBOT_ID      = "ROBOT_01";

// URL publique ngrok du backend (Personne 1), sans slash final.
// Exemple : "https://subsystem-tusk-impromptu.ngrok-free.dev"
const char* BACKEND_URL   = "https://subsystem-tusk-impromptu.ngrok-free.dev";

const uint32_t POLL_INTERVAL_MS      = 2500;
const uint32_t STEP_INTERVAL_MS      = 1200;
const uint32_t WIFI_RETRY_MS         = 5000;
const uint32_t HTTP_TIMEOUT_MS       = 8000;
const uint8_t  MAX_STOPS             = 10;
const uint8_t  MAX_DONE_ATTEMPTS     = 3;

const int   TRIG_PIN             = 5;
const int   ECHO_PIN             = 18;
const float OBSTACLE_THRESHOLD_CM = 15.0f;

// ---------------------------------------------------------------------------
// État de la mission
// ---------------------------------------------------------------------------
enum Phase : uint8_t { PHASE_MOVING, PHASE_COLLECTING, PHASE_DONE };

struct Mission {
  bool     active           = false;
  Phase    phase            = PHASE_MOVING;
  char     id[64]           = "";
  char     stops[MAX_STOPS][32];
  uint8_t  stopCount        = 0;
  uint8_t  stopIndex        = 0;
  bool     obstacleAnnounced = false;
  uint8_t  doneAttempts     = 0;
  uint32_t lastStepMs       = 0;
};

Mission mission;
uint32_t lastPollMs = 0;
uint32_t lastWifiAttemptMs = 0;

// ---------------------------------------------------------------------------
// Utilitaires
// ---------------------------------------------------------------------------
void copySafe(char* dst, size_t size, const char* src) {
  if (size == 0) return;
  strncpy(dst, src ? src : "", size - 1);
  dst[size - 1] = '\0';
}

void iso8601Now(char* out, size_t size) {
  time_t now = time(nullptr);
  if (now < 1000000000) {  // NTP pas encore synchronisé
    copySafe(out, size, "1970-01-01T00:00:00Z");
    return;
  }
  struct tm tmUtc;
  gmtime_r(&now, &tmUtc);
  strftime(out, size, "%Y-%m-%dT%H:%M:%SZ", &tmUtc);
}

float measureDistanceCm() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  unsigned long duration = pulseIn(ECHO_PIN, HIGH, 30000UL);
  if (duration == 0) return -1.0f;  // pas d'écho
  return duration * 0.0343f / 2.0f;
}

int progressAt(uint8_t index, float ratioInStop) {
  if (mission.stopCount == 0) return 0;
  float pct = (index + ratioInStop) / mission.stopCount * 100.0f;
  if (pct < 0.0f) pct = 0.0f;
  if (pct > 100.0f) pct = 100.0f;
  return static_cast<int>(lroundf(pct));
}

// ---------------------------------------------------------------------------
// HTTP
// ---------------------------------------------------------------------------
bool httpPost(const char* path, const String& body) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("[HTTP] WiFi indisponible, envoi differe");
    return false;
  }
  HTTPClient http;
  const String url = String(BACKEND_URL) + path;
  if (!http.begin(url)) {
    Serial.printf("[HTTP] begin impossible : %s\n", url.c_str());
    return false;
  }
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("ngrok-skip-browser-warning", "true");
  const int code = http.POST(body);
  http.end();
  if (code < 200 || code >= 300) {
    Serial.printf("[HTTP] POST %s -> %d\n", path, code);
    return false;
  }
  return true;
}

bool postRobotStatus(const char* eventType, JsonDocument& doc) {
  char ts[24];
  iso8601Now(ts, sizeof(ts));
  doc["type"] = eventType;
  doc["timestamp"] = ts;
  doc["source"] = "robot";
  String body;
  serializeJson(doc, body);
  return httpPost("/robot/status", body);
}

bool postMissionReceived() {
  JsonDocument doc;
  JsonObject payload = doc["payload"].to<JsonObject>();
  payload["mission_id"] = mission.id;
  payload["robot_id"] = ROBOT_ID;
  payload["status"] = "ACCEPTED";
  return postRobotStatus("mission_received", doc);
}

bool postPosition(const char* state, int progressPercent) {
  JsonDocument doc;
  JsonObject payload = doc["payload"].to<JsonObject>();
  payload["robot_id"] = ROBOT_ID;
  payload["mission_id"] = mission.id;
  payload["current_target"] = mission.stops[mission.stopIndex];
  payload["state"] = state;
  payload["progress_percent"] = progressPercent;
  return postRobotStatus("robot_position", doc);
}

bool postCollectionDone(const char* binId) {
  JsonDocument doc;
  JsonObject payload = doc["payload"].to<JsonObject>();
  payload["robot_id"] = ROBOT_ID;
  payload["mission_id"] = mission.id;
  payload["bin_id"] = binId;
  payload["fill_level_after"] = 0;
  return postRobotStatus("collection_done", doc);
}

// ---------------------------------------------------------------------------
// Mission : polling et exécution
// ---------------------------------------------------------------------------
void resetMission() {
  mission = Mission{};
}

void pollMission() {
  if (WiFi.status() != WL_CONNECTED) return;

  HTTPClient http;
  const String url =
      String(BACKEND_URL) + "/missions/next?robot_id=" + String(ROBOT_ID);
  if (!http.begin(url)) {
    Serial.printf("[HTTP] begin impossible : %s\n", url.c_str());
    return;
  }
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.addHeader("ngrok-skip-browser-warning", "true");
  const int code = http.GET();
  if (code == 204) {  // aucune mission en attente
    http.end();
    return;
  }
  if (code != 200) {
    Serial.printf("[HTTP] GET /missions/next -> %d\n", code);
    http.end();
    return;
  }
  const String body = http.getString();
  http.end();

  JsonDocument doc;
  const DeserializationError err = deserializeJson(doc, body);
  if (err) {
    Serial.printf("[JSON] reponse invalide : %s\n", err.c_str());
    return;
  }

  const char* id = doc["mission_id"] | "";
  JsonArray stops = doc["stops"].as<JsonArray>();
  if (id[0] == '\0' || stops.isNull() || stops.size() == 0) {
    Serial.println("[MISSION] reponse sans mission_id ou sans arrets, ignoree");
    return;
  }

  resetMission();
  copySafe(mission.id, sizeof(mission.id), id);
  for (JsonVariant stop : stops) {
    if (mission.stopCount >= MAX_STOPS) {
      Serial.println("[MISSION] trop d'arrets, surplus ignore");
      break;
    }
    copySafe(mission.stops[mission.stopCount], sizeof(mission.stops[0]),
             stop.as<const char*>());
    mission.stopCount++;
  }
  mission.active = true;
  mission.phase = PHASE_MOVING;
  mission.stopIndex = 0;
  mission.lastStepMs = millis();

  Serial.printf("[MISSION] %s recue | priorite=%s | arrets=%u\n",
                mission.id, doc["priority"] | "INCONNUE",
                static_cast<unsigned>(mission.stopCount));

  if (!postMissionReceived()) {
    Serial.println("[MISSION] accuse de reception non envoye, nouvel essai");
  }
}

void executeMission(uint32_t now) {
  if (WiFi.status() != WL_CONNECTED) return;
  if (now - mission.lastStepMs < STEP_INTERVAL_MS) return;
  mission.lastStepMs = now;

  if (mission.phase == PHASE_DONE) {
    if (postPosition("DONE", 100)) {
      Serial.printf("[MISSION] %s terminee (DONE 100%%)\n", mission.id);
      resetMission();
      lastPollMs = millis();
      return;
    }
    if (++mission.doneAttempts >= MAX_DONE_ATTEMPTS) {
      Serial.println("[MISSION] DONE non acquitte par le backend, abandon");
      resetMission();
      lastPollMs = millis();
    }
    return;
  }

  const char* target = mission.stops[mission.stopIndex];

  if (mission.phase == PHASE_MOVING) {
    const float distance = measureDistanceCm();
    if (distance > 0.0f && distance < OBSTACLE_THRESHOLD_CM) {
      if (!mission.obstacleAnnounced) {
        mission.obstacleAnnounced = true;
        Serial.printf("[ROBOT] Obstacle a %.1f cm vers %s -> pause\n",
                      distance, target);
      }
      postPosition("OBSTACLE", progressAt(mission.stopIndex, 0.5f));
      return;
    }
    if (mission.obstacleAnnounced) {
      mission.obstacleAnnounced = false;
      Serial.println("[ROBOT] Voie libre, reprise du deplacement");
    }

    const int pct = progressAt(mission.stopIndex, 0.5f);
    if (postPosition("MOVING", pct)) {
      Serial.printf("[ROBOT] Deplacement vers %s (%d%%)\n", target, pct);
      mission.phase = PHASE_COLLECTING;
    }
    return;
  }

  if (mission.phase == PHASE_COLLECTING) {
    if (!postCollectionDone(target)) return;
    Serial.printf("[ROBOT] Collecte %s terminee\n", target);
    mission.stopIndex++;
    if (mission.stopIndex >= mission.stopCount) {
      mission.phase = PHASE_DONE;
      mission.stopIndex = mission.stopCount - 1;
      mission.doneAttempts = 0;
    } else {
      mission.phase = PHASE_MOVING;
    }
  }
}

// ---------------------------------------------------------------------------
// WiFi et cycle principal
// ---------------------------------------------------------------------------
void ensureWiFi(uint32_t now) {
  if (WiFi.status() == WL_CONNECTED) return;
  if (now - lastWifiAttemptMs < WIFI_RETRY_MS) return;
  lastWifiAttemptMs = now;
  Serial.println("[WiFi] Reconnexion...");
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void setup() {
  Serial.begin(115200);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  digitalWrite(TRIG_PIN, LOW);

  Serial.println("\n=== Tana Propre & Sure — Robot virtuel ===");
  Serial.printf("Backend : %s\n", BACKEND_URL);

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 20000) {
    delay(300);
    Serial.print(".");
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\n[WiFi] Connecte, IP %s\n", WiFi.localIP().toString().c_str());
  } else {
    Serial.println("\n[WiFi] Non connecte, nouvelles tentatives en cours");
  }
  configTime(0, 0, "pool.ntp.org", "time.google.com");
}

void loop() {
  const uint32_t now = millis();
  ensureWiFi(now);

  if (mission.active) {
    executeMission(now);
  } else if (now - lastPollMs >= POLL_INTERVAL_MS) {
    lastPollMs = now;
    pollMission();
  }
  delay(50);
}
