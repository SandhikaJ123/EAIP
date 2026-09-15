"""Test Qdrant vector search"""
import asyncio
import sys
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

async def test():
    from eaip.engines.document_engine import embed_query
    from qdrant_client import QdrantClient
    
    # Get embedding
    query = 'ADCB-497 issue slowness SME'
    print(f'Query: {query}')
    embedding = await embed_query(query)
    print(f'Embedding: {len(embedding)} dims')
    
    # Search Qdrant
    client = QdrantClient(host='localhost', port=6333)
    results = client.query_points(
        collection_name='eaip_documents',
        query=embedding,
        limit=3
    ).points
    
    print(f'\nSearch results ({len(results)} hits):')
    for r in results:
        payload = r.payload or {}
        title = str(payload.get('title', '?'))[:40]
        text = str(payload.get('text', '?'))[:150]
        print(f'  Score: {r.score:.3f} | {title}')
        print(f'    {text}...\n')

if __name__ == "__main__":
    asyncio.run(test())
