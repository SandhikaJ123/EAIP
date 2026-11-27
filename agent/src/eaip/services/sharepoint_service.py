"""
SharePoint Service for EAIP

Integrates with Microsoft Graph API to:
- Authenticate via OAuth2 (delegated/user login)
- Browse SharePoint folders and files
- Download documents for indexing
- Track sync status

Requirements:
1. Azure AD App Registration with:
   - Redirect URI: http://localhost:8000/api/v1/sharepoint/callback
   - API Permissions: Microsoft Graph > Files.ReadWrite.All, Sites.ReadWrite.All
   - Client ID (no secret needed for delegated auth with PKCE)
"""

import asyncio
import hashlib
import secrets
import base64
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode, quote

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db.models import (
    SharePointConfig,
    SharePointFolder,
    SharePointDocument,
    Document,
    generate_uuid,
)

logger = structlog.get_logger()

# Microsoft Graph API endpoints
MS_GRAPH_BASE = "https://graph.microsoft.com/v1.0"
MS_AUTH_BASE = "https://login.microsoftonline.com"

# PKCE code verifier storage (in-memory, would use Redis in production)
_pkce_store: dict[str, str] = {}


def _generate_pkce_pair() -> tuple[str, str]:
    """Generate PKCE code verifier and challenge."""
    code_verifier = secrets.token_urlsafe(64)[:128]
    code_challenge = base64.urlsafe_b64encode(
        hashlib.sha256(code_verifier.encode()).digest()
    ).decode().rstrip("=")
    return code_verifier, code_challenge


def get_auth_url(
    config_id: str,
    client_id: str,
    tenant_id: str,
    redirect_uri: str,
) -> str:
    """
    Generate Microsoft OAuth2 authorization URL with PKCE.
    
    Args:
        config_id: SharePoint config ID to link auth to
        client_id: Azure AD App Client ID
        tenant_id: Azure AD Tenant ID
        redirect_uri: OAuth callback URL
        
    Returns:
        Authorization URL for user redirect
    """
    # Generate PKCE pair
    code_verifier, code_challenge = _generate_pkce_pair()
    
    # Store verifier for token exchange (keyed by config_id)
    _pkce_store[config_id] = code_verifier
    
    # Build auth URL
    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": "https://graph.microsoft.com/Files.ReadWrite.All https://graph.microsoft.com/Sites.ReadWrite.All offline_access",
        "state": config_id,  # Pass config_id through OAuth flow
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    
    auth_url = f"{MS_AUTH_BASE}/{tenant_id}/oauth2/v2.0/authorize?{urlencode(params)}"
    logger.info("sharepoint_auth_url_generated", config_id=config_id)
    return auth_url


async def exchange_code_for_token(
    config_id: str,
    auth_code: str,
    client_id: str,
    client_secret: str,
    tenant_id: str,
    redirect_uri: str,
) -> dict:
    """
    Exchange authorization code for access/refresh tokens.
    
    Args:
        config_id: SharePoint config ID
        auth_code: Authorization code from OAuth callback
        client_id: Azure AD App Client ID
        client_secret: Azure AD App Client Secret
        tenant_id: Azure AD Tenant ID
        redirect_uri: OAuth callback URL (must match auth request)
        
    Returns:
        Token response with access_token, refresh_token, expires_in
    """
    # Get stored PKCE verifier
    code_verifier = _pkce_store.get(config_id)
    if not code_verifier:
        raise ValueError("PKCE verifier not found - auth session expired")
    
    # Exchange code for tokens
    token_url = f"{MS_AUTH_BASE}/{tenant_id}/oauth2/v2.0/token"
    
    data = {
        "client_id": client_id,
        "client_secret": client_secret,
        "scope": "https://graph.microsoft.com/Files.ReadWrite.All https://graph.microsoft.com/Sites.ReadWrite.All offline_access",
        "code": auth_code,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": code_verifier,
    }
    
    async with httpx.AsyncClient() as client:
        response = await client.post(token_url, data=data)
        
        if response.status_code != 200:
            logger.error("sharepoint_token_exchange_failed", 
                        status=response.status_code, 
                        error=response.text)
            raise ValueError(f"Token exchange failed: {response.text}")
        
        tokens = response.json()
        
    # Clean up PKCE verifier
    _pkce_store.pop(config_id, None)
    
    logger.info("sharepoint_token_obtained", config_id=config_id)
    return tokens


