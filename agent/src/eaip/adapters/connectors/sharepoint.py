"""
SharePoint Connector

From AGENT.md §19 P6:
- MS Graph delta query for incremental sync
- Hourly sync via Celery Beat
- Syncs SharePoint document libraries to EAIP

Uses Microsoft Graph API with delta queries for efficient syncing.
"""

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

import httpx
import structlog
from pydantic import BaseModel, Field

from core.config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class SharePointConfig(BaseModel):
    """SharePoint connection configuration."""
    
    tenant_id: str = Field(..., description="Azure AD tenant ID")
    client_id: str = Field(..., description="Application (client) ID")  
    client_secret: str = Field(..., description="Client secret")
    site_ids: list[str] = Field(default_factory=list, description="SharePoint site IDs to sync")
    drive_ids: list[str] = Field(default_factory=list, description="Document library drive IDs to sync")
    access_level: str = Field(default="L2", description="Default access level for synced docs")
    department: str = Field(default="BA", description="Default department for synced docs")


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class SharePointFile(BaseModel):
    """Parsed SharePoint file."""
    
    file_id: str
    drive_id: str
    site_id: str
    name: str
    path: str
    content_type: str
    size_bytes: int
    content: bytes
    content_text: Optional[str]
    last_modified: datetime
    modified_by: str
    content_hash: str
    web_url: str


class SharePointSyncResult(BaseModel):
    """Result of a SharePoint sync operation."""
    
    files_checked: int
    files_new: int
    files_updated: int
    files_unchanged: int
    files_deleted: int
    errors: list[str]
    delta_link: Optional[str]
    duration_seconds: float


# ═══════════════════════════════════════════════════════════════════════════════
# MS GRAPH CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


