"""Manual document indexing fix script."""
import asyncio
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

from eaip.db.database import SessionLocal
from eaip.db.models import Document
from eaip.services.vector_indexer import index_single_document_to_qdrant

async def fix_indexing():
    db = SessionLocal()
    
    # Reindex ALL documents since Qdrant collection was recreated
    docs = db.query(Document).all()
    
    print(f"Found {len(docs)} documents to reindex")
    
    for doc in docs:
        print(f"\nIndexing: {doc.title}")
        print(f"  File: {doc.file_path}")
        
        # Reset status for reindexing
        doc.status = 'processing'
        doc.vectors_indexed = 0
        db.commit()
        
        try:
            result = await index_single_document_to_qdrant(doc)
            print(f"  Result: vectors_created={result.get('vectors_created', 0)}")
        except Exception as e:
            print(f"  Error: {e}")
    
    db.close()

if __name__ == "__main__":
    asyncio.run(fix_indexing())
