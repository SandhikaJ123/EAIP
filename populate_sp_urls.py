"""Populate missing sharepoint_web_url for documents with sharepoint_item_id."""
import sqlite3
import asyncio
import httpx
import sys
sys.path.insert(0, 'agent/src')

from eaip.db.database import get_db
from eaip.db.models import Document, SharePointConfig
from sqlalchemy import select

MS_GRAPH_BASE = "https://graph.microsoft.com/v1.0"

async def get_item_web_url(access_token: str, drive_id: str, item_id: str) -> str | None:
    """Get webUrl for a SharePoint item."""
    api_url = f"{MS_GRAPH_BASE}/drives/{drive_id}/items/{item_id}?$select=webUrl"
    
    async with httpx.AsyncClient() as client:
        response = await client.get(
            api_url,
            headers={"Authorization": f"Bearer {access_token}"}
        )
        
        if response.status_code == 200:
            data = response.json()
            return data.get("webUrl")
        else:
            print(f"  Error fetching {item_id}: {response.status_code}")
            return None

async def main():
    # Get DB session
    db = next(get_db())
    
    # Get active SharePoint config
    config = db.execute(
        select(SharePointConfig).where(SharePointConfig.is_connected == True)
    ).scalar_one_or_none()
    
    if not config:
        print("No active SharePoint configuration found")
        return
    
    if not config.access_token:
        print("No access token - please reconnect SharePoint")
        return
    
    # Get documents with sharepoint_item_id but no sharepoint_web_url
    docs = db.execute(
        select(Document).where(
            Document.sharepoint_item_id.isnot(None),
            (Document.sharepoint_web_url.is_(None)) | (Document.sharepoint_web_url == "")
        )
    ).scalars().all()
    
    print(f"Found {len(docs)} documents needing SharePoint URLs")
    
    if not docs:
        print("All documents already have SharePoint URLs!")
        return
    
    # Get drive_id from first SharePoint folder
    from eaip.db.models import SharePointFolder
    folder = db.execute(
        select(SharePointFolder).where(SharePointFolder.config_id == config.id)
    ).scalars().first()
    
    if not folder:
        print("No SharePoint folders configured")
        return
    
    drive_id = folder.drive_id
    print(f"Using drive_id: {drive_id}")
    
    updated = 0
    for doc in docs:
        web_url = await get_item_web_url(config.access_token, drive_id, doc.sharepoint_item_id)
        if web_url:
            doc.sharepoint_web_url = web_url
            updated += 1
            print(f"  Updated: {doc.title[:40]} -> {web_url[:60]}...")
        else:
            print(f"  Failed: {doc.title[:40]}")
    
    db.commit()
    print(f"\nUpdated {updated} documents with SharePoint URLs")

if __name__ == "__main__":
    asyncio.run(main())
