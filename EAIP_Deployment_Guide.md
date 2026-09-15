# EAIP Deployment Guide
## Enterprise AI Intelligence Platform — Step-by-Step Deployment

> **Version:** 1.0 (Phase 14)  
> **Last Updated:** June 2026  
> **Environments Covered:** Local Dev · Docker · Production  

---

## ⚠️ PRE-FLIGHT: Fix Dockerfile and docker-compose.yml

> The current `Dockerfile` and `docker-compose.yml` in the repo are from an unrelated project (Vibe-Trading).  
> They have wrong labels, wrong entry point, and wrong ports.  
> **Replace both files before any Docker deployment.**

### Correct `Dockerfile` (replace existing)

```dockerfile
# ============================================================================
# Stage 1: Build frontend
# ============================================================================
FROM node:20-slim AS frontend-build

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --ignore-scripts
COPY frontend/ ./
RUN npm run build

# ============================================================================
# Stage 2: Python runtime
# ============================================================================
FROM python:3.11-slim AS runtime

LABEL org.opencontainers.image.title="EAIP" \
    org.opencontainers.image.description="Enterprise AI Intelligence Platform" \
    org.opencontainers.image.version="1.0.0"

WORKDIR /app

# System deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpango-1.0-0 libpangoft2-1.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Python deps
COPY agent/requirements.txt agent/requirements.txt
RUN pip install --no-cache-dir -r agent/requirements.txt

# Copy source
COPY agent/ agent/
COPY run_eaip.py ./

# Copy built frontend into FastAPI static directory
COPY --from=frontend-build /app/frontend/dist agent/src/eaip/static/

# Create data directories
RUN mkdir -p data/uploads data/generated data/backups

# Non-root user
RUN useradd --create-home --shell /usr/sbin/nologin eaip \
    && chown -R eaip:eaip /app
USER eaip

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1

CMD ["python", "run_eaip.py"]
```

### Correct `docker-compose.yml` (replace existing)

```yaml
services:
  qdrant:
    image: qdrant/qdrant:latest
    ports:
      - "6333:6333"
    volumes:
      - qdrant-data:/qdrant/storage
    restart: unless-stopped

  redis:
    image: redis:7-alpine
    ports:
      - "6379:6379"
    command: redis-server --appendonly yes
    volumes:
      - redis-data:/data
    restart: unless-stopped

  eaip:
    build: .
    ports:
      - "8000:8000"
    env_file:
      - .env
    volumes:
      - eaip-data:/app/data
    depends_on:
      - qdrant
      - redis
    restart: unless-stopped

volumes:
  qdrant-data:
  redis-data:
  eaip-data:
```

---

## Option A — Local Development (Fastest to Start)

### Prerequisites

| Tool | Version | Check |
|------|---------|-------|
| Python | 3.11 | `python --version` |
| Node.js | 18 or 20 LTS | `node --version` |
| Docker Desktop | 24+ | For Qdrant + Redis only |
| Git | Any | `git --version` |

---

### Step 1 — Clone the Repository

```bash
git clone <repo-url> EAIP_V2
cd EAIP_V2
```

---

### Step 2 — Create Python Virtual Environment

```bash
# Create venv
python -m venv .venv

# Activate — Windows PowerShell
.venv\Scripts\Activate.ps1

# Activate — Linux / macOS
source .venv/bin/activate
```

---

### Step 3 — Install Python Dependencies

```bash
pip install --upgrade pip
pip install -r agent/requirements.txt
```

> **If WeasyPrint fails on Windows**, install GTK3 runtime from https://github.com/tschoonj/GTK-for-Windows-Runtime-Environment-Installer/releases  
> WeasyPrint is only needed for PDF generation — skip if not needed.

---

### Step 4 — Install Frontend Dependencies

```bash
cd frontend
npm install
cd ..
```

---

### Step 5 — Configure Environment

```bash
# Copy the example env file
copy .env.eaip.example .env        # Windows
cp .env.eaip.example .env          # Linux / macOS
```

**Edit `.env` — minimum required values:**

