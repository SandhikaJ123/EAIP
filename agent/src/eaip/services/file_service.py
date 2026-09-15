"""
File Service

Secure file generation and storage.
From AGENT.md §18 Tier 0 task 4.

Storage: ./data/generated/{user_id}/{uuid}.{ext}
TTL: 1 hour (configurable)
Download validates user_id matches file owner.
"""

import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from uuid import uuid4

import structlog
from fastapi import HTTPException, status

from ..config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# FILE EXTENSIONS
# ═══════════════════════════════════════════════════════════════════════════════

ALLOWED_EXTENSIONS = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "csv": "text/csv",
    "json": "application/json",
    "md": "text/markdown",
}


# ═══════════════════════════════════════════════════════════════════════════════
# PATH UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════


def get_user_storage_path(user_id: str) -> Path:
    """Get storage directory for a user."""
    base_path = Path(settings.generated_dir)
    user_path = base_path / user_id
    user_path.mkdir(parents=True, exist_ok=True)
    return user_path


def generate_filename(extension: str) -> str:
    """Generate unique filename with timestamp."""
    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    unique_id = str(uuid4())[:8]
    return f"{unique_id}_{timestamp}.{extension}"


def parse_file_url(file_url: str) -> tuple[str, str]:
    """
    Parse file URL to extract user_id and filename.
    
    URL format: /api/v1/files/{user_id}/{filename}
    """
    parts = file_url.strip("/").split("/")
    if len(parts) < 2:
        raise ValueError("Invalid file URL format")
    
    # Extract user_id and filename from path
    # Expected: api/v1/files/{user_id}/{filename}
    try:
        user_id_idx = parts.index("files") + 1
        user_id = parts[user_id_idx]
        filename = parts[user_id_idx + 1]
        return user_id, filename
    except (ValueError, IndexError):
        raise ValueError("Invalid file URL format")


# ═══════════════════════════════════════════════════════════════════════════════
# FILE OPERATIONS
# ═══════════════════════════════════════════════════════════════════════════════


async def save_generated_file(
    user_id: str,
    content: bytes,
    extension: str,
    original_filename: Optional[str] = None,
) -> str:
    """
    Save a generated file to user's storage.
    
    Args:
        user_id: Owner of the file
        content: File content as bytes
        extension: File extension (xlsx, pdf, docx, csv)
        original_filename: Optional original name for logging
    
    Returns:
        File URL for download
    """
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(f"Extension {extension} not allowed. Allowed: {list(ALLOWED_EXTENSIONS.keys())}")
    
    user_path = get_user_storage_path(user_id)
    filename = generate_filename(extension)
    file_path = user_path / filename
    
    # Write file
    with open(file_path, "wb") as f:
        f.write(content)
    
    # Generate URL
    file_url = f"/api/v1/files/{user_id}/{filename}"
    
    logger.info(
        "file_saved",
        user_id=user_id,
        filename=filename,
        size_bytes=len(content),
        extension=extension,
        file_url=file_url,
    )
    
    return file_url


async def get_file(
    file_url: str,
    requesting_user_id: str,
) -> tuple[bytes, str, str]:
    """
    Get file content with ownership validation.
    
    Args:
        file_url: URL of the file to retrieve
        requesting_user_id: ID of user requesting the file
    
    Returns:
        (content_bytes, content_type, filename)
    
    Raises:
        HTTPException 403: Cross-user file access blocked
        HTTPException 410: File expired (TTL exceeded)
        HTTPException 404: File not found
    """
    try:
        file_owner_id, filename = parse_file_url(file_url)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    
    # CRITICAL: Validate ownership
    if file_owner_id != requesting_user_id:
        logger.warning(
            "cross_user_file_access_blocked",
            requesting_user_id=requesting_user_id,
            file_owner_id=file_owner_id,
            filename=filename,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this file",
        )
    
    # Get file path
    file_path = get_user_storage_path(file_owner_id) / filename
    
    if not file_path.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )
    
    # Check TTL
    file_stat = file_path.stat()
    file_age = datetime.utcnow() - datetime.fromtimestamp(file_stat.st_mtime)
    
    if file_age > timedelta(hours=settings.file_ttl_hours):
        logger.info(
            "file_expired",
            filename=filename,
            age_hours=file_age.total_seconds() / 3600,
        )
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail={
                "message": "File has expired",
                "can_regenerate": True,
                "regenerate_url": f"/api/v1/files/{file_owner_id}/{filename}/regenerate",
            },
        )
    
    # Read file
    with open(file_path, "rb") as f:
        content = f.read()
    
    # Determine content type
    extension = filename.rsplit(".", 1)[-1].lower()
    content_type = ALLOWED_EXTENSIONS.get(extension, "application/octet-stream")
    
    return content, content_type, filename


