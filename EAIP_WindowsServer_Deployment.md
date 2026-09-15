# EAIP — Windows Server Deployment Guide

---

## Which Option to Use

| Condition | Recommended Path |
|-----------|-----------------|
| Docker is installed / can be installed | **Option A — Docker** (easiest, same as Linux) |
| Docker not allowed by policy | **Option B — Native Python on Windows** |
| Windows Server 2022 or 2019 | Either option works |
| Windows Server 2016 | Option B (Docker support is limited on 2016) |

---

## Option A — Docker on Windows Server (Recommended)

Docker on Windows Server 2019/2022 runs Linux containers via Hyper-V or WSL2.  
The deployment is identical to Linux once Docker is running.

### A-1 · Enable Required Windows Features

Run in **PowerShell (Administrator)**:

```powershell
# Enable Hyper-V and containers (requires reboot)
Enable-WindowsOptionalFeature -Online -FeatureName Microsoft-Hyper-V -All
Enable-WindowsOptionalFeature -Online -FeatureName Containers -All

# Reboot
Restart-Computer
```

### A-2 · Install Docker Engine on Windows Server

```powershell
# Install Docker provider
Install-Module -Name DockerMsftProvider -Repository PSGallery -Force
 
 ** Install **Docker Desktop for Windows** if the server has a GUI.  
> Download from: https://www.docker.com/products/docker-desktop/

### A-3 · Switch Docker to Linux Containers

```powershell
# If using Docker Desktop — right-click tray icon → "Switch to Linux containers"
# If using Docker Engine on Server Core:
& "C:\Program Files\Docker\Docker\DockerCli.exe" -SwitchLinuxEngine
```

### A-4 · Copy Deployment Package and Deploy

```powershell
# Extract the deployment zip
Expand-Archive -Path eaip-deploy-1.0.0.zip -DestinationPath C:\eaip\

cd C:\eaip\eaip-deploy-1.0.0

# Load the Docker image (no internet needed)
docker load -i eaip-1.0.0.tar

# Copy and edit .env
Copy-Item .env.example .env
notepad .env    # Set ANTHROPIC_API_KEY and JWT_SECRET_KEY at minimum
```

### A-5 · Update docker-compose.yml for Windows paths

Open `docker-compose.yml` and verify volume paths. Named volumes work fine on Windows — no changes needed unless you want specific host paths:

```yaml
# Works as-is on Windows with named volumes
volumes:
  qdrant-data:
  redis-data:
  eaip-data:
```

### A-6 · Start the Application

```powershell
docker-compose up -d

# Watch startup logs
docker-compose logs -f eaip

# Seed the database
docker-compose exec eaip python -m agent.src.eaip.scripts.seed_db
```

### A-7 · Open Windows Firewall Port

```powershell
# Allow EAIP through Windows Firewall
New-NetFirewallRule `
  -DisplayName "EAIP Application" `
  -Direction Inbound `
  -Protocol TCP `
  -LocalPort 8000 `
  -Action Allow

# Verify
Test-NetConnection -ComputerName localhost -Port 8000
```

### A-8 · Verify

```powershell
# Health check
Invoke-WebRequest http://localhost:8000/api/health | Select-Object -ExpandProperty Content
# Expected: {"status":"ok"}
```

Open browser: `http://<server-ip>:8000`

---

## Option B — Native Python on Windows Server (No Docker)

Use this when Docker is not available or not permitted by policy.

### B-1 · Install Prerequisites

Download and install all of the following on the Windows Server:

| Software | Version | Download |
|----------|---------|----------|
| Python | 3.11 (64-bit) | https://python.org/downloads/ |
| Node.js | 20 LTS | https://nodejs.org/ |
| Git | Latest | https://git-scm.com/ |
| GTK3 Runtime | Latest | https://github.com/tschoonj/GTK-for-Windows-Runtime-Environment-Installer/releases |

> **GTK3 is required for WeasyPrint (PDF generation).** Download the latest `.exe` installer from the link above and run it with default settings. Reboot after install.

### B-2 · Install Qdrant (Vector Database)

**Option B2a — Qdrant via Docker (if Docker is available for infra only):**
```powershell
docker run -d --name qdrant -p 6333:6333 `
  -v qdrant-data:/qdrant/storage qdrant/qdrant
```

**Option B2b — Qdrant native Windows binary:**
```powershell
# Download Qdrant Windows binary
$url = "https://github.com/qdrant/qdrant/releases/latest/download/qdrant-x86_64-pc-windows-msvc.zip"
Invoke-WebRequest -Uri $url -OutFile C:\eaip\qdrant.zip
Expand-Archive -Path C:\eaip\qdrant.zip -DestinationPath C:\eaip\qdrant\