```env
# LLM — choose at least one
USE_ANTHROPIC=true
ANTHROPIC_API_KEY=sk-ant-your-key-here

# OR use local Ollama (free, no API key)
USE_LOCAL_MODELS=true
OLLAMA_BASE_URL=http://localhost:11434

# Embeddings + reranking (recommended)
COHERE_API_KEY=your-cohere-key-here

# Change this before going beyond local dev
JWT_SECRET_KEY=change-this-to-a-random-secret

# These point to Docker containers started in Step 6
QDRANT_URL=http://localhost:6333
REDIS_URL=redis://localhost:6379/0
```

---

### Step 6 — Start Infrastructure (Qdrant + Redis)

```bash
# Start Qdrant
docker run -d --name qdrant -p 6333:6333 -v qdrant-data:/qdrant/storage qdrant/qdrant

# Start Redis
docker run -d --name redis -p 6379:6379 redis:7-alpine

# Verify both are running
docker ps
```

---

### Step 7 — Create Data Directories and Seed Database

```bash
# Create data directories
mkdir -p data\uploads data\generated data\backups   # Windows
mkdir -p data/uploads data/generated data/backups   # Linux / macOS

# Seed database (creates schema + demo users)
python -m agent.src.eaip.scripts.seed_db
```

---

### Step 8 — Run the Phase 14 SQL Migration

```bash
# If using SQLite (default local):
sqlite3 data/eaip.db < agent/src/eaip/db/migrations/phase14_rewriter_tracking.sql
sqlite3 data/eaip.db < agent/src/eaip/db/migrations/feedback_fix_query_log_id.sql

# If using PostgreSQL:
psql $DATABASE_URL -f agent/src/eaip/db/migrations/phase14_rewriter_tracking.sql
psql $DATABASE_URL -f agent/src/eaip/db/migrations/feedback_fix_query_log_id.sql
```

---

### Step 9 — Start Backend

```bash
# Terminal 1
python run_eaip.py
```

Expected output:
```
╔══════════════════════════════════════════╗
║   EAIP — Enterprise AI Intelligence     ║
║   API Server: http://0.0.0.0:8000       ║
║   API Docs:   http://0.0.0.0:8000/api/docs ║
╚══════════════════════════════════════════╝
```

---

### Step 10 — Start Frontend

```bash
# Terminal 2
cd frontend
npm run dev
```

Frontend runs at: **http://localhost:5899**

---

### Step 11 — Verify Local Deployment

| Check | URL / Command | Expected |
|-------|--------------|----------|
| API health | `http://localhost:8000/api/health` | `{"status": "ok"}` |
| API docs | `http://localhost:8000/api/docs` | Swagger UI renders |
| Frontend | `http://localhost:5899` | Login page renders |
| Login | admin@eaip.com / eaip2024 | Chat interface opens |
| Qdrant | `http://localhost:6333/dashboard` | Qdrant dashboard |
| Upload test PDF | Admin → Documents → Upload | Status changes to "indexed" |
| Ask a question | Type in chat | Response with citations |

---

## Option B — Docker (Single Command After Setup)

> Use this for staging, team demos, or quick production trials.  
> Replaces Dockerfile and docker-compose.yml as shown in the Pre-Flight section above.

### Step 1 — Replace Dockerfile and docker-compose.yml

Copy the corrected files from the Pre-Flight section above into the project root.

---

### Step 2 — Configure `.env`

```bash
cp .env.eaip.example .env
```

For Docker, update these values in `.env`:

```env
ENVIRONMENT=staging
USE_ANTHROPIC=true
ANTHROPIC_API_KEY=sk-ant-your-key-here
COHERE_API_KEY=your-cohere-key-here
JWT_SECRET_KEY=<generate-with: python -c "import secrets; print(secrets.token_hex(32))">
DATABASE_URL=sqlite:///./data/eaip.db
QDRANT_URL=http://qdrant:6333          # ← service name, not localhost
REDIS_URL=redis://redis:6379/0         # ← service name, not localhost
EAIP_RELOAD=false
```

---

### Step 3 — Build and Start All Services

```bash
# Build image and start all services (Qdrant + Redis + EAIP)
docker-compose up -d --build

# Watch logs
docker-compose logs -f eaip
```

First build takes ~3–5 minutes (npm build + pip install).

---

### Step 4 — Seed Database

```bash
# Run seed inside the running container
docker-compose exec eaip python -m agent.src.eaip.scripts.seed_db
```

---

### Step 5 — Run SQL Migrations

