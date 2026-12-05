#!/usr/bin/env python
"""Deploy RegWise AI to a Hugging Face Space (Docker SDK).

Run from the repo root on the machine that has the built index
(data/chroma, data/processed/chunks.jsonl) and the vendor/ models, after
logging in once with `hf auth login` (a token with write access).

    .venv/bin/python scripts/deploy_hf.py                 # upload + secrets
    .venv/bin/python scripts/deploy_hf.py --secrets-only   # just push .env keys
    SPACE_ID=me/regwise .venv/bin/python scripts/deploy_hf.py

Only the files the Dockerfile copies are uploaded (about 4.6 GB the first
time; later runs upload only what changed). If the connection drops, run
the same command again: files already uploaded are skipped.

The Space builds the Dockerfile itself. Its free CPU tier (2 vCPU, 16 GB
RAM) fits RegWise, but its disk is wiped on every restart: to keep users
and payments, add persistent storage in the Space settings and set the
variable DATA_DIR=/data (this script sets it when PERSIST=1).
"""
import argparse
import os
import sys
from pathlib import Path

from dotenv import dotenv_values
from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent

# Exactly what the Dockerfile COPYs, plus the Space card (README.md).
ALLOW = [
    "README.md", "LICENSE", "Dockerfile", "requirements.txt", "*.py",
    "index/**", "ingest/**", "web/**", "vendor/**",
    "data/raw/**", "data/chroma/**",
    "data/processed/chunks.jsonl", "data/processed/graph.jsonl",
]
IGNORE = ["**/__pycache__/**", "**/*.pyc"]

# .env keys sent as encrypted Space secrets. Scraper cookies stay local.
SECRETS = ["CAIMEX_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY",
           "OPENAI_API_KEY", "PAYNOW_ID", "PAYNOW_KEY", "ADMIN_TOKEN"]
# Non-secret settings sent as plain Space variables.
VARIABLES = ["PROVIDER", "CAIMEX_MODELS", "CAIMEX_BASE_URL", "CAIMEX_THINKING",
             "GEMINI_MODELS", "MODEL", "OPENAI_MODEL"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--secrets-only", action="store_true")
    ap.add_argument("--private", action="store_true",
                    help="create the Space private (visitors need a login)")
    args = ap.parse_args()

    api = HfApi()
    try:
        user = api.whoami()["name"]
    except Exception:
        sys.exit("Not logged in: run `.venv/bin/hf auth login` first.")
    space = os.getenv("SPACE_ID", f"{user}/regwise")

    for f in ["data/chroma", "data/processed/chunks.jsonl",
              "vendor/onnx_models", "vendor/fastembed_cache"]:
        if not (ROOT / f).exists():
            sys.exit(f"missing {f}: build the index / vendor models first")

    api.create_repo(space, repo_type="space", space_sdk="docker",
                    private=args.private, exist_ok=True)
    print(f"==> Space {space}")

    env = dotenv_values(ROOT / ".env")
    for k in SECRETS:
        if env.get(k):
            api.add_space_secret(space, k, env[k])
            print(f"    secret   {k}")
    for k in VARIABLES:
        if env.get(k):
            api.add_space_variable(space, k, env[k])
            print(f"    variable {k}={env[k]}")
    url = f"https://{space.replace('/', '-').replace('_', '-').lower()}.hf.space"
    api.add_space_variable(space, "BASE_URL", url)
    if os.getenv("PERSIST") == "1":
        api.add_space_variable(space, "DATA_DIR", "/data")
        print("    variable DATA_DIR=/data (needs persistent storage)")

    if not args.secrets_only:
        # upload_folder, not upload_large_folder: the latter re-creates the
        # repo without space_sdk and fails for Spaces (huggingface_hub 1.24).
        # Files already on the Space are skipped, so a rerun resumes.
        print("==> Uploading (rerun if interrupted; unchanged files skip)")
        api.upload_folder(repo_id=space, repo_type="space",
                          folder_path=str(ROOT),
                          allow_patterns=ALLOW, ignore_patterns=IGNORE,
                          commit_message="Deploy RegWise AI")

    print(f"==> Done. Build logs: https://huggingface.co/spaces/{space}")
    print(f"    App: {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