async def refresh_access_token(
    refresh_token: str,
    client_id: str,
    tenant_id: str,
    client_secret: str = None,
) -> dict:
    """
    Refresh expired access token.
    
    Args:
        refresh_token: Current refresh token
        client_id: Azure AD App Client ID
        tenant_id: Azure AD Tenant ID
        client_secret: Azure AD App Client Secret (required for confidential apps)
        
    Returns:
        New token response
    """
    token_url = f"{MS_AUTH_BASE}/{tenant_id}/oauth2/v2.0/token"
    
    data = {
        "client_id": client_id,
        "scope": "https://graph.microsoft.com/Files.ReadWrite.All https://graph.microsoft.com/Sites.ReadWrite.All offline_access",
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    
    # Add client_secret if provided (required for confidential client apps)
    if client_secret:
        data["client_secret"] = client_secret
    
    async with httpx.AsyncClient() as client:
        response = await client.post(token_url, data=data)
        
        if response.status_code != 200:
            logger.error("sharepoint_token_refresh_failed", error=response.text)
            raise ValueError(f"Token refresh failed: {response.text}")
        
        return response.json()


async def _get_valid_token(config: SharePointConfig, db: Session) -> str:
    """Get valid access token, refreshing if needed."""
    # Check if token is still valid (with 5 min buffer)
    if config.token_expires_at and config.token_expires_at > datetime.utcnow() + timedelta(minutes=5):
        return config.access_token
    
    # Need to refresh
    if not config.refresh_token:
        raise ValueError("No refresh token available - need to re-authenticate")
    
    tokens = await refresh_access_token(
        config.refresh_token,
        config.client_id,
        config.tenant_id,
        config.client_secret,
    )
    
    # Update tokens in database
    config.access_token = tokens["access_token"]
    config.refresh_token = tokens.get("refresh_token", config.refresh_token)
    config.token_expires_at = datetime.utcnow() + timedelta(seconds=tokens["expires_in"])
    db.commit()
    
    return config.access_token


async def get_site_info(access_token: str, site_url: str) -> dict:
    """
    Get SharePoint site information.
    
    Args:
        access_token: Valid MS Graph access token
        site_url: SharePoint site URL
        
    Returns:
        Site information including ID
    """
    # Parse site URL to get hostname and path
    # e.g., https://contoso.sharepoint.com/sites/MySite
    from urllib.parse import urlparse
    parsed = urlparse(site_url)
    hostname = parsed.netloc
    site_path = parsed.path.rstrip("/")
    
    # Get site by URL
    if site_path and site_path != "/":
        api_url = f"{MS_GRAPH_BASE}/sites/{hostname}:{site_path}"
    else:
        # Root site or OneDrive for Business
        api_url = f"{MS_GRAPH_BASE}/sites/{hostname}"
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            api_url,
            headers={"Authorization": f"Bearer {access_token}"}
        )
        
        if response.status_code != 200:
            logger.error("sharepoint_get_site_failed", error=response.text)
            raise ValueError(f"Failed to get site info: {response.text}")
        
        return response.json()


async def get_drives(access_token: str, site_id: str) -> list[dict]:
    """
    Get document libraries (drives) for a SharePoint site.
    
    Args:
        access_token: Valid MS Graph access token
        site_id: SharePoint site ID
        
    Returns:
        List of drives with id, name, webUrl
    """
    api_url = f"{MS_GRAPH_BASE}/sites/{site_id}/drives"
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            api_url,
            headers={"Authorization": f"Bearer {access_token}"}
        )
        
        if response.status_code != 200:
            logger.error("sharepoint_get_drives_failed", error=response.text)
            raise ValueError(f"Failed to get drives: {response.text}")
        
        data = response.json()
        return data.get("value", [])


