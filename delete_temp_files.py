"""Delete temporary ~$ files from database and Qdrant."""
import sqlite3
from qdrant_client import QdrantClient

# Connect to DB
conn = sqlite3.connect('data/eaip.db')
cur = conn.cursor()

# Find temp files
cur.execute("SELECT doc_id, title FROM documents WHERE title LIKE '~$%'")
temp_docs = cur.fetchall()
print(f"Found {len(temp_docs)} temporary files to delete:")
for doc_id, title in temp_docs:
    print(f"  - {title}")

if temp_docs:
    # Delete from documents table
    doc_ids = [d[0] for d in temp_docs]
    placeholders = ','.join(['?' for _ in doc_ids])
    cur.execute(f"DELETE FROM documents WHERE doc_id IN ({placeholders})", doc_ids)
    print(f"\nDeleted {cur.rowcount} documents from database")
    
    # Delete from Qdrant
    try:
        qdrant = QdrantClient(host="localhost", port=6333)
        
        # Delete vectors with these doc_ids
        from qdrant_client.models import Filter, FieldCondition, MatchAny
        
        result = qdrant.delete(
            collection_name="eaip_documents",
            points_selector=Filter(
                must=[
                    FieldCondition(
                        key="doc_id",
                        match=MatchAny(any=doc_ids)
                    )
                ]
            )
        )
        print(f"Deleted vectors from Qdrant")
    except Exception as e:
        print(f"Qdrant deletion error: {e}")
    
    conn.commit()
    print("Changes committed")
else:
    print("No temporary files to delete")

conn.close()
