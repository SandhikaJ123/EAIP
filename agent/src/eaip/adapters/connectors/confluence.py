"""
Confluence Connector

From AGENT.md §19 P6:
- REST API v2
- Hourly delta sync
- SHA256 dedup to avoid re-ingesting unchanged content

Syncs Confluence spaces to EAIP document library for RAG retrieval.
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


class ConfluenceConfig(BaseModel):
    """Confluence connection configuration."""
    
    base_url: str = Field(..., description="Confluence base URL (e.g., https://company.atlassian.net/wiki)")
    username: str = Field(..., description="Atlassian account email")
    api_token: str = Field(..., description="Atlassian API token")
    spaces: list[str] = Field(default_factory=list, description="Space keys to sync (empty = all)")
    access_level: str = Field(default="L2", description="Default access level for synced docs")
    department: str = Field(default="BA", description="Default department for synced docs")


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class ConfluencePage(BaseModel):
    """Parsed Confluence page."""
    
    page_id: str
    space_key: str
    title: str
    content_html: str
    content_text: str
    version: int
    last_modified: datetime
    author: str
    labels: list[str]
    content_hash: str


class SyncResult(BaseModel):
    """Result of a sync operation."""
    
    pages_checked: int
    pages_new: int
    pages_updated: int
    pages_unchanged: int
    errors: list[str]
    duration_seconds: float


# ═══════════════════════════════════════════════════════════════════════════════
# CONFLUENCE CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


class ConfluenceClient:
    """
    Confluence REST API v2 client.
    
    Uses pagination and delta sync for efficient syncing.
    """
    
    def __init__(self, config: ConfluenceConfig):
        self.config = config
        self.base_url = config.base_url.rstrip("/")
        self.api_v2_url = f"{self.base_url}/api/v2"
        
        # Basic auth with email:api_token
        self._auth = (config.username, config.api_token)
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(
            auth=self._auth,
            timeout=httpx.Timeout(30.0),
            headers={"Accept": "application/json"},
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    async def get_spaces(self) -> list[dict]:
        """Get all accessible spaces."""
        spaces = []
        cursor = None
        
        while True:
            params = {"limit": 25}
            if cursor:
                params["cursor"] = cursor
            
            response = await self._client.get(
                f"{self.api_v2_url}/spaces",
                params=params,
            )
            response.raise_for_status()
            data = response.json()
            
            spaces.extend(data.get("results", []))
            
            # Pagination
            links = data.get("_links", {})
            if "next" in links:
                # Extract cursor from next URL
                cursor = links["next"].split("cursor=")[-1].split("&")[0]
            else:
                break
        
        return spaces
    
    async def get_pages_modified_since(
        self,
        space_key: str,
        since: Optional[datetime] = None,
    ) -> list[dict]:
        """
        Get pages modified since a given time.
        
        If since is None, gets all pages in the space.
        """
        pages = []
        cursor = None
        
        while True:
            params = {
                "space-id": space_key,
                "limit": 25,
                "body-format": "storage",  # HTML storage format
            }
            if cursor:
                params["cursor"] = cursor
            
            response = await self._client.get(
                f"{self.api_v2_url}/pages",
                params=params,
            )
            response.raise_for_status()
            data = response.json()
            
            for page in data.get("results", []):
                # Filter by modification time
                modified = datetime.fromisoformat(
                    page.get("version", {}).get("createdAt", "").replace("Z", "+00:00")
                )
                
                if since is None or modified > since:
                    pages.append(page)
            
            # Pagination
            links = data.get("_links", {})
            if "next" in links:
                cursor = links["next"].split("cursor=")[-1].split("&")[0]
            else:
                break
        
        return pages
    
    async def get_page_content(self, page_id: str) -> dict:
        """Get full page content including body."""
        response = await self._client.get(
            f"{self.api_v2_url}/pages/{page_id}",
            params={"body-format": "storage"},
        )
        response.raise_for_status()
        return response.json()
    
    async def get_page_labels(self, page_id: str) -> list[str]:
        """Get labels for a page."""
        response = await self._client.get(
            f"{self.api_v2_url}/pages/{page_id}/labels",
        )
        response.raise_for_status()
        data = response.json()
        
        return [label.get("name", "") for label in data.get("results", [])]


# ═══════════════════════════════════════════════════════════════════════════════
# CONTENT PROCESSING
# ═══════════════════════════════════════════════════════════════════════════════


def compute_content_hash(content: str) -> str:
    """Compute SHA256 hash of content for deduplication."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def html_to_text(html: str) -> str:
    """
    Convert Confluence storage format (HTML) to plain text.
    
    Simple implementation — strips tags and normalizes whitespace.
    """
    import re
    
    # Remove script and style elements
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
    
    # Replace common elements with newlines
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</div>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</li>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</h[1-6]>", "\n\n", text, flags=re.IGNORECASE)
    
    # Strip all remaining tags
    text = re.sub(r"<[^>]+>", "", text)
    
    # Decode HTML entities
    import html
    text = html.unescape(text)
    
    # Normalize whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    
    return text.strip()