async def get_my_drive(access_token: str) -> dict:
    """
    Get user's OneDrive for Business.
    
    Args:
        access_token: Valid MS Graph access token
        
    Returns:
        Drive info with id, name, webUrl
    """
    api_url = f"{MS_GRAPH_BASE}/me/drive"
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            api_url,
            headers={"Authorization": f"Bearer {access_token}"}
        )
        
        if response.status_code != 200:
            logger.error("sharepoint_get_my_drive_failed", error=response.text)
            raise ValueError(f"Failed to get OneDrive: {response.text}")
        
        return response.json()


async def list_folder_contents(
    access_token: str,
    drive_id: str,
    folder_path: str = "/",
    include_files: bool = True,
    include_folders: bool = True,
) -> list[dict]:
    """
    List contents of a SharePoint/OneDrive folder.
    
    Args:
        access_token: Valid MS Graph access token
        drive_id: Drive ID
        folder_path: Folder path (e.g., "/Documents/Policies")
        include_files: Include files in results
        include_folders: Include subfolders in results
        
    Returns:
        List of items with id, name, folder/file info, size, lastModifiedDateTime
    """
    # Build API URL
    if folder_path == "/" or folder_path == "":
        api_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/root/children"
    else:
        # Encode path
        encoded_path = quote(folder_path.strip("/"), safe="")
        api_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/root:/{folder_path}:/children"
    
    items = []
    next_link = api_url
    
    async with httpx.AsyncClient() as client:
        while next_link:
            response = await client.get(
                next_link,
                headers={"Authorization": f"Bearer {access_token}"}
            )
            
            if response.status_code != 200:
                logger.error("sharepoint_list_folder_failed", error=response.text)
                raise ValueError(f"Failed to list folder: {response.text}")
            
            data = response.json()
            
            for item in data.get("value", []):
                is_folder = "folder" in item
                is_file = "file" in item
                
                # Skip Office temporary/lock files (start with ~$)
                if item["name"].startswith("~$"):
                    logger.debug("sharepoint_skip_temp_file", name=item["name"])
                    continue
                
                if (is_folder and include_folders) or (is_file and include_files):
                    items.append({
                        "id": item["id"],
                        "name": item["name"],
                        "path": item.get("parentReference", {}).get("path", "") + "/" + item["name"],
                        "is_folder": is_folder,
                        "size": item.get("size", 0),
                        "modified_at": item.get("lastModifiedDateTime"),
                        "etag": item.get("eTag"),
                        "mime_type": item.get("file", {}).get("mimeType") if is_file else None,
                        "download_url": item.get("@microsoft.graph.downloadUrl"),
                        "web_url": item.get("webUrl"),  # SharePoint web URL for viewing
                        "child_count": item.get("folder", {}).get("childCount", 0) if is_folder else 0,
                    })
            
            next_link = data.get("@odata.nextLink")
    
    return items


async def list_all_files_recursive(
    access_token: str,
    drive_id: str,
    folder_path: str = "/",
    file_extensions: Optional[list[str]] = None,
) -> list[dict]:
    """
    Recursively list all files in a folder and subfolders.
    
    Args:
        access_token: Valid MS Graph access token
        drive_id: Drive ID
        folder_path: Starting folder path
        file_extensions: Optional list of extensions to filter (e.g., ['.pdf', '.docx'])
        
    Returns:
        List of all files with full paths
    """
    all_files = []
    
    # Default supported extensions
    if file_extensions is None:
        file_extensions = ['.pdf', '.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt', '.txt', '.csv']
    
    async def _recurse(path: str):
        items = await list_folder_contents(access_token, drive_id, path)
        
        for item in items:
            if item["is_folder"]:
                # Recurse into subfolder
                await _recurse(item["path"].replace(f"/drives/{drive_id}/root:", ""))
            else:
                # Check extension
                name_lower = item["name"].lower()
                if any(name_lower.endswith(ext) for ext in file_extensions):
                    all_files.append(item)
    
    await _recurse(folder_path)
    return all_files


