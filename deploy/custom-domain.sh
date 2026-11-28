#!/usr/bin/env bash
# Eigene Domain (z. B. routen.vorname-nachname.de) mit der Webapp verbinden.
#
#   DOMAIN=routen.vorname-nachname.de PROJECT_ID=mein-projekt ./deploy/custom-domain.sh
#
# Ablauf:
#   1. prüft, ob die Hauptdomain bei Google als Ihre bestätigt ist (sonst Anleitung, Abbruch)
#   2. stellt die Webapp in einer Region mit Domain-Zuordnung bereit (Standard europe-west1)
#   3. verbindet die Domain mit dem Frontend-Dienst (Cloud Run Domain Mapping)
#   4. zeigt die DNS-Einträge, die beim Domain-Anbieter einzutragen sind
#   5. bietet an, die alten Dienste in der bisherigen Region zu löschen (mit Rückfrage)
#
# Optionale Variablen:
#   ROOT_DOMAIN  zu bestätigende Hauptdomain (Standard: die letzten zwei Teile von DOMAIN)
#   NEW_REGION   Standard europe-west1 (Belgien)
#   OLD_REGION   Standard europe-west3 (Frankfurt)
set -euo pipefail

DOMAIN="${DOMAIN:?DOMAIN setzen, z. B. DOMAIN=routen.vorname-nachname.de}"
PROJECT_ID="${PROJECT_ID:?PROJECT_ID setzen}"
ROOT_DOMAIN="${ROOT_DOMAIN:-$(echo "$DOMAIN" | awk -F. '{print $(NF-1)"."$NF}')}"
NEW_REGION="${NEW_REGION:-europe-west1}"
OLD_REGION="${OLD_REGION:-europe-west3}"
BACKEND_SERVICE="${BACKEND_SERVICE:-route-optimizer-api}"
FRONTEND_SERVICE="${FRONTEND_SERVICE:-route-optimizer}"

cd "$(dirname "$0")/.."
gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> 1. Inhaberschaft von ${ROOT_DOMAIN} prüfen"
if ! gcloud domains list-user-verified --format='value(id)' 2>/dev/null | grep -qx "$ROOT_DOMAIN"; then
  cat <<MSG

Die Domain ${ROOT_DOMAIN} ist noch nicht als Ihre bestätigt. So geht es:
  1. Befehl ausführen:  gcloud domains verify ${ROOT_DOMAIN}
  2. Im geöffneten Link (Google Search Console) die Methode "TXT-Eintrag" wählen.
  3. Den angezeigten TXT-Eintrag beim Domain-Anbieter für ${ROOT_DOMAIN} anlegen
     (one.com: Kontrollpanel > Erweiterte Einstellungen > DNS-Einstellungen).
  4. Einige Minuten warten, in der Search Console auf "Bestätigen" klicken.
  5. Dieses Skript erneut starten.
MSG
  exit 1
fi
echo "    bestätigt."

echo "==> 2. Webapp in ${NEW_REGION} bereitstellen"
REGION="$NEW_REGION" ./deploy/cloudrun.sh

echo "==> 3. Domain ${DOMAIN} mit ${FRONTEND_SERVICE} verbinden"
if gcloud beta run domain-mappings describe --domain="$DOMAIN" --region="$NEW_REGION" >/dev/null 2>&1; then
  echo "    Zuordnung vorhanden."
else
  gcloud beta run domain-mappings create --service="$FRONTEND_SERVICE" \
    --domain="$DOMAIN" --region="$NEW_REGION"
fi

echo "==> 4. DNS-Einträge beim Domain-Anbieter anlegen:"
gcloud beta run domain-mappings describe --domain="$DOMAIN" --region="$NEW_REGION" \
  --format=json | python3 -c '
import json, sys
records = json.load(sys.stdin).get("status", {}).get("resourceRecords", [])
if not records:
    print("    (noch keine Angaben – in einer Minute erneut ausführen)")
for r in records:
    kind = r.get("type", "")
    name = r.get("name") or "@"
    value = r.get("rrdata", "")
    print(f"    Typ: {kind:6}  Name/Host: {name:20}  Wert/Ziel: {value}")
'

if gcloud run services describe "$FRONTEND_SERVICE" --region="$OLD_REGION" >/dev/null 2>&1; then
  echo
  read -r -p "==> 5. Alte Dienste und Container-Images in ${OLD_REGION} löschen? [j/N] " answer
  if [ "$answer" = "j" ] || [ "$answer" = "J" ]; then
    gcloud run services delete "$FRONTEND_SERVICE" --region="$OLD_REGION" --quiet
    gcloud run services delete "$BACKEND_SERVICE" --region="$OLD_REGION" --quiet
    gcloud artifacts repositories delete cloud-run-source-deploy --location="$OLD_REGION" \
      --quiet 2>/dev/null || true
    echo "    gelöscht."
  else
    echo "    übersprungen (die alten Dienste verursachen ohne Aufrufe keine Kosten)."
  fi
fi

cat <<MSG

Fertig. Nach dem Eintragen der DNS-Einträge stellt Google automatisch ein HTTPS-
Zertifikat aus (Minuten bis einige Stunden). Danach ist die Webapp erreichbar unter:
  https://${DOMAIN}
Stand prüfen:
  gcloud beta run domain-mappings describe --domain=${DOMAIN} --region=${NEW_REGION}
MSG
