#!/usr/bin/env bash
# Bereitstellung auf Google Cloud Run (Backend und Frontend als getrennte Dienste).
#
# Voraussetzungen: gcloud CLI angemeldet (oder Google Cloud Shell), Projekt mit
# verknüpftem Rechnungskonto. Aufruf aus dem Repository-Wurzelverzeichnis:
#
#   PROJECT_ID=mein-projekt ./deploy/cloudrun.sh
#
# Optionale Variablen:
#   COST_MODE         free (Standard): nur kostenfreie Google-Kontingente, Monatszähler in
#                     Firestore, Karte über OpenStreetMap, kein Browserschlüssel.
#                     full: Alternativrouten, Google-Karte, 25 Stopps (kann Kosten erzeugen)
#   LIVE_TRAFFIC      true (Standard): Live-Verkehr im Rahmen des freien Pro-Kontingents
#   PASSWORD_PROTECTED  false (Standard): öffentlich ohne Passwort; true: Zugangspasswort
#   DAILY_FRACTION    Anteil des Monatskontingents je Tag (Standard 0.05 = 1/20)
#   FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH, FREE_ROUTES_TRAFFIC_PER_MONTH
#                     Monatsgrenzen mit Live-Verkehr (Standard je 4500, frei sind 5000)
#   REGION            Standard europe-west3 (Frankfurt)
#   MAPS_MAP_ID       Map-ID für Advanced Markers (nur COST_MODE=full)
#   RATE_LIMIT_PER_MINUTE, DAILY_REQUEST_LIMIT  Schutz vor Missbrauch
#   FREE_MATRIX_ELEMENTS_PER_MONTH, FREE_ROUTES_PER_MONTH, FREE_AUTOCOMPLETE_PER_MONTH
#                     Monatsgrenzen (Standard je 9000, unter den 10 000 freien Ereignissen)
#   TMS_ADMIN_EMAIL   Anmeldename des ersten Administrators im Betriebsbereich
#                     (Standard admin@tms.local; das Passwort wird erzeugt, siehe Ausgabe)
#   TMS_GEOCODER      nominatim (Standard, OpenStreetMap, kostenfrei, gedrosselt) oder offline
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?PROJECT_ID setzen, z. B. PROJECT_ID=mein-projekt ./deploy/cloudrun.sh}"
REGION="${REGION:-europe-west3}"
BACKEND_SERVICE="${BACKEND_SERVICE:-route-optimizer-api}"
FRONTEND_SERVICE="${FRONTEND_SERVICE:-route-optimizer}"
MAPS_MAP_ID="${MAPS_MAP_ID:-}"
COST_MODE="${COST_MODE:-free}"
PASSWORD_PROTECTED="${PASSWORD_PROTECTED:-false}"
DAILY_FRACTION="${DAILY_FRACTION:-0.05}"
LIVE_TRAFFIC="${LIVE_TRAFFIC:-true}"
FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH="${FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH:-4500}"
FREE_ROUTES_TRAFFIC_PER_MONTH="${FREE_ROUTES_TRAFFIC_PER_MONTH:-4500}"
RATE_LIMIT_PER_MINUTE="${RATE_LIMIT_PER_MINUTE:-10}"
DAILY_REQUEST_LIMIT="${DAILY_REQUEST_LIMIT:-300}"
FREE_MATRIX_ELEMENTS_PER_MONTH="${FREE_MATRIX_ELEMENTS_PER_MONTH:-9000}"
FREE_ROUTES_PER_MONTH="${FREE_ROUTES_PER_MONTH:-9000}"
FREE_AUTOCOMPLETE_PER_MONTH="${FREE_AUTOCOMPLETE_PER_MONTH:-9000}"
case "$COST_MODE" in free | full) ;; *) echo "COST_MODE muss free oder full sein." >&2; exit 1 ;; esac
SECRET_MAPS_KEY="route-optimizer-maps-server-key"
SECRET_PASSWORD="route-optimizer-app-password"
SECRET_TMS_SESSION="tms-session-secret"
SECRET_TMS_ADMIN="tms-admin-password"
TMS_ADMIN_EMAIL="${TMS_ADMIN_EMAIL:-admin@tms.local}"
TMS_GEOCODER="${TMS_GEOCODER:-nominatim}"
case "$TMS_GEOCODER" in nominatim | offline) ;; *) echo "TMS_GEOCODER muss nominatim oder offline sein." >&2; exit 1 ;; esac
BROWSER_KEY_ID="route-optimizer-browser"