async def download_file(
    access_token: str,
    drive_id: str,
    item_id: str,
    save_path: Path,
) -> Path:
    """
    Download a file from SharePoint/OneDrive.
    
    Args:
        access_token: Valid MS Graph access token
        drive_id: Drive ID
        item_id: Item ID of the file
        save_path: Local path to save the file
        
    Returns:
        Path to downloaded file
    """
    # Get download URL
    api_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/items/{item_id}/content"
    
    # Use longer timeout for file downloads (5 minutes)
    async with httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(300.0)) as client:
        response = await client.get(
            api_url,
            headers={"Authorization": f"Bearer {access_token}"}
        )
        
        if response.status_code != 200:
            logger.error("sharepoint_download_failed", 
                        item_id=item_id, 
                        status=response.status_code)
            raise ValueError(f"Failed to download file: {response.status_code}")
        
        # Ensure directory exists
        save_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Write file
        save_path.write_bytes(response.content)
        
    logger.info("sharepoint_file_downloaded", item_id=item_id, path=str(save_path))
    return save_path


_LEVEL_FROM_FOLDER = {
    "public": "L1", "internal": "L2", "confidential": "L3",
    "l1": "L1", "l2": "L2", "l3": "L3",
}


def _level_from_path(sp_path: str, default: str) -> str:
    """Infer access level from the SharePoint folder path.

    Recognises both the descriptive names (Public/Internal/Confidential)
    and the older L1/L2/L3 form. Falls back to the folder default.
    """
    if not sp_path:
        return default
    for part in reversed(sp_path.replace("\\", "/").split("/")):
        token = part.strip().lower()
        for key, level in _LEVEL_FROM_FOLDER.items():
            if token == key or token.endswith(f" {key} kb") or token.endswith(f" {key}"):
                return level
    return default


