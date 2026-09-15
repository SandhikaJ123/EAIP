"""
Connectors package for enterprise source integrations.

Available connectors:
- Confluence (REST API v2)
- SharePoint (MS Graph delta)
- URL (httpx + html2text)
- Accounting (Zoho Books / QuickBooks)
- HR (Darwinbox / Keka)
"""

from adapters.connectors.confluence import (
    ConfluenceClient,
    ConfluenceConfig,
    ConfluencePage,
    ConfluenceSyncService,
    SyncResult,
)

__all__ = [
    "ConfluenceClient",
    "ConfluenceConfig",
    "ConfluencePage",
    "ConfluenceSyncService",
    "SyncResult",
]