```bash
docker-compose exec eaip sqlite3 data/eaip.db \
  < agent/src/eaip/db/migrations/phase14_rewriter_tracking.sql

docker-compose exec eaip sqlite3 data/eaip.db \
  < agent/src/eaip/db/migrations/feedback_fix_query_log_id.sql
```

---

### Step 6 — Verify Docker Deployment

```bash
# All containers running?
docker-compose ps

# Health check
curl http://localhost:8000/api/health

# App accessible
open http://localhost:8000
```

---

### Useful Docker Commands

```bash
# Restart only the EAIP container (after code changes)
docker-compose up -d --build eaip

# View live logs
docker-compose logs -f eaip

# Shell into running container
docker-compose exec eaip bash

# Stop everything
docker-compose down

# Stop and wipe all data volumes
docker-compose down -v
```

---

## Option C — Production Deployment

### Infrastructure Setup

| Component | What to Use | Notes |
|-----------|------------|-------|
| Server | Ubuntu 22.04 LTS | 8+ cores, 16 GB RAM |
| Database | PostgreSQL 14+ (RDS/managed) | Set `DATABASE_URL` |
| Vector DB | Qdrant Cloud or self-hosted with volume | Set `QDRANT_URL` + `QDRANT_API_KEY` |
| Cache | Redis 7 managed (ElastiCache / Upstash) | Set `REDIS_URL` with auth |
| File Storage | S3 or compatible | Set `STORAGE_BACKEND=s3` |
| Reverse Proxy | nginx (TLS termination) | See nginx config below |
| Process Manager | systemd or Docker + restart policy | |

---

### Step 1 — Production `.env`

```env
ENVIRONMENT=production

# LLM
USE_ANTHROPIC=true
ANTHROPIC_API_KEY=sk-ant-prod-key
COHERE_API_KEY=prod-cohere-key

# Database (PostgreSQL)
DATABASE_URL=postgresql://eaip_user:strong_password@db.internal:5432/eaip_prod
DATABASE_ECHO=false

# Vector DB
QDRANT_URL=https://your-cluster.qdrant.io
QDRANT_API_KEY=your-qdrant-api-key
QDRANT_COLLECTION_NAME=eaip_documents

# Cache
REDIS_URL=redis://:your-redis-password@redis.internal:6379/0

# Auth — MUST change from dev default
JWT_SECRET_KEY=<python -c "import secrets; print(secrets.token_hex(32))">
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=480
JWT_REFRESH_TOKEN_EXPIRE_DAYS=30

# Storage
STORAGE_BACKEND=s3
UPLOAD_DIR=./data/uploads

# Server
EAIP_HOST=0.0.0.0
EAIP_PORT=8000
EAIP_RELOAD=false

# Feature flags
ENABLE_QUERY_REWRITING=False    # Enable only after 48h staging validation
```

---

### Step 2 — Build Frontend for Production

```bash
cd frontend
npm ci
npm run build
# Output: frontend/dist/
```

Configure FastAPI to serve `frontend/dist` as static files, OR serve via nginx.

---

### Step 3 — Run Database Migrations

```bash
# Run on production DB before starting application
psql $DATABASE_URL -f agent/src/eaip/db/migrations/phase14_rewriter_tracking.sql
psql $DATABASE_URL -f agent/src/eaip/db/migrations/feedback_fix_query_log_id.sql
```

---

### Step 4 — Seed Production Database

```bash
# Creates schema and admin user ONLY — no demo users
python -m agent.src.eaip.scripts.seed_db --env production
```

> After seeding, immediately change the admin password via the Admin UI.

---

### Step 5 — Start with uvicorn (Production Mode)

```bash
# With reload=false and multiple workers
uvicorn agent.src.eaip.api.main:app \
  --host 0.0.0.0 \
  --port 8000 \
  --workers 4 \
  --no-reload \
  --log-level info
```

Or use systemd service (recommended):

```ini
# /etc/systemd/system/eaip.service
[Unit]
Description=EAIP Enterprise AI Intelligence Platform
After=network.target

[Service]
User=eaip
WorkingDirectory=/opt/eaip
EnvironmentFile=/opt/eaip/.env
ExecStart=/opt/eaip/.venv/bin/uvicorn agent.src.eaip.api.main:app \
  --host 0.0.0.0 --port 8000 --workers 4 --no-reload
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable eaip
sudo systemctl start eaip
sudo systemctl status eaip
```

