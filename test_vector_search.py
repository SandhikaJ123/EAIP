"""Test vector search directly."""
import requests

# Get embedding for test query using exact API format
ollama_url = 'http://192.168.0.119:11434/api/embeddings'
query = 'ADCB maintenance issues common problems'
resp = requests.post(ollama_url, json={'model': 'mxbai-embed-large:335m', 'prompt': query}, timeout=60)
embedding = resp.json().get('embedding', [])
print(f'Embedding length: {len(embedding)}')

# Search in Qdrant using query_points
qdrant_url = 'http://localhost:6333/collections/eaip_documents/points/query'
search_resp = requests.post(qdrant_url, json={
    'query': embedding,
    'limit': 5,
    'with_payload': True
}, timeout=60)
results = search_resp.json()
points = results.get('result', {}).get('points', results.get('result', []))
print(f'Search results: {len(points)}')

for i, p in enumerate(points[:5]):
    score = p.get('score', 'N/A')
    payload = p.get('payload', {})
    doc_name = payload.get('doc_name', 'Unknown')
    text = payload.get('text', '')[:150]
    print(f'\n{i+1}. Score: {score:.4f}')
    print(f'   Doc: {doc_name}')
    print(f'   Text: {text}...')
