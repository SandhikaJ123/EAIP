"""
Test queries against the actual Qdrant data to verify anti-hallucination.
"""
import sys
import asyncio
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

from qdrant_client import QdrantClient
from eaip.core.hallucination_detection import (
    check_kb_coverage,
    verify_response_grounding,
    build_i_dont_know_response,
    REFUSE_THRESHOLD,
)
from eaip.engines.document_engine import embed_query


def print_section(title: str):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}\n")


async def search_qdrant(query: str, limit: int = 5) -> list:
    """Search Qdrant and return results."""
    # Get embedding for query
    query_embedding = await embed_query(query)
    
    client = QdrantClient('localhost', port=6333)
    results = client.query_points(
        collection_name="eaip_documents",
        query=query_embedding,
        limit=limit,
        with_payload=True,
    )
    
    # Format results
    chunks = []
    for r in results.points:
        chunks.append({
            "text": r.payload.get("text", r.payload.get("content", "")),
            "doc_name": r.payload.get("doc_name", r.payload.get("document_name", "unknown")),
            "doc_id": r.payload.get("doc_id", ""),
            "rerank_score": r.score,  # Qdrant returns cosine similarity
        })
    return chunks


async def test_query(query: str, description: str, expect_refuse: bool = False):
    """Test a single query and show results."""
    print(f"Query: {query}")
    print(f"Expected: {'REFUSE' if expect_refuse else 'ANSWER'}")
    print("-" * 60)
    
    # Search Qdrant
    chunks = await search_qdrant(query, limit=5)
    
    if not chunks:
        print("❌ No results from Qdrant")
        return False
    
    # Show top results
    print(f"Top {len(chunks)} results:")
    for i, c in enumerate(chunks):
        score = c["rerank_score"]
        doc = c["doc_name"][:30]
        text = c["text"][:80].replace("\n", " ")
        print(f"  {i+1}. [{score:.2%}] {doc}: {text}...")
    
    # Check KB coverage
    coverage = check_kb_coverage(query, chunks)
    
    print(f"\n📊 Coverage Analysis:")
    print(f"   Has Coverage: {coverage.has_coverage}")
    print(f"   Coverage Score: {coverage.coverage_score:.2%}")
    print(f"   Best Match: {coverage.best_match_score:.2%}")
    print(f"   Should Refuse: {coverage.should_refuse}")
    print(f"   Reason: {coverage.explanation}")
    
    # Check if behavior matches expectation
    actual_refuse = coverage.should_refuse
    passed = actual_refuse == expect_refuse
    
    print(f"\n{'✅ PASS' if passed else '❌ FAIL'}: Expected {'refuse' if expect_refuse else 'answer'}, got {'refuse' if actual_refuse else 'answer'}")
    
    # If should refuse, show the "I don't know" response
    if coverage.should_refuse:
        response = build_i_dont_know_response(query, coverage, chunks)
        print(f"\nGenerated Response:\n{response[:300]}...")
    
    return passed


async def main():
    print_section("EAIP Live Qdrant Test - Anti-Hallucination Verification")
    
    results = {}
    
    # Test 1: Query about ADCB maintenance data (should ANSWER)
    print_section("TEST 1: ADCB Maintenance Issue Query")
    results["ADCB Query"] = await test_query(
        query="What is the resolution for ADCB performance issues?",
        description="ADCB maintenance data is indexed",
        expect_refuse=False
    )
    
    # Test 2: Query about HR policies (should ANSWER if Vela Policies exists)
    print_section("TEST 2: HR Policy Query")
    results["HR Policy"] = await test_query(
        query="What is the leave policy for employees?",
        description="Vela Policies PDF is indexed",
        expect_refuse=False
    )
    
    # Test 3: Query about FHLB data
    print_section("TEST 3: FHLB Data Query")
    results["FHLB Query"] = await test_query(
        query="What is the status of FHLBIndiana operations?",
        description="FHLB Excel files are indexed",
        expect_refuse=False
    )
    
    # Test 4: Completely unrelated query (should REFUSE)
    print_section("TEST 4: Out-of-Scope Query (Quantum Computing)")
    results["Out of Scope 1"] = await test_query(
        query="What is the implementation plan for quantum computing?",
        description="No quantum computing docs exist",
        expect_refuse=True
    )
    
    # Test 5: Another unrelated query (should REFUSE)
    print_section("TEST 5: Out-of-Scope Query (Stock Market)")
    results["Out of Scope 2"] = await test_query(
        query="What are the best stocks to invest in 2026?",
        description="No stock market docs exist",
        expect_refuse=True
    )
    
    # Test 6: Slightly related but specific unindexed topic
    print_section("TEST 6: Edge Case - Related But Not Indexed")
    results["Edge Case"] = await test_query(
        query="What is the salary structure for contract employees?",
        description="May or may not be in HR docs",
        expect_refuse=False  # Might be in Vela Policies
    )
    
    # Summary
    print_section("TEST SUMMARY")
    passed = 0
    failed = 0
    for name, result in results.items():
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"  {status} - {name}")
        if result:
            passed += 1
        else:
            failed += 1
    
    print(f"\n  Total: {passed}/{len(results)} tests passed")
    print(f"\n  REFUSE_THRESHOLD: {REFUSE_THRESHOLD:.2%}")


if __name__ == "__main__":
    asyncio.run(main())
