#!/usr/bin/env bash
# Run ASHA Vaani without Docker (Linux/macOS). Needs Python 3.11+, Node 18.18+, PostgreSQL 16 with pgvector.
# Creates the database if missing, migrates, seeds the synthetic finale demo, builds the PWA and serves everything on :8000.
set -euo pipefail
cd "$(dirname "$0")/.."
DB_URL="${DATABASE_URL:-postgresql+psycopg://asha:asha@localhost:5432/asha_vaani}"
echo "1/6 Python packages"; python3 -m venv backend/.venv; . backend/.venv/bin/activate; pip install -q -r backend/requirements-dev.txt
echo "2/6 Node packages"; npm ci --no-audit --no-fund
if [ ! -f backend/.env ]; then
  echo "3/6 backend/.env (development, on-screen OTP)"
  python - <<'PY'
import secrets
from cryptography.fernet import Fernet
src = open("backend/.env.example").read()
src = src.replace("SECRET_KEY=\n", f"SECRET_KEY={secrets.token_urlsafe(48)}\n", 1).replace("FIELD_ENCRYPTION_KEY=\n", f"FIELD_ENCRYPTION_KEY={Fernet.generate_key().decode()}\n", 1)
src = src.replace("AUTH_PROVIDER=firebase", "AUTH_PROVIDER=dev").replace("EMBEDDINGS_PROVIDER=local", "EMBEDDINGS_PROVIDER=none")
src = src.replace("postgresql+psycopg://asha:CHANGE_ME@localhost:5432/asha_vaani", "postgresql+psycopg://asha:asha@localhost:5432/asha_vaani")
open("backend/.env", "w").write(src)
PY
fi
echo "4/6 Database migrate + synthetic demo data"
( cd backend && DATABASE_URL="$DB_URL" alembic upgrade head && DATABASE_URL="$DB_URL" python -m app.cli seed-finale && DATABASE_URL="$DB_URL" python -m app.cli ingest >/dev/null )
echo "5/6 Build the PWA"; VITE_API_BASE=same-origin npm run build >/dev/null
echo "6/6 Start → http://localhost:8000  (ASHA 9800000002 · ANM 9800000003 · Admin 9800000001; code shown on screen)"
cd backend && DATABASE_URL="$DB_URL" exec uvicorn app.main:app --host 0.0.0.0 --port 8000
