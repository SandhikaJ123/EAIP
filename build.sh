#!/usr/bin/env bash
# ============================================================
# EAIP — Linux / macOS Build Script
# Builds Docker image and exports deployment package
# Usage: ./build.sh [version]   e.g.  ./build.sh 1.0.0
# ============================================================
set -euo pipefail

VERSION="${1:-1.0.0}"
IMAGE="eaip:${VERSION}"
OUTDIR="dist"
PACKAGE="eaip-deploy-${VERSION}"

echo ""
echo "============================================================"
echo "  EAIP Build  |  Version: ${VERSION}"
echo "============================================================"
echo ""

# ── 1. Pre-flight ─────────────────────────────────────────────
echo "[1/5] Checking prerequisites..."

if ! docker info > /dev/null 2>&1; then
  echo "ERROR: Docker is not running."
  exit 1
fi

if ! command -v node &> /dev/null; then
  echo "ERROR: Node.js not found. Install Node 20 LTS."
  exit 1
fi

if ! command -v python3 &> /dev/null; then
  echo "ERROR: Python 3 not found."
  exit 1
fi

echo "    OK - Docker, Node, Python found."
echo ""

# ── 2. Build frontend ─────────────────────────────────────────
echo "[2/5] Building frontend (npm run build)..."

cd frontend
npm ci --silent
npm run build
cd ..

echo "    OK - Frontend built to frontend/dist/"
echo ""

# ── 3. Build Docker image ─────────────────────────────────────
echo "[3/5] Building Docker image (${IMAGE})..."

docker build -t "${IMAGE}" -t eaip:latest .
echo "    OK - Image built: ${IMAGE}"
echo ""

# ── 4. Export image ───────────────────────────────────────────
echo "[4/5] Exporting Docker image to tar..."

mkdir -p "${OUTDIR}"
docker save "${IMAGE}" -o "${OUTDIR}/eaip-${VERSION}.tar"
echo "    OK - Saved to ${OUTDIR}/eaip-${VERSION}.tar"
echo ""

# ── 5. Create deployment package ─────────────────────────────
echo "[5/5] Creating deployment package (${PACKAGE}.zip)..."

PKG_DIR="${OUTDIR}/${PACKAGE}"
mkdir -p "${PKG_DIR}"
mkdir -p "${PKG_DIR}/migrations"

cp docker-compose.yml                               "${PKG_DIR}/docker-compose.yml"
cp .env.eaip.example                                "${PKG_DIR}/.env.example"
cp "${OUTDIR}/eaip-${VERSION}.tar"                  "${PKG_DIR}/eaip-${VERSION}.tar"
cp agent/src/eaip/db/migrations/*.sql               "${PKG_DIR}/migrations/"
cp EAIP_Deployment_Guide.md                         "${PKG_DIR}/EAIP_Deployment_Guide.md"

# Generate deploy.sh inside the package
cat > "${PKG_DIR}/deploy.sh" << DEPLOY_EOF
#!/usr/bin/env bash
# EAIP Deployment Script — run on the target server
set -e

VERSION="${VERSION}"
IMAGE="eaip:\${VERSION}"

echo "==> Loading Docker image..."
docker load -i "eaip-\${VERSION}.tar"

echo "==> Setting up .env..."
if [ ! -f .env ]; then
  cp .env.example .env
  echo ""
  echo "  ** IMPORTANT: Edit .env and set your API keys before continuing **"
  echo "     Minimum required: ANTHROPIC_API_KEY, JWT_SECRET_KEY"
  echo "     Then re-run this script."
  exit 0
fi

echo "==> Starting infrastructure (Qdrant + Redis + EAIP)..."
docker-compose up -d

echo "==> Waiting for EAIP to be ready..."
for i in \$(seq 1 30); do
  if curl -sf http://localhost:8000/api/health > /dev/null 2>&1; then
    echo "    EAIP is up!"
    break
  fi
  sleep 2
  echo "    Waiting... (\${i}/30)"
done

echo "==> Seeding database..."
docker-compose exec -T eaip python -m agent.src.eaip.scripts.seed_db

echo "==> Running SQL migrations..."
docker-compose exec -T eaip sh -c "
  python -c \"
import sqlite3, os
db_path = './data/eaip.db'
conn = sqlite3.connect(db_path)
for f in ['migrations/phase14_rewriter_tracking.sql', 'migrations/feedback_fix_query_log_id.sql']:
    if os.path.exists(f):
        with open(f) as sql: conn.executescript(sql.read())
        print(f'Applied: {f}')
conn.commit(); conn.close()
\"
"

echo ""
echo "============================================================"
echo "  EAIP is running!"
echo "  URL: http://\$(hostname -I | awk '{print \$1}'):8000"
echo "  Admin login: admin@eaip.com / eaip2024"
echo "  ** Change the admin password immediately after first login **"
echo "============================================================"
DEPLOY_EOF

chmod +x "${PKG_DIR}/deploy.sh"

# Zip the package
if command -v zip &> /dev/null; then
  cd "${OUTDIR}"
  zip -r "${PACKAGE}.zip" "${PACKAGE}/"
  cd - > /dev/null
  echo "    OK - Deployment package: ${OUTDIR}/${PACKAGE}.zip"
else
  tar -czf "${OUTDIR}/${PACKAGE}.tar.gz" -C "${OUTDIR}" "${PACKAGE}/"
  echo "    OK - Deployment package: ${OUTDIR}/${PACKAGE}.tar.gz"
fi

echo ""
echo "============================================================"
echo "  BUILD COMPLETE"
echo ""
echo "  Docker image  : ${OUTDIR}/eaip-${VERSION}.tar"
echo "  Deploy package: ${OUTDIR}/${PACKAGE}.zip"
echo ""
echo "  To test locally:"
echo "    docker load -i ${OUTDIR}/eaip-${VERSION}.tar"
echo "    docker-compose up -d"
echo "============================================================"
echo ""
