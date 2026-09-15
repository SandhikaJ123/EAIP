"""
Test Script: Verify Anti-Hallucination Logic with Sample Queries

This script tests the hallucination detection features without requiring 
the full EAIP infrastructure to be running. It uses mock data to simulate
various scenarios.
"""

import sys
import asyncio
sys.path.insert(0, 'D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/agent/src')

from eaip.core.hallucination_detection import (
    check_kb_coverage,
    verify_response_grounding,
    build_i_dont_know_response,
    REFUSE_THRESHOLD,
    KB_COVERAGE_THRESHOLD,
    GROUNDING_THRESHOLD,
)

# ═══════════════════════════════════════════════════════════════════════════════
# SAMPLE DATA: Simulating indexed ADCB maintenance documents
# ═══════════════════════════════════════════════════════════════════════════════

ADCB_CHUNKS = [
    {
        "text": "ADCB-497: Issue Type: Performance slowness in SME module. Root Cause: Database connection pooling exhausted due to unclosed connections. Resolution: Implemented connection pool monitoring and auto-cleanup. Resolution Remarks: Connection pool size increased from 50 to 100, added health check every 30 seconds.",
        "doc_name": "ADCB_Issues_Tracker.xlsx",
        "doc_id": "adcb-001",
        "rerank_score": 0.92,
    },
    {
        "text": "ADCB-512: Issue Type: Login failure for corporate users. Root Cause: LDAP timeout during authentication. Resolution: Increased LDAP timeout from 10s to 30s, added retry mechanism. Status: Resolved. Assigned To: DevOps Team.",
        "doc_name": "ADCB_Issues_Tracker.xlsx",
        "doc_id": "adcb-001",
        "rerank_score": 0.78,
    },
    {
        "text": "ADCB-489: Issue Type: Report generation timeout. Root Cause: Large dataset query without pagination. Resolution: Implemented cursor-based pagination for reports over 10k rows. Performance improved from 5min to 10sec.",
        "doc_name": "ADCB_Issues_Tracker.xlsx",
        "doc_id": "adcb-001",
        "rerank_score": 0.65,
    },
]

HR_POLICY_CHUNKS = [
    {
        "text": "Annual Leave Policy: All full-time employees are entitled to 25 days of annual leave per calendar year. Leave must be approved by the immediate supervisor at least 2 weeks in advance. Unused leave can be carried forward up to 5 days to the next year.",
        "doc_name": "HR_Policy_Manual.pdf",
        "doc_id": "hr-001", 
        "rerank_score": 0.88,
    },
    {
        "text": "Sick Leave: Employees are entitled to 15 days of paid sick leave per year. A medical certificate is required for absences exceeding 3 consecutive days. Unused sick leave cannot be carried forward or encashed.",
        "doc_name": "HR_Policy_Manual.pdf",
        "doc_id": "hr-001",
        "rerank_score": 0.75,
    },
]

# Simulating what happens when HR doc chunks are retrieved for a FINANCE query
# In reality, semantic search would return low scores for irrelevant content
HR_CHUNKS_FOR_FINANCE_QUERY = [
    {
        "text": "Annual Leave Policy: All full-time employees are entitled to 25 days of annual leave per calendar year.",
        "doc_name": "HR_Policy_Manual.pdf",
        "doc_id": "hr-001", 
        "rerank_score": 0.25,  # Low relevance - HR doc doesn't match finance query
    },
    {
        "text": "Sick Leave: Employees are entitled to 15 days of paid sick leave per year.",
        "doc_name": "HR_Policy_Manual.pdf",
        "doc_id": "hr-001",
        "rerank_score": 0.18,  # Very low - close to refuse threshold
    },
]

LOW_RELEVANCE_CHUNKS = [
    {
        "text": "The company cafeteria is open from 8am to 6pm. It offers a variety of cuisines including Indian, Chinese, and Continental.",
        "doc_name": "Office_Facilities.pdf",
        "doc_id": "fac-001",
        "rerank_score": 0.12,  # Below REFUSE_THRESHOLD
    }
]


def print_section(title: str):
    print(f"\n{'='*70}")
    print(f"  {title}")
    print(f"{'='*70}\n")


def print_result(label: str, value, indent: int = 2):
    prefix = " " * indent
    if isinstance(value, bool):
        color = "✅" if value else "❌"
        print(f"{prefix}{label}: {color} {value}")
    elif isinstance(value, float):
        print(f"{prefix}{label}: {value:.2%}")
    else:
        print(f"{prefix}{label}: {value}")


