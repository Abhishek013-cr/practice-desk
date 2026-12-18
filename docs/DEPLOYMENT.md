# Deployment

The image in `Dockerfile` contains the API, the worker and the built React app. `ROLE=api` / `ROLE=worker` run one role each; `ROLE=all` (the default) runs both in one container. Every start runs the Alembic migrations (serialised with a Postgres advisory lock), so the schema is created automatically.

## Live demo (as submitted): managed PostgreSQL + API/worker + Cloudflare tunnel

### 1. Database (Neon, free)
1. Create a project at neon.tech (PostgreSQL 16+).
2. Copy the connection string and change the scheme to `postgresql+psycopg://`, e.g.
   `postgresql+psycopg://USER:PASSWORD@ep-xxxx.region.aws.neon.tech/neondb?sslmode=require`
   (the first migration creates the `vector` extension).
3. Put it in a gitignored file at the repository root, `.env.live`, as one line: `DATABASE_URL=postgresql+psycopg://...`

### 2. Seed demo data into it (once)
```bash
cd backend
# fixtures extracted into ../fixtures (assignment ZIP); samples/ is in the repo
DATABASE_URL='postgresql+psycopg://…' DEMO_PASSWORD='<private password>' python -m scripts.seed_demo
```

### 3. Serve it publicly (Windows)
```powershell
winget install Cloudflare.cloudflared                                      # once
powershell -ExecutionPolicy Bypass -File scripts\serve_public.ps1         # prints LIVE URL (also in .run\public_url.txt)
powershell -ExecutionPolicy Bypass -File scripts\serve_public.ps1 -Stop   # stop
```
The script runs the migrations, starts the API (serving `frontend/dist`) and the worker with capped ONNX threads, opens a Cloudflare quick tunnel (HTTPS, no account) and checks `/api/health`. The URL works while the machine is awake and online, and changes on every start. If a new URL answers Cloudflare error 1016 for more than a couple of minutes, run the script again for a fresh tunnel.

### 4. Verify
```bash
cd backend && python -m scripts.evaluate --base-url <live URL> --password '<private password>' --out ../EVALUATION_REPORT_LIVE.md
cd ../frontend && PD_BASE_URL=<live URL> PD_PASSWORD='<private password>' npx playwright test
```

## Any Docker host
```bash
docker compose up --build -d                                                              # db + api (:8000, serves UI) + worker
docker compose exec -e DEMO_PASSWORD='<choose one>' api python -m scripts.seed_demo       # demo data (fixtures/ + samples/ are mounted)
```
Or run the image twice against a managed Postgres: `ROLE=api` for the web service and `ROLE=worker` for the worker, both with the same `DATABASE_URL`. On one machine, set `ONNX_THREADS` on the worker (e.g. half the cores) so OCR cannot starve query latency.

Notes:
* Neon's free compute suspends when idle and resumes in about a second; data is not lost.
* Keep the demo password out of the repository; give it to reviewers through the private submission form.

## Production checklist (beyond the prototype)
Set `ENABLE_FAULT_INJECTION=false`, restrict `CORS_ORIGINS`, terminate TLS at the platform, back up Postgres (PITR), and move originals to object storage (see HLD/02).
