#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
export CRM_URL
CRM_URL=$(.venv/bin/python - <<'PY'
from dotenv import dotenv_values
from urllib.parse import urlsplit
url = dotenv_values(".env")["CRM_FRONTEND_URL"].rstrip("/")
parsed = urlsplit(url)
if not parsed.hostname or url != "https://" + parsed.hostname or parsed.hostname == "crm.example.com":
    raise SystemExit("Укажите рабочий HTTPS-домен в CRM_FRONTEND_URL без пути и порта")
print(url)
PY
)
(cd extension && npm ci --no-audit --no-fund && npm run package)
(cd web && npm ci --no-audit --no-fund && npm run build)
cmp web/public/downloads/rehubpro-crm-extension.zip web/.next/standalone/public/downloads/rehubpro-crm-extension.zip
