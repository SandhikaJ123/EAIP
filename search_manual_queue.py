"""Search for manual queue issue in indexed content."""

from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

client = QdrantClient(host='localhost', port=6333)
doc_id = '455f4661-ed56-4b9e-ab51-a69ea33250b3'

# Get all chunks from ADCB document
all_points = []
offset = None
while True:
    results = client.scroll(
        collection_name='eaip_documents',
        scroll_filter=Filter(must=[
            FieldCondition(key='doc_id', match=MatchValue(value=doc_id))
        ]),
        limit=100,
        offset=offset,
        with_payload=True
    )
    points, offset = results
    if not points:
        break
    all_points.extend(points)

print(f'Total chunks in ADCB doc: {len(all_points)}')

# Search for manual queue
search_terms = ['manual queue', 'unable to move', 'manual', 'queue']
found = []
for p in all_points:
    text = p.payload.get('text', '').lower()
    for term in search_terms:
        if term in text:
            found.append((term, p.payload.get('text', '')))
            break

print(f'\nFound {len(found)} chunks with search terms:')
for i, (term, text) in enumerate(found[:5]):
    print(f'\n--- Match {i+1} (term: {term}) ---')
    print(text[:800])
    print('...')
