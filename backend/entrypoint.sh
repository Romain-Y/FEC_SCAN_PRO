#!/bin/sh
# Applique les migrations puis démarre le serveur d'application.
set -e
python manage.py migrate --noinput
exec gunicorn core.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${GUNICORN_WORKERS:-3}" \
    --timeout "${GUNICORN_TIMEOUT:-120}" \
    --access-logfile -