cd "$(dirname "$0")/.."
gcloud config set project "$PROJECT_ID" >/dev/null

echo "==> APIs aktivieren"
gcloud services enable \
  run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com apikeys.googleapis.com firestore.googleapis.com \
  routes.googleapis.com places.googleapis.com
if [ "$COST_MODE" = "full" ]; then
  gcloud services enable maps-backend.googleapis.com
fi

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RUNTIME_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"

# Wiederholt einen Befehl bei vorübergehenden Fehlern, z. B. gleichzeitigen
# IAM-Änderungen ("concurrent policy changes"), mit steigender Wartezeit.
retry() {
  local attempt=1 delay=5
  until "$@"; do
    if [ "$attempt" -ge 5 ]; then
      echo "Befehl nach $attempt Versuchen fehlgeschlagen: $*" >&2
      return 1
    fi
    echo "    vorübergehender Fehler, neuer Versuch in ${delay}s ..." >&2
    sleep "$delay"
    attempt=$((attempt + 1))
    delay=$((delay * 2))
  done
}

SERVER_KEY_ID="route-optimizer-server"

SERVER_KEY_NAME="projects/${PROJECT_ID}/locations/global/keys/${SERVER_KEY_ID}"

# Erzeugt einen Serverschlüssel, der nur Routes API und Places API (Adressvorschläge)
# aufrufen darf, und gibt ihn aus. Er verlässt das Backend nie.
create_server_key() {
  if ! gcloud services api-keys describe "$SERVER_KEY_NAME" >/dev/null 2>&1; then
    gcloud services api-keys create --key-id="$SERVER_KEY_ID" \
      --display-name="Route Optimizer Server" \
      --api-target=service=routes.googleapis.com \
      --api-target=service=places.googleapis.com >/dev/null 2>&1
  fi
  gcloud services api-keys get-key-string "$SERVER_KEY_NAME" --format='value(keyString)'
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
  retry gcloud secrets add-iam-policy-binding "$name" \
    --member="serviceAccount:${RUNTIME_SA}" --role=roles/secretmanager.secretAccessor >/dev/null
}

