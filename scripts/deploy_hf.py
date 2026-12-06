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
from huggingface_hub import HfApi, get_token

ROOT = Path(__file__).resolve().parent.parent

# Space repos are capped at 1 GB, so the Space gets code only and the
# corpus, index and models go to a private dataset repo that Dockerfile.hf
# downloads at build time. Patterns are anchored: fnmatch's "*" crosses
# "/", so a bare "*.py" would also match .venv/.
CODE = ["README.md", "LICENSE", "requirements.txt",
        "index/*.py", "ingest/*.py", "web/**"]
DATA = ["data/raw/**", "data/chroma/**", "data/processed/chunks.jsonl",
        "data/processed/graph.jsonl", "vendor/**"]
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
        data_repo = f"{user}/regwise-data"
        api.create_repo(data_repo, repo_type="dataset", private=True,
                        exist_ok=True)
        print(f"==> Data -> {data_repo} (private, resumable: rerun if "
              "interrupted)")
        api.upload_large_folder(repo_id=data_repo, repo_type="dataset",
                                folder_path=str(ROOT), allow_patterns=DATA,
                                ignore_patterns=IGNORE)
        # The build downloads the dataset with this token (a build secret).
        token = os.getenv("HF_TOKEN") or get_token()
        api.add_space_secret(space, "HF_TOKEN", token)

        print("==> Code -> Space")
        root_py = [p.name for p in ROOT.glob("*.py")]
        api.upload_folder(repo_id=space, repo_type="space",
                          folder_path=str(ROOT),
                          allow_patterns=CODE + root_py,
                          ignore_patterns=IGNORE,
                          delete_patterns=[".venv/**", "data/**", "vendor/**"],
                          commit_message="Deploy RegWise AI (code)")
        api.upload_file(path_or_fileobj=str(ROOT / "Dockerfile.hf"),
                        path_in_repo="Dockerfile", repo_id=space,
                        repo_type="space",
                        commit_message="Deploy RegWise AI (Dockerfile)")

    print(f"==> Done. Build logs: https://huggingface.co/spaces/{space}")
    print(f"    App: {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
