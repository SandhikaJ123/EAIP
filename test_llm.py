"""Test LLM client directly."""
import asyncio
import sys
sys.path.insert(0, 'd:\\MK\\LendAIPerfect\\EAIP_BK\\EAIP_V2\\agent\\src')

async def test_llm():
    from eaip.core.llm_client import call_haiku, LLMMessage
    
    print("Testing LLM client...")
    try:
        response, cost = await call_haiku(
            [LLMMessage(role="user", content="Say 'hello' in one word")],
            max_tokens=10,
            temperature=0.0,
        )
        print(f"Response: {response}")
        print(f"Cost: ${cost:.6f}")
    except Exception as e:
        print(f"Error: {type(e).__name__}: {e}")

if __name__ == '__main__':
    asyncio.run(test_llm())
