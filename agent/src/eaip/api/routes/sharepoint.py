"""
SharePoint API Routes for EAIP

Endpoints for:
- Configuring SharePoint connections
- OAuth authentication flow
- Browsing SharePoint folders
- Managing sync folders
- Triggering sync operations
"""

from datetime import datetime, timedelta
from typing import Optional

import structlog
from fastapi import APIRouter, Depends, HTTPException, Query, BackgroundTasks
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import settings
from ...db.database import get_db
from ...db.models import (
    SharePointConfig,
    SharePointFolder,
    SharePointDocument,
    generate_uuid,
)
from ...services import sharepoint_service
from .auth import get_current_user, UserContext
from .admin import require_super_admin

logger = structlog.get_logger()
router = APIRouter(prefix="/sharepoint", tags=["SharePoint"])


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class SharePointConfigCreate(BaseModel):
    """Schema for creating a SharePoint configuration."""
    name: str = Field(..., max_length=255, description="Friendly name")
    tenant_id: str = Field(..., max_length=100, description="Azure AD Tenant ID")
    client_id: str = Field(..., max_length=100, description="Azure App Client ID")
    client_secret: str = Field(..., max_length=255, description="Azure App Client Secret")
    site_url: str = Field(..., max_length=500, description="SharePoint site URL")


class SharePointConfigResponse(BaseModel):
    """Schema for SharePoint configuration response."""
    id: str
    name: str
    tenant_id: str
    client_id: str
    site_url: str
    is_connected: bool
    last_sync_at: Optional[datetime]
    sync_status: str
    sync_error: Optional[str]
    created_at: datetime
    folder_count: int = 0

    class Config:
        from_attributes = True


class SharePointFolderCreate(BaseModel):
    """Schema for adding a folder to sync."""
    folder_path: str = Field(..., description="Folder path (e.g., /Documents/Policies)")
    folder_name: str = Field(..., max_length=255)
    drive_id: str = Field(..., max_length=100)
    folder_id: str = Field(..., max_length=100)
    sync_subfolders: bool = True
    department: Optional[str] = Field(default=None, max_length=50, description="Department (defaults to folder name)")
    access_level: str = Field(default="L2", pattern="^L[1-4]$")


class SharePointFolderResponse(BaseModel):
    """Schema for folder response."""
    id: str
    folder_path: str
    folder_name: str
    drive_id: str
    is_enabled: bool
    sync_subfolders: bool
    department: str
    access_level: str
    last_sync_at: Optional[datetime]
    file_count: int

    class Config:
        from_attributes = True


class FolderContentItem(BaseModel):
    """Schema for folder/file item."""
    id: str
    name: str
    path: str
    is_folder: bool
    size: int = 0
    modified_at: Optional[str]
    child_count: int = 0
    mime_type: Optional[str]


