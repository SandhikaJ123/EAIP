"""
EAIP FastAPI Application

Main entry point for the API server.
"""

import logging
import logging.handlers
import time
import uuid
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, Tuple

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..config import settings

# ═══════════════════════════════════════════════════════════════════════════════
# LOGGING CONFIGURATION - Console + Rotating File
# ═══════════════════════════════════════════════════════════════════════════════

# Create logs directory
LOG_DIR = Path(__file__).parent.parent.parent.parent.parent / "data" / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "eaip.log"
ERROR_LOG_FILE = LOG_DIR / "eaip_errors.log"

# Configure standard logging with file handler
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

# Add daily rotating file handler (rotates at midnight, keeps 30 days)
file_handler = logging.handlers.TimedRotatingFileHandler(
    LOG_FILE,
    when="midnight",      # Rotate at midnight
    interval=1,           # Every 1 day
    backupCount=30,       # Keep 30 days of logs
    encoding="utf-8",
)
file_handler.suffix = "%Y-%m-%d"  # Log files: eaip.log.2026-06-29
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
))

# Add ERROR-ONLY file handler (separate file for easy error tracking)
error_handler = logging.handlers.TimedRotatingFileHandler(
    ERROR_LOG_FILE,
    when="midnight",
    interval=1,
    backupCount=30,
    encoding="utf-8",
)
error_handler.suffix = "%Y-%m-%d"  # Log files: eaip_errors.log.2026-06-29
error_handler.setLevel(logging.WARNING)  # WARNING and above (WARNING, ERROR, CRITICAL)
error_handler.setFormatter(logging.Formatter(
    "%(asctime)s [%(levelname)s] %(name)s: %(message)s\n%(pathname)s:%(lineno)d",
    datefmt="%Y-%m-%d %H:%M:%S",
))

# Add file handlers to root logger
logging.getLogger().addHandler(file_handler)
logging.getLogger().addHandler(error_handler)

# Configure structlog to use stdlib logging (which outputs to both console and file)
structlog.configure(
    processors=[
        structlog.stdlib.filter_by_level,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.stdlib.PositionalArgumentsFormatter(),
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.UnicodeDecoder(),
        structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
    ],
    wrapper_class=structlog.stdlib.BoundLogger,
    context_class=dict,
    logger_factory=structlog.stdlib.LoggerFactory(),
    cache_logger_on_first_use=True,
)

# Add structlog formatter to handlers for structured output
formatter = structlog.stdlib.ProcessorFormatter(
    processor=structlog.dev.ConsoleRenderer(),
    foreign_pre_chain=[
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
    ],
)

# Apply formatter to console output
for handler in logging.getLogger().handlers:
    if isinstance(handler, logging.StreamHandler) and not isinstance(handler, logging.handlers.TimedRotatingFileHandler):
        handler.setFormatter(formatter)

logger = structlog.get_logger()
logger.info("logging_initialized", log_file=str(LOG_FILE), error_log=str(ERROR_LOG_FILE))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    logger.info("app_starting", environment=settings.environment, api_version="v1")
    
    # Initialize database
    from ..db.database import init_db
    init_db()
    
    yield
    
    logger.info("app_shutdown")