---

### Step 6 — nginx Reverse Proxy (TLS)

```nginx
server {
    listen 443 ssl;
    server_name eaip.yourcompany.com;

    ssl_certificate     /etc/ssl/eaip.crt;
    ssl_certificate_key /etc/ssl/eaip.key;

    # Frontend static files (if built into nginx)
    root /opt/eaip/frontend/dist;
    index index.html;

    # API proxy
    location /api/ {
        proxy_pass         http://127.0.0.1:8000;
        proxy_set_header   Host $host;
        proxy_set_header   X-Real-IP $remote_addr;
        proxy_set_header   X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto $scheme;
        proxy_read_timeout 120s;   # Allow for long RAG responses

        # SSE (streaming) support
        proxy_buffering    off;
        proxy_cache        off;
    }

    # SPA fallback
    location / {
        try_files $uri $uri/ /index.html;
    }
}

# Redirect HTTP → HTTPS
server {
    listen 80;
    server_name eaip.yourcompany.com;
    return 301 https://$host$request_uri;
}
```

---

### Production Go-Live Checklist

- [ ] `JWT_SECRET_KEY` replaced with cryptographically random 256-bit value
- [ ] HTTPS configured; HTTP → HTTPS redirect active
- [ ] Demo passwords changed (admin@eaip.com default password rotated)
- [ ] PostgreSQL deployed with backups enabled
- [ ] Qdrant running with persistent volume (data survives container restart)
- [ ] Redis AUTH password set; updated in `REDIS_URL`
- [ ] Both SQL migration scripts executed on production DB
- [ ] `EAIP_RELOAD=false` in production `.env`
- [ ] `ENABLE_QUERY_REWRITING=False` until staging 48h validation passes
- [ ] Application health check confirmed: `GET /api/health` → 200
- [ ] Document upload tested end-to-end (upload → indexed → queryable)
- [ ] Thumbs-up/down feedback tested; `query_feedback` table receiving rows
- [ ] Monitoring/alerting wired to application logs (structlog JSON output)
- [ ] Log rotation configured (prevent disk fill)
- [ ] Firewall: only ports 80, 443 exposed publicly; 8000, 6333, 6379 internal only

---

## Quick Reference — Ports

| Service | Port | Notes |
|---------|------|-------|
| EAIP Backend (FastAPI) | 8000 | Internal; proxied via nginx in prod |
| Frontend (Vite dev) | 5899 | Local dev only; built as static in prod |
| Qdrant HTTP | 6333 | Internal only — never expose publicly |
| Redis | 6379 | Internal only — never expose publicly |
| nginx HTTPS | 443 | Public-facing |
| nginx HTTP | 80 | Redirect to 443 only |

---

## Demo Credentials (Development Only)

> ⚠️ Remove or rotate these before any non-local deployment.

| Email | Password | Role |
|-------|----------|------|
| admin@eaip.com | eaip2024 | Super Admin |
| hr@eaip.com | eaip2024 | HR Admin |
| finance@eaip.com | eaip2024 | Finance Admin |
| dev@eaip.com | eaip2024 | Developer |
| user@eaip.com | eaip2024 | Regular User |

---

## Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|-------------|-----|
| `ModuleNotFoundError` on startup | venv not activated | `source .venv/bin/activate` |
| Port 8000 already in use | Another process | `lsof -i:8000` (Linux) or Task Manager (Windows) |
| Qdrant connection refused | Container not running | `docker start qdrant` |
| Redis connection refused | Container not running | `docker start redis` |
| `seed_db` fails | DB file locked / wrong path | Check `DATABASE_URL` in `.env` |
| WeasyPrint import error | GTK3 missing (Windows) | Install GTK3 runtime or skip PDF feature |
| Frontend shows blank page | `npm run build` not run | Run `cd frontend && npm run build` |
| JWT errors | Clock skew or wrong secret | Verify `JWT_SECRET_KEY` matches between restarts |
| Slow first response (>30s) | Ollama cold start | Switch to Anthropic API or pre-warm Ollama |
| `query_feedback` table empty | Feedback fix not applied | Apply `feedback_fix_query_log_id.sql` migration |

---

*CONFIDENTIAL — Internal Engineering Use Only*
