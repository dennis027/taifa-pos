# Hosting: GitHub Pages + Render + Neon

The hosted setup has three free parts:

| Part | Where | What runs |
|---|---|---|
| POS app (PWA) | GitHub Pages: `https://dennis027.github.io/taifa-pos/` | The React app in `frontend/`, built with `npm run build:ghpages` |
| API + back-office | Render: `https://taifa-pos.onrender.com` (`/api/`, `/admin/`) | The Docker image in `backend/`, started by `backend/deploy/render-start.sh` |
| Database | Neon (Postgres, aws us-east-2) | Everything: catalogue, stock, sales, shifts, users, sync log |

The Compose stack (`compose.yml`) is unchanged. It is still the way to run a branch hub on the club's LAN, where
it keeps working with no internet.

## How hosted mode differs from the LAN hub

- **Two sites.** The app is on `github.io` and the API on `onrender.com`. The app calls the API directly with a
  JWT and the device token (`X-Device-Token`); there are no cookies. CORS allows only the origins in
  `CORS_ALLOWED_ORIGINS`.
- **Device setup.** When a tablet is registered, *Server address* is prefilled with `VITE_API_BASE` (the Render
  URL) from `frontend/.env.ghpages`. On the LAN hub it is still the page's own address.
- **Cold starts.** A free Render service sleeps after 15 minutes without requests. The first request after that
  takes about 30–60 s. The POS is offline-first, so sales are kept on the device and synced when the API answers.
  Neon also suspends an idle database; Django checks connections before reusing them (`conn_health_checks`).
- **Temporary disk.** The free plan has no persistent disk. Product images and expense attachments are lost when
  the service restarts or sleeps. All other data is in Neon. Use a paid instance with a disk, or object storage,
  if you need uploads to stay.
- **No backup container.** Neon keeps point-in-time history (restore from the Neon console). For an extra copy,
  run `pg_dump "$DATABASE_URL" -Fc > taifa.dump` from any machine.

## 1. Neon

1. Create a project at <https://console.neon.tech> in region **AWS US East 2 (Ohio)**, next to Render's Ohio region.
2. Copy the connection string for the **direct** host (turn *Connection pooling* off). Django keeps connections
   open (`DB_CONN_MAX_AGE=60`), which works best without PgBouncer in transaction mode. It looks like:
   `postgresql://neondb_owner:…@ep-xxxx.us-east-2.aws.neon.tech/neondb?sslmode=require`
3. Keep it secret: it goes into Render only. TLS is also enforced on the Django side (`DATABASE_SSL_REQUIRE=true`).

## 2. Render (Web Service)

1. Push this repository to GitHub as `dennis027/taifa-pos`, on the `main` branch
   (`git branch -M main && git push -u origin main`).
