"""Test document query with Vela Policies."""
import asyncio
import httpx

BASE_URL = "http://localhost:8001"  # Use 8001 since 8000 is stuck

async def test():
    async with httpx.AsyncClient(timeout=180) as client:
        # Login
        login = await client.post(f'{BASE_URL}/api/v1/auth/login', json={
            'email': 'admin@eaip.com',
            'password': 'admin123'
        })
        token = login.json().get('access_token')
        print(f'Login: {login.status_code}')
        
        # Get documents
        docs = await client.get(f'{BASE_URL}/api/v1/documents',
            headers={'Authorization': f'Bearer {token}'})
        response = docs.json()
        doc_list = response.get('documents', [])
        print(f'Documents: {len(doc_list)} found')
        
        # Find Vela Policies
        vela = next((d for d in doc_list if 'Vela' in d.get('title', '')), None)
        if vela:
            print(f'Vela doc_id: {vela["doc_id"]}')
            print(f'Vela department: {vela.get("department")}')
            print(f'Vela access_level: {vela.get("access_level")}')
            
            # Create conversation and query
            conv = await client.post(f'{BASE_URL}/api/v1/conversations',
                headers={'Authorization': f'Bearer {token}'})
            conv_id = conv.json().get('id')
            print(f'Conversation: {conv_id}')
            
            # Send message
            print('Sending query (may take a while)...')
            msg = await client.post(f'{BASE_URL}/api/v1/conversations/{conv_id}/messages',
                headers={'Authorization': f'Bearer {token}'},
                json={
                    'content': 'Brief this document',
                    'context_doc_ids': [vela['doc_id']]
                })
            print(f'Message status: {msg.status_code}')
            result = msg.json()
            if 'error' in result:
                print(f'Error: {result}')
            else:
                answer = result.get('content', '')[:800]
                print(f'Answer: {answer}...')
        else:
            print('Vela Policies not found')

if __name__ == '__main__':
    asyncio.run(test())
