#!/usr/bin/env bash
# Automatische Notabschaltung der Abrechnung (einmalig einrichten).
#
#   PROJECT_ID=mein-projekt ./deploy/kill-switch.sh
#
# Legt an: Pub/Sub-Thema, Funktion "billing-kill-switch" (Cloud Run functions), eigenes
# Dienstkonto mit der Rolle "Project Billing Manager" und ein Budget, das seinen Stand an
# das Thema meldet. Sobald die Monatskosten des Projekts MAX_COST erreichen, trennt die
# Funktion das Projekt vom Rechnungskonto. Die Webapp ist dann offline, bis die
# Abrechnung manuell wieder verknüpft wird (siehe README).
#
# Optionale Variablen:
#   MAX_COST       Abschaltgrenze in der Währung des Rechnungskontos (Standard 0.01)
#   BUDGET_AMOUNT  Budgetbetrag für E-Mail-Warnungen (Standard 1)
#   REGION         Standard europe-west3
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?PROJECT_ID setzen, z. B. PROJECT_ID=mein-projekt ./deploy/kill-switch.sh}"
REGION="${REGION:-europe-west3}"
MAX_COST="${MAX_COST:-0.01}"
BUDGET_AMOUNT="${BUDGET_AMOUNT:-1}"
TOPIC="billing-kill-switch"
FUNCTION="billing-kill-switch"
SA_NAME="billing-kill-switch"
SA="${SA_NAME}@${PROJECT_ID}.iam.gserviceaccount.com"
BUDGET_NAME="Route Optimizer Notabschaltung"

# Wiederholt einen Befehl bei vorübergehenden Fehlern (z. B. gleichzeitige IAM-Änderungen).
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

cd "$(dirname "$0")"
gcloud config set project "$PROJECT_ID" >/dev/null

BILLING_ACCOUNT="$(gcloud billing projects describe "$PROJECT_ID" --format='value(billingAccountName)')"
BILLING_ACCOUNT="${BILLING_ACCOUNT#billingAccounts/}"
[ -n "$BILLING_ACCOUNT" ] || { echo "Projekt hat kein Rechnungskonto." >&2; exit 1; }
CURRENCY="$(gcloud billing accounts describe "$BILLING_ACCOUNT" --format='value(currencyCode)')"
echo "==> Rechnungskonto ${BILLING_ACCOUNT} (${CURRENCY}), Abschaltgrenze ${MAX_COST} ${CURRENCY}"

echo "==> APIs aktivieren"
gcloud services enable cloudbilling.googleapis.com billingbudgets.googleapis.com \
  pubsub.googleapis.com cloudfunctions.googleapis.com run.googleapis.com \
  cloudbuild.googleapis.com eventarc.googleapis.com artifactregistry.googleapis.com

echo "==> Dienstkonto und Berechtigung (Project Billing Manager)"
if ! gcloud iam service-accounts describe "$SA" >/dev/null 2>&1; then
  gcloud iam service-accounts create "$SA_NAME" --display-name="Billing Kill Switch"
fi
# Neu angelegte Dienstkonten sind teils erst nach einigen Sekunden nutzbar: daher retry
retry gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${SA}" --role=roles/billing.projectManager --condition=None >/dev/null

echo "==> Pub/Sub-Thema"
if ! gcloud pubsub topics describe "$TOPIC" >/dev/null 2>&1; then
  gcloud pubsub topics create "$TOPIC"
fi

echo "==> Funktion bereitstellen"
gcloud functions deploy "$FUNCTION" \
  --gen2 --runtime=python312 --region="$REGION" \
  --source=kill_switch --entry-point=stop_billing \
  --trigger-topic="$TOPIC" \
  --service-account="$SA" --trigger-service-account="$SA" \
  --max-instances=1 --memory=256Mi \
  --set-env-vars="TARGET_PROJECT_ID=${PROJECT_ID},MAX_COST=${MAX_COST}"
retry gcloud run services add-iam-policy-binding "$FUNCTION" --region="$REGION" \
  --member="serviceAccount:${SA}" --role=roles/run.invoker >/dev/null

echo "==> Budget mit Meldung an die Funktion"
EXISTING="$(gcloud billing budgets list --billing-account="$BILLING_ACCOUNT" \
  --filter="displayName=\"${BUDGET_NAME}\"" --format='value(name)')"
if [ -z "$EXISTING" ]; then
  gcloud billing budgets create --billing-account="$BILLING_ACCOUNT" \
    --display-name="$BUDGET_NAME" \
    --budget-amount="${BUDGET_AMOUNT}${CURRENCY}" \
    --filter-projects="projects/${PROJECT_ID}" \
    --threshold-rule=percent=0.01 --threshold-rule=percent=0.5 --threshold-rule=percent=1.0 \
    --notifications-rule-pubsub-topic="projects/${PROJECT_ID}/topics/${TOPIC}"
else
  echo "    Budget vorhanden: ${EXISTING}"
fi

cat <<MSG

Notabschaltung aktiv.
  Sobald die Monatskosten des Projekts ${MAX_COST} ${CURRENCY} erreichen, wird die
  Abrechnung getrennt und die Webapp geht offline.
  Wieder einschalten:
    gcloud billing projects link ${PROJECT_ID} --billing-account=${BILLING_ACCOUNT}
MSG
