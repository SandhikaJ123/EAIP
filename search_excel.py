import asyncio
import httpx

async def test_search():
    query = "what is the solution for the issue Slowness in SME"
    
    # Get embedding
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post('http://localhost:11434/api/embeddings', 
                             json={'model': 'nomic-embed-text', 'prompt': query})
        embedding = r.json().get('embedding')
    
    # Search Qdrant
    from qdrant_client import QdrantClient
    qdrant = QdrantClient(host='localhost', port=6333)
    
    results = qdrant.query_points(
        collection_name='eaip_documents',
        query=embedding,
        limit=5
    )
    
    print(f'=== Search Results for: "{query}" ===\n')
    for i, r in enumerate(results.points):
        score = round(r.score, 3)
        text = r.payload.get('text', '')
        print(f'--- Result {i+1} (Score: {score}) ---')
        print(text[:600])
        print()

asyncio.run(test_search())