# Start Qdrant
Start-Process C:\eaip\qdrant\qdrant.exe -ArgumentList "--uri", "http://0.0.0.0:6333"
```

### B-3 · Install Redis (Cache)

Redis has no official Windows port for recent versions. Use one of these:

**Option B3a — Memurai (Redis-compatible for Windows, free tier):**
```
Download: https://www.memurai.com/get-memurai
Run installer → starts as Windows service automatically on port 6379
```

**Option B3b — Redis via Docker (if Docker available for infra):**
```powershell
docker run -d --name redis -p 6379:6379 redis:7-alpine
```

**Option B3c — Redis via WSL2:**
```powershell
# In WSL2 terminal
sudo apt-get install redis-server
sudo service redis-server start
```

### B-4 · Extract Application Source

```powershell
# Copy the EAIP source zip or clone the repo
Expand-Archive -Path eaip-source.zip -DestinationPath C:\eaip\app\
cd C:\eaip\app
```

### B-5 · Create Python Virtual Environment

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1

# If execution policy blocks:
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

pip install --upgrade pip
pip install -r agent/requirements.txt
```

> **If WeasyPrint install fails:** Ensure GTK3 Runtime is installed (Step B-1) and the GTK3 `bin` folder is in your system PATH. Reboot and retry.

### B-6 · Build Frontend

```powershell
cd frontend
npm install
npm run build
cd ..
```

### B-7 · Configure Environment

```powershell
Copy-Item .env.eaip.example .env
notepad .env
```

**Minimum values to set:**

```env
ENVIRONMENT=production
USE_ANTHROPIC=true
ANTHROPIC_API_KEY=sk-ant-your-key-here
COHERE_API_KEY=your-cohere-key
JWT_SECRET_KEY=<generate below>
DATABASE_URL=sqlite:///C:/eaip/app/data/eaip.db
QDRANT_URL=http://localhost:6333
REDIS_URL=redis://localhost:6379/0
EAIP_HOST=0.0.0.0
EAIP_PORT=8000
EAIP_RELOAD=false
```

**Generate JWT secret:**
```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

---

### AI Server Configuration

EAIP uses a multi-provider LLM architecture with automatic fallback:

| Provider | Purpose | Models |
|----------|---------|--------|
| **Anthropic** (Primary) | Main LLM for chat/reasoning | `claude-sonnet-4-6`, `claude-haiku-4-5-20251001` |
| **GitHub Models** (Fallback) | Cloud fallback if Anthropic fails | `gpt-4o`, `gpt-4o-mini`, `text-embedding-3-small` |
| **Ollama** (Local) | Local/offline fallback | `ollama/gemma4:latest`, `ollama/mxbai-embed-large:335m` |
| **Cohere** | Embeddings & Reranking | `embed-multilingual-v3.0`, `rerank-v3.5` |

**Full AI Configuration (.env):**

```env
# ═══════════════════════════════════════════════════════════════
# ANTHROPIC (Primary LLM) — Required
# ═══════════════════════════════════════════════════════════════
USE_ANTHROPIC=true
ANTHROPIC_API_KEY=sk-ant-your-key-here
ANTHROPIC_MODEL=claude-sonnet-4-6
ANTHROPIC_FAST_MODEL=claude-haiku-4-5-20251001

# ═══════════════════════════════════════════════════════════════
# GITHUB MODELS (Fallback LLM) — Optional but recommended
# ═══════════════════════════════════════════════════════════════
# Get token from: https://github.com/settings/tokens (models:read scope)
GITHUB_TOKEN=ghp_your-github-token
GITHUB_MODELS_BASE_URL=https://models.inference.ai.azure.com
GITHUB_MODEL=gpt-4o
GITHUB_FAST_MODEL=gpt-4o-mini
GITHUB_EMBED_MODEL=text-embedding-3-small

# ═══════════════════════════════════════════════════════════════
# OLLAMA (Local Fallback) — Optional for air-gapped/offline
# ═══════════════════════════════════════════════════════════════
# Install Ollama: https://ollama.com/download
# Pull models: ollama pull gemma4:latest && ollama pull mxbai-embed-large:335m
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=ollama/gemma4:latest
OLLAMA_EMBED_MODEL=ollama/mxbai-embed-large:335m

# ═══════════════════════════════════════════════════════════════
# COHERE (Embeddings & Reranking) — Required for semantic search
# ═══════════════════════════════════════════════════════════════
# Get key from: https://dashboard.cohere.com/api-keys
COHERE_API_KEY=your-cohere-key
COHERE_EMBED_MODEL=embed-multilingual-v3.0
COHERE_RERANK_MODEL=rerank-v3.5
```

**Fallback Behavior:**
1. **Primary:** Anthropic Claude (fastest, highest quality)
2. **First Fallback:** GitHub Models GPT-4o (if Anthropic fails/billing issue)
3. **Final Fallback:** Ollama local models (if all cloud providers fail)

> **Note:** For air-gapped deployments, install Ollama and disable cloud providers:
> ```env
> USE_ANTHROPIC=false
> OLLAMA_BASE_URL=http://localhost:11434
> ```

---

### B-8 · Create Data Directories and Seed Database

```powershell
New-Item -ItemType Directory -Force -Path C:\eaip\app\data\uploads
New-Item -ItemType Directory -Force -Path C:\eaip\app\data\generated
New-Item -ItemType Directory -Force -Path C:\eaip\app\data\backups