2. Go to Render → **New → Web Service** (not *Blueprint*), connect the repository, and fill in:

   | Field | Value |
   |---|---|
   | Name | `taifa-pos` (gives `taifa-pos.onrender.com`, or a suffixed name if taken) |
   | Language / Runtime | **Docker** |
   | Branch | `main` |
   | Region | **Ohio (US East)**, next to Neon |
   | Root Directory | *(empty)* |
   | Dockerfile Path | `./backend/Dockerfile` |
   | Docker Build Context | `./backend` |
   | Docker Command | `/app/deploy/render-start.sh` (**required**: the image's default command listens on 8000, not `$PORT`) |
   | Instance Type | Free |
   | Health Check Path (Advanced) | `/api/health/` |
   | Auto-Deploy (Advanced) | **Off** if you use the CI deploy hook below, otherwise On |

   If the build fails with `"/requirements.txt": not found`, the Docker Build Context is the repository root:
   set it to `./backend` (Settings → Build & Deploy) and deploy again.

3. Add these **Environment Variables** (or paste your local, untracked `.env.render` with **Add from .env**):

   | Key | Value |
   |---|---|
   | `DATABASE_URL` | the Neon connection string |
   | `DATABASE_SSL_REQUIRE` | `true` |
   | `DJANGO_SECRET_KEY` | click **Generate** (or a long random string) |
   | `DJANGO_DEBUG` | `false` |
   | `DJANGO_ALLOWED_HOSTS` | `.onrender.com` |
   | `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://dennis027.github.io` |
   | `CORS_ALLOWED_ORIGINS` | `https://dennis027.github.io,http://localhost:5173` |
   | `SECURE_COOKIES` | `true` |
   | `TRUSTED_PROXY_COUNT` | `1` |
   | `ADMIN_USERNAME` | `admin` |
   | `ADMIN_PASSWORD` | a strong password of your own (reset on every boot) |
   | `ADMIN_PIN` | optional: the admin's POS PIN (reset on every boot) |
   | `SEED_DEMO` | `true` for the demo branch, menu, staff and device code; `false` for real use |
   | `DEMO_DEVICE_SIGNUP` | `true` on a demo server: visitors register with *Try the demo*, no code needed |
   | `MPESA_*` | optional, see below |

4. Create the service. On every boot it applies migrations to Neon and runs `python manage.py taifa_hosted_boot`:
   permissions, units and roles; the demo data once if `SEED_DEMO=true`; and the `admin` account with
   `ADMIN_PASSWORD`. That replaces the demo's published admin password (`taifa-admin-123`).
5. Check that `https://taifa-pos.onrender.com/api/health/` returns `{"ok": true, ...}`, and sign in to the
   back-office at `https://taifa-pos.onrender.com/admin/`.
6. If Render gave the service a different hostname, change `VITE_API_BASE` in `frontend/.env.ghpages` and
   `MPESA_CALLBACK_BASE_URL`.

### First device

**Demo server** (`SEED_DEMO=true`, `DEMO_DEVICE_SIGNUP=true`, and `VITE_DEMO=true` in `frontend/.env.ghpages`):
open `https://dennis027.github.io/taifa-pos/` and press **No code? Try the demo**. The API creates a new tablet in
the demo branch for each visitor (`POST /api/devices/demo/`, at most 10 per hour per IP). The sign-in screen shows
the demo PINs from `VITE_DEMO_PINS`: Jane 1111, Peter 2222 (waiters), Sam 3333 (storekeeper), Admin 9999.

**Real use:** set `DEMO_DEVICE_SIGNUP=false` on Render and remove `VITE_DEMO` and `VITE_DEMO_PINS`. Then each
tablet needs a code: back-office → **Core → Devices**, tick the device, action **Issue registration code (valid
24h)**. Enter it with the prefilled server address.

### M-Pesa

Render gives the public HTTPS URL that Daraja callbacks need. Set `MPESA_ENABLED=1`, `MPESA_ENV`, the consumer
key/secret, shortcode and passkey, `MPESA_CALLBACK_BASE_URL=https://taifa-pos.onrender.com`, and a random
`MPESA_CALLBACK_SECRET`. A sleeping free service can miss a callback's first attempt; use a paid instance for live
payments.

### Deploys from CI

To deploy only commits that passed CI, turn Auto-Deploy off and use the deploy hook:

1. Render → taifa-pos → **Settings → Deploy Hook**: copy the URL.
2. GitHub → repository → **Settings → Environments → New environment** `production`, then add a secret
   `RENDER_DEPLOY_HOOK_URL` with that URL.
3. Every push to `main` that touches `backend/` runs the backend tests and the image build, then
   calls the hook. Frontend- or docs-only commits don't redeploy the API. Migrations run when the service boots.

## 3. GitHub Pages

1. GitHub → repository → **Settings → Pages → Source: GitHub Actions**.
2. Push to `main` (or run the *frontend → GitHub Pages* workflow by hand). The workflow builds with
   `frontend/.env.ghpages`:
   - `VITE_BASE=/taifa-pos/`: the repository path on Pages (also the PWA's scope and start URL);
   - `VITE_API_BASE`: the Render URL, prefilled on the device setup screen.
3. The app is a PWA: after a new deploy, open devices show the update prompt.

If you rename the repository, change `VITE_BASE`. If you change the GitHub account or use a custom domain, update
`CORS_ALLOWED_ORIGINS` and `DJANGO_CSRF_TRUSTED_ORIGINS` in Render to match.

## Local check of the hosted configuration

```bash
# API as on Render (Postgres or SQLite), on :10000
cd backend
export DJANGO_DEBUG=false DJANGO_SECRET_KEY=$(openssl rand -hex 32) DJANGO_ALLOWED_HOSTS=localhost \
       CORS_ALLOWED_ORIGINS=http://localhost:5173 SEED_DEMO=true ADMIN_PASSWORD=change-me
sh deploy/render-start.sh

# App on :5173, calling the API directly (as on Pages)
cd frontend && npm install && VITE_API_BASE=http://localhost:10000 npm run dev
```
