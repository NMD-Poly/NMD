---
name: docker
description: "Containerise the Polymarket Prediction System. Use when the user asks about Docker, deployment, running the app in a container, or setting up a production environment. Creates Dockerfile, docker-compose.yml, .dockerignore."
---

# Docker — Polymarket Prediction System

## Stack

This project has two services that need containerisation:

| Service | Stack | Port |
|---------|-------|------|
| `backend` | Python 3.12, FastAPI, Uvicorn | 8000 |
| `frontend` | Node 20, Vite (build), Nginx (serve) | 80 / 5173 |
| `db` | DuckDB is file-based — no separate container needed for dev | — |

---

## Files to create

- `Dockerfile.backend`
- `Dockerfile.frontend`
- `docker-compose.yml`
- `.dockerignore`

---

## Dockerfile.backend template

```dockerfile
FROM python:3.12-slim

WORKDIR /app

# Install dependencies first (layer cache)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy source
COPY backend/ ./backend/
COPY data/ ./data/

# Non-root user
RUN useradd -m appuser && chown -R appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s \
  CMD python3 -c "import httpx; httpx.get('http://localhost:8000/health')" || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

## Dockerfile.frontend template (multi-stage)

```dockerfile
# Build stage
FROM node:20-alpine AS builder
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

# Serve stage
FROM nginx:alpine
COPY --from=builder /app/dist /usr/share/nginx/html
COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
```

## docker-compose.yml template

```yaml
services:
  backend:
    build:
      context: .
      dockerfile: Dockerfile.backend
    restart: unless-stopped
    env_file: .env
    volumes:
      - ./backend:/app/backend   # live-reload in dev
      - ./data:/app/data
    ports:
      - "${BACKEND_PORT:-8000}:8000"

  frontend:
    build:
      context: .
      dockerfile: Dockerfile.frontend
    restart: unless-stopped
    ports:
      - "80:80"
    depends_on:
      - backend
```

## .dockerignore template

```
.env
.git
__pycache__
*.pyc
*.pyo
frontend/node_modules
.venv
venv
tmp/
*.log
.DS_Store
data/raw/
```

---

## Smart rebuild rules

| What changed | Action |
|-------------|--------|
| Python code (`.py`) | No rebuild — volumes map code in real-time |
| `requirements.txt` | Rebuild: `docker-compose up --build backend` |
| Frontend code (`.tsx`) | In dev: use `npm run dev` directly. In prod: rebuild |
| `Dockerfile` or `docker-compose.yml` | Always rebuild |
| Deploy to server | Always full rebuild |

## Security rules

- `.env` via `env_file` in docker-compose — **NEVER** copy into image
- **NEVER** hardcode secrets in Dockerfile
- Run as non-root user
- `.env` must be in `.dockerignore`

## Verification steps

1. `docker-compose build` — check build succeeds
2. `docker-compose up -d` — start services
3. `docker-compose logs -f backend` — check no errors
4. `curl http://localhost:8000/health` — backend responds
5. `curl http://localhost:80` — frontend serves