python -m agent.src.eaip.scripts.seed_db
```

### B-9 · Run SQL Migrations

```powershell
# Apply Phase 14 migrations
python -c "
import sqlite3
db = sqlite3.connect('data/eaip.db')
for f in ['agent/src/eaip/db/migrations/phase14_rewriter_tracking.sql',
          'agent/src/eaip/db/migrations/feedback_fix_query_log_id.sql']:
    with open(f) as sql: db.executescript(sql.read())
    print(f'Applied: {f}')
db.commit(); db.close()
"
```

### B-10 · Install EAIP as a Windows Service (NSSM)

Running EAIP as a Windows Service means it starts automatically on boot and restarts on failure.

**Install NSSM (Non-Sucking Service Manager):**
```powershell
# Download NSSM
Invoke-WebRequest https://nssm.cc/release/nssm-2.24.zip -OutFile C:\tools\nssm.zip
Expand-Archive C:\tools\nssm.zip -DestinationPath C:\tools\nssm\
# Add C:\tools\nssm\nssm-2.24\win64\ to PATH
```

**Register EAIP as a service:**
```powershell
nssm install EAIP "C:\eaip\app\.venv\Scripts\python.exe"
nssm set EAIP AppParameters "C:\eaip\app\run_eaip.py"
nssm set EAIP AppDirectory "C:\eaip\app"
nssm set EAIP AppEnvironmentExtra `
  "EAIP_HOST=0.0.0.0" `
  "EAIP_PORT=8000" `
  "EAIP_RELOAD=false"
nssm set EAIP DisplayName "EAIP - Enterprise AI Intelligence Platform"
nssm set EAIP Start SERVICE_AUTO_START
nssm set EAIP AppStdout "C:\eaip\logs\eaip.log"
nssm set EAIP AppStderr "C:\eaip\logs\eaip-error.log"

New-Item -ItemType Directory -Force -Path C:\eaip\logs

# Start the service
nssm start EAIP

# Verify
nssm status EAIP
```

### B-11 · Open Windows Firewall

```powershell
New-NetFirewallRule `
  -DisplayName "EAIP Application" `
  -Direction Inbound -Protocol TCP `
  -LocalPort 8000 -Action Allow
```

### B-12 · Verify

```powershell
Invoke-WebRequest http://localhost:8000/api/health | Select-Object -ExpandProperty Content
```

---

## IIS Reverse Proxy (Optional — Enterprise Standard)

If your Windows Server uses IIS as the front door, configure IIS to proxy to EAIP:

### Install IIS URL Rewrite + ARR

```powershell
# Install IIS with management tools
Enable-WindowsOptionalFeature -Online -FeatureName IIS-WebServer -All
Enable-WindowsOptionalFeature -Online -FeatureName IIS-ManagementConsole -All

# Download and install ARR (Application Request Routing)
# https://www.iis.net/downloads/microsoft/application-request-routing

# Download and install URL Rewrite
# https://www.iis.net/downloads/microsoft/url-rewrite
```

### IIS web.config (place in IIS site root)

```xml
<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <system.webServer>
    <rewrite>
      <rules>
        <rule name="EAIP Proxy" stopProcessing="true">
          <match url="(.*)" />
          <action type="Rewrite" url="http://localhost:8000/{R:1}" />
          <serverVariables>
            <set name="HTTP_X_FORWARDED_FOR" value="{REMOTE_ADDR}" />
            <set name="HTTP_X_FORWARDED_PROTO" value="https" />
          </serverVariables>
        </rule>
      </rules>
    </rewrite>
    <proxy enabled="true" reverseRewriteHostInResponseHeaders="false" />
  </system.webServer>
</configuration>
```

> **SSE (Streaming) note:** IIS buffers responses by default, which breaks the real-time chat streaming. Add this to your IIS site:
> ```powershell
> # Disable response buffering for streaming
> Set-WebConfigurationProperty -Filter "//asp" `
>   -Name "bufferingOn" -Value "false" -PSPath "IIS:\"
> ```

---

## Service Management Commands

```powershell
# Option A (Docker)
docker-compose start        # Start
docker-compose stop         # Stop
docker-compose restart eaip # Restart app only
docker-compose logs -f eaip # Live logs

# Option B (NSSM Service)
nssm start EAIP             # Start
nssm stop EAIP              # Stop
nssm restart EAIP           # Restart
Get-Content C:\eaip\logs\eaip.log -Wait  # Live logs
```

---

## Comparison

| | Option A (Docker) | Option B (Native) |
|-|-------------------|-------------------|
| Setup complexity | Low | Medium |
| WeasyPrint (PDF) | Works (Linux in container) | Requires GTK3 install |
| Qdrant | Included in compose | Separate install |
| Redis | Included in compose | Memurai or WSL2 |
| Auto-restart on boot | docker `restart: unless-stopped` | NSSM Windows service |
| Windows Server 2022 | ✅ | ✅ |
| Windows Server 2019 | ✅ | ✅ |
| Windows Server 2016 | Limited Docker support | ✅ |
| No internet on server | Load image from tar | Needs pip access once |

---

*CONFIDENTIAL — Internal Engineering Use Only*
