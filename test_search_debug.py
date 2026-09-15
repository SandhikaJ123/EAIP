"""Debug search - check what's indexed and test retrieval."""

import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue

def main():
    client = QdrantClient(host='localhost', port=6333)
    
    # ADCB doc ID
    doc_id = '455f4661-ed56-4b9e-ab51-a69ea33250b3'
    
    # Count chunks for this doc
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
    
    print(f'Total chunks for ADCB Maintenance: {len(all_points)}')
    
    # Show a sample of chunks
    print('\n--- Sample chunks ---')
    for i, p in enumerate(all_points[:3]):
        text = p.payload.get('text', '')
        print(f'\nChunk {i+1} ({len(text)} chars):')
        print(text[:500])
        print('...')
    
    # Search for specific term
    search_term = 'PIL'
    found = []
    for p in all_points:
        text = p.payload.get('text', '')
        if search_term.lower() in text.lower():
            found.append(text)
    
    print(f'\n\n=== Found {len(found)} chunks containing "{search_term}" ===')
    for i, text in enumerate(found[:2]):
        print(f'\n--- Match {i+1} ---')
        print(text[:800])

if __name__ == '__main__':
    main()