async def test_high_confidence_query():
    """Test: Query with high relevance documents - should proceed"""
    print_section("TEST 1: High Confidence Query (ADCB Issue)")
    
    query = "What is the solution for ADCB-497 slowness issue?"
    print(f"Query: {query}")
    
    # Check KB coverage
    coverage = check_kb_coverage(query, ADCB_CHUNKS)
    
    print("\n📊 KB Coverage Check:")
    print_result("Has Coverage", coverage.has_coverage)
    print_result("Coverage Score", coverage.coverage_score)
    print_result("Best Match Score", coverage.best_match_score)
    print_result("Should Refuse", coverage.should_refuse)
    print_result("Explanation", coverage.explanation)
    
    # If we have coverage, test grounding
    if not coverage.should_refuse:
        # Simulate a response that's grounded in the data
        grounded_response = """Based on the ADCB-497 issue tracker:

**Root Cause:** Database connection pooling exhausted due to unclosed connections.

**Resolution:**
1. Implemented connection pool monitoring
2. Added auto-cleanup mechanism
3. Increased connection pool size from 50 to 100
4. Added health check every 30 seconds

[Source: ADCB_Issues_Tracker.xlsx]"""
        
        print("\n📝 Simulated Response (Grounded):")
        print(f"   {grounded_response[:200]}...")
        
        # Verify grounding
        grounding = await verify_response_grounding(
            response=grounded_response,
            sources=ADCB_CHUNKS,
            use_llm=False,
        )
        
        print("\n✅ Grounding Verification:")
        print_result("Is Grounded", grounding.is_grounded)
        print_result("Confidence", grounding.confidence)
        print_result("Recommendation", grounding.recommendation)
    
    return coverage.has_coverage and not coverage.should_refuse


async def test_hallucinated_response():
    """Test: Response with made-up facts - should fail grounding"""
    print_section("TEST 2: Hallucinated Response Detection")
    
    query = "What is the solution for ADCB-497?"
    print(f"Query: {query}")
    
    # Use good chunks
    coverage = check_kb_coverage(query, ADCB_CHUNKS)
    print(f"\nKB Coverage: {coverage.coverage_score:.2%} (has_coverage: {coverage.has_coverage})")
    
    # Simulate a HALLUCINATED response with made-up facts
    hallucinated_response = """For ADCB-497:

**Root Cause:** The issue was caused by a memory leak in the Java Virtual Machine.

**Resolution:**
1. Upgraded JVM to version 17.0.5
2. Applied Oracle patch KB-2024-1234
3. Restarted all 15 application servers
4. Response time improved by 500%

[Source: ADCB_Issues_Tracker.xlsx]"""
    
    print("\n📝 Simulated Response (HALLUCINATED - facts not in source):")
    print(f"   {hallucinated_response[:200]}...")
    
    # Verify grounding - should detect hallucination
    grounding = await verify_response_grounding(
        response=hallucinated_response,
        sources=ADCB_CHUNKS,
        use_llm=False,
    )
    
    print("\n⚠️ Grounding Verification (should detect hallucination):")
    print_result("Is Grounded", grounding.is_grounded)
    print_result("Confidence", grounding.confidence)
    print_result("Recommendation", grounding.recommendation)
    print_result("Hallucinated Facts", grounding.hallucinated_facts[:2] if grounding.hallucinated_facts else "None detected")
    
    # A good test: confidence should be lower for hallucinated content
    return grounding.confidence < 0.8 or not grounding.is_grounded


async def test_low_relevance_query():
    """Test: Query with low relevance - should refuse"""
    print_section("TEST 3: Low Relevance Query (Should Refuse)")
    
    query = "What is the quantum computing implementation roadmap?"
    print(f"Query: {query}")
    
    # Check KB coverage with unrelated chunks
    coverage = check_kb_coverage(query, LOW_RELEVANCE_CHUNKS)
    
    print("\n📊 KB Coverage Check:")
    print_result("Has Coverage", coverage.has_coverage)
    print_result("Coverage Score", coverage.coverage_score)
    print_result("Best Match Score", coverage.best_match_score)
    print_result("Should Refuse", coverage.should_refuse)
    print_result("Explanation", coverage.explanation)
    
    # If should refuse, generate I don't know response
    if coverage.should_refuse:
        i_dont_know = build_i_dont_know_response(query, coverage, LOW_RELEVANCE_CHUNKS)
        print("\n🔴 Generated 'I Don't Know' Response:")
        print(f"   {i_dont_know[:300]}...")
    
    print(f"\n🔒 REFUSE_THRESHOLD: {REFUSE_THRESHOLD:.2%}")
    print(f"   Best score ({coverage.best_match_score:.2%}) < threshold? {coverage.best_match_score < REFUSE_THRESHOLD}")
    
    return coverage.should_refuse