# Create FastAPI application
app = FastAPI(
    title="EAIP",
    description="Enterprise AI Intelligence Platform API",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.is_local else ["https://eaip.internal"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Rate limiting configuration
RATE_LIMIT_REQUESTS = 60  # requests per window
RATE_LIMIT_WINDOW = 60  # seconds

# In-memory rate limit tracking (user_id -> (count, window_start))
_rate_limit_store: Dict[str, Tuple[int, float]] = defaultdict(lambda: (0, time.time()))


def _get_rate_limit_info(user_id: str) -> Tuple[int, int, int]:
    """
    Get rate limit info for a user.
    Returns: (remaining, limit, reset_seconds)
    """
    count, window_start = _rate_limit_store[user_id]
    now = time.time()
    
    # Reset window if expired
    if now - window_start >= RATE_LIMIT_WINDOW:
        _rate_limit_store[user_id] = (0, now)
        return RATE_LIMIT_REQUESTS, RATE_LIMIT_REQUESTS, RATE_LIMIT_WINDOW
    
    remaining = max(0, RATE_LIMIT_REQUESTS - count)
    reset_in = int(RATE_LIMIT_WINDOW - (now - window_start))
    
    return remaining, RATE_LIMIT_REQUESTS, reset_in


def _increment_rate_limit(user_id: str) -> bool:
    """
    Increment rate limit counter for a user.
    Returns: True if within limit, False if exceeded.
    """
    count, window_start = _rate_limit_store[user_id]
    now = time.time()
    
    # Reset window if expired
    if now - window_start >= RATE_LIMIT_WINDOW:
        _rate_limit_store[user_id] = (1, now)
        return True
    
    if count >= RATE_LIMIT_REQUESTS:
        return False
    
    _rate_limit_store[user_id] = (count + 1, window_start)
    return True


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next) -> Response:
    """Middleware for rate limiting chat/query endpoints."""
    # Only rate limit specific endpoints
    path = request.url.path
    rate_limited_paths = ["/api/v1/conversations/", "/api/v1/query/"]
    
    if any(path.startswith(p) for p in rate_limited_paths) and request.method == "POST":
        # Get user ID from auth header or use IP as fallback
        auth_header = request.headers.get("Authorization", "")
        user_id = auth_header or request.client.host if request.client else "anonymous"
        
        remaining, limit, reset_in = _get_rate_limit_info(user_id)
        
        if not _increment_rate_limit(user_id):
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Rate limit exceeded. Please slow down.",
                    "retry_after": reset_in,
                },
                headers={
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Reset": str(reset_in),
                    "Retry-After": str(reset_in),
                },
            )
        
        # Add rate limit headers to response
        response = await call_next(request)
        remaining, limit, reset_in = _get_rate_limit_info(user_id)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Reset"] = str(reset_in)
        return response
    
    return await call_next(request)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next) -> Response:
    """Middleware for request logging and tracing."""
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = request_id
    request.state.start_time = time.time()

    log = logger.bind(
        request_id=request_id,
        method=request.method,
        path=request.url.path,
    )

    try:
        response = await call_next(request)
        latency_ms = int((time.time() - request.state.start_time) * 1000)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Latency-MS"] = str(latency_ms)

        log.info("http_request", status_code=response.status_code, latency_ms=latency_ms)
        return response

    except Exception as e:
        latency_ms = int((time.time() - request.state.start_time) * 1000)
        log.error("http_error", error=str(e), latency_ms=latency_ms)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
            headers={"X-Request-ID": request_id},
        )


# Import and register routers
from .routes import auth, auth_microsoft, conversations, query, documents, admin, health, sharepoint, db_sources
from .routes import m365, demi
from .routes import settings as settings_routes

router = app.router

app.include_router(health.router, tags=["Health"])
app.include_router(auth.router, prefix="/api/v1/auth", tags=["Authentication"])
app.include_router(auth_microsoft.router, prefix="/api/v1", tags=["Auth - Microsoft SSO"])
app.include_router(conversations.router, prefix="/api/v1/conversations", tags=["Conversations"])
app.include_router(query.router, prefix="/api/v1/query", tags=["Query"])
app.include_router(documents.router, prefix="/api/v1/documents", tags=["Documents"])
app.include_router(admin.router, prefix="/api/v1/admin", tags=["Admin"])
app.include_router(sharepoint.router, prefix="/api/v1", tags=["SharePoint"])
app.include_router(settings_routes.router, prefix="/api/v1/settings", tags=["Settings"])
app.include_router(db_sources.router, prefix="/api/v1/db-sources", tags=["Database Sources"])
app.include_router(m365.router, prefix="/api/v1", tags=["Microsoft 365"])
app.include_router(demi.router, prefix="/api/v1", tags=["Demi Agent"])


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "name": "EAIP",
        "version": "1.0.0",
        "description": "Enterprise AI Intelligence Platform",
        "docs": "/api/docs",
    }
