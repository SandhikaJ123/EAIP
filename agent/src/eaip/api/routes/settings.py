"""
Settings API Routes

GET    /api/v1/settings           - Get all app settings
GET    /api/v1/settings/{key}     - Get specific setting
PUT    /api/v1/settings/{key}     - Update setting (admin only)
GET    /api/v1/settings/user      - Get current user's settings
PUT    /api/v1/settings/user      - Update current user's settings
"""

from typing import Annotated, Optional, List
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from ...db.database import get_db
from ...db.models import AppSettings, User, UserMemory
from .auth import get_current_user, UserContext

router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class SettingValue(BaseModel):
    """Single setting value."""
    key: str
    value: str
    description: Optional[str] = None


class AppSettingsResponse(BaseModel):
    """All app settings response."""
    theme: str = "dark"
    product_name: str = "EAIP"
    logo_url: str = ""
    primary_color: str = "#3b82f6"
    accent_color: str = "#10b981"


class SelectedDocument(BaseModel):
    """Selected document for context filtering."""
    doc_id: str
    title: str
    department: str
    file_type: Optional[str] = None


class FilterSelection(BaseModel):
    """Filter selection state for context picker."""
    documents: list[SelectedDocument] = []
    department: Optional[str] = None
    locked: bool = False
    selected_sheet: Optional[str] = None


class UserSettingsUpdate(BaseModel):
    """User settings update request."""
    theme: Optional[str] = None
    filter_selection: Optional[FilterSelection] = None


class UserSettingsResponse(BaseModel):
    """User settings response."""
    theme: str = "dark"
    filter_selection: Optional[FilterSelection] = None
    product_name: str = "EAIP"
    logo_url: str = ""
    primary_color: str = "#3b82f6"
    accent_color: str = "#10b981"


class AppSettingsUpdate(BaseModel):
    """App settings update request (admin only)."""
    theme: Optional[str] = None  # Default theme for new users
    product_name: Optional[str] = None
    logo_url: Optional[str] = None
    primary_color: Optional[str] = None
    accent_color: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════════
# DEFAULT SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════

DEFAULT_SETTINGS = {
    "theme": "dark",
    "product_name": "EAIP",
    "logo_url": "",
    "primary_color": "#3b82f6",
    "accent_color": "#10b981",
}


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=AppSettingsResponse)
async def get_all_settings(
    db: Annotated[Session, Depends(get_db)],
):
    """Get all app settings (public - no auth required for app init)."""
    settings = db.query(AppSettings).all()
    
    result = AppSettingsResponse()
    for s in settings:
        if hasattr(result, s.key):
            setattr(result, s.key, s.value)
    
    return result


@router.get("/user", response_model=UserSettingsResponse)
async def get_user_settings(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Get current user's personal settings including filter selections."""
    db_user = db.query(User).filter(User.id == user.user_id).first()
    
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Merge user settings with app settings
    app_settings = await get_all_settings(db)
    user_settings = db_user.settings or {}
    
    # Parse filter_selection from user settings if present
    filter_selection = None
    if "filter_selection" in user_settings:
        try:
            filter_selection = FilterSelection(**user_settings["filter_selection"])
        except Exception:
            filter_selection = None
    
    return UserSettingsResponse(
        theme=user_settings.get("theme", app_settings.theme),
        filter_selection=filter_selection,
        product_name=app_settings.product_name,
        logo_url=app_settings.logo_url,
        primary_color=app_settings.primary_color,
        accent_color=app_settings.accent_color,
    )


@router.put("/user")
async def update_user_settings(
    request: UserSettingsUpdate,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Update current user's personal settings (theme, filter selections, etc.)."""
    db_user = db.query(User).filter(User.id == user.user_id).first()
    
    if not db_user:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Initialize or update settings
    current_settings = dict(db_user.settings) if db_user.settings else {}
    
    if request.theme:
        current_settings["theme"] = request.theme
    
    # Handle filter_selection update
    if request.filter_selection is not None:
        current_settings["filter_selection"] = request.filter_selection.model_dump()
    
    db_user.settings = current_settings
    flag_modified(db_user, "settings")  # SQLAlchemy needs this for JSON columns
    db.commit()
    
    # Return updated filter_selection
    filter_selection = None
    if "filter_selection" in current_settings:
        try:
            filter_selection = FilterSelection(**current_settings["filter_selection"])
        except Exception:
            filter_selection = None
    
    return {"status": "ok", "settings": {"theme": current_settings.get("theme"), "filter_selection": filter_selection}}


@router.put("")
async def update_app_settings(
    request: AppSettingsUpdate,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Update global app settings (admin only)."""
    if not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    
    updates = request.dict(exclude_none=True)
    
    for key, value in updates.items():
        setting = db.query(AppSettings).filter(AppSettings.key == key).first()
        
        if setting:
            setting.value = str(value)
            setting.updated_by = user.user_id
        else:
            setting = AppSettings(
                key=key,
                value=str(value),
                updated_by=user.user_id,
            )
            db.add(setting)
    
    db.commit()
    
    return await get_all_settings(db)


@router.post("/init")
async def initialize_settings(
    db: Annotated[Session, Depends(get_db)],
):
    """Initialize default settings if not exist (internal use)."""
    for key, value in DEFAULT_SETTINGS.items():
        existing = db.query(AppSettings).filter(AppSettings.key == key).first()
        if not existing:
            setting = AppSettings(key=key, value=str(value), description=f"Default {key}")
            db.add(setting)
    
    db.commit()
    return {"status": "initialized"}


# ═══════════════════════════════════════════════════════════════════════════════
# USER MEMORY ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


class MemoryItem(BaseModel):
    """User memory item."""
    id: str
    topic: str
    fact: str
    confidence: float
    mention_count: int
    last_seen: datetime
    created_at: datetime


class MemoryListResponse(BaseModel):
    """User memories list response."""
    memories: List[MemoryItem]
    total: int


@router.get("/memories", response_model=MemoryListResponse)
async def get_user_memories(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    topic: Optional[str] = None,
    limit: int = 50,
):
    """
    Get current user's learned memories.
    
    These are facts and preferences extracted from past conversations.
    """
    query = db.query(UserMemory).filter(
        UserMemory.user_id == user.user_id,
    )
    
    if topic:
        query = query.filter(UserMemory.topic == topic)
    
    total = query.count()
    
    memories = query.order_by(
        UserMemory.last_seen.desc(),
        UserMemory.confidence.desc(),
    ).limit(limit).all()
    
    return MemoryListResponse(
        memories=[
            MemoryItem(
                id=m.id,
                topic=m.topic,
                fact=m.fact,
                confidence=float(m.confidence),
                mention_count=m.mention_count,
                last_seen=m.last_seen,
                created_at=m.created_at,
            )
            for m in memories
        ],
        total=total,
    )


@router.delete("/memories/{memory_id}")
async def delete_user_memory(
    memory_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Delete a specific memory."""
    memory = db.query(UserMemory).filter(
        UserMemory.id == memory_id,
        UserMemory.user_id == user.user_id,
    ).first()
    
    if not memory:
        raise HTTPException(status_code=404, detail="Memory not found")
    
    db.delete(memory)
    db.commit()
    
    return {"message": "Memory deleted"}


@router.delete("/memories")
async def clear_user_memories(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Clear all of user's memories."""
    deleted = db.query(UserMemory).filter(
        UserMemory.user_id == user.user_id,
    ).delete()
    
    db.commit()
    
    return {"message": f"Deleted {deleted} memories"}