async def sync_folder(
    config: SharePointConfig,
    folder: SharePointFolder,
    db: Session,
) -> dict:
    """
    Sync all files from a SharePoint folder to EAIP.
    
    Args:
        config: SharePoint configuration with valid tokens
        folder: Folder to sync
        db: Database session
        
    Returns:
        Sync results with counts
    """
    from .document_processor import process_document
    # Note: process_document now handles vector indexing internally
    
    results = {
        "total_files": 0,
        "new_files": 0,
        "updated_files": 0,
        "skipped_files": 0,
        "failed_files": 0,
        "errors": [],
    }
    
    try:
        # Get valid access token
        access_token = await _get_valid_token(config, db)
        
        # List all files in folder
        files = await list_all_files_recursive(
            access_token,
            folder.drive_id,
            folder.folder_path,
        )
        
        results["total_files"] = len(files)
        logger.info("sharepoint_sync_starting", 
                   folder=folder.folder_name, 
                   file_count=len(files))
        
        for file_info in files:
            try:
                # Check if file already synced
                existing = db.execute(
                    select(SharePointDocument).where(
                        SharePointDocument.folder_id == folder.id,
                        SharePointDocument.sp_item_id == file_info["id"]
                    )
                ).scalar_one_or_none()
                
                # Check if file changed (by etag)
                if existing and existing.sp_etag == file_info["etag"]:
                    results["skipped_files"] += 1
                    continue
                
                # Download file
                file_ext = Path(file_info["name"]).suffix.lower()
                local_filename = f"sp_{folder.id}_{file_info['id']}{file_ext}"
                save_dir = settings.upload_dir / "sharepoint" / folder.department
                save_path = save_dir / local_filename
                
                await download_file(
                    access_token,
                    folder.drive_id,
                    file_info["id"],
                    save_path,
                )
                
                # Create or update Document record
                if existing and existing.document_id:
                    # Update existing document
                    doc = db.get(Document, existing.document_id)
                    if doc:
                        doc.file_path = str(save_path)
                        doc.file_size = file_info["size"]
                        doc.status = "pending"
                        doc.updated_at = datetime.utcnow()
                        # Do NOT overwrite department/access_level on an existing doc.
                        # A document uploaded from EAIP already carries the values the
                        # user chose; resetting them to folder defaults silently
                        # downgrades classification (an L3 doc became L2 this way).
                        # Ensure SharePoint fields are set
                        doc.sharepoint_item_id = file_info["id"]
                        doc.sharepoint_path = file_info["path"]
                        doc.sharepoint_web_url = file_info.get("web_url")  # Set SharePoint view URL
                        logger.info("sharepoint_sync_updated_doc", 
                                   filename=file_info["name"], 
                                   doc_id=doc.doc_id,
                                   department=doc.department,
                                   access_level=doc.access_level)
                else:
                    # Check if document already exists by SharePoint item ID first
                    existing_doc = db.execute(
                        select(Document).where(Document.sharepoint_item_id == file_info["id"])
                    ).scalar_one_or_none()
                    
                    if not existing_doc:
                        # Also check by title (with and without extension) to prevent duplicates
                        title_with_ext = file_info["name"]
                        title_without_ext = Path(file_info["name"]).stem
                        existing_doc = db.execute(
                            select(Document).where(
                                (Document.title == title_with_ext) | 
                                (Document.title == title_without_ext)
                            )
                        ).scalar_one_or_none()
                    
                    if existing_doc:
                        # Use existing document instead of creating duplicate
                        doc = existing_doc
                        doc.file_path = str(save_path)
                        doc.file_size = file_info["size"]
                        doc.status = "pending"
                        doc.updated_at = datetime.utcnow()
                        # Do NOT overwrite department/access_level on an existing doc.
                        # A document uploaded from EAIP already carries the values the
                        # user chose; resetting them to folder defaults silently
                        # downgrades classification (an L3 doc became L2 this way).
                        # Link to SharePoint
                        doc.sharepoint_item_id = file_info["id"]
                        doc.sharepoint_path = file_info["path"]
                        doc.sharepoint_web_url = file_info.get("web_url")  # Set SharePoint view URL
                        logger.info("sharepoint_sync_using_existing_doc", 
                                   filename=file_info["name"], 
                                   doc_id=doc.doc_id,
                                   department=doc.department,
                                   access_level=doc.access_level)
                    else:
                        # Create new document (strip extension from title like upload does)
                        doc = Document(
                            doc_id=generate_uuid(),
                            title=Path(file_info["name"]).stem,  # Title without extension
                            description=f"Synced from SharePoint: {folder.folder_name}",
                            file_path=str(save_path),
                            file_type=file_ext.lstrip("."),
                            file_size=file_info["size"],
                            department=folder.department,
                            access_level=_level_from_path(file_info["path"], folder.access_level),
                            status="pending",
                            uploaded_by=config.created_by,
                            tags=f"sharepoint,{folder.folder_name}",
                            sharepoint_item_id=file_info["id"],
                            sharepoint_path=file_info["path"],
                            sharepoint_web_url=file_info.get("web_url"),  # SharePoint view URL
                        )
                        db.add(doc)
                        db.flush()
                
                # Track SharePoint document
                if existing:
                    existing.sp_modified_at = datetime.fromisoformat(file_info["modified_at"].replace("Z", "+00:00"))
                    existing.sp_etag = file_info["etag"]
                    existing.sp_size = file_info["size"]
                    existing.document_id = doc.doc_id
                    existing.sync_status = "synced"
                    existing.last_synced_at = datetime.utcnow()
                    results["updated_files"] += 1
                else:
                    sp_doc = SharePointDocument(
                        id=generate_uuid(),
                        folder_id=folder.id,
                        document_id=doc.doc_id,
                        sp_item_id=file_info["id"],
                        sp_name=file_info["name"],
                        sp_path=file_info["path"],
                        sp_size=file_info["size"],
                        sp_modified_at=datetime.fromisoformat(file_info["modified_at"].replace("Z", "+00:00")),
                        sp_etag=file_info["etag"],
                        sync_status="synced",
                        last_synced_at=datetime.utcnow(),
                    )
                    db.add(sp_doc)
                    results["new_files"] += 1
                
                # Process document (extract text, summarize, index to Qdrant)
                # Note: process_document now handles vector indexing automatically
                try:
                    await process_document(
                        doc.doc_id,
                        str(save_path),
                        doc.title,
                        doc.department,
                        doc.access_level,
                    )
                    doc.status = "indexed"
                except Exception as proc_err:
                    logger.warning("sharepoint_process_failed", 
                                  file=file_info["name"],
                                  error=str(proc_err))
                    doc.status = "failed"
                
                db.commit()
                
            except Exception as file_err:
                results["failed_files"] += 1
                results["errors"].append(f"{file_info['name']}: {str(file_err)}")
                logger.error("sharepoint_sync_file_failed",
                           file=file_info["name"],
                           error=str(file_err))
        
        # Update folder sync status
        folder.last_sync_at = datetime.utcnow()
        folder.file_count = results["new_files"] + results["updated_files"] + results["skipped_files"]
        db.commit()
        
    except Exception as e:
        results["errors"].append(str(e))
        logger.error("sharepoint_sync_failed", folder=folder.folder_name, error=str(e))
        raise
    
    logger.info("sharepoint_sync_completed", 
               folder=folder.folder_name,
               results=results)
    return results


