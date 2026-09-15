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

# System deps (build-essential + WeasyPrint PDF dependencies)
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpango-1.0-0 libpangoft2-1.0-0 \
    && rm -rf /var/lib/apt/lists/*

# Python deps (install before copying code for layer caching)
COPY agent/requirements.txt agent/requirements.txt
RUN pip install --no-cache-dir -r agent/requirements.txt

# Copy EAIP source and entry point
COPY agent/ agent/
COPY run_eaip.py ./

# Copy built frontend into static directory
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
