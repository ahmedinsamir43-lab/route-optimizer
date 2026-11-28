#!/usr/bin/env bash
# Bereitstellung auf Google Cloud Run (Backend und Frontend als getrennte Dienste).
#
# Voraussetzungen: gcloud CLI angemeldet (oder Google Cloud Shell), Projekt mit
# verknüpftem Rechnungskonto. Aufruf aus dem Repository-Wurzelverzeichnis:
#
#   PROJECT_ID=mein-projekt ./deploy/cloudrun.sh
#
# Optionale Variablen:
#   REGION            Standard europe-west3 (Frankfurt)
#   MAPS_MAP_ID       Map-ID für Advanced Markers (sonst DEMO_MAP_ID)
#   RATE_LIMIT_PER_MINUTE, DAILY_REQUEST_LIMIT  Schutz vor Kostenmissbrauch
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?PROJECT_ID setzen, z. B. PROJECT_ID=mein-projekt ./deploy/cloudrun.sh}"
REGION="${REGION:-europe-west3}"
BACKEND_SERVICE="${BACKEND_SERVICE:-route-optimizer-api}"
FRONTEND_SERVICE="${FRONTEND_SERVICE:-route-optimizer}"
MAPS_MAP_ID="${MAPS_MAP_ID:-}"
RATE_LIMIT_PER_MINUTE="${RATE_LIMIT_PER_MINUTE:-10}"
DAILY_REQUEST_LIMIT="${DAILY_REQUEST_LIMIT:-500}"
SECRET_MAPS_KEY="route-optimizer-maps-server-key"
SECRET_PASSWORD="route-optimizer-app-password"
BROWSER_KEY_ID="route-optimizer-browser"

cd "$(dirname "$0")/.."
gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> APIs aktivieren"
gcloud services enable \
  run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com apikeys.googleapis.com \
  routes.googleapis.com maps-backend.googleapis.com places.googleapis.com

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

SERVER_KEY_ID="route-optimizer-server"

# Erzeugt einen Serverschlüssel, der nur die Routes API aufrufen darf, und gibt ihn aus.
create_server_key() {
  local name="projects/${PROJECT_ID}/locations/global/keys/${SERVER_KEY_ID}"
  if ! gcloud services api-keys describe "$name" >/dev/null 2>&1; then
    gcloud services api-keys create --key-id="$SERVER_KEY_ID" \
      --display-name="Route Optimizer Server" \
      --api-target=service=routes.googleapis.com >/dev/null 2>&1
  fi
  gcloud services api-keys get-key-string "$name" --format='value(keyString)'
}

# Liest einen geheimen Wert verdeckt von der Tastatur (Abbruch mit Meldung statt stumm).
read_secret() {
  local prompt="$1" value=""
  if ! IFS= read -rsp "$prompt: " value; then
    echo
    echo "Eingabe nicht gelesen (z. B. Strg+D). Bitte Skript erneut starten." >&2
    exit 1
  fi
  echo >&2
  printf '%s' "$value"
}

# ensure_secret NAME PROMPT [GENERATOR] [VORGABE]: legt das Secret an, falls es fehlt.
# Bleibt die Eingabe leer und ist ein GENERATOR angegeben, wird der Wert erzeugt.
ensure_secret() {
  local name="$1" prompt="$2" generator="${3:-}" preset="${4:-}" value
  if gcloud secrets describe "$name" >/dev/null 2>&1; then
    echo "==> Secret $name vorhanden"
  else
    value="$preset"
    if [ -z "$value" ]; then
      value="$(read_secret "$prompt")" || exit 1
    fi
    if [ -z "$value" ] && [ -n "$generator" ]; then
      echo "    erzeuge automatisch ..."
      value="$($generator)" || { echo "Automatische Erzeugung fehlgeschlagen." >&2; exit 1; }
    fi
    if [ -z "$value" ]; then
      echo "Leerer Wert für $name, Abbruch. Bitte Skript erneut starten." >&2
      exit 1
    fi
    printf '%s' "$value" | gcloud secrets create "$name" --replication-policy=automatic --data-file=-
  fi
  gcloud secrets add-iam-policy-binding "$name" \
    --member="serviceAccount:${RUNTIME_SA}" --role=roles/secretmanager.secretAccessor >/dev/null
}