async def sync_all_folders(config: SharePointConfig, db: Session) -> dict:
    """
    Sync all enabled folders for a SharePoint configuration.
    
    Args:
        config: SharePoint configuration
        db: Database session
        
    Returns:
        Combined sync results
    """
    # Update sync status
    config.sync_status = "syncing"
    config.sync_error = None
    db.commit()
    
    total_results = {
        "folders_synced": 0,
        "total_files": 0,
        "new_files": 0,
        "updated_files": 0,
        "skipped_files": 0,
        "failed_files": 0,
        "errors": [],
    }
    
    try:
        # Get enabled folders
        folders = db.execute(
            select(SharePointFolder).where(
                SharePointFolder.config_id == config.id,
                SharePointFolder.is_enabled == True
            )
        ).scalars().all()
        
        for folder in folders:
            try:
                results = await sync_folder(config, folder, db)
                total_results["folders_synced"] += 1
                total_results["total_files"] += results["total_files"]
                total_results["new_files"] += results["new_files"]
                total_results["updated_files"] += results["updated_files"]
                total_results["skipped_files"] += results["skipped_files"]
                total_results["failed_files"] += results["failed_files"]
                total_results["errors"].extend(results["errors"])
            except Exception as folder_err:
                total_results["errors"].append(f"Folder {folder.folder_name}: {str(folder_err)}")
        
        config.sync_status = "completed"
        config.last_sync_at = datetime.utcnow()
        
    except Exception as e:
        config.sync_status = "failed"
        config.sync_error = str(e)
        total_results["errors"].append(str(e))
    
    db.commit()
    return total_results


# ═══════════════════════════════════════════════════════════════════════════════
# UPLOAD TO SHAREPOINT
# ═══════════════════════════════════════════════════════════════════════════════


