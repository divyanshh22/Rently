# Deploying to Render

The app deploys to Render as a **Blueprint** ([`render.yaml`](../render.yaml)):
one web service + one **Render-managed PostgreSQL** database, wired together
automatically — no connection strings are ever pasted into the dashboard or
committed to Git.

```
render.yaml
├── services: rental-marketplace   (Python, free plan, Singapore)
│     DATABASE_URL ← fromDatabase (resolved at sync time)
│     start: flask db upgrade → flask seed → gunicorn
└── databases: rental-marketplace-db  (Render Postgres, free plan, PG 18)
```

**Local development is unchanged:** it keeps using MySQL (`.env` / `DB_*`
variables) with `APP_CONFIG=development`. A local *production* run without
`DATABASE_URL` also falls back to MySQL; on Render, `DATABASE_URL` points at
PostgreSQL.

## What's verified (not assumed)

| Check | Result |
|---|---|
| Alembic migrations on a real **PostgreSQL 18** (`flask db upgrade`) | ✅ 15 tables |
| `flask seed` on PostgreSQL (idempotent demo data) | ✅ |
| Pages, search, sort, filters, 404 on PostgreSQL | ✅ |
| Register/login (CSRF) + customer/seller/admin dashboards | ✅ |
| **Double-booking prevention** (`SELECT … FOR UPDATE`) on PostgreSQL | ✅ blocked |
| Full lifecycle: approve → pay → activate → complete → review | ✅ |
| Dashboard aggregates (`GROUP BY`) on PostgreSQL | ✅ |
| Legacy `postgres://` URL scheme normalization | ✅ |
| Local dev MySQL still healthy after the changes | ✅ 200s |
| CI (compile + templates + assets) | ✅ |

## Step 1 — Connect the repository

1. Push the repo to GitHub (`divyanshh22/Rently`, branch `main`).
2. Render → **New → Blueprint** → select the repository.
   Render reads `render.yaml` and plans both resources:
   the web service **and** the Postgres database.
3. `SECRET_KEY` is auto-generated (`generateValue: true`). There are **no
   database env vars to fill in** — `DATABASE_URL` is injected from the
   database resource at sync time.
4. Apply. First deploy runs the start command:
   `flask db upgrade` → `flask seed` → `gunicorn`.

> Pushing to `main` alone does **not** deploy (`autoDeployTrigger: 'off'`).
> Deploy manually from the dashboard, or set up the deploy hook in Step 3.

## Step 2 — Verify the live app

- [ ] `https://<service>.onrender.com/` returns 200 (health check `/`).
- [ ] Homepage shows seeded products **with images** (seed images ship in
      `app/static/images/` and are served via `/media/products/seed/…`).
- [ ] Register + log in; book a product end-to-end.
- [ ] Demo logins work:
      `admin@rently.test / admin12345`,
      `seller1@rently.test / demo12345`,
      `renter1@rently.test / demo12345`

> ⚠️ The seed creates demo accounts with **publicly-known passwords** —
> intentional for a portfolio demo. For anything private: remove
> `flask --app run seed &&` from the start command, delete the seeded users,
> and rotate `SECRET_KEY`.

## Step 3 — Auto-deploy on push (optional)

The repo ships [`.github/workflows/ci-cd.yml`](../.github/workflows/ci-cd.yml):
CI validates the app on every push/PR, then triggers a Render deploy on pushes
to `main` **if** a secret exists.

1. Render → your service → **Settings → Build & Deploy → Deploy Hook** → copy URL.
2. GitHub → repo → **Settings → Secrets and variables → Actions → New
   repository secret** → name `RENDER_DEPLOY_HOOK_URL`, paste the URL.

Without the secret, CI prints a notice and skips the deploy step.

## Free-plan limitations (read this)

| Limitation | Detail | What to do |
|---|---|---|
| **Free Postgres expires 30 days after creation** | Then a 14-day grace period, then data is deleted. 1 GB storage, 256 MB RAM, no backups | Upgrade to a paid DB plan before day 30, or re-run `flask db upgrade && flask seed` on a fresh free DB (demo data only) |
| **Web service sleeps after 15 min idle** | Cold start ≈ 1 minute | First visitor waits; paid plans stay awake |
| **750 free instance hours/month** | Suspended until next month if exhausted | Enough for one always-on service |
| **Ephemeral filesystem** | Seller/renter uploads are lost on redeploy/spin-down | Seed images (bundled) always survive; for user uploads attach a **paid** Render Disk at `/var/data` and uncomment `UPLOAD_FOLDER=/var/data` in `render.yaml` |

## Troubleshooting

| Symptom in Render logs | Cause | Fix |
|---|---|---|
| `SECRET_KEY environment variable is required in production` | Secret missing | Blueprint generates it — re-apply the Blueprint |
| `psycopg` / driver import errors | Dependencies not installed | `pip install -r requirements.txt` runs in `buildCommand`; check the build log |
| `connection refused` / timeout to DB | DB resource not provisioned yet or wrong region | Both resources must sync; DB is `singapore` like the service |
| `password authentication failed` | Stale `DATABASE_URL` | Re-sync the Blueprint so `fromDatabase` re-resolves the connection string |
| Images 404 | Only user-uploaded images (ephemeral) | Seed images are bundled and should never 404 — see limitations |
| Login works but cookies drop | HTTPS mismatch | Render serves HTTPS; `SESSION_COOKIE_SECURE=True` is already set |
| `flask: command not found` | venv not active in start command | Render activates the venv for `startCommand`; use `python -m flask …` if ever needed |

## Local development (unchanged)

```powershell
Copy-Item .env.example .env   # then edit your local MySQL credentials
.\.venv\Scripts\python.exe run.py
```

Local runs use `APP_CONFIG=development` + your local MySQL. None of the
Render settings are needed on your machine. To smoke-test the *production*
code path locally against MySQL, leave `DATABASE_URL` unset and run:

```powershell
$env:APP_CONFIG='production'; $env:SECRET_KEY='local-test'
python -m flask --app run db upgrade
```
