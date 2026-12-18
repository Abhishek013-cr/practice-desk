# Deployment

The image in `Dockerfile` contains the API, the worker and the built React app. `ROLE=all` (the default) runs the worker and the API in one container. It runs Alembic migrations at start, so the database schema is created automatically.

## Recommended free setup: Hugging Face Spaces (Docker, CPU) + Neon PostgreSQL

Why: a CPU Space has 2 vCPU / 16 GB RAM (enough for OCR and embeddings), a public HTTPS URL and no reviewer installation. Neon gives a free managed PostgreSQL with `pgvector`, so data, files and jobs persist across Space restarts.

### 1. Database (Neon)
1. Create a free project at neon.tech (PostgreSQL 16).
2. Copy the connection string and change the scheme to `postgresql+psycopg://`, e.g.
   `postgresql+psycopg://USER:PASSWORD@ep-xxxx.region.aws.neon.tech/neondb?sslmode=require`
   (the `vector` extension is created by the first migration).

### 2. App (Hugging Face Space)

**One-command path** (after creating the Space, any SDK, and running `hf auth login` with a *write* token):
```bash
# DATABASE_URL from the environment, or from a gitignored env file with a DATABASE_URL= line
python scripts/deploy_hf_space.py --space <user>/<space> --env-file .env.huggingface
```
It sets the `DATABASE_URL` secret and the `CORS_ORIGINS` / `WORKER_THREADS` variables, uploads every git-tracked file in one commit (binaries included; `.env*` and fixtures never leave the machine), removes the default template files, waits for the build and checks `/api/health`.

**Manual path:**
1. Create a Space: SDK **Docker**, hardware **CPU basic (free)**, visibility **Public**.
2. In *Settings → Variables and secrets* add:
   * secret `DATABASE_URL` = the Neon string above
   * variable `CORS_ORIGINS` = `https://<user>-<space>.hf.space`
   * variable `WORKER_THREADS` = `1`
3. Push this repository to the Space (the root `README.md` already has the Space header `sdk: docker`, `app_port: 8000`):
   ```bash
   git remote add space https://huggingface.co/spaces/<user>/<space>
   git push space main          # use an HF access token with write permission as the password
   ```
4. Wait for the build (~10 min: it installs Python packages and downloads the OCR and embedding models into the image). Then open `https://<user>-<space>.hf.space/api/health` → `{"status":"ok","database":"ok"}`.

### 3. Seed demo data (from your machine, into Neon)
```bash
cd backend
# DATABASE_URL points at Neon; fixtures extracted locally into ../fixtures
DATABASE_URL='postgresql+psycopg://…neon…' DEMO_PASSWORD='<private password>' python -m scripts.seed_demo
```
The documents are queued; the worker inside the Space processes them (≈ 3–5 minutes for all fixtures on the free CPU).

### 4. Verify the live deployment
```bash
python -m scripts.evaluate --base-url https://<user>-<space>.hf.space --password '<private password>' --out ../EVALUATION_REPORT_LIVE.md
cd ../frontend && PD_BASE_URL=https://<user>-<space>.hf.space PD_PASSWORD='<private password>' npx playwright test
```

Notes:
* If the Space rejects the push because of binary files (`samples/*.pdf|png`), either `git lfs install && git lfs track "*.pdf" "*.png"` and commit, or push a branch without `samples/` (the image does not need them; they can be regenerated with `python samples/generate_samples.py`).
* Free Spaces sleep after 48 h without visits and wake on the next request (cold start ~1–2 min). Neon's free compute suspends when idle and resumes in about a second. Data is not lost in either case.
* Keep the demo password out of the repository; give it to reviewers through the private submission form.

## Permanent free host: one VM (Oracle Cloud Always Free) + Caddy HTTPS
`deploy/oracle/` runs the image as two services (API, worker) against Neon, behind Caddy, which gets a Let's Encrypt certificate automatically. `https://<ip-with-dashes>.sslip.io` needs no domain purchase. Every service has `restart: always`, so the demo survives crashes and VM reboots.
1. Create an Ampere A1 VM (2 OCPU / 12 GB, Ubuntu 24.04, public IPv4) and allow TCP 80 and 443 in the subnet's security list.
2. Copy the database URL to the VM, then run the setup script (installs Docker, opens the VM firewall, clones, builds, starts, waits for `/api/health`):
   ```bash
   ssh ubuntu@<ip> 'mkdir -p ~/practice-desk/deploy/oracle'
   scp deploy/oracle/.env ubuntu@<ip>:practice-desk/deploy/oracle/.env    # one line: DATABASE_URL=postgresql+psycopg://...
   ssh ubuntu@<ip> 'curl -fsSL https://raw.githubusercontent.com/Abhishek013-cr/practice-desk/main/deploy/oracle/setup.sh | bash'
   ```
   Re-running the script pulls the latest commit and redeploys.

## Fallback used for the live demo: this PC + Cloudflare quick tunnel
New free Hugging Face accounts can get `Quota exceeded for flavor cpu-basic … limit=0` (no free CPU Spaces). Without another host, the same app runs on a local machine against the Neon database and is exposed through a free Cloudflare quick tunnel (no account):
```powershell
winget install Cloudflare.cloudflared            # once
powershell -ExecutionPolicy Bypass -File scripts\serve_public.ps1         # prints LIVE URL (also in .run\public_url.txt)
powershell -ExecutionPolicy Bypass -File scripts\serve_public.ps1 -Stop   # stop
```
It runs migrations, starts the API (serving `frontend/dist`) and the worker, opens the tunnel and checks `/api/health`. The URL works while the PC is awake and changes on every start. If a new URL answers Cloudflare error 1016 for more than a couple of minutes, run the script again to get a fresh tunnel.

## Any Docker host (VM, Railway, Render paid, Fly.io…)
```bash
docker compose up --build -d          # db + api (:8000, serves UI) + worker
```
Or run the image twice against a managed Postgres: `ROLE=api` for the web service and `ROLE=worker` for the worker, both with the same `DATABASE_URL`.

## Production checklist (beyond the prototype)
Set `ENABLE_FAULT_INJECTION=false`, restrict `CORS_ORIGINS`, terminate TLS at the platform, back up Postgres (PITR), and move originals to object storage (see HLD/02).
