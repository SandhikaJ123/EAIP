"""Check Qdrant document metadata."""
from qdrant_client import QdrantClient

c = QdrantClient('localhost', port=6333)
results = c.scroll(collection_name='eaip_documents', limit=5, with_payload=True)

print("Sample Qdrant documents:")
print("=" * 60)
for p in results[0]:
    print(f"ID: {p.id}")
    print(f"  status: {p.payload.get('status', 'NOT SET')}")
    print(f"  access_level: {p.payload.get('access_level', 'NOT SET')}")
    print(f"  departments: {p.payload.get('departments', 'NOT SET')}")
    print(f"  doc_name: {p.payload.get('doc_name', 'NOT SET')}")
    print(f"  doc_id: {p.payload.get('doc_id', 'NOT SET')}")
    text = p.payload.get('text', '')[:100]
    print(f"  text: {text}...")
    print("-" * 60)
