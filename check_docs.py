"""Check documents in DB and index them to Qdrant if needed."""
import sqlite3
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

from qdrant_client import QdrantClient

# Check DB
conn = sqlite3.connect('data/eaip.db')
cur = conn.cursor()
cur.execute('SELECT doc_id, title, file_type, department, vectors_indexed FROM documents ORDER BY created_at DESC')
docs = cur.fetchall()

print(f"Documents in Database ({len(docs)}):")
print("-" * 80)
for d in docs:
    indexed = "✅" if d[4] else "❌"
    title = d[1][:45] if d[1] else "Untitled"
    ftype = d[2] or "?"
    dept = d[3] or "N/A"
    print(f"  {indexed} {title:45} | {ftype:10} | {dept}")

# Check Qdrant
print("\n" + "=" * 80)
print("Qdrant Status:")
try:
    c = QdrantClient('localhost', port=6333)
    collections = c.get_collections()
    if collections.collections:
        for col in collections.collections:
            info = c.get_collection(col.name)
            print(f"  Collection: {col.name} - {info.points_count} points")
    else:
        print("  No collections exist yet")
except Exception as e:
    print(f"  Error: {e}")
