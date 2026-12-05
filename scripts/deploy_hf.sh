#!/usr/bin/env bash
# Deploy RegWise AI to Hugging Face Spaces (Docker SDK).
#
# Prerequisites:
#   pip install huggingface_hub
#   huggingface-cli login   # or set HF_TOKEN
#
# Run from the repo root on the machine that has the built index
# (data/chroma, data/processed/chunks.jsonl) and vendor/ models.
#
# After first deploy, set secrets in HF Space settings:
#   CAIMEX_API_KEY, GEMINI_API_KEY (optional)
set -euo pipefail

HF_USER=${HF_USER:-kzhuwaki}
SPACE_NAME=${SPACE_NAME:-RegWise-AI}
SPACE_ID="$HF_USER/$SPACE_NAME"

# Check required files exist
for f in data/chroma data/processed/chunks.jsonl vendor/onnx_models vendor/fastembed_cache; do
  [ -e "$f" ] || { echo "missing $f — build the index / vendor models first"; exit 1; }
done

echo "==> Creating Space $SPACE_ID (if not exists)"
python3 -c "
from huggingface_hub import HfApi
api = HfApi()
try:
    api.space_info('$SPACE_ID')
    print('Space already exists')
except Exception:
    api.create_repo('$SPACE_NAME', repo_type='space', space_sdk='docker', private=False)
    print('Space created')
"

echo "==> Cloning Space repo"
TMPDIR=$(mktemp -d)
git clone "https://huggingface.co/spaces/$SPACE_ID" "$TMPDIR/space"

echo "==> Copying files"
# Copy everything needed
rsync -a --exclude='.git' --exclude='__pycache__' --exclude='.venv' \
  --exclude='data/regwise.db' --exclude='data/onegov.db' --exclude='.env' \
  ./ "$TMPDIR/space/"

cd "$TMPDIR/space"
git add -A
git commit -m "Deploy RegWise AI" || echo "No changes"

echo "==> Pushing to HF Spaces"
git push

echo "==> Done! Space will build at: https://huggingface.co/spaces/$SPACE_ID"
echo "    Set secrets (CAIMEX_API_KEY etc) in Space settings if not done yet."

rm -rf "$TMPDIR"
