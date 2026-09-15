@echo off
:: ============================================================
:: EAIP — Windows Build Script
:: Builds Docker image and exports deployment package
:: Usage: build.bat [version]   e.g.  build.bat 1.0.0
:: ============================================================
setlocal EnableDelayedExpansion

set VERSION=%1
if "%VERSION%"=="" set VERSION=1.0.0

set IMAGE=eaip:%VERSION%
set OUTDIR=dist
set PACKAGE=eaip-deploy-%VERSION%

echo.
echo ============================================================
echo   EAIP Build  ^|  Version: %VERSION%
echo ============================================================
echo.

:: ── 1. Pre-flight checks ─────────────────────────────────────
echo [1/5] Checking prerequisites...

docker info >nul 2>&1
if errorlevel 1 (
    echo ERROR: Docker is not running. Start Docker Desktop and retry.
    exit /b 1
)

node --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Node.js not found. Install Node 20 LTS from nodejs.org
    exit /b 1
)

python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found. Install Python 3.11 from python.org
    exit /b 1
)

echo     OK - Docker, Node, Python found.
echo.

:: ── 2. Build frontend ────────────────────────────────────────
echo [2/5] Building frontend (npm run build)...

cd frontend
call npm ci --silent
if errorlevel 1 (
    echo ERROR: npm ci failed. Check frontend/package.json dependencies.
    exit /b 1
)

call npm run build
if errorlevel 1 (
    echo ERROR: Frontend build failed. Check TypeScript errors above.
    exit /b 1
)

cd ..
echo     OK - Frontend built to frontend/dist/
echo.

:: ── 3. Build Docker image ────────────────────────────────────
echo [3/5] Building Docker image (%IMAGE%)...

docker build -t %IMAGE% -t eaip:latest .
if errorlevel 1 (
    echo ERROR: Docker build failed. Check Dockerfile and logs above.
    exit /b 1
)

echo     OK - Image built: %IMAGE%
echo.

:: ── 4. Export image as tar ───────────────────────────────────
echo [4/5] Exporting Docker image to tar...

if not exist %OUTDIR% mkdir %OUTDIR%
docker save %IMAGE% -o %OUTDIR%\eaip-%VERSION%.tar
if errorlevel 1 (
    echo ERROR: docker save failed.
    exit /b 1
)

echo     OK - Saved to %OUTDIR%\eaip-%VERSION%.tar
echo.

:: ── 5. Create deployment package ─────────────────────────────
echo [5/5] Creating deployment package (%PACKAGE%.zip)...

if not exist %OUTDIR%\%PACKAGE% mkdir %OUTDIR%\%PACKAGE%

:: Copy deployment artifacts
copy docker-compose.yml         %OUTDIR%\%PACKAGE%\docker-compose.yml
copy .env.eaip.example          %OUTDIR%\%PACKAGE%\.env.example
copy %OUTDIR%\eaip-%VERSION%.tar %OUTDIR%\%PACKAGE%\eaip-%VERSION%.tar
xcopy /E /I /Q agent\src\eaip\db\migrations  %OUTDIR%\%PACKAGE%\migrations
copy EAIP_Deployment_Guide.md   %OUTDIR%\%PACKAGE%\EAIP_Deployment_Guide.md

:: Generate deploy.sh inside the package
(
echo #!/usr/bin/env bash
echo # EAIP Deployment Script
echo # Run this on the target server after copying the package
echo set -e
echo.
echo VERSION=%VERSION%
echo IMAGE=eaip:$VERSION
echo.
echo echo "==> Loading Docker image..."
echo docker load -i eaip-$VERSION.tar
echo.
echo echo "==> Copying .env.example to .env ..."
echo if [ ! -f .env ]; then cp .env.example .env && echo "Edit .env before proceeding."; fi
echo.
echo echo "==> Running SQL migrations..."
echo docker run --rm --env-file .env -v ^$(pwd^)/data:/app/data $IMAGE \
echo   sh -c "sqlite3 /app/data/eaip.db ^< /app/agent/src/eaip/db/migrations/phase14_rewriter_tracking.sql ^&^& \
echo          sqlite3 /app/data/eaip.db ^< /app/agent/src/eaip/db/migrations/feedback_fix_query_log_id.sql"
echo.
echo echo "==> Starting services..."
echo docker-compose up -d
echo.
echo echo "==> Seeding database..."
echo docker-compose exec eaip python -m agent.src.eaip.scripts.seed_db
echo.
echo echo "==> Done. App running at http://localhost:8000"
) > %OUTDIR%\%PACKAGE%\deploy.sh

:: Zip it
powershell -NoProfile -Command "Compress-Archive -Force -Path '%OUTDIR%\%PACKAGE%\*' -DestinationPath '%OUTDIR%\%PACKAGE%.zip'"
if errorlevel 1 (
    echo WARNING: Could not create zip. Package folder is at %OUTDIR%\%PACKAGE%\
) else (
    echo     OK - Deployment package: %OUTDIR%\%PACKAGE%.zip
)

echo.
echo ============================================================
echo   BUILD COMPLETE
echo.
echo   Docker image  : %OUTDIR%\eaip-%VERSION%.tar
echo   Deploy package: %OUTDIR%\%PACKAGE%.zip
echo.
echo   To test locally:
echo     docker load -i %OUTDIR%\eaip-%VERSION%.tar
echo     docker-compose up -d
echo ============================================================
echo.
endlocal
