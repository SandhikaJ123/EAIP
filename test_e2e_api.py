"""
End-to-end test via the API to verify full anti-hallucination pipeline.
"""
import httpx
import asyncio

BASE_URL = "http://localhost:8000/api/v1"

async def get_token(client: httpx.AsyncClient) -> str:
    """Login and get token."""
    resp = await client.post(f'{BASE_URL}/auth/login', json={
        "email": "admin@eaip.com",
        "password": "admin123"
    })
    if resp.status_code == 200:
        return resp.json().get("access_token")
    return None

async def send_query(client: httpx.AsyncClient, token: str, query: str) -> dict:
    """Send a query to the conversation endpoint."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    
    # First create a conversation
    resp = await client.post(f'{BASE_URL}/conversations', 
        headers=headers,
        json={"title": f"Test: {query[:30]}"}
    )
    if resp.status_code != 200:
        print(f"Failed to create conversation: {resp.status_code}")
        return None
    
    conv_id = resp.json().get("id")
    
    # Send the query (using the sync query endpoint for simplicity)
    resp = await client.post(f'{BASE_URL}/query/search',
        headers=headers,
        json={
            "query": query,
            "conversation_id": conv_id,
            "max_results": 5
        },
        timeout=60
    )
    
    if resp.status_code == 200:
        return resp.json()
    else:
        print(f"Query failed: {resp.status_code} - {resp.text[:200]}")
        return None


async def test_query(client: httpx.AsyncClient, token: str, query: str, expect_description: str):
    """Test a query and show results."""
    print(f"\n{'='*60}")
    print(f"Query: {query}")
    print(f"Expect: {expect_description}")
    print("-" * 60)
    
    result = await send_query(client, token, query)
    
    if not result:
        print("❌ No response")
        return
    
    # Show response
    answer = result.get("answer", result.get("response", "No answer"))
    confidence = result.get("confidence", result.get("confidence_score", 0))
    sources = result.get("sources", result.get("documents", []))
    warning = result.get("confidence_warning", result.get("warning", ""))
    
    print(f"\n📝 Response ({len(answer)} chars):")
    print(f"   {answer[:300]}...")
    
    print(f"\n📊 Metrics:")
    print(f"   Confidence: {confidence:.2%}" if isinstance(confidence, float) else f"   Confidence: {confidence}")
    print(f"   Sources: {len(sources)}")
    if warning:
        print(f"   ⚠️ Warning: {warning}")
    
    # Check for "I don't know" type responses
    idk_phrases = ["don't have information", "couldn't find", "no information", "not available", "unable to find"]
    is_idk_response = any(phrase in answer.lower() for phrase in idk_phrases)
    
    print(f"\n   Is 'I don't know' response: {'Yes ✅' if is_idk_response else 'No'}")


async def main():
    print("="*60)
    print("  EAIP End-to-End Anti-Hallucination Test")
    print("="*60)
    
    async with httpx.AsyncClient(timeout=120) as client:
        token = await get_token(client)
        if not token:
            print("Failed to authenticate")
            return
        print(f"✅ Authenticated")
        
        # Test 1: In-scope query (ADCB)
        await test_query(client, token,
            query="What is ADCB-1420 defect about?",
            expect_description="Should answer with ADCB maintenance data"
        )
        
        # Test 2: Out-of-scope query
        await test_query(client, token,
            query="What is the quantum computing implementation plan?",
            expect_description="Should say 'I don't know' - no quantum docs"
        )
        
        # Test 3: Partially related query
        await test_query(client, token,
            query="What is the AI adoption status?",
            expect_description="Should answer from Taurus Q2 Objectives"
        )
        
        # Test 4: Completely unrelated
        await test_query(client, token,
            query="Who won the 2024 World Cup?",
            expect_description="Should say 'I don't know' - sports not in KB"
        )


if __name__ == "__main__":
    asyncio.run(main())
