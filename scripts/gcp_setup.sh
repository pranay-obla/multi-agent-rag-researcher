#!/usr/bin/env bash
# One-time setup of a Google Cloud project for this app. Safe to re-run: existing resources are kept,
# and re-running uploads the current keys from .env as new secret versions.
#
# Needs: gcloud logged in (`gcloud auth login`), a project with billing enabled, and in .env:
#   GCP_PROJECT_ID, OPENAI_API_KEY, ANTHROPIC_API_KEY, TAVILY_API_KEY  (optional: GCP_REGION, CLOUD_RUN_SERVICE)
# Usage: ./scripts/gcp_setup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID in .env}"
PROJECT="$GCP_PROJECT_ID"
REGION="${GCP_REGION:-us-west1}"
SERVICE="${CLOUD_RUN_SERVICE:-agent-papers}"
REPO="$SERVICE"
RUNTIME_SA_NAME="${SERVICE}-run"
RUNTIME_SA="${RUNTIME_SA_NAME}@${PROJECT}.iam.gserviceaccount.com"

echo "== 1/5 Enable the APIs this app uses"
# compute: in new projects Cloud Build runs builds as the Compute Engine default service account.
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  firestore.googleapis.com secretmanager.googleapis.com compute.googleapis.com --project "$PROJECT"

# That account doesn't always get the Editor role on new projects (org policy
# iam.automaticIamGrantsForDefaultServiceAccounts), so give it what builds need explicitly:
# read the uploaded source, write build logs, push the image to Artifact Registry.
PROJECT_NUMBER="$(gcloud projects describe "$PROJECT" --format 'value(projectNumber)')"
BUILD_SA="${PROJECT_NUMBER}-compute@developer.gserviceaccount.com"
# In a brand-new project this account appears a little after the Compute Engine API is enabled.
for attempt in 1 2 3 4 5 6 7 8 9; do
  gcloud iam service-accounts describe "$BUILD_SA" --project "$PROJECT" >/dev/null 2>&1 && break
  echo "   waiting for $BUILD_SA to exist ($attempt/9)..."
  sleep 10
done
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$BUILD_SA" \
  --role roles/cloudbuild.builds.builder --condition=None >/dev/null

echo "== 2/5 Artifact Registry repository for the container image"
gcloud artifacts repositories describe "$REPO" --location "$REGION" --project "$PROJECT" >/dev/null 2>&1 ||
  gcloud artifacts repositories create "$REPO" --repository-format docker --location "$REGION" --project "$PROJECT"

echo "== 3/5 Firestore database (Native mode, same region as the service; location cannot change later)"
gcloud firestore databases describe --database="(default)" --project "$PROJECT" >/dev/null 2>&1 ||
  gcloud firestore databases create --location "$REGION" --type firestore-native --project "$PROJECT"

echo "== 4/5 Service account the Cloud Run service runs as, with only the roles it needs"
gcloud iam service-accounts describe "$RUNTIME_SA" --project "$PROJECT" >/dev/null 2>&1 ||
  gcloud iam service-accounts create "$RUNTIME_SA_NAME" --display-name "$SERVICE Cloud Run runtime" --project "$PROJECT"
# Read/write conversation checkpoints in Firestore
gcloud projects add-iam-policy-binding "$PROJECT" --member "serviceAccount:$RUNTIME_SA" \
  --role roles/datastore.user --condition=None >/dev/null

echo "== 5/5 Secrets from .env (keys never go into the image or the service's plain env config)"
for pair in "openai-api-key:OPENAI_API_KEY" "anthropic-api-key:ANTHROPIC_API_KEY" "tavily-api-key:TAVILY_API_KEY"; do
  secret="${pair%%:*}"
  var="${pair##*:}"
  : "${!var:?Set $var in .env}"
  if gcloud secrets describe "$secret" --project "$PROJECT" >/dev/null 2>&1; then
    printf '%s' "${!var}" | gcloud secrets versions add "$secret" --data-file=- --project "$PROJECT" >/dev/null
  else
    printf '%s' "${!var}" | gcloud secrets create "$secret" --data-file=- --replication-policy automatic --project "$PROJECT" >/dev/null
  fi
  gcloud secrets add-iam-policy-binding "$secret" --member "serviceAccount:$RUNTIME_SA" \
    --role roles/secretmanager.secretAccessor --project "$PROJECT" >/dev/null
  echo "   $secret: stored; readable by $RUNTIME_SA"
done

echo "Done. Next: ./deploy.sh"
