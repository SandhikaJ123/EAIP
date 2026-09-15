"""Check if API returns documents."""
import httpx
import asyncio

async def check():
    async with httpx.AsyncClient(timeout=30) as client:
        # Login
        login = await client.post('http://localhost:8000/api/v1/auth/login', json={
            'email': 'admin@eaip.com',
            'password': 'admin123'
        })
        if login.status_code != 200:
            print(f'Login failed: {login.status_code}')
            return
        
        token = login.json()['access_token']
        headers = {'Authorization': f'Bearer {token}'}
        
        # Get documents
        docs = await client.get('http://localhost:8000/api/v1/documents', headers=headers)
        print(f'GET /api/v1/documents: {docs.status_code}')
        if docs.status_code == 200:
            data = docs.json()
            doc_list = data.get('documents', data)
            print(f'Documents returned: {len(doc_list)}')
            for d in doc_list[:10]:
                title = d.get("title", "?")[:40]
                dept = d.get("department", "?")
                print(f'  - {title} ({dept})')
        else:
            print(f'Error: {docs.text[:200]}')

if __name__ == "__main__":
    asyncio.run(check())
