# Rental Marketplace

Flask application for a product rental marketplace.

## GitHub Actions CI/CD

Pull requests and pushes to `main` run a Python compile check and application
smoke checks. A successful push to `main` triggers a Render deploy when the
`RENDER_DEPLOY_HOOK_URL` repository Actions secret is configured.

## Deploying to Render

Full step-by-step guide: **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

The `render.yaml` Blueprint provisions everything — web service **and** a
Render-managed PostgreSQL database (`DATABASE_URL` is injected automatically,
never committed):

1. Render → **New → Blueprint** → connect this repository → Apply.
   `SECRET_KEY` is generated; no database env vars to fill in.
2. On start, Render runs `flask db upgrade` → `flask seed` (idempotent demo
   data) → `gunicorn`.
3. Optional: copy the service's Deploy Hook URL into GitHub
   (**Settings → Secrets and variables → Actions**, name
   `RENDER_DEPLOY_HOOK_URL`) so pushes to `main` auto-deploy.

**Database split:** local development runs on MySQL (`.env` / `DB_*` vars);
production on Render runs PostgreSQL 18. Both paths are verified (see the
guide). Free Render Postgres expires after 30 days — the guide explains the
options.

Never commit real credentials — `.env` is git-ignored. Seed product images
are bundled with the app; Render's filesystem is ephemeral, so user-uploaded
images need a persistent disk before production use (see the guide).

## Local development

Copy `.env.example` to `.env`, configure a local MySQL database, then run:

```powershell
.\.venv\Scripts\python.exe run.py
```
