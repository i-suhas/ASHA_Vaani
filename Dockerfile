# One container: builds the PWA, then FastAPI serves it and the API on port 8000.
FROM node:20-alpine AS web
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY index.html vite.config.ts tsconfig.json tailwind.config.js postcss.config.js ./
COPY public public
COPY src src
RUN VITE_API_BASE=same-origin npx vite build

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend backend
COPY src/config src/config
COPY --from=web /app/dist dist
RUN useradd -r -u 10001 asha && chown -R asha /srv
USER asha
WORKDIR /srv/backend
EXPOSE 8000
# Apply database migrations, optionally load the synthetic finale demo (SEED_DEMO=true; safe to repeat), then start.
# PORT is set by most hosts (Render, Railway, Cloud Run).
CMD ["sh", "-c", "alembic upgrade head && if [ \"$SEED_DEMO\" = \"true\" ]; then python -m app.cli seed-finale && python -m app.cli ingest; fi && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]
