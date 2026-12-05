#!/usr/bin/env bash
# Deploy RegWise AI to Hugging Face Spaces. See scripts/deploy_hf.py.
#   .venv/bin/hf auth login      # once
#   scripts/deploy_hf.sh         # PERSIST=1 to keep the DB on /data
set -euo pipefail
cd "$(dirname "$0")/.."
exec .venv/bin/python scripts/deploy_hf.py "$@"
