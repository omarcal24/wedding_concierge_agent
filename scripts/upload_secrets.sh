#!/usr/bin/env bash
# Copy secret values from an env file into Google Secret Manager.
# Values go straight to gcloud and are never printed.
#
# Usage: GCP_PROJECT_ID=your-project scripts/upload_secrets.sh path/to/env-file
set -euo pipefail

: "${GCP_PROJECT_ID:?set GCP_PROJECT_ID to the project that should receive the secrets}"
FILE="${1:?usage: scripts/upload_secrets.sh path/to/env-file}"
KEYS=(DATABASE_URL TELEGRAM_BOT_TOKEN TELEGRAM_WEBHOOK_SECRET LLM_API_KEY
      SERPAPI_API_KEY DUFFEL_ACCESS_TOKEN GOOGLE_PLACES_API_KEY
      LANGFUSE_PUBLIC_KEY LANGFUSE_SECRET_KEY VOICE_WEBHOOK_SECRET)

[ -f "$FILE" ] || { echo "Missing $FILE" >&2; exit 1; }

for key in "${KEYS[@]}"; do
  value=$(grep -E "^${key}=" "$FILE" | head -1 | cut -d= -f2- || true)
  value="${value%\"}"; value="${value#\"}"
  if [ -z "$value" ]; then
    echo "skip   $key (empty)"
    continue
  fi
  if gcloud secrets describe "$key" --project "$GCP_PROJECT_ID" >/dev/null 2>&1; then
    printf '%s' "$value" |
      gcloud secrets versions add "$key" --project "$GCP_PROJECT_ID" --data-file=- >/dev/null
    echo "update $key"
  else
    printf '%s' "$value" |
      gcloud secrets create "$key" --project "$GCP_PROJECT_ID" --data-file=- >/dev/null
    echo "create $key"
  fi
done
