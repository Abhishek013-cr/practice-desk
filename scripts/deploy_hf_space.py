"""Deploy this repository to a Hugging Face Docker Space in one step.

Prerequisite (once): `hf auth login` with a token that has *write* access.

    python scripts/deploy_hf_space.py --space <user>/<space> [--env-file .env.huggingface]

What it does:
1. Sets the Space secret DATABASE_URL (from the environment or --env-file; never printed)
   and the variables CORS_ORIGINS and WORKER_THREADS.
2. Uploads every git-tracked file at HEAD (uncommitted and gitignored files are never sent,
   so .env files and the assignment fixtures stay local) in a single commit, and deletes
   files on the Space that are not tracked here (e.g. the default static template).
   The root README.md carries the Space header (sdk: docker, app_port: 8000).
3. Waits for the build and checks GET /api/health on the public URL.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi

ROOT = Path(__file__).resolve().parents[1]


def database_url(env_file: str | None) -> str:
    url = os.environ.get("DATABASE_URL", "")
    if not url and env_file:
        for line in Path(env_file).read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                url = line.split("=", 1)[1].strip().strip('"')
    if not url.startswith("postgresql+psycopg://"):
        sys.exit("DATABASE_URL missing or not a postgresql+psycopg:// URL (set it or pass --env-file)")
    return url


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    if dirty.strip():
        print("warning: uncommitted changes; the working-tree version of tracked files is uploaded")
    return [p for p in out.decode().split("\0") if p and (ROOT / p).is_file()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--space", required=True, help="<user>/<space>")
    ap.add_argument("--env-file", default=str(ROOT / ".env.huggingface"))
    ap.add_argument("--no-wait", action="store_true")
    a = ap.parse_args()

    api = HfApi()
    print("logged in to Hugging Face as", api.whoami()["name"])
    host = f"https://{a.space.replace('/', '-').replace('_', '-').lower()}.hf.space"

    api.add_space_secret(a.space, "DATABASE_URL", database_url(a.env_file))
    api.add_space_variable(a.space, "CORS_ORIGINS", host)
    api.add_space_variable(a.space, "WORKER_THREADS", "1")
    print("secrets/variables set (DATABASE_URL, CORS_ORIGINS, WORKER_THREADS)")

    files = [p for p in tracked_files() if p != ".gitattributes"]  # keep the Space's LFS rules
    remote = set(api.list_repo_files(a.space, repo_type="space"))
    ops = [CommitOperationAdd(path_in_repo=p, path_or_fileobj=str(ROOT / p)) for p in files]
    ops += [CommitOperationDelete(path_in_repo=p) for p in sorted(remote - set(files) - {".gitattributes"})]
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    info = api.create_commit(a.space, operations=ops, repo_type="space", commit_message=f"Deploy {head}")
    print(f"uploaded {len(files)} files -> {info.commit_url}")

    if a.no_wait:
        print("app URL:", host)
        return
    print("waiting for the Docker build (about 10-15 minutes on free CPU)...")
    stage = None
    for _ in range(180):
        time.sleep(10)
        rt = api.get_space_runtime(a.space)
        if rt.stage != stage:
            stage = rt.stage
            print("  stage:", stage)
        if stage in ("BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR"):
            sys.exit(f"Space failed ({stage}); see the logs at https://huggingface.co/spaces/{a.space}?logs=container")
        if stage == "RUNNING":
            try:
                r = httpx.get(f"{host}/api/health", timeout=30)
                if r.status_code == 200:
                    print("health:", r.text)
                    print("LIVE:", host)
                    return
            except httpx.HTTPError:
                pass
    sys.exit("timed out waiting for the Space; check its logs")


if __name__ == "__main__":
    main()