async def delete_file(
    file_url: str,
    requesting_user_id: str,
) -> bool:
    """
    Delete a file (owner only).
    """
    try:
        file_owner_id, filename = parse_file_url(file_url)
    except ValueError:
        return False
    
    # Validate ownership
    if file_owner_id != requesting_user_id:
        return False
    
    file_path = get_user_storage_path(file_owner_id) / filename
    
    if file_path.exists():
        file_path.unlink()
        logger.info("file_deleted", filename=filename, user_id=requesting_user_id)
        return True
    
    return False


# ═══════════════════════════════════════════════════════════════════════════════
# REGENERATION
# ═══════════════════════════════════════════════════════════════════════════════


async def get_regeneration_context(
    file_url: str,
    user_id: str,
    db,  # Session
) -> Optional[dict]:
    """
    Get context needed to regenerate an expired file.
    
    Looks up the conversation turn that created this file
    and returns the original query + parameters.
    """
    from ..db.models import ConversationTurn
    
    try:
        _, filename = parse_file_url(file_url)
    except ValueError:
        return None
    
    # Find the turn that created this file
    turn = db.query(ConversationTurn).filter(
        ConversationTurn.file_path.contains(filename)
    ).first()
    
    if not turn:
        return None
    
    # Get the user's query (previous turn)
    user_turn = db.query(ConversationTurn).filter(
        ConversationTurn.conversation_id == turn.conversation_id,
        ConversationTurn.role == "user",
        ConversationTurn.created_at < turn.created_at,
    ).order_by(ConversationTurn.created_at.desc()).first()
    
    if not user_turn:
        return None
    
    return {
        "original_query": user_turn.content,
        "conversation_id": turn.conversation_id,
        "original_turn_id": turn.id,
        "intent": turn.intent,
        "output_format": turn.output_format,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# CLEANUP
# ═══════════════════════════════════════════════════════════════════════════════


async def cleanup_expired_files(
    ttl_hours: Optional[int] = None,
) -> int:
    """
    Delete files older than TTL.
    
    Run via daily Celery task.
    """
    ttl = ttl_hours or settings.file_ttl_hours
    cutoff = datetime.utcnow() - timedelta(hours=ttl)
    
    base_path = Path(settings.generated_dir)
    deleted_count = 0
    
    if not base_path.exists():
        return 0
    
    for user_dir in base_path.iterdir():
        if not user_dir.is_dir():
            continue
        
        for file_path in user_dir.iterdir():
            if not file_path.is_file():
                continue
            
            file_stat = file_path.stat()
            file_time = datetime.fromtimestamp(file_stat.st_mtime)
            
            if file_time < cutoff:
                file_path.unlink()
                deleted_count += 1
    
    if deleted_count > 0:
        logger.info(
            "expired_files_cleaned",
            count=deleted_count,
            ttl_hours=ttl,
        )
    
    return deleted_count


async def get_user_storage_stats(user_id: str) -> dict:
    """Get storage statistics for a user."""
    user_path = get_user_storage_path(user_id)
    
    if not user_path.exists():
        return {"file_count": 0, "total_bytes": 0}
    
    file_count = 0
    total_bytes = 0
    
    for file_path in user_path.iterdir():
        if file_path.is_file():
            file_count += 1
            total_bytes += file_path.stat().st_size
    
    return {
        "file_count": file_count,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
    }

