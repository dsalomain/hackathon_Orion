#!/usr/bin/env bash
set -euo pipefail

if [ -f "$HOME/blynk_token.env" ]; then
  # shellcheck disable=SC1090
  source "$HOME/blynk_token.env"
fi

: "${BLYNK_TOKEN:?BLYNK_TOKEN manquant}"

BASE="https://blynk.cloud/external/api"

echo "Update V3..."
curl -s -o /dev/null -w "V3 HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V3=3"
echo "Update V4..."
curl -s -o /dev/null -w "V4 HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V4=MOVING"
echo "Update V5..."
curl -s -o /dev/null -w "V5 HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V5=45"
echo "Update V6..."
curl -s -o /dev/null -w "V6 HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V6=33.3"

echo "--- GET ---"
for pin in V3 V4 V5 V6; do
  printf "%s = " "$pin"
  curl -s "$BASE/get?token=$BLYNK_TOKEN&$pin"
  echo
done