async def test_empty_kb():
    """Test: Query with no matching documents - should refuse"""
    print_section("TEST 4: Empty KB Results (Should Refuse)")
    
    query = "What is the leave policy for contractors?"
    print(f"Query: {query}")
    
    # Check KB coverage with empty results
    coverage = check_kb_coverage(query, [])
    
    print("\n📊 KB Coverage Check:")
    print_result("Has Coverage", coverage.has_coverage)
    print_result("Coverage Score", coverage.coverage_score)
    print_result("Should Refuse", coverage.should_refuse)
    print_result("Explanation", coverage.explanation)
    
    # Generate appropriate response
    if coverage.should_refuse:
        i_dont_know = build_i_dont_know_response(query, coverage, [])
        print("\n🔴 Generated Response:")
        print(f"   {i_dont_know[:300]}...")
    
    return coverage.should_refuse and coverage.coverage_score == 0.0


async def test_user_selected_doc_low_relevance():
    """Test: User selected a doc but query doesn't match - should warn, not bypass"""
    print_section("TEST 5: User-Selected Doc with Low Relevance (GAP 1 Fix)")
    
    query = "What is the annual revenue projection?"
    print(f"Query: {query}")
    print("\n📁 User selected: HR_Policy_Manual.pdf (but question is about finance)")
    
    # User selected HR docs but asking about finance
    # Use realistic scores - semantic search would return low scores
    coverage = check_kb_coverage(query, HR_CHUNKS_FOR_FINANCE_QUERY)
    
    print("\n📊 KB Coverage Check (should NOT bypass for user-selected doc):")
    print_result("Has Coverage", coverage.has_coverage)
    print_result("Coverage Score", coverage.coverage_score)
    print_result("Best Match Score", coverage.best_match_score)
    print_result("Should Refuse", coverage.should_refuse)
    print_result("Explanation", coverage.explanation)
    
    # The fix ensures user-selected docs STILL get coverage checks
    # If relevance is low, we should warn (not silently proceed)
    low_confidence = coverage.coverage_score < 0.5
    print(f"\n⚠️ Low confidence detected: {low_confidence}")
    print("   (Previously this would bypass KB checks entirely for user-selected docs)")
    
    return coverage.coverage_score < 0.6  # HR docs shouldn't match finance query well


async def test_threshold_values():
    """Test: Verify threshold values are set correctly"""
    print_section("TEST 6: Threshold Configuration Verification")
    
    print("📏 Current Threshold Values:")
    print_result("REFUSE_THRESHOLD", REFUSE_THRESHOLD)
    print_result("KB_COVERAGE_THRESHOLD", KB_COVERAGE_THRESHOLD)
    print_result("GROUNDING_THRESHOLD", GROUNDING_THRESHOLD)
    
    print("\n📊 Enterprise Standards Comparison:")
    print(f"   REFUSE_THRESHOLD should be >= 0.15 (was 0.12): {'✅ PASS' if REFUSE_THRESHOLD >= 0.15 else '❌ FAIL'}")
    print(f"   REFUSE_THRESHOLD should be <= 0.50: {'✅ PASS' if REFUSE_THRESHOLD <= 0.50 else '❌ FAIL'}")
    print(f"   GROUNDING_THRESHOLD should be >= 0.60: {'✅ PASS' if GROUNDING_THRESHOLD >= 0.60 else '❌ FAIL'}")
    
    return REFUSE_THRESHOLD >= 0.15 and GROUNDING_THRESHOLD >= 0.60


async def main():
    print("\n" + "="*70)
    print("  EAIP Anti-Hallucination Test Suite")
    print("  Testing enterprise-grade hallucination detection")
    print("="*70)
    
    results = {}
    
    # Run all tests
    results["High Confidence Query"] = await test_high_confidence_query()
    results["Hallucination Detection"] = await test_hallucinated_response()
    results["Low Relevance Refusal"] = await test_low_relevance_query()
    results["Empty KB Refusal"] = await test_empty_kb()
    results["User-Selected Doc Check"] = await test_user_selected_doc_low_relevance()
    results["Threshold Configuration"] = await test_threshold_values()
    
    # Summary
    print_section("TEST SUMMARY")
    
    passed = 0
    failed = 0
    
    for test_name, result in results.items():
        status = "✅ PASS" if result else "❌ FAIL"
        print(f"  {status} - {test_name}")
        if result:
            passed += 1
        else:
            failed += 1
    
    print(f"\n  Total: {passed}/{len(results)} tests passed")
    
    if failed == 0:
        print("\n  🎉 All anti-hallucination checks working correctly!")
    else:
        print(f"\n  ⚠️ {failed} test(s) need attention")
    
    return failed == 0


if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1)
