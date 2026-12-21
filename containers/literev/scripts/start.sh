#!/usr/bin/env bash


set -ex

if [[ "$ENV" != "dev" ]]; then
  # if in prod or staging environment: collectstatic and start wsgi
  python manage.py collectstatic --no-input
  # Threaded workers: a request that waits on a model, Elasticsearch or a PDF
  # conversion holds one thread, not a whole worker, so the other requests
  # (progress polling among them) are still served.
  gunicorn config.wsgi:application \
    --worker-class gthread \
    -w ${GUNICORN_WORKERS:-2} \
    --threads ${GUNICORN_THREADS:-8} \
    --timeout 120 \
    -b 0.0.0.0:${DJANGO_PORT:-8000}
else
  # if in dev environment: forget about uwsgi and
  # collectstatic, just run the Django dev server
  python manage.py runserver 0.0.0.0:${DJANGO_PORT:-8000}
fi

set +ex
