# Rental Marketplace

Flask application for a product rental marketplace.

## GitHub Actions CI/CD

Pull requests and pushes to `main` run a Python compile check and application
smoke checks. A successful push to `main` triggers a Render deploy when the
`RENDER_DEPLOY_HOOK_URL` repository Actions secret is configured.

To connect Render:

1. Create a Render **Web Service** from this repository's `render.yaml` Blueprint.
2. Provide `DATABASE_URL` in Render as a reachable MySQL SQLAlchemy URL, for
   example `mysql+pymysql://USER:PASSWORD@HOST:3306/DB_NAME?charset=utf8mb4`.
   URL-encode special characters in credentials. Do not commit this value or
   send it in chat.
3. Render generates `SECRET_KEY` and applies database migrations on startup.
4. Copy the service's Deploy Hook URL into GitHub:
   **Settings → Secrets and variables → Actions → New repository secret**,
   named `RENDER_DEPLOY_HOOK_URL`.

The workflow skips deployment until that GitHub secret exists. Render's local
filesystem is ephemeral; use persistent/object storage for user-uploaded images
before production use. Seed product images are bundled with the app.

## Local development

Copy `.env.example` to `.env`, configure a local MySQL database, then run:

```powershell
.\.venv\Scripts\python.exe run.py
```