async def ensure_folder_exists(
    access_token: str,
    drive_id: str,
    folder_path: str,
) -> str:
    """
    Ensure a folder path exists in SharePoint, creating if necessary.
    
    Args:
        access_token: Valid MS Graph access token
        drive_id: Drive ID
        folder_path: Folder path (e.g., "/MGMT/L4")
        
    Returns:
        Folder item ID
    """
    # Clean the path
    folder_path = folder_path.strip("/")
    if not folder_path:
        # Return root folder ID
        api_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/root"
        async with httpx.AsyncClient() as client:
            response = await client.get(api_url, headers={"Authorization": f"Bearer {access_token}"})
            if response.status_code == 200:
                return response.json()["id"]
            raise ValueError(f"Failed to get root folder: {response.text}")
    
    # Create folders level by level
    parts = folder_path.split("/")
    current_parent = "root"
    
    async with httpx.AsyncClient() as client:
        for part in parts:
            # Check if folder exists
            check_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/{current_parent}:/{part}"
            response = await client.get(check_url, headers={"Authorization": f"Bearer {access_token}"})
            
            if response.status_code == 200:
                # Folder exists
                current_parent = f"items/{response.json()['id']}"
            elif response.status_code == 404:
                # Create folder
                create_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/{current_parent}/children"
                folder_data = {
                    "name": part,
                    "folder": {},
                    "@microsoft.graph.conflictBehavior": "fail"
                }
                create_response = await client.post(
                    create_url,
                    headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                    json=folder_data
                )
                
                if create_response.status_code in (200, 201):
                    current_parent = f"items/{create_response.json()['id']}"
                    logger.info("sharepoint_folder_created", folder=part)
                elif create_response.status_code == 409:
                    # Folder already exists (race condition), get it
                    response = await client.get(check_url, headers={"Authorization": f"Bearer {access_token}"})
                    if response.status_code == 200:
                        current_parent = f"items/{response.json()['id']}"
                    else:
                        raise ValueError(f"Failed to create folder {part}: {create_response.text}")
                else:
                    raise ValueError(f"Failed to create folder {part}: {create_response.text}")
            else:
                raise ValueError(f"Failed to check folder {part}: {response.text}")
    
    # Return the ID of the final folder
    final_id = current_parent.replace("items/", "")
    return final_id


async def upload_file_to_sharepoint(
    access_token: str,
    drive_id: str,
    folder_id: str,
    file_path: Path,
    file_name: Optional[str] = None,
) -> dict:
    """
    Upload a file to SharePoint.
    
    Args:
        access_token: Valid MS Graph access token
        drive_id: Drive ID
        folder_id: Parent folder item ID
        file_path: Local file path
        file_name: Optional name override (defaults to file_path.name)
        
    Returns:
        Uploaded file metadata from MS Graph
    """
    file_name = file_name or file_path.name
    file_size = file_path.stat().st_size
    
    # For files under 4MB, use simple upload
    # For larger files, use upload session (resumable)
    if file_size < 4 * 1024 * 1024:
        # Simple upload
        upload_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/items/{folder_id}:/{quote(file_name)}:/content"
        
        async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as client:
            with open(file_path, "rb") as f:
                file_content = f.read()
            
            response = await client.put(
                upload_url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/octet-stream",
                },
                content=file_content
            )
            
            if response.status_code not in (200, 201):
                raise ValueError(f"Upload failed: {response.text}")
            
            logger.info("sharepoint_file_uploaded", file=file_name, size=file_size)
            return response.json()
    else:
        # Large file - use upload session
        # Create upload session
        session_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/items/{folder_id}:/{quote(file_name)}:/createUploadSession"
        
        async with httpx.AsyncClient(timeout=httpx.Timeout(600.0)) as client:
            session_response = await client.post(
                session_url,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                json={"item": {"@microsoft.graph.conflictBehavior": "replace"}}
            )
            
            if session_response.status_code not in (200, 201):
                raise ValueError(f"Failed to create upload session: {session_response.text}")
            
            upload_url = session_response.json()["uploadUrl"]
            
            # Upload in 10MB chunks
            chunk_size = 10 * 1024 * 1024
            
            with open(file_path, "rb") as f:
                offset = 0
                while offset < file_size:
                    chunk = f.read(chunk_size)
                    chunk_len = len(chunk)
                    end = offset + chunk_len - 1
                    
                    chunk_response = await client.put(
                        upload_url,
                        headers={
                            "Content-Length": str(chunk_len),
                            "Content-Range": f"bytes {offset}-{end}/{file_size}",
                        },
                        content=chunk
                    )
                    
                    if chunk_response.status_code not in (200, 201, 202):
                        raise ValueError(f"Chunk upload failed: {chunk_response.text}")
                    
                    offset += chunk_len
                    
                    # Last chunk returns the file metadata
                    if chunk_response.status_code in (200, 201):
                        logger.info("sharepoint_large_file_uploaded", file=file_name, size=file_size)
                        return chunk_response.json()
            
            raise ValueError("Upload completed but no metadata returned")


