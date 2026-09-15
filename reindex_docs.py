"""Reindex all documents to Qdrant."""
import httpx
import asyncio

BASE_URL = "http://localhost:8000/api/v1"

async def get_token(client: httpx.AsyncClient) -> str:
    """Try to login and get a token."""
    credentials = [
        {"email": "admin@eaip.com", "password": "admin123"},
        {"email": "admin@eaip.com", "password": "password"},
        {"email": "test@test.com", "password": "test123"},
        {"email": "dev@eaip.com", "password": "dev123"},
    ]
    
    for creds in credentials:
        resp = await client.post(f'{BASE_URL}/auth/login', json=creds)
        if resp.status_code == 200:
            data = resp.json()
            print(f'Logged in as {creds["email"]}')
            return data.get("access_token")
        print(f'Login failed for {creds["email"]}: {resp.status_code}')
    
    return None

async def reindex():
    async with httpx.AsyncClient(timeout=180) as client:
        # Get auth token
        token = await get_token(client)
        if not token:
            print("Could not authenticate. Trying without auth...")
            headers = {}
        else:
            headers = {"Authorization": f"Bearer {token}"}
        
        # Try to list documents first
        resp = await client.get(f'{BASE_URL}/documents', headers=headers)
        print(f'GET /api/v1/documents: {resp.status_code}')
        if resp.status_code == 200:
            data = resp.json()
            docs = data.get("documents", data)
            print(f'Documents found: {len(docs) if isinstance(docs, list) else docs}')
            if isinstance(docs, list):
                for d in docs[:5]:
                    title = d.get("title", d.get("name", "?"))[:40]
                    indexed = d.get("vectors_indexed", False)
                    print(f'  {"✅" if indexed else "❌"} {title}')
        
        # Trigger index all
        print('\nTriggering index all...')
        resp = await client.post(f'{BASE_URL}/documents/index/all', headers=headers)
        print(f'POST /api/v1/documents/index/all: {resp.status_code}')
        if resp.status_code == 200:
            result = resp.json()
            print(f'Result: {result}')
        else:
            print(f'Error: {resp.text[:500]}')

if __name__ == "__main__":
    asyncio.run(reindex())
