"""Test embedding generation for cache."""
import asyncio

async def test_embedding():
    from agent.src.eaip.services.vector_indexer import get_embedding
    
    text = "According to the ADCB maintenance documents, what issues are most common?"
    print(f"Testing embedding for: {text[:50]}...")
    
    embedding = await get_embedding(text)
    print(f"Embedding length: {len(embedding)}")
    print(f"First 5 values: {embedding[:5]}")
    print(f"Non-zero: {sum(1 for v in embedding if v != 0.0)}")

if __name__ == "__main__":
    asyncio.run(test_embedding())
