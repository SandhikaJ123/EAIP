# EAIP Fresh Deployment Guide

This guide covers deploying EAIP on a new Windows machine from the Git repository.

---

## Prerequisites

Install the following software before starting:

| Software | Version | Download Link |
|----------|---------|---------------|
| **Git** | Latest | https://git-scm.com/download/win |
| **Python** | 3.11+ (64-bit) | https://python.org/downloads/ |
| **Node.js** | 20 LTS | https://nodejs.org/ |
| **Docker Desktop** | Latest | https://docker.com/products/docker-desktop/ |

> **Note:** During Python installation, check "Add Python to PATH"

---

## Step 1: Clone Repository

Open PowerShell and run:

```powershell
# Navigate to your preferred directory
cd C:\Projects

# Clone the repository
git clone https://sysarcgitlab.sysarcin.com:1473/sys-con-dlp/sai-eaip.git

# Enter the project directory
cd sai-eaip

# Checkout the development branch
git checkout SAI-EAIP-REACT-DEV
```

---

## Step 2: Start Infrastructure Services

EAIP requires Qdrant (vector database) and Redis (cache). Start them using Docker:

```powershell
# Start both services
docker-compose up -d qdrant redis
```

Or start manually:

```powershell
# Start Qdrant (Vector Database)
docker run -d --name qdrant -p 6333:6333 -v qdrant_data:/qdrant/storage qdrant/qdrant

# Start Redis (Cache)
docker run -d --name redis -p 6379:6379 redis:alpine
```

Verify services are running:

```powershell
docker ps
# Should show both qdrant and redis containers
```

---

## Step 3: Setup Python Virtual Environment

```powershell
# Create virtual environment
python -m venv .venv

# Activate virtual environment
.\.venv\Scripts\Activate.ps1

# Install Python dependencies
pip install -r agent/requirements.txt
```

> **Troubleshooting:** If you get "execution policy" error, run:
> ```powershell
> Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
> ```

---

## Step 4: Setup Frontend

```powershell
# Navigate to frontend directory
cd frontend

# Install Node.js dependencies
npm install

# Return to project root
cd ..
```

---

## Step 5: Configure Environment Variables

The `.env` file is included in the repository. Review and update if needed:

```powershell
# Open .env file in notepad
notepad .env
```

### Key Configuration Settings

```ini
# ═══════════════════════════════════════════════════════════════
# LLM PROVIDERS (at least one required)
# ═══════════════════════════════════════════════════════════════
USE_ANTHROPIC=true
ANTHROPIC_API_KEY=sk-ant-api03-xxxxx

USE_GITHUB_MODELS=true
GITHUB_TOKEN=ghp_xxxxx

# ═══════════════════════════════════════════════════════════════
# LOCAL MODELS (Optional - for offline/hybrid mode)
# ═══════════════════════════════════════════════════════════════
USE_LOCAL_MODELS=false
OLLAMA_HOST=http://192.168.0.119:11434

# ═══════════════════════════════════════════════════════════════
# INFRASTRUCTURE
# ═══════════════════════════════════════════════════════════════
DATABASE_URL=sqlite:///data/eaip.db
QDRANT_HOST=localhost
QDRANT_PORT=6333
REDIS_HOST=localhost
REDIS_PORT=6379

# ═══════════════════════════════════════════════════════════════
# APPLICATION
# ═══════════════════════════════════════════════════════════════
ENVIRONMENT=local
JWT_SECRET_KEY=your-secret-key-change-in-production
```

---

## Step 6: Start EAIP Application

### Option A: Using Server Manager Script (Recommended)

```powershell
# Start all services
.\scripts\manage-servers.ps1 -Action start

# Check status
.\scripts\manage-servers.ps1 -Action status
```

### Option B: Manual Start

Open two PowerShell terminals:

**Terminal 1 - Backend API:**
```powershell
cd C:\Projects\sai-eaip
.\.venv\Scripts\Activate.ps1
cd agent
..\.venv\Scripts\python.exe -m uvicorn src.eaip.api.main:app --host 0.0.0.0 --port 8000 --reload
```

**Terminal 2 - Frontend:**
```powershell
cd C:\Projects\sai-eaip\frontend
npm run dev
```

---