async def upload_documents_to_sharepoint(
    config: SharePointConfig,
    documents: list,
    db: Session,
) -> dict:
    """
    Upload local documents to SharePoint with folder structure: /{Department}/{AccessLevel}/
    
    Args:
        config: SharePoint configuration with valid tokens
        documents: List of Document objects to upload
        db: Database session
        
    Returns:
        Upload results summary
    """
    results = {
        "total": len(documents),
        "uploaded": 0,
        "skipped": 0,
        "failed": 0,
        "errors": [],
    }
    
    if not documents:
        return results
    
    try:
        # Get valid access token
        access_token = await _get_valid_token(config, db)
        
        # Get site and drive info
        site_info = await get_site_info(access_token, config.site_url)
        drives = await get_drives(access_token, site_info["id"])
        
        if not drives:
            raise ValueError("No document libraries found in SharePoint site")
        
        # Use first drive (usually "Documents")
        drive_id = drives[0]["id"]
        
        # Cache for folder IDs to avoid recreating
        folder_cache = {}
        
        for doc in documents:
            try:
                # Check if already uploaded (has sharepoint_item_id)
                if hasattr(doc, 'sharepoint_item_id') and doc.sharepoint_item_id:
                    results["skipped"] += 1
                    continue
                
                # Build folder path: /{Department}/{AccessLevel}/
                # Level folders use descriptive names: L1=Public, L2=Internal, L3=Confidential
                _LEVEL_FOLDER = {"L1": "Public", "L2": "Internal", "L3": "Confidential"}
                _suffix = _LEVEL_FOLDER.get(doc.access_level, doc.access_level)
                folder_path = f"/{doc.department}/{doc.department} {_suffix} KB"
                
                # Get or create folder
                if folder_path not in folder_cache:
                    folder_id = await ensure_folder_exists(access_token, drive_id, folder_path)
                    folder_cache[folder_path] = folder_id
                else:
                    folder_id = folder_cache[folder_path]
                
                # Upload file
                file_path = Path(doc.file_path)
                if not file_path.exists():
                    results["failed"] += 1
                    results["errors"].append(f"{doc.title}: File not found")
                    continue
                
                uploaded = await upload_file_to_sharepoint(
                    access_token,
                    drive_id,
                    folder_id,
                    file_path,
                    doc.title if doc.title.endswith(f".{doc.file_type}") else f"{doc.title}.{doc.file_type}"
                )
                
                # Update document with SharePoint reference
                doc.sharepoint_item_id = uploaded["id"]
                doc.sharepoint_path = f"{folder_path}/{uploaded['name']}"
                doc.sharepoint_web_url = uploaded.get("webUrl")
                db.commit()
                
                results["uploaded"] += 1
                logger.info("document_uploaded_to_sharepoint", 
                           doc_id=doc.doc_id, 
                           sp_path=doc.sharepoint_path)
                
            except Exception as doc_err:
                results["failed"] += 1
                results["errors"].append(f"{doc.title}: {str(doc_err)}")
                logger.error("sharepoint_upload_failed", doc_id=doc.doc_id, error=str(doc_err))
        
    except Exception as e:
        results["errors"].append(str(e))
        logger.error("sharepoint_upload_batch_failed", error=str(e))
    
    return results