# Zufallswert für Sitzungsschlüssel und Erstpasswort (nur bei fehlendem Secret verwendet)
random_token() {
  head -c 32 /dev/urandom | base64 | tr -d '=+/\n' | cut -c1-32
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
SECRETS="GOOGLE_MAPS_API_KEY=${SECRET_MAPS_KEY}:latest"
if [ "$PASSWORD_PROTECTED" = "true" ]; then
  if ! gcloud secrets describe "$SECRET_PASSWORD" >/dev/null 2>&1 && [ -z "${APP_PASSWORD:-}" ]; then
    APP_PASSWORD="$(ask_password)" || exit 1
  fi
  ensure_secret "$SECRET_PASSWORD" "Zugangspasswort" "" "${APP_PASSWORD:-}"
  SECRETS="${SECRETS},APP_PASSWORD=${SECRET_PASSWORD}:latest"
  echo "    Zugangspasswort aktiv."
else
  echo "==> Öffentlicher Zugang ohne Passwort (Schutz: Monats- und Tagesgrenzen)"
fi

# TMS: Signaturschlüssel der Sitzungstoken und Erstpasswort des Administrators.
# Beide werden erzeugt, falls sie fehlen, und verlassen den Secret Manager nicht.
ensure_secret "$SECRET_TMS_SESSION" "TMS-Sitzungsschlüssel" "" "$(random_token)"
ensure_secret "$SECRET_TMS_ADMIN" "TMS-Administratorpasswort" "" "$(random_token)"
SECRETS="${SECRETS},TMS_SESSION_SECRET=${SECRET_TMS_SESSION}:latest,TMS_ADMIN_PASSWORD=${SECRET_TMS_ADMIN}:latest"

# Bereits vorhandener, automatisch erzeugter Serverschlüssel: Places API ergänzen
if gcloud services api-keys describe "$SERVER_KEY_NAME" >/dev/null 2>&1; then
  echo "==> Serverschlüssel: Routes API + Places API freigeben"
  gcloud services api-keys update "$SERVER_KEY_NAME" \
    --api-target=service=routes.googleapis.com \
    --api-target=service=places.googleapis.com >/dev/null
fi

echo "==> Firestore (Monatszähler für das Freikontingent und TMS-Betriebsdaten)"
if ! gcloud firestore databases describe --database="(default)" >/dev/null 2>&1; then
  gcloud firestore databases create --database="(default)" --location="$REGION" \
    --type=firestore-native >/dev/null
fi
retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${RUNTIME_SA}" --role=roles/datastore.user \
  --condition=None >/dev/null

echo "==> Backend bereitstellen ($BACKEND_SERVICE)"
# --max-instances 1 und min 0: Kosten nur bei Nutzung, im Cloud-Run-Freikontingent.
# Eine Instanz ist zugleich Voraussetzung für die Demo-Sandboxen (Arbeitsspeicher je Sitzung).
gcloud run deploy "$BACKEND_SERVICE" \
  --source backend --region "$REGION" --allow-unauthenticated \
  --min-instances 0 --max-instances 1 --memory 512Mi --cpu 1 --timeout 120 \
  --set-secrets "$SECRETS" \
  --set-env-vars "^;^COST_MODE=${COST_MODE};USAGE_STORE=firestore;RATE_LIMIT_PER_MINUTE=${RATE_LIMIT_PER_MINUTE};DAILY_REQUEST_LIMIT=${DAILY_REQUEST_LIMIT};FREE_MATRIX_ELEMENTS_PER_MONTH=${FREE_MATRIX_ELEMENTS_PER_MONTH};FREE_ROUTES_PER_MONTH=${FREE_ROUTES_PER_MONTH};FREE_AUTOCOMPLETE_PER_MONTH=${FREE_AUTOCOMPLETE_PER_MONTH};LIVE_TRAFFIC=${LIVE_TRAFFIC};FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH=${FREE_MATRIX_TRAFFIC_ELEMENTS_PER_MONTH};FREE_ROUTES_TRAFFIC_PER_MONTH=${FREE_ROUTES_TRAFFIC_PER_MONTH};DAILY_FRACTION=${DAILY_FRACTION};TMS_LIVE_STORE=firestore;TMS_ADMIN_EMAIL=${TMS_ADMIN_EMAIL};TMS_GEOCODER=${TMS_GEOCODER}"
BACKEND_URL="$(gcloud run services describe "$BACKEND_SERVICE" --region "$REGION" --format='value(status.url)')"

echo "==> Frontend bereitstellen ($FRONTEND_SERVICE)"
# --set-env-vars ersetzt alle Variablen: im Kostenlos-Modus entfällt MAPS_BROWSER_API_KEY
gcloud run deploy "$FRONTEND_SERVICE" \
  --source frontend --region "$REGION" --allow-unauthenticated \
  --min-instances 0 --max-instances 1 --memory 512Mi --cpu 1 \
  --set-env-vars "BACKEND_URL=${BACKEND_URL},MAPS_MAP_ID=${MAPS_MAP_ID}"
FRONTEND_URL="$(gcloud run services describe "$FRONTEND_SERVICE" --region "$REGION" --format='value(status.url)')"

BROWSER_KEY_NAME="projects/${PROJECT_ID}/locations/global/keys/${BROWSER_KEY_ID}"
if [ "$COST_MODE" = "full" ]; then
  echo "==> Browserschlüssel (nur Maps JavaScript API, nur für ${FRONTEND_URL})"
  if ! gcloud services api-keys describe "$BROWSER_KEY_NAME" >/dev/null 2>&1; then
    gcloud services api-keys create --key-id="$BROWSER_KEY_ID" \
      --display-name="Route Optimizer Browser" \
      --api-target=service=maps-backend.googleapis.com \
      --allowed-referrers="${FRONTEND_URL}/*"
  fi
  BROWSER_KEY="$(gcloud services api-keys get-key-string "$BROWSER_KEY_NAME" --format='value(keyString)')"
  gcloud run services update "$FRONTEND_SERVICE" --region "$REGION" \
    --update-env-vars "MAPS_BROWSER_API_KEY=${BROWSER_KEY}" >/dev/null
elif gcloud services api-keys describe "$BROWSER_KEY_NAME" >/dev/null 2>&1; then
  # Kostenlos-Modus: Ein öffentlich sichtbarer Browserschlüssel wäre ein Kostenrisiko
  echo "==> Kostenlos-Modus: nicht mehr benötigten Browserschlüssel löschen"
  gcloud services api-keys delete "$BROWSER_KEY_NAME" --quiet >/dev/null
fi

echo "==> Speicher klein halten (Container-Images, Quellarchive)"
POLICY_FILE="$(mktemp)"
cat >"$POLICY_FILE" <<'JSON'
[
  {"name": "delete-old", "action": {"type": "Delete"},
   "condition": {"tagState": "any", "olderThan": "1d"}},
  {"name": "keep-latest", "action": {"type": "Keep"},
   "mostRecentVersions": {"keepCount": 1}}
]
JSON
gcloud artifacts repositories set-cleanup-policies cloud-run-source-deploy \
  --location="$REGION" --policy="$POLICY_FILE" --no-dry-run >/dev/null ||
  echo "    Hinweis: Bereinigungsregel für Container-Images nicht gesetzt (siehe README)."
LIFECYCLE_FILE="$(mktemp)"
echo '{"rule": [{"action": {"type": "Delete"}, "condition": {"age": 1}}]}' >"$LIFECYCLE_FILE"
SOURCE_BUCKET="gs://run-sources-${PROJECT_ID}-${REGION}"
if gcloud storage buckets describe "$SOURCE_BUCKET" >/dev/null 2>&1; then
  gcloud storage buckets update "$SOURCE_BUCKET" --lifecycle-file="$LIFECYCLE_FILE" >/dev/null
fi
rm -f "$POLICY_FILE" "$LIFECYCLE_FILE"

cat <<MSG

Fertig.
  Webapp:  ${FRONTEND_URL}
  Backend: ${BACKEND_URL}/api/health

Kostenmodus: ${COST_MODE}, Live-Verkehr: ${LIVE_TRAFFIC}, Passwort: ${PASSWORD_PROTECTED}
Die Monatszähler begrenzen die Google-Anfragen auf die Freikontingente.

TMS-Betrieb: Anmeldung unter ${FRONTEND_URL}/anmelden mit ${TMS_ADMIN_EMAIL}.
Erstpasswort (nur in Ihrer Cloud Shell anzeigen, danach unter Profil ändern):
  gcloud secrets versions access latest --secret=${SECRET_TMS_ADMIN}
Die Demo ist ohne Anmeldung nutzbar und vom Betrieb getrennt.
Optional: Notabschaltung (schaltet das Projekt bei Kosten ab, siehe README 4.2):
  PROJECT_ID=${PROJECT_ID} ./deploy/kill-switch.sh
MSG