# Zugangspasswort zweimal abfragen, damit sich kein Tippfehler einschleicht.
# Alternativ vorab setzen: APP_PASSWORD='...' PROJECT_ID=... ./deploy/cloudrun.sh
ask_password() {
  local first second
  while true; do
    first="$(read_secret "Zugangspasswort für die Webapp festlegen (Eingabe unsichtbar)")" || exit 1
    if [ -z "$first" ]; then
      echo "Das Passwort darf nicht leer sein." >&2
      continue
    fi
    second="$(read_secret "Passwort wiederholen")" || exit 1
    if [ "$first" = "$second" ]; then
      printf '%s' "$first"
      return
    fi
    echo "Die Eingaben stimmen nicht überein, bitte erneut." >&2
  done
}

echo "==> Secrets (Secret Manager)"
ensure_secret "$SECRET_MAPS_KEY" \
  "Google-Serverschlüssel (Routes API) – Enter = automatisch erzeugen" create_server_key
if ! gcloud secrets describe "$SECRET_PASSWORD" >/dev/null 2>&1 && [ -z "${APP_PASSWORD:-}" ]; then
  APP_PASSWORD="$(ask_password)" || exit 1
fi
ensure_secret "$SECRET_PASSWORD" "Zugangspasswort" "" "${APP_PASSWORD:-}"
echo "    Zugangspasswort gespeichert."

echo "==> Backend bereitstellen ($BACKEND_SERVICE)"
# --max-instances 1: Ratenbegrenzung und Tageskontingent liegen im Speicher einer Instanz
gcloud run deploy "$BACKEND_SERVICE" \
  --source backend --region "$REGION" --allow-unauthenticated \
  --max-instances 1 --memory 1Gi --cpu 1 --timeout 120 \
  --set-secrets "GOOGLE_MAPS_API_KEY=${SECRET_MAPS_KEY}:latest,APP_PASSWORD=${SECRET_PASSWORD}:latest" \
  --set-env-vars "RATE_LIMIT_PER_MINUTE=${RATE_LIMIT_PER_MINUTE},DAILY_REQUEST_LIMIT=${DAILY_REQUEST_LIMIT}"
BACKEND_URL="$(gcloud run services describe "$BACKEND_SERVICE" --region "$REGION" --format='value(status.url)')"

echo "==> Frontend bereitstellen ($FRONTEND_SERVICE)"
gcloud run deploy "$FRONTEND_SERVICE" \
  --source frontend --region "$REGION" --allow-unauthenticated \
  --max-instances 3 --memory 512Mi --cpu 1 \
  --set-env-vars "BACKEND_URL=${BACKEND_URL},MAPS_MAP_ID=${MAPS_MAP_ID}"
FRONTEND_URL="$(gcloud run services describe "$FRONTEND_SERVICE" --region "$REGION" --format='value(status.url)')"

echo "==> Browserschlüssel (nur Maps JavaScript API + Places API, nur für ${FRONTEND_URL})"
KEY_NAME="projects/${PROJECT_ID}/locations/global/keys/${BROWSER_KEY_ID}"
if ! gcloud services api-keys describe "$KEY_NAME" >/dev/null 2>&1; then
  gcloud services api-keys create --key-id="$BROWSER_KEY_ID" \
    --display-name="Route Optimizer Browser" \
    --api-target=service=maps-backend.googleapis.com \
    --api-target=service=places.googleapis.com \
    --allowed-referrers="${FRONTEND_URL}/*"
fi
BROWSER_KEY="$(gcloud services api-keys get-key-string "$KEY_NAME" --format='value(keyString)')"
gcloud run services update "$FRONTEND_SERVICE" --region "$REGION" \
  --update-env-vars "MAPS_BROWSER_API_KEY=${BROWSER_KEY}" >/dev/null

cat <<MSG

Fertig.
  Webapp:  ${FRONTEND_URL}
  Backend: ${BACKEND_URL}/api/health

Empfohlen: In der Cloud Console unter "Google Maps Platform > Kontingente" Tageslimits
für Routes API und Places API setzen und ein Budget mit Warnung anlegen.
MSG