class SyncResult(BaseModel):
    """Schema for sync operation result."""
    folders_synced: int = 0
    total_files: int = 0
    new_files: int = 0
    updated_files: int = 0
    skipped_files: int = 0
    failed_files: int = 0
    errors: list[str] = []


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/configs", response_model=list[SharePointConfigResponse])
async def list_sharepoint_configs(
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """List all SharePoint configurations. Requires super admin."""
    configs = db.execute(
        select(SharePointConfig).order_by(SharePointConfig.created_at.desc())
    ).scalars().all()
    
    result = []
    for config in configs:
        folder_count = db.execute(
            select(SharePointFolder).where(SharePointFolder.config_id == config.id)
        ).scalars().all()
        
        resp = SharePointConfigResponse(
            id=config.id,
            name=config.name,
            tenant_id=config.tenant_id,
            client_id=config.client_id,
            site_url=config.site_url,
            is_connected=config.is_connected,
            last_sync_at=config.last_sync_at,
            sync_status=config.sync_status,
            sync_error=config.sync_error,
            created_at=config.created_at,
            folder_count=len(folder_count),
        )
        result.append(resp)
    
    return result


@router.post("/configs", response_model=SharePointConfigResponse)
async def create_sharepoint_config(
    data: SharePointConfigCreate,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Create a new SharePoint configuration. Requires super admin."""
    config = SharePointConfig(
        id=generate_uuid(),
        name=data.name,
        tenant_id=data.tenant_id,
        client_id=data.client_id,
        client_secret=data.client_secret,
        site_url=data.site_url,
        created_by=user.user_id,
    )
    db.add(config)
    db.commit()
    db.refresh(config)
    
    logger.info("sharepoint_config_created", config_id=config.id, name=config.name)
    
    return SharePointConfigResponse(
        id=config.id,
        name=config.name,
        tenant_id=config.tenant_id,
        client_id=config.client_id,
        site_url=config.site_url,
        is_connected=config.is_connected,
        last_sync_at=config.last_sync_at,
        sync_status=config.sync_status,
        sync_error=config.sync_error,
        created_at=config.created_at,
        folder_count=0,
    )


@router.delete("/configs/{config_id}")
async def delete_sharepoint_config(
    config_id: str,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Delete a SharePoint configuration and all related data. Requires super admin."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    db.delete(config)
    db.commit()
    
    logger.info("sharepoint_config_deleted", config_id=config_id)
    return {"message": "Configuration deleted"}


# ═══════════════════════════════════════════════════════════════════════════════
# OAUTH AUTHENTICATION
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/configs/{config_id}/auth-url")
async def get_sharepoint_auth_url(
    config_id: str,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Get Microsoft OAuth authorization URL for SharePoint connection."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    # Build redirect URI (adjust for your deployment)
    redirect_uri = f"{_eaip_public_api_url()}/api/v1/sharepoint/callback"
    
    auth_url = sharepoint_service.get_auth_url(
        config_id=config.id,
        client_id=config.client_id,
        tenant_id=config.tenant_id,
        redirect_uri=redirect_uri,
    )
    
    return {"auth_url": auth_url}


@router.get("/callback")
async def sharepoint_oauth_callback(
    code: str = Query(..., description="Authorization code"),
    state: str = Query(..., description="Config ID passed through OAuth"),
    error: Optional[str] = Query(None),
    error_description: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """
    OAuth callback endpoint. Microsoft redirects here after user login.
    This endpoint exchanges the code for tokens and saves them.
    """
    if error:
        logger.error("sharepoint_oauth_error", error=error, description=error_description)
        # Redirect to frontend with error
        return RedirectResponse(
            url=f"{_eaip_frontend_url()}/documents?sharepoint_error={error}"
        )
    
    # Get config by ID (passed in state)
    config = db.get(SharePointConfig, state)
    if not config:
        return RedirectResponse(
            url=f"{_eaip_frontend_url()}/documents?sharepoint_error=config_not_found"
        )
    
    try:
        # Exchange code for tokens
        redirect_uri = f"{_eaip_public_api_url()}/api/v1/sharepoint/callback"
        tokens = await sharepoint_service.exchange_code_for_token(
            config_id=config.id,
            auth_code=code,
            client_id=config.client_id,
            client_secret=config.client_secret,
            tenant_id=config.tenant_id,
            redirect_uri=redirect_uri,
        )
        
        # Save tokens
        config.access_token = tokens["access_token"]
        config.refresh_token = tokens.get("refresh_token")
        config.token_expires_at = datetime.utcnow() + timedelta(seconds=tokens["expires_in"])
        config.is_connected = True
        db.commit()
        
        logger.info("sharepoint_connected", config_id=config.id)
        
        # Redirect to frontend with success
        return RedirectResponse(
            url=f"{_eaip_frontend_url()}/documents?sharepoint_connected={config.id}"
        )
        
    except Exception as e:
        logger.error("sharepoint_token_exchange_failed", error=str(e))
        return RedirectResponse(
            url=f"{_eaip_frontend_url()}/documents?sharepoint_error=token_exchange_failed"
        )


@router.post("/configs/{config_id}/disconnect")
async def disconnect_sharepoint(
    config_id: str,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Disconnect SharePoint (revoke tokens)."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    config.access_token = None
    config.refresh_token = None
    config.token_expires_at = None
    config.is_connected = False
    db.commit()
    
    logger.info("sharepoint_disconnected", config_id=config_id)
    return {"message": "Disconnected from SharePoint"}


# ═══════════════════════════════════════════════════════════════════════════════
# FOLDER BROWSING
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/configs/{config_id}/drives")
async def list_sharepoint_drives(
    config_id: str,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """List available drives (document libraries) for a SharePoint site."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    if not config.is_connected:
        raise HTTPException(status_code=400, detail="SharePoint not connected")
    
    try:
        # Get valid token
        access_token = await sharepoint_service._get_valid_token(config, db)
        
        # Check if it's OneDrive for Business (personal site)
        if "-my.sharepoint.com" in config.site_url:
            # Get user's OneDrive
            drive = await sharepoint_service.get_my_drive(access_token)
            return [{"id": drive["id"], "name": drive["name"], "web_url": drive.get("webUrl", "")}]
        else:
            # Get site drives
            site_info = await sharepoint_service.get_site_info(access_token, config.site_url)
            drives = await sharepoint_service.get_drives(access_token, site_info["id"])
            return [{"id": d["id"], "name": d["name"], "web_url": d.get("webUrl", "")} for d in drives]
            
    except Exception as e:
        logger.error("sharepoint_list_drives_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/configs/{config_id}/browse", response_model=list[FolderContentItem])
async def browse_sharepoint_folder(
    config_id: str,
    drive_id: str = Query(..., description="Drive ID"),
    path: str = Query("/", description="Folder path"),
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Browse contents of a SharePoint folder."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    if not config.is_connected:
        raise HTTPException(status_code=400, detail="SharePoint not connected")
    
    try:
        access_token = await sharepoint_service._get_valid_token(config, db)
        
        items = await sharepoint_service.list_folder_contents(
            access_token,
            drive_id,
            path,
            include_files=True,
            include_folders=True,
        )
        
        return [FolderContentItem(**item) for item in items]
        
    except Exception as e:
        logger.error("sharepoint_browse_failed", error=str(e))
        raise HTTPException(status_code=500, detail=str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# FOLDER MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/configs/{config_id}/folders", response_model=list[SharePointFolderResponse])
async def list_sync_folders(
    config_id: str,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """List folders configured for syncing."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    folders = db.execute(
        select(SharePointFolder).where(SharePointFolder.config_id == config_id)
    ).scalars().all()
    
    return [SharePointFolderResponse.model_validate(f) for f in folders]


@router.post("/configs/{config_id}/folders", response_model=SharePointFolderResponse)
async def add_sync_folder(
    config_id: str,
    data: SharePointFolderCreate,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Add a folder to sync from SharePoint."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    # Check if folder already added
    existing = db.execute(
        select(SharePointFolder).where(
            SharePointFolder.config_id == config_id,
            SharePointFolder.folder_path == data.folder_path,
            SharePointFolder.drive_id == data.drive_id,
        )
    ).scalar_one_or_none()
    
    if existing:
        raise HTTPException(status_code=400, detail="Folder already configured for sync")
    
    # Use folder_name as department if not explicitly specified
    department = data.department if data.department else data.folder_name.upper()
    
    folder = SharePointFolder(
        id=generate_uuid(),
        config_id=config_id,
        folder_path=data.folder_path,
        folder_name=data.folder_name,
        drive_id=data.drive_id,
        folder_id=data.folder_id,
        sync_subfolders=data.sync_subfolders,
        department=department,
        access_level=data.access_level,
    )
    db.add(folder)
    db.commit()
    db.refresh(folder)
    
    logger.info("sharepoint_folder_added", folder_id=folder.id, path=folder.folder_path)
    return SharePointFolderResponse.model_validate(folder)


@router.delete("/configs/{config_id}/folders/{folder_id}")
async def remove_sync_folder(
    config_id: str,
    folder_id: str,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Remove a folder from sync configuration."""
    folder = db.get(SharePointFolder, folder_id)
    if not folder or folder.config_id != config_id:
        raise HTTPException(status_code=404, detail="Folder not found")
    
    db.delete(folder)
    db.commit()
    
    logger.info("sharepoint_folder_removed", folder_id=folder_id)
    return {"message": "Folder removed from sync"}


@router.patch("/configs/{config_id}/folders/{folder_id}")
async def update_sync_folder(
    config_id: str,
    folder_id: str,
    is_enabled: Optional[bool] = None,
    sync_subfolders: Optional[bool] = None,
    department: Optional[str] = None,
    access_level: Optional[str] = None,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Update folder sync settings."""
    folder = db.get(SharePointFolder, folder_id)
    if not folder or folder.config_id != config_id:
        raise HTTPException(status_code=404, detail="Folder not found")
    
    if is_enabled is not None:
        folder.is_enabled = is_enabled
    if sync_subfolders is not None:
        folder.sync_subfolders = sync_subfolders
    if department is not None:
        folder.department = department
    if access_level is not None:
        folder.access_level = access_level
    
    db.commit()
    return SharePointFolderResponse.model_validate(folder)


# ═══════════════════════════════════════════════════════════════════════════════
# SYNC OPERATIONS
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/configs/{config_id}/sync", response_model=SyncResult)
async def trigger_sync(
    config_id: str,
    background_tasks: BackgroundTasks,
    folder_id: Optional[str] = Query(None, description="Sync specific folder only"),
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """
    Trigger sync operation for SharePoint folders.
    Runs in background and returns immediately.
    """
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    if not config.is_connected:
        raise HTTPException(status_code=400, detail="SharePoint not connected")
    
    if config.sync_status == "syncing":
        raise HTTPException(status_code=400, detail="Sync already in progress")
    
    # Update status
    config.sync_status = "syncing"
    db.commit()
    
    # Run sync in background
    if folder_id:
        folder = db.get(SharePointFolder, folder_id)
        if not folder or folder.config_id != config_id:
            raise HTTPException(status_code=404, detail="Folder not found")
        
        # Note: In production, use Celery or similar for background tasks
        # For now, we'll run synchronously (blocking)
        try:
            result = await sharepoint_service.sync_folder(config, folder, db)
            config.sync_status = "completed"
            config.last_sync_at = datetime.utcnow()
            db.commit()
            return SyncResult(**result)
        except Exception as e:
            config.sync_status = "failed"
            config.sync_error = str(e)
            db.commit()
            raise HTTPException(status_code=500, detail=str(e))
    else:
        try:
            result = await sharepoint_service.sync_all_folders(config, db)
            return SyncResult(**result)
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))


@router.get("/configs/{config_id}/sync-status")
async def get_sync_status(
    config_id: str,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """Get current sync status."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    # Count synced documents
    doc_count = db.execute(
        select(SharePointDocument).join(SharePointFolder).where(
            SharePointFolder.config_id == config_id,
            SharePointDocument.sync_status == "synced"
        )
    ).scalars().all()
    
    return {
        "status": config.sync_status,
        "last_sync_at": config.last_sync_at,
        "error": config.sync_error,
        "synced_documents": len(doc_count),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# SYNCED DOCUMENTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/configs/{config_id}/documents")
async def list_synced_documents(
    config_id: str,
    folder_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """List documents synced from SharePoint."""
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    query = select(SharePointDocument).join(SharePointFolder).where(
        SharePointFolder.config_id == config_id
    )
    
    if folder_id:
        query = query.where(SharePointDocument.folder_id == folder_id)
    if status:
        query = query.where(SharePointDocument.sync_status == status)
    
    query = query.order_by(SharePointDocument.last_synced_at.desc())
    query = query.limit(limit).offset(offset)
    
    documents = db.execute(query).scalars().all()
    
    return [{
        "id": doc.id,
        "sp_name": doc.sp_name,
        "sp_path": doc.sp_path,
        "sp_size": doc.sp_size,
        "sync_status": doc.sync_status,
        "last_synced_at": doc.last_synced_at,
        "document_id": doc.document_id,
        "folder_id": doc.folder_id,
    } for doc in documents]


# ═══════════════════════════════════════════════════════════════════════════════
# UPLOAD TO SHAREPOINT
# ═══════════════════════════════════════════════════════════════════════════════


class UploadToSharePointRequest(BaseModel):
    """Request to upload documents to SharePoint."""
    doc_ids: Optional[list[str]] = Field(None, description="Specific document IDs to upload (None = all unsynced)")


class UploadToSharePointResponse(BaseModel):
    """Response from upload operation."""
    total: int
    uploaded: int
    skipped: int
    failed: int
    errors: list[str] = []


@router.post("/configs/{config_id}/upload-documents", response_model=UploadToSharePointResponse)
async def upload_documents_to_sharepoint(
    config_id: str,
    request: Optional[UploadToSharePointRequest] = None,
    db: Session = Depends(get_db),
    user: UserContext = Depends(require_super_admin),
):
    """
    Upload local documents to SharePoint.
    
    Documents are organized into folders: /{Department}/{AccessLevel}/
    Only uploads documents that haven't been synced to SharePoint yet.
    
    Note: Requires Files.ReadWrite.All permission in Azure AD.
    """
    config = db.get(SharePointConfig, config_id)
    if not config:
        raise HTTPException(status_code=404, detail="Configuration not found")
    
    if not config.is_connected:
        raise HTTPException(status_code=400, detail="SharePoint not connected")
    
    # Get documents to upload
    from ...db.models import Document
    
    if request and request.doc_ids:
        # Upload specific documents
        documents = db.execute(
            select(Document).where(
                Document.doc_id.in_(request.doc_ids),
                Document.status == "indexed",  # Only indexed documents
            )
        ).scalars().all()
    else:
        # Upload all indexed documents not yet in SharePoint
        documents = db.execute(
            select(Document).where(
                Document.status == "indexed",
                Document.sharepoint_item_id.is_(None),  # Not yet uploaded
            )
        ).scalars().all()
    
    if not documents:
        return UploadToSharePointResponse(
            total=0, uploaded=0, skipped=0, failed=0, errors=[]
        )
    
    logger.info("sharepoint_upload_starting", config_id=config_id, doc_count=len(documents))
    
    # Upload documents
    results = await sharepoint_service.upload_documents_to_sharepoint(config, documents, db)
    
    logger.info("sharepoint_upload_completed", 
               config_id=config_id, 
               uploaded=results["uploaded"],
               failed=results["failed"])
    
    return UploadToSharePointResponse(
        total=results["total"],
        uploaded=results["uploaded"],
        skipped=results["skipped"],
        failed=results["failed"],
        errors=results["errors"],
    )


def _eaip_public_api_url():
    """Base address for SharePoint callbacks (EAIP_PUBLIC_API_URL in .env)."""
    import os
    return os.getenv("EAIP_PUBLIC_API_URL", "https://localhost:8000").rstrip("/")


def _eaip_frontend_url():
    """Address users return to after SharePoint sign-in (EAIP_FRONTEND_URL in .env)."""
    import os
    return os.getenv("EAIP_FRONTEND_URL", "https://localhost:4554").rstrip("/")
