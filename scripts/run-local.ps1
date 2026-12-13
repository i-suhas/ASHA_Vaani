# Run ASHA Vaani without Docker on Windows (PowerShell). Needs Python 3.11+, Node 18.18+, PostgreSQL 16 with pgvector.
# Easiest on Windows is Docker Desktop instead:  docker compose up --build   → http://localhost:8000
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not $env:DATABASE_URL) { $env:DATABASE_URL = "postgresql+psycopg://asha:asha@localhost:5432/asha_vaani" }
Write-Host "1/6 Python packages"; python -m venv backend\.venv; & backend\.venv\Scripts\python.exe -m pip install -q -r backend\requirements-dev.txt
Write-Host "2/6 Node packages"; npm ci --no-audit --no-fund
if (-not (Test-Path backend\.env)) {
  Write-Host "3/6 backend\.env (development, on-screen OTP)"
  & backend\.venv\Scripts\python.exe -c "import secrets;from cryptography.fernet import Fernet;s=open('backend/.env.example').read();s=s.replace('SECRET_KEY=\n','SECRET_KEY='+secrets.token_urlsafe(48)+'\n',1).replace('FIELD_ENCRYPTION_KEY=\n','FIELD_ENCRYPTION_KEY='+Fernet.generate_key().decode()+'\n',1).replace('AUTH_PROVIDER=firebase','AUTH_PROVIDER=dev').replace('EMBEDDINGS_PROVIDER=local','EMBEDDINGS_PROVIDER=none');open('backend/.env','w').write(s)"
}
Write-Host "4/6 Database migrate + synthetic demo data"
Push-Location backend
& .venv\Scripts\alembic.exe upgrade head
& .venv\Scripts\python.exe -m app.cli seed-finale
& .venv\Scripts\python.exe -m app.cli ingest | Out-Null
Pop-Location
Write-Host "5/6 Build the PWA"; $env:VITE_API_BASE = "same-origin"; npm run build | Out-Null
Write-Host "6/6 Start -> http://localhost:8000  (ASHA 9800000002, ANM 9800000003, Admin 9800000001; code shown on screen)"
Push-Location backend
& .venv\Scripts\uvicorn.exe app.main:app --host 0.0.0.0 --port 8000
