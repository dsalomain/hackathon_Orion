#!/usr/bin/env bash
set -euo pipefail
source "$HOME/blynk_token.env"
: "${BLYNK_TOKEN:?BLYNK_TOKEN manquant}"
BASE="https://blynk.cloud/external/api"

curl -s -o /dev/null -w "V3 (priorite)    : HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V3=3"
curl -s -o /dev/null -w "V4 (etat_robot)  : HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V4=MOVING"
curl -s -o /dev/null -w "V5 (progression) : HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V5=45"
curl -s -o /dev/null -w "V6 (gain)        : HTTP %{http_code}\n" "$BASE/update?token=$BLYNK_TOKEN&V6=33.3"

echo "--- Verification GET ---"
for pin in V3 V4 V5 V6; do
  printf "%s = " "$pin"
  curl -s "$BASE/get?token=$BLYNK_TOKEN&$pin"
  echo
done