def parse_confluence_page(page_data: dict, labels: list[str]) -> ConfluencePage:
    """Parse raw Confluence API response into ConfluencePage."""
    content_html = page_data.get("body", {}).get("storage", {}).get("value", "")
    content_text = html_to_text(content_html)
    
    version_data = page_data.get("version", {})
    
    return ConfluencePage(
        page_id=page_data.get("id", ""),
        space_key=page_data.get("spaceId", ""),
        title=page_data.get("title", ""),
        content_html=content_html,
        content_text=content_text,
        version=version_data.get("number", 1),
        last_modified=datetime.fromisoformat(
            version_data.get("createdAt", "").replace("Z", "+00:00")
        ) if version_data.get("createdAt") else datetime.now(timezone.utc),
        author=version_data.get("authorId", ""),
        labels=labels,
        content_hash=compute_content_hash(content_text),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SYNC LOGIC
# ═══════════════════════════════════════════════════════════════════════════════


class ConfluenceSyncService:
    """
    Service for syncing Confluence pages to EAIP.
    
    Uses SHA256 dedup to avoid re-ingesting unchanged content.
    """
    
    def __init__(
        self,
        config: ConfluenceConfig,
        content_hash_cache: dict[str, str],  # page_id -> hash
    ):
        self.config = config
        self.content_hash_cache = content_hash_cache
    
    async def sync(
        self,
        since: Optional[datetime] = None,
    ) -> tuple[list[ConfluencePage], SyncResult]:
        """
        Sync pages modified since a given time.
        
        Returns list of pages that need ingesting (new or changed).
        """
        import time
        start = time.time()
        
        pages_to_ingest = []
        errors = []
        stats = {
            "checked": 0,
            "new": 0,
            "updated": 0,
            "unchanged": 0,
        }
        
        async with ConfluenceClient(self.config) as client:
            # Get spaces to sync
            if self.config.spaces:
                space_keys = self.config.spaces
            else:
                spaces = await client.get_spaces()
                space_keys = [s.get("key", "") for s in spaces]
            
            logger.info("confluence_sync_started", spaces=space_keys, since=since)
            
            for space_key in space_keys:
                try:
                    pages = await client.get_pages_modified_since(space_key, since)
                    
                    for page_data in pages:
                        stats["checked"] += 1
                        page_id = page_data.get("id", "")
                        
                        try:
                            # Get labels
                            labels = await client.get_page_labels(page_id)
                            
                            # Parse page
                            page = parse_confluence_page(page_data, labels)
                            
                            # Check hash for dedup
                            cached_hash = self.content_hash_cache.get(page_id)
                            
                            if cached_hash is None:
                                # New page
                                stats["new"] += 1
                                pages_to_ingest.append(page)
                                self.content_hash_cache[page_id] = page.content_hash
                                
                            elif cached_hash != page.content_hash:
                                # Page changed
                                stats["updated"] += 1
                                pages_to_ingest.append(page)
                                self.content_hash_cache[page_id] = page.content_hash
                                
                            else:
                                # Unchanged
                                stats["unchanged"] += 1
                        
                        except Exception as e:
                            errors.append(f"Page {page_id}: {str(e)}")
                            logger.warning("confluence_page_error", page_id=page_id, error=str(e))
                
                except Exception as e:
                    errors.append(f"Space {space_key}: {str(e)}")
                    logger.warning("confluence_space_error", space_key=space_key, error=str(e))
        
        duration = time.time() - start
        
        result = SyncResult(
            pages_checked=stats["checked"],
            pages_new=stats["new"],
            pages_updated=stats["updated"],
            pages_unchanged=stats["unchanged"],
            errors=errors,
            duration_seconds=round(duration, 2),
        )
        
        logger.info(
            "confluence_sync_completed",
            pages_checked=result.pages_checked,
            pages_new=result.pages_new,
            pages_updated=result.pages_updated,
            duration_seconds=result.duration_seconds,
        )
        
        return pages_to_ingest, result


# ═══════════════════════════════════════════════════════════════════════════════
# CELERY TASK INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════════


async def confluence_hourly_sync(
    config: ConfluenceConfig,
    content_hash_cache: dict[str, str],
) -> SyncResult:
    """
    Hourly sync task entry point.
    
    Called by Celery Beat hourly.
    """
    # Delta sync: only pages modified in last 2 hours (overlap for safety)
    since = datetime.now(timezone.utc) - timedelta(hours=2)
    
    sync_service = ConfluenceSyncService(config, content_hash_cache)
    pages_to_ingest, result = await sync_service.sync(since=since)
    
    if pages_to_ingest:
        # Queue pages for ingestion
        # This would call the ingestion service
        logger.info(
            "confluence_pages_queued_for_ingestion",
            count=len(pages_to_ingest),
        )
    
    return result


def page_to_document_create(
    page: ConfluencePage,
    config: ConfluenceConfig,
) -> dict:
    """
    Convert ConfluencePage to DocumentCreate dict for ingestion.
    
    Returns dict compatible with DocumentCreate schema.
    """
    return {
        "doc_id": f"confluence_{page.page_id}",
        "title": page.title,
        "description": f"Confluence page from space {page.space_key}",
        "content": page.content_text,
        "access_level": config.access_level,
        "permitted_departments": [config.department],
        "min_role_level": 2,
        "source": "confluence",
        "source_id": page.page_id,
        "source_url": f"{config.base_url}/wiki/pages/viewpage.action?pageId={page.page_id}",
        "metadata": {
            "space_key": page.space_key,
            "version": page.version,
            "labels": page.labels,
            "author": page.author,
            "last_modified": page.last_modified.isoformat(),
            "content_hash": page.content_hash,
        },
    }
