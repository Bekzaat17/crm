#!/bin/bash
set -eu
cd /srv/rehubpro-crm/backend
case "$1" in
  api) exec ../.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8100 --workers 2 --timeout 120 --forwarded-allow-ips=127.0.0.1 ;;
  web) cd ../web; exec env HOSTNAME=127.0.0.1 PORT=3100 node .next/standalone/server.js ;;
  worker) exec ../.venv/bin/python manage.py run_worker ;;
  monitor) exec ../.venv/bin/python manage.py run_worker --queue monitor ;;
  *) exit 2 ;;
esac
