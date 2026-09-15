"""Test document query with SSE handling."""
import asyncio
import httpx
import json

BASE_URL = "http://localhost:8000"

async def test():
    async with httpx.AsyncClient(timeout=httpx.Timeout(300.0)) as client:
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
            
            # Create conversation
            conv = await client.post(f'{BASE_URL}/api/v1/conversations',
                headers={'Authorization': f'Bearer {token}'})
            conv_id = conv.json().get('id')
            print(f'Conversation: {conv_id}')
            
            # Send message (SSE streaming)
            print('Sending query (SSE streaming)...')
            
            async with client.stream(
                "POST",
                f'{BASE_URL}/api/v1/conversations/{conv_id}/messages',
                headers={'Authorization': f'Bearer {token}'},
                json={'content': 'Brief this document', 'context_doc_ids': [vela['doc_id']]}
            ) as response:
                print(f'Response status: {response.status_code}')
                print(f'Response headers: {dict(response.headers)}')
                
                async for line in response.aiter_lines():
                    if line.startswith('data: '):
                        try:
                            data = json.loads(line[6:])
                            event_type = data.get('type', 'unknown')
                            
                            if event_type == 'status':
                                print(f'Status: {data.get("data", {}).get("status")}')
                            elif event_type == 'token':
                                text = data.get('data', {}).get('text', '')
                                print(f'Token received: {len(text)} chars')
                            elif event_type == 'turn_end':
                                print(f'Done! Turn ID: {data.get("data", {}).get("turn_id")}')
                                print(f'Latency: {data.get("data", {}).get("latency_ms")}ms')
                            elif event_type == 'error':
                                print(f'ERROR: {data.get("data", {}).get("message")}')
                            else:
                                print(f'Event: {event_type}')
                        except json.JSONDecodeError:
                            print(f'Raw: {line[:100]}')
        else:
            print('Vela Policies not found')

if __name__ == '__main__':
    asyncio.run(test())
