#!/bin/sh
# Render web service entrypoint (Docker Command of the Web Service; see docs/deploy-render.md).
# The database is Neon (DATABASE_URL); the frontend is on GitHub Pages and calls this API directly.
# Render's free plan has no persistent disk: uploaded product images / expense attachments are
# kept on temporary storage and lost when the service restarts or sleeps.
set -e
export MEDIA_ROOT="${MEDIA_ROOT:-/tmp/taifa/media}"
mkdir -p "$MEDIA_ROOT"

python manage.py migrate --noinput
# Permissions, units, roles; the demo branch when SEED_DEMO=true; admin password from ADMIN_PASSWORD.
python manage.py taifa_hosted_boot

# Free instances have 512 MB of RAM: two workers with a few threads each.
exec gunicorn taifa.wsgi:application --bind "0.0.0.0:${PORT:-10000}" \
     --workers "${GUNICORN_WORKERS:-2}" --threads 4 --timeout 60 \
     --forwarded-allow-ips "*" --access-logfile -
