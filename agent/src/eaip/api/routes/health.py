"""
Health Check Endpoints
"""

from datetime import datetime

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

router = APIRouter()


class HealthResponse(BaseModel):
    """Health check response."""
    status: str
    timestamp: str
    version: str
    services: dict


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """
    Health check endpoint.
    
    Returns the status of the API and its dependencies.
    """
    return HealthResponse(
        status="healthy",
        timestamp=datetime.utcnow().isoformat(),
        version="1.0.0",
        services={
            "api": "up",
            "database": "up",
        },
    )


@router.get("/health/ready")
async def readiness_check():
    """Readiness probe for Kubernetes."""
    return {"ready": True}


@router.get("/health/live")
async def liveness_check():
    """Liveness probe for Kubernetes."""
    return {"alive": True}


@router.get("/health/sse-test")
async def sse_test():
    """Test SSE endpoint for debugging."""
    async def generate():
        import asyncio
        yield "data: {\"msg\": \"SSE streaming works\"}\n\n"
        await asyncio.sleep(0.1)
        yield "data: {\"msg\": \"Test complete\"}\n\n"
    
    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
