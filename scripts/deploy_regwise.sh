#!/usr/bin/env bash
# Build RegWise AI locally and deploy it as an Azure Container App.
# Set RG/ACR/APP to your own Azure names; SOURCE_APP names an existing
# Container App whose environment is reused when APP does not exist yet
# (leave it empty to create a new environment).
#
# Run from the repo root on the machine that has the built index
# (data/chroma, data/processed/chunks.jsonl) and vendor/ models — they are
# gitignored, which is why CI cannot build this image.
#
# Needs: az CLI logged in (az login), Docker running.
#   CAIMEX_API_KEY=sk-or-... CAIMEX_MODELS=<model-id> scripts/deploy_regwise.sh
#
# Optional env: RG, ACR, APP, SOURCE_APP, GEMINI_API_KEY (fallback provider),
# MIN_REPLICAS (default 1 so judges never hit a cold start; set 0 after).
set -euo pipefail

RG=${RG:-regwise-rg}
ACR=${ACR:-regwiseacr}
APP=${APP:-regwise}
SOURCE_APP=${SOURCE_APP:-}             # existing app whose environment we reuse
MIN_REPLICAS=${MIN_REPLICAS:-1}
IMAGE="$ACR.azurecr.io/$APP:$(date +%Y%m%d%H%M)"

: "${CAIMEX_API_KEY:?Set CAIMEX_API_KEY (create one at caimex.ai/api-keys)}"
CAIMEX_MODELS=${CAIMEX_MODELS:-caimex/auto}

for f in data/chroma data/processed/chunks.jsonl vendor/onnx_models vendor/fastembed_cache; do
  [ -e "$f" ] || { echo "missing $f — build the index / vendor models first (see DEPLOY.md)"; exit 1; }
done

echo "==> Building and pushing $IMAGE"
az acr login -n "$ACR"
docker build -t "$IMAGE" .
docker push "$IMAGE"

SECRETS="caimex-key=$CAIMEX_API_KEY"
ENVV="PROVIDER=caimex CAIMEX_API_KEY=secretref:caimex-key CAIMEX_MODELS=$CAIMEX_MODELS"
if [ -n "${GEMINI_API_KEY:-}" ]; then
  SECRETS="$SECRETS gemini-key=$GEMINI_API_KEY"
  ENVV="$ENVV GEMINI_API_KEY=secretref:gemini-key"
fi

if az containerapp show -n "$APP" -g "$RG" >/dev/null 2>&1; then
  echo "==> Updating $APP"
  # shellcheck disable=SC2086
  az containerapp secret set -n "$APP" -g "$RG" --secrets $SECRETS >/dev/null
  # shellcheck disable=SC2086
  az containerapp update -n "$APP" -g "$RG" --image "$IMAGE" \
    --set-env-vars $ENVV --min-replicas "$MIN_REPLICAS" >/dev/null
else
  if [ -n "$SOURCE_APP" ]; then
    echo "==> Creating $APP in the environment of $SOURCE_APP"
    ENV_ID=$(az containerapp show -n "$SOURCE_APP" -g "$RG" \
               --query properties.managedEnvironmentId -o tsv)
  else
    echo "==> Creating $APP and a new environment $APP-env"
    az containerapp env create -n "$APP-env" -g "$RG" --location "${LOCATION:-southafricanorth}" >/dev/null
    ENV_ID="$APP-env"
  fi
  # shellcheck disable=SC2086
  az containerapp create -n "$APP" -g "$RG" --environment "$ENV_ID" \
    --image "$IMAGE" --registry-server "$ACR.azurecr.io" \
    --target-port 8000 --ingress external \
    --cpu 1.0 --memory 2.0Gi \
    --min-replicas "$MIN_REPLICAS" --max-replicas 1 \
    --secrets $SECRETS --env-vars $ENVV >/dev/null
fi

URL=$(az containerapp show -n "$APP" -g "$RG" \
        --query properties.configuration.ingress.fqdn -o tsv)
echo "==> Live at https://$URL  (health: https://$URL/api/health)"