## Step 7: Verify Deployment

### Check Service Health

```powershell
# Backend API health
Invoke-WebRequest http://localhost:8000/api/health | Select-Object -ExpandProperty Content
# Expected: {"status":"ok"}

# Qdrant health
Invoke-WebRequest http://localhost:6333/health | Select-Object -ExpandProperty Content

# Full status check
.\scripts\manage-servers.ps1 -Action status
```

### Access Application

| Service | URL |
|---------|-----|
| **Frontend** | http://localhost:5899 |
| **Backend API** | http://localhost:8000 |
| **API Documentation** | http://localhost:8000/docs |
| **Qdrant Dashboard** | http://localhost:6333/dashboard |

---

## Step 8: Initial Setup (First Time Only)

### Create Admin User

The database (`data/eaip.db`) includes a default super admin user:

| Field | Value |
|-------|-------|
| Username | `admin` |
| Password | `admin123` |
| Role | Super Admin |

> **Important:** Change the admin password after first login!

### Configure SharePoint (Optional)

1. Login to EAIP as admin
2. Go to **Settings** → **SharePoint**
3. Enter your SharePoint credentials:
   - Tenant ID
   - Client ID
   - Client Secret
   - Site URL

---

## Server Manager Commands

| Action | Command |
|--------|---------|
| Start all services | `.\scripts\manage-servers.ps1 -Action start` |
| Stop all services | `.\scripts\manage-servers.ps1 -Action stop` |
| Restart all services | `.\scripts\manage-servers.ps1 -Action restart` |
| Check status | `.\scripts\manage-servers.ps1 -Action status` |

---

## Troubleshooting

### Port Already in Use

```powershell
# Find and kill process using port 8000
Get-Process -Id (Get-NetTCPConnection -LocalPort 8000).OwningProcess | Stop-Process -Force

# Find and kill process using port 5899
Get-Process -Id (Get-NetTCPConnection -LocalPort 5899).OwningProcess | Stop-Process -Force
```

### Docker Not Running

```powershell
# Check Docker status
docker ps

# If Docker Desktop is installed, start it from Start Menu
# Or via command line:
Start-Process "C:\Program Files\Docker\Docker\Docker Desktop.exe"
```

### Python Module Not Found

```powershell
# Ensure virtual environment is activated
.\.venv\Scripts\Activate.ps1

# Reinstall dependencies
pip install -r agent/requirements.txt --force-reinstall
```

### Qdrant Connection Error

```powershell
# Check if Qdrant container is running
docker ps | Select-String qdrant

# Restart Qdrant
docker restart qdrant

# Check Qdrant logs
docker logs qdrant --tail 50
```

### Redis Connection Error

```powershell
# Check if Redis container is running
docker ps | Select-String redis

# Restart Redis
docker restart redis
```

### Frontend Build Errors

```powershell
# Clear node_modules and reinstall
cd frontend
Remove-Item -Recurse -Force node_modules
Remove-Item package-lock.json
npm install
```

---

## Windows Firewall Configuration

To allow external access to EAIP:

```powershell
# Allow Backend API (port 8000)
New-NetFirewallRule -DisplayName "EAIP Backend" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow

# Allow Frontend (port 5899)
New-NetFirewallRule -DisplayName "EAIP Frontend" -Direction Inbound -Protocol TCP -LocalPort 5899 -Action Allow

# Allow Qdrant (port 6333) - optional
New-NetFirewallRule -DisplayName "Qdrant" -Direction Inbound -Protocol TCP -LocalPort 6333 -Action Allow
```

---

## Directory Structure

```
sai-eaip/
├── .env                    # Environment configuration
├── agent/
│   ├── src/eaip/          # Backend Python code
│   └── requirements.txt   # Python dependencies
├── frontend/              # React frontend
├── data/
│   ├── eaip.db           # SQLite database
│   ├── logs/             # Application logs
│   └── uploads/          # Uploaded documents
├── scripts/
│   └── manage-servers.ps1 # Server management script
└── docker-compose.yml     # Infrastructure services
```

---

## Support

For issues or questions:
1. Check `data/logs/eaip.log` for error details
2. Review this guide's troubleshooting section
3. Contact the development team

---

*Last Updated: June 29, 2026*