class MSGraphClient:
    """
    Microsoft Graph API client for SharePoint.
    
    Uses application permissions (client credentials flow).
    """
    
    GRAPH_URL = "https://graph.microsoft.com/v1.0"
    TOKEN_URL = "https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/token"
    
    def __init__(self, config: SharePointConfig):
        self.config = config
        self._access_token: Optional[str] = None
        self._token_expires: Optional[datetime] = None
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(60.0))
        await self._ensure_token()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    async def _ensure_token(self) -> None:
        """Ensure we have a valid access token."""
        if self._access_token and self._token_expires and datetime.now(timezone.utc) < self._token_expires:
            return
        
        token_url = self.TOKEN_URL.format(tenant_id=self.config.tenant_id)
        
        response = await self._client.post(
            token_url,
            data={
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
        )
        response.raise_for_status()
        data = response.json()
        
        self._access_token = data["access_token"]
        # Token typically valid for 1 hour; refresh 5 min early
        expires_in = data.get("expires_in", 3600)
        self._token_expires = datetime.now(timezone.utc) + timedelta(seconds=expires_in - 300)
    
    async def _request(self, method: str, url: str, **kwargs) -> dict:
        """Make authenticated request to Graph API."""
        await self._ensure_token()
        
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {self._access_token}"
        
        response = await self._client.request(method, url, headers=headers, **kwargs)
        response.raise_for_status()
        
        return response.json()
    
    async def get_drive_delta(
        self,
        drive_id: str,
        delta_link: Optional[str] = None,
    ) -> tuple[list[dict], Optional[str]]:
        """
        Get drive changes using delta query.
        
        Returns (items, next_delta_link).
        """
        items = []
        
        if delta_link:
            url = delta_link
        else:
            url = f"{self.GRAPH_URL}/drives/{drive_id}/root/delta"
        
        while url:
            data = await self._request("GET", url)
            items.extend(data.get("value", []))
            
            # Check for more pages
            url = data.get("@odata.nextLink")
            
            # Get delta link for next sync
            if "@odata.deltaLink" in data:
                return items, data["@odata.deltaLink"]
        
        return items, None
    
    async def get_file_content(self, drive_id: str, item_id: str) -> bytes:
        """Download file content."""
        await self._ensure_token()
        
        url = f"{self.GRAPH_URL}/drives/{drive_id}/items/{item_id}/content"
        
        response = await self._client.get(
            url,
            headers={"Authorization": f"Bearer {self._access_token}"},
            follow_redirects=True,
        )
        response.raise_for_status()
        
        return response.content
    
    async def get_sites(self) -> list[dict]:
        """Get all sites (requires Sites.Read.All)."""
        sites = []
        url = f"{self.GRAPH_URL}/sites?search=*"
        
        while url:
            data = await self._request("GET", url)
            sites.extend(data.get("value", []))
            url = data.get("@odata.nextLink")
        
        return sites
    
    async def get_site_drives(self, site_id: str) -> list[dict]:
        """Get document libraries for a site."""
        data = await self._request("GET", f"{self.GRAPH_URL}/sites/{site_id}/drives")
        return data.get("value", [])


# ═══════════════════════════════════════════════════════════════════════════════
# CONTENT PROCESSING
# ═══════════════════════════════════════════════════════════════════════════════


SUPPORTED_EXTENSIONS = {
    ".txt", ".md", ".csv", ".json",
    ".pdf", ".docx", ".xlsx", ".pptx",
    ".html", ".htm",
}


def compute_content_hash(content: bytes) -> str:
    """Compute SHA256 hash of file content."""
    return hashlib.sha256(content).hexdigest()


def is_supported_file(name: str) -> bool:
    """Check if file type is supported for text extraction."""
    import os
    ext = os.path.splitext(name)[1].lower()
    return ext in SUPPORTED_EXTENSIONS


def extract_text_from_content(content: bytes, filename: str) -> Optional[str]:
    """
    Extract text from file content.
    
    Handles common formats. Returns None if extraction fails.
    """
    import os
    ext = os.path.splitext(filename)[1].lower()
    
    try:
        if ext in {".txt", ".md", ".csv", ".json"}:
            return content.decode("utf-8", errors="ignore")
        
        elif ext == ".pdf":
            # Would use pdfplumber
            import io
            try:
                import pdfplumber
                with pdfplumber.open(io.BytesIO(content)) as pdf:
                    text = "\n".join(
                        page.extract_text() or ""
                        for page in pdf.pages
                    )
                return text
            except ImportError:
                return None
        
        elif ext == ".docx":
            # Would use python-docx
            import io
            try:
                from docx import Document
                doc = Document(io.BytesIO(content))
                text = "\n".join(para.text for para in doc.paragraphs)
                return text
            except ImportError:
                return None
        
        elif ext in {".html", ".htm"}:
            import re
            text = content.decode("utf-8", errors="ignore")
            text = re.sub(r"<[^>]+>", "", text)
            import html
            return html.unescape(text)
        
        else:
            return None
    
    except Exception as e:
        logger.warning("text_extraction_failed", filename=filename, error=str(e))
        return None


def parse_sharepoint_item(
    item: dict,
    drive_id: str,
    site_id: str,
    content: bytes,
) -> SharePointFile:
    """Parse raw Graph API item into SharePointFile."""
    content_text = extract_text_from_content(content, item.get("name", ""))
    
    last_modified_str = item.get("lastModifiedDateTime", "")
    if last_modified_str:
        last_modified = datetime.fromisoformat(last_modified_str.replace("Z", "+00:00"))
    else:
        last_modified = datetime.now(timezone.utc)
    
    return SharePointFile(
        file_id=item.get("id", ""),
        drive_id=drive_id,
        site_id=site_id,
        name=item.get("name", ""),
        path=item.get("parentReference", {}).get("path", ""),
        content_type=item.get("file", {}).get("mimeType", ""),
        size_bytes=item.get("size", 0),
        content=content,
        content_text=content_text,
        last_modified=last_modified,
        modified_by=item.get("lastModifiedBy", {}).get("user", {}).get("email", ""),
        content_hash=compute_content_hash(content),
        web_url=item.get("webUrl", ""),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SYNC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class SharePointSyncService:
    """
    Service for syncing SharePoint files to EAIP.
    
    Uses MS Graph delta queries for efficient incremental sync.
    """
    
    def __init__(
        self,
        config: SharePointConfig,
        delta_links: dict[str, str],  # drive_id -> delta_link
        content_hash_cache: dict[str, str],  # file_id -> hash
    ):
        self.config = config
        self.delta_links = delta_links
        self.content_hash_cache = content_hash_cache
    
    async def sync(self) -> tuple[list[SharePointFile], SharePointSyncResult]:
        """
        Sync all configured drives.
        
        Returns list of files that need ingesting.
        """
        import time
        start = time.time()
        
        files_to_ingest = []
        errors = []
        stats = {
            "checked": 0,
            "new": 0,
            "updated": 0,
            "unchanged": 0,
            "deleted": 0,
        }
        new_delta_links = {}
        
        async with MSGraphClient(self.config) as client:
            drive_ids = self.config.drive_ids
            
            # If no specific drives, get all from configured sites
            if not drive_ids and self.config.site_ids:
                for site_id in self.config.site_ids:
                    try:
                        drives = await client.get_site_drives(site_id)
                        drive_ids.extend(d.get("id", "") for d in drives)
                    except Exception as e:
                        errors.append(f"Site {site_id}: {str(e)}")
            
            logger.info("sharepoint_sync_started", drives=len(drive_ids))
            
            for drive_id in drive_ids:
                try:
                    # Get delta
                    delta_link = self.delta_links.get(drive_id)
                    items, new_delta = await client.get_drive_delta(drive_id, delta_link)
                    
                    if new_delta:
                        new_delta_links[drive_id] = new_delta
                    
                    for item in items:
                        stats["checked"] += 1
                        file_id = item.get("id", "")
                        
                        # Check if deleted
                        if item.get("deleted"):
                            stats["deleted"] += 1
                            self.content_hash_cache.pop(file_id, None)
                            continue
                        
                        # Skip folders
                        if "folder" in item:
                            continue
                        
                        # Skip unsupported files
                        if not is_supported_file(item.get("name", "")):
                            continue
                        
                        try:
                            # Download content
                            content = await client.get_file_content(drive_id, file_id)
                            content_hash = compute_content_hash(content)
                            
                            # Check hash for dedup
                            cached_hash = self.content_hash_cache.get(file_id)
                            
                            if cached_hash is None:
                                # New file
                                stats["new"] += 1
                                site_id = item.get("parentReference", {}).get("siteId", "")
                                sp_file = parse_sharepoint_item(item, drive_id, site_id, content)
                                files_to_ingest.append(sp_file)
                                self.content_hash_cache[file_id] = content_hash
                                
                            elif cached_hash != content_hash:
                                # File changed
                                stats["updated"] += 1
                                site_id = item.get("parentReference", {}).get("siteId", "")
                                sp_file = parse_sharepoint_item(item, drive_id, site_id, content)
                                files_to_ingest.append(sp_file)
                                self.content_hash_cache[file_id] = content_hash
                                
                            else:
                                stats["unchanged"] += 1
                        
                        except Exception as e:
                            errors.append(f"File {file_id}: {str(e)}")
                
                except Exception as e:
                    errors.append(f"Drive {drive_id}: {str(e)}")
        
        # Update delta links
        self.delta_links.update(new_delta_links)
        
        duration = time.time() - start
        
        result = SharePointSyncResult(
            files_checked=stats["checked"],
            files_new=stats["new"],
            files_updated=stats["updated"],
            files_unchanged=stats["unchanged"],
            files_deleted=stats["deleted"],
            errors=errors,
            delta_link=list(new_delta_links.values())[0] if new_delta_links else None,
            duration_seconds=round(duration, 2),
        )
        
        logger.info(
            "sharepoint_sync_completed",
            files_checked=result.files_checked,
            files_new=result.files_new,
            files_updated=result.files_updated,
            duration_seconds=result.duration_seconds,
        )
        
        return files_to_ingest, result


# ═══════════════════════════════════════════════════════════════════════════════
# CELERY INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════════


async def sharepoint_hourly_sync(
    config: SharePointConfig,
    delta_links: dict[str, str],
    content_hash_cache: dict[str, str],
) -> SharePointSyncResult:
    """
    Hourly sync task entry point.
    
    Called by Celery Beat hourly.
    """
    sync_service = SharePointSyncService(config, delta_links, content_hash_cache)
    files_to_ingest, result = await sync_service.sync()
    
    if files_to_ingest:
        logger.info(
            "sharepoint_files_queued_for_ingestion",
            count=len(files_to_ingest),
        )
    
    return result


def file_to_document_create(
    sp_file: SharePointFile,
    config: SharePointConfig,
) -> dict:
    """Convert SharePointFile to DocumentCreate dict for ingestion."""
    return {
        "doc_id": f"sharepoint_{sp_file.file_id}",
        "title": sp_file.name,
        "description": f"SharePoint file from {sp_file.path}",
        "content": sp_file.content_text or "",
        "access_level": config.access_level,
        "permitted_departments": [config.department],
        "min_role_level": 2,
        "source": "sharepoint",
        "source_id": sp_file.file_id,
        "source_url": sp_file.web_url,
        "metadata": {
            "drive_id": sp_file.drive_id,
            "site_id": sp_file.site_id,
            "path": sp_file.path,
            "content_type": sp_file.content_type,
            "size_bytes": sp_file.size_bytes,
            "modified_by": sp_file.modified_by,
            "last_modified": sp_file.last_modified.isoformat(),
            "content_hash": sp_file.content_hash,
        },
    }
