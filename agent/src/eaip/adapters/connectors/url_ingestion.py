"""
URL Ingestion Service

From AGENT.md §12 step 1:
- httpx for fetching web pages
- html2text for converting HTML to markdown/text
- Integrate with document ingestion pipeline

Allows users to add web pages to the knowledge base by URL.
"""

import hashlib
import re
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
import structlog
from pydantic import BaseModel, Field, HttpUrl

from core.config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class URLIngestionConfig(BaseModel):
    """Configuration for URL ingestion."""
    
    max_content_length: int = Field(default=10_000_000, description="Max bytes to download (10MB)")
    timeout_seconds: int = Field(default=30, description="Request timeout")
    follow_redirects: bool = Field(default=True, description="Follow HTTP redirects")
    verify_ssl: bool = Field(default=True, description="Verify SSL certificates")
    user_agent: str = Field(
        default="EAIP-Bot/1.0 (Enterprise AI Intelligence Platform)",
        description="User-Agent header",
    )
    allowed_content_types: list[str] = Field(
        default_factory=lambda: [
            "text/html",
            "text/plain",
            "application/pdf",
            "text/markdown",
        ],
        description="Allowed content types",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class WebPage(BaseModel):
    """Extracted web page content."""
    
    url: str
    final_url: str  # After redirects
    title: str
    content_html: str
    content_text: str
    content_markdown: str
    content_type: str
    content_length: int
    content_hash: str
    fetched_at: datetime
    metadata: dict


class URLIngestionResult(BaseModel):
    """Result of URL ingestion."""
    
    success: bool
    url: str
    final_url: Optional[str]
    title: Optional[str]
    content_hash: Optional[str]
    content_length: Optional[int]
    error: Optional[str]


# ═══════════════════════════════════════════════════════════════════════════════
# HTML PROCESSING
# ═══════════════════════════════════════════════════════════════════════════════


def extract_title(html: str) -> str:
    """Extract title from HTML."""
    # Try <title> tag
    match = re.search(r"<title[^>]*>([^<]+)</title>", html, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    # Try <h1> tag
    match = re.search(r"<h1[^>]*>([^<]+)</h1>", html, re.IGNORECASE)
    if match:
        return match.group(1).strip()
    
    return "Untitled"


def extract_metadata(html: str, url: str) -> dict:
    """Extract metadata from HTML meta tags."""
    metadata = {
        "source_url": url,
        "domain": urlparse(url).netloc,
    }
    
    # Description
    match = re.search(
        r'<meta\s+[^>]*name=["\']description["\'][^>]*content=["\']([^"\']+)["\']',
        html,
        re.IGNORECASE,
    )
    if match:
        metadata["description"] = match.group(1)
    
    # Keywords
    match = re.search(
        r'<meta\s+[^>]*name=["\']keywords["\'][^>]*content=["\']([^"\']+)["\']',
        html,
        re.IGNORECASE,
    )
    if match:
        metadata["keywords"] = match.group(1).split(",")
    
    # Author
    match = re.search(
        r'<meta\s+[^>]*name=["\']author["\'][^>]*content=["\']([^"\']+)["\']',
        html,
        re.IGNORECASE,
    )
    if match:
        metadata["author"] = match.group(1)
    
    # Published date (various formats)
    for pattern in [
        r'<meta\s+[^>]*property=["\']article:published_time["\'][^>]*content=["\']([^"\']+)["\']',
        r'<meta\s+[^>]*name=["\']date["\'][^>]*content=["\']([^"\']+)["\']',
        r'<time\s+[^>]*datetime=["\']([^"\']+)["\']',
    ]:
        match = re.search(pattern, html, re.IGNORECASE)
        if match:
            metadata["published_date"] = match.group(1)
            break
    
    return metadata


def html_to_text(html: str) -> str:
    """
    Convert HTML to plain text.
    
    Removes scripts, styles, and tags while preserving structure.
    """
    # Remove script and style elements
    text = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<style[^>]*>.*?</style>", "", text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<noscript[^>]*>.*?</noscript>", "", text, flags=re.DOTALL | re.IGNORECASE)
    
    # Remove comments
    text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
    
    # Replace block elements with newlines
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</div>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</li>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</h[1-6]>", "\n\n", text, flags=re.IGNORECASE)
    
    # Strip all remaining tags
    text = re.sub(r"<[^>]+>", "", text)
    
    # Decode HTML entities
    import html
    text = html.unescape(text)
    
    # Normalize whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +\n", "\n", text)
    
    return text.strip()


def html_to_markdown(html: str) -> str:
    """
    Convert HTML to markdown format.
    
    Preserves headers, lists, links, and emphasis.
    """
    # Remove script, style, and nav elements
    md = re.sub(r"<script[^>]*>.*?</script>", "", html, flags=re.DOTALL | re.IGNORECASE)
    md = re.sub(r"<style[^>]*>.*?</style>", "", md, flags=re.DOTALL | re.IGNORECASE)
    md = re.sub(r"<nav[^>]*>.*?</nav>", "", md, flags=re.DOTALL | re.IGNORECASE)
    md = re.sub(r"<footer[^>]*>.*?</footer>", "", md, flags=re.DOTALL | re.IGNORECASE)
    md = re.sub(r"<header[^>]*>.*?</header>", "", md, flags=re.DOTALL | re.IGNORECASE)
    
    # Convert headers
    for i in range(1, 7):
        md = re.sub(
            rf"<h{i}[^>]*>(.*?)</h{i}>",
            rf"\n{'#' * i} \1\n",
            md,
            flags=re.DOTALL | re.IGNORECASE,
        )
    
    # Convert emphasis
    md = re.sub(r"<(strong|b)[^>]*>(.*?)</\1>", r"**\2**", md, flags=re.IGNORECASE)
    md = re.sub(r"<(em|i)[^>]*>(.*?)</\1>", r"*\2*", md, flags=re.IGNORECASE)
    
    # Convert links
    md = re.sub(
        r'<a[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
        r"[\2](\1)",
        md,
        flags=re.IGNORECASE,
    )
    
    # Convert lists
    md = re.sub(r"<li[^>]*>(.*?)</li>", r"- \1\n", md, flags=re.DOTALL | re.IGNORECASE)
    md = re.sub(r"</?[uo]l[^>]*>", "\n", md, flags=re.IGNORECASE)
    
    # Convert paragraphs
    md = re.sub(r"<p[^>]*>(.*?)</p>", r"\1\n\n", md, flags=re.DOTALL | re.IGNORECASE)
    
    # Convert line breaks
    md = re.sub(r"<br\s*/?>", "\n", md, flags=re.IGNORECASE)
    
    # Strip remaining tags
    md = re.sub(r"<[^>]+>", "", md)
    
    # Decode entities
    import html
    md = html.unescape(md)
    
    # Normalize whitespace
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = re.sub(r"[ \t]+", " ", md)
    
    return md.strip()


def compute_content_hash(content: str) -> str:
    """Compute SHA256 hash of content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# ═══════════════════════════════════════════════════════════════════════════════
# URL INGESTION SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class URLIngestionService:
    """
    Service for ingesting web pages by URL.
    
    Fetches, parses, and converts to document format.
    """
    
    def __init__(self, config: Optional[URLIngestionConfig] = None):
        self.config = config or URLIngestionConfig()
    
    async def fetch_url(self, url: str) -> WebPage:
        """
        Fetch and parse a URL.
        
        Raises:
            ValueError: If URL is invalid or unsupported
            httpx.HTTPError: If fetch fails
        """
        log = logger.bind(url=url)
        
        # Validate URL
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ValueError(f"Unsupported URL scheme: {parsed.scheme}")
        
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self.config.timeout_seconds),
            follow_redirects=self.config.follow_redirects,
            verify=self.config.verify_ssl,
        ) as client:
            # Fetch with HEAD first to check content type
            head_response = await client.head(
                url,
                headers={"User-Agent": self.config.user_agent},
            )
            
            content_type = head_response.headers.get("content-type", "").split(";")[0].strip()
            
            # Check content type
            if not any(
                allowed in content_type
                for allowed in self.config.allowed_content_types
            ):
                raise ValueError(f"Unsupported content type: {content_type}")
            
            # Check content length
            content_length = int(head_response.headers.get("content-length", 0))
            if content_length > self.config.max_content_length:
                raise ValueError(
                    f"Content too large: {content_length} bytes "
                    f"(max: {self.config.max_content_length})"
                )
            
            # Fetch full content
            response = await client.get(
                url,
                headers={"User-Agent": self.config.user_agent},
            )
            response.raise_for_status()
            
            final_url = str(response.url)
            html = response.text
            
            # Extract content
            title = extract_title(html)
            content_text = html_to_text(html)
            content_markdown = html_to_markdown(html)
            metadata = extract_metadata(html, final_url)
            
            log.info(
                "url_fetched",
                final_url=final_url,
                content_type=content_type,
                content_length=len(html),
            )
            
            return WebPage(
                url=url,
                final_url=final_url,
                title=title,
                content_html=html,
                content_text=content_text,
                content_markdown=content_markdown,
                content_type=content_type,
                content_length=len(html),
                content_hash=compute_content_hash(content_text),
                fetched_at=datetime.now(timezone.utc),
                metadata=metadata,
            )
    
    async def ingest_url(
        self,
        url: str,
        access_level: str = "L2",
        department: str = "BA",
        min_role_level: int = 2,
    ) -> URLIngestionResult:
        """
        Ingest a URL into the document pipeline.
        
        Returns ingestion result with success/error info.
        """
        log = logger.bind(url=url)
        
        try:
            webpage = await self.fetch_url(url)
            
            log.info(
                "url_ingested",
                title=webpage.title,
                content_hash=webpage.content_hash,
                content_length=webpage.content_length,
            )
            
            return URLIngestionResult(
                success=True,
                url=url,
                final_url=webpage.final_url,
                title=webpage.title,
                content_hash=webpage.content_hash,
                content_length=webpage.content_length,
                error=None,
            )
        
        except Exception as e:
            log.warning("url_ingestion_failed", error=str(e))
            
            return URLIngestionResult(
                success=False,
                url=url,
                final_url=None,
                title=None,
                content_hash=None,
                content_length=None,
                error=str(e),
            )
    
    async def ingest_urls(
        self,
        urls: list[str],
        access_level: str = "L2",
        department: str = "BA",
    ) -> list[URLIngestionResult]:
        """Ingest multiple URLs."""
        results = []
        for url in urls:
            result = await self.ingest_url(url, access_level, department)
            results.append(result)
        return results


def webpage_to_document_create(
    webpage: WebPage,
    access_level: str = "L2",
    department: str = "BA",
    min_role_level: int = 2,
) -> dict:
    """Convert WebPage to DocumentCreate dict for ingestion."""
    from urllib.parse import urlparse
    
    domain = urlparse(webpage.final_url).netloc
    doc_id = f"url_{compute_content_hash(webpage.final_url)[:16]}"
    
    return {
        "doc_id": doc_id,
        "title": webpage.title,
        "description": webpage.metadata.get("description", f"Web page from {domain}"),
        "content": webpage.content_markdown,  # Use markdown for better structure
        "access_level": access_level,
        "permitted_departments": [department],
        "min_role_level": min_role_level,
        "source": "url",
        "source_id": webpage.content_hash[:16],
        "source_url": webpage.final_url,
        "metadata": {
            **webpage.metadata,
            "original_url": webpage.url,
            "content_type": webpage.content_type,
            "content_hash": webpage.content_hash,
            "fetched_at": webpage.fetched_at.isoformat(),
        },
    }
