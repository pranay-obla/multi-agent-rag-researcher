#!/usr/bin/env bash
# Build the container with Cloud Build, push it to Artifact Registry, and deploy it to Cloud Run.
# Run ./scripts/gcp_setup.sh once first (APIs, Firestore, service account, secrets).
# Usage: ./deploy.sh        (reads GCP_PROJECT_ID and optional GCP_REGION / CLOUD_RUN_SERVICE / model IDs from .env)
set -euo pipefail
cd "$(dirname "$0")"
set -a; source .env; set +a

: "${GCP_PROJECT_ID:?Set GCP_PROJECT_ID in .env}"
PROJECT="$GCP_PROJECT_ID"
REGION="${GCP_REGION:-us-west1}"
SERVICE="${CLOUD_RUN_SERVICE:-agent-papers}"
IMAGE="${REGION}-docker.pkg.dev/${PROJECT}/${SERVICE}/${SERVICE}"
RUNTIME_SA="${SERVICE}-run@${PROJECT}.iam.gserviceaccount.com"

if [[ ! -f chroma_index/chroma.sqlite3 || ! -f data/papers.db ]]; then
  echo "Missing chroma_index/ or data/papers.db: build them first (README: Build the corpus)." >&2
  exit 1
fi

# Build on Google's x86 machines (works from Apple Silicon too) and push the image.
gcloud builds submit --project "$PROJECT" --tag "$IMAGE"

# Secrets come from Secret Manager; the rest is plain configuration.
# min-instances 0: nothing billed while idle (first request after idle is a cold start, measured in docs/evaluation.md).
# timeout 300: room for long streamed answers. Conversation state lives in Firestore, so instances can scale.
gcloud run deploy "$SERVICE" \
  --project "$PROJECT" \
  --region "$REGION" \
  --image "$IMAGE" \
  --service-account "$RUNTIME_SA" \
  --allow-unauthenticated \
  --memory 1Gi \
  --cpu 1 \
  --cpu-boost \
  --concurrency 10 \
  --timeout 300 \
  --min-instances 0 \
  --max-instances 3 \
  --set-secrets "OPENAI_API_KEY=openai-api-key:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest,TAVILY_API_KEY=tavily-api-key:latest" \
  --set-env-vars "OPENAI_MODEL=${OPENAI_MODEL:-gpt-6-luna},ANTHROPIC_MODEL=${ANTHROPIC_MODEL:-claude-haiku-5-5},OPENAI_EMBEDDING_MODEL=${OPENAI_EMBEDDING_MODEL:-text-embedding-3-small},STATE_BACKEND=firestore,FIRESTORE_PROJECT_ID=${PROJECT},FIRESTORE_COLLECTION=${FIRESTORE_COLLECTION:-checkpoints}"

URL="$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format 'value(status.url)')"
echo "Deployed: $URL"
echo "Health:   curl -s $URL/api/health"
