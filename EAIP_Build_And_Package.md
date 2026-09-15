# EAIP — Build & Deployment Package Guide

---

## Overview

The build process produces a single `.zip` file containing everything the ops team needs to deploy EAIP on any server with Docker — no internet access, no source code, no build tools required on the target machine.

```
eaip-deploy-1.0.0.zip
├── eaip-1.0.0.tar          ← Docker image (pre-built, loadable offline)
├── docker-compose.yml       ← Starts Qdrant + Redis + EAIP
├── .env.example             ← Config template (fill API keys)
├── migrations/
│   ├── phase14_rewriter_tracking.sql
│   └── feedback_fix_query_log_id.sql
├── deploy.sh                ← One-command deployment script
└── EAIP_Deployment_Guide.md ← Full reference
```

---

## Step 1 — Build on the Developer Machine

### Windows

```bat
:: Default version 1.0.0
build.bat

:: Specific version
build.bat 1.2.0
```

### Linux / macOS

```bash
# Make executable (first time only)
chmod +x build.sh

# Build
./build.sh

# Specific version
./build.sh 1.2.0
```

### What the build script does (5 steps):

| Step | Action | Output |
|------|--------|--------|
| 1 | Checks Docker, Node, Python are available | Pre-flight gate |
| 2 | `npm ci && npm run build` | `frontend/dist/` |
| 3 | `docker build -t eaip:1.0.0 .` | Docker image |
| 4 | `docker save eaip:1.0.0` | `dist/eaip-1.0.0.tar` |
| 5 | Zips image + compose + env + migrations + deploy script | `dist/eaip-deploy-1.0.0.zip` |

**Build time:** ~5–10 min on first run (npm + pip layers cached on rebuild).

---

## Step 2 — Transfer the Package to the Target Server

```bash
# SCP (Linux / macOS)
scp dist/eaip-deploy-1.0.0.zip user@server-ip:/opt/eaip/

# Windows → server (PowerShell)
scp dist\eaip-deploy-1.0.0.zip user@server-ip:/opt/eaip/

# USB / shared drive — copy the .zip directly
```

---

## Step 3 — Deploy on the Target Server

```bash
# On the target server
cd /opt/eaip

# Extract the package
unzip eaip-deploy-1.0.0.zip

cd eaip-deploy-1.0.0

# Run the deployment script
chmod +x deploy.sh
./deploy.sh
```

### What `deploy.sh` does automatically:

1. `docker load -i eaip-1.0.0.tar` — loads image into Docker (no internet needed)
2. Copies `.env.example` → `.env` and **pauses** so you can fill in API keys
3. `docker-compose up -d` — starts Qdrant + Redis + EAIP
4. Polls `GET /api/health` until EAIP is ready
5. Seeds the database with schema + admin user
6. Runs both SQL migration scripts

### First-run `.env` values you must fill in:

```env
ANTHROPIC_API_KEY=sk-ant-your-key-here      # Required
JWT_SECRET_KEY=<run: python -c "import secrets; print(secrets.token_hex(32))">
COHERE_API_KEY=your-cohere-key              # Recommended for embeddings
```

After editing `.env`, re-run `./deploy.sh` to complete.

---

## Step 4 — Verify

```bash
# Health check
curl http://localhost:8000/api/health
# Expected: {"status": "ok"}

# All containers running
docker-compose ps
```

Open browser: `http://<server-ip>:8000`  
Login: `admin@eaip.com` / `eaip2024` → **change password immediately**

---

## Versioning

Each release creates a new package with the version in the filename:

```
dist/
├── eaip-1.0.0.tar
├── eaip-deploy-1.0.0.zip
├── eaip-1.1.0.tar          ← next release
└── eaip-deploy-1.1.0.zip
```

To roll back: `docker load -i eaip-1.0.0.tar && docker-compose up -d`

---

## Incremental Update (Patch Deploy)

When only code changes (not DB schema):

```bash
# Developer machine — rebuild image only
docker build -t eaip:1.0.1 -t eaip:latest .
docker save eaip:1.0.1 -o dist/eaip-1.0.1.tar

# On server
docker load -i eaip-1.0.1.tar
docker-compose up -d --no-deps eaip   # Restarts only EAIP, keeps Qdrant/Redis running
```

When DB schema also changes — include and run new `.sql` migration files before restarting.

---

## Troubleshooting Build

| Error | Cause | Fix |
|-------|-------|-----|
| `npm ci` fails | `package-lock.json` out of sync | Delete `node_modules/` and `package-lock.json`, run `npm install` first |
| `tsc` errors on build | TypeScript errors in frontend | Fix TypeScript errors — check `frontend/src/` |
| `docker build` fails | Dockerfile syntax or pip error | Check `docker build` output; verify `agent/requirements.txt` |
| `docker save` fails | Disk full | Free space on build machine — image is ~1.5 GB |
| `Compress-Archive` fails (Windows) | PowerShell policy | Run PowerShell as Administrator or use 7-Zip manually |

---

*CONFIDENTIAL — Internal Engineering Use Only*
