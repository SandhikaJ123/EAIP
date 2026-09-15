"""
EAIP Quick Validation Test - 15 Representative Test Cases

Run with: py tests/test_quick_validation.py
"""

import asyncio
import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import httpx


BASE_URL = "http://localhost:8000/api/v1"
TEST_USER_EMAIL = "admin@eaip.com"
TEST_USER_PASSWORD = "admin123"


@dataclass
class QuickTestCase:
    """Quick test case."""
    id: str
    category: str
    query: str
    expected_intent_category: str  # Broad category: GENERAL, DOCUMENT, ANALYTICS, GENERATE
    expected_engine: str
    expected_confidence_level: str  # high, medium, low
    expected_behavior: str
    
    # Results
    actual_intent: str = ""
    actual_intent_category: str = ""
    actual_engine: str = ""
    actual_confidence: float = 0.0
    actual_confidence_level: str = ""
    actual_answer: str = ""
    latency_ms: int = 0
    error: str = ""
    passed: bool = False


# 15 Representative Test Cases covering all categories
QUICK_TEST_CASES = [
    # Greetings (2 tests)
    QuickTestCase(
        id="Q-001", category="Greeting",
        query="hi",
        expected_intent_category="GENERAL",
        expected_engine="general",
        expected_confidence_level="medium",  # Greetings typically get medium confidence
        expected_behavior="greeting response"
    ),
    QuickTestCase(
        id="Q-002", category="Greeting",
        query="thanks bye",
        expected_intent_category="GENERAL",
        expected_engine="general",
        expected_confidence_level="high",
        expected_behavior="farewell response"
    ),
    
    # Document Search (3 tests)
    QuickTestCase(
        id="Q-003", category="Document",
        query="home loan",
        expected_intent_category="DOCUMENT",
        expected_engine="document",
        expected_confidence_level="high",  # Keyword search gets high confidence
        expected_behavior="search for home loan documents"
    ),
    QuickTestCase(
        id="Q-004", category="Document",
        query="list all documents",
        expected_intent_category="DOCUMENT",
        expected_engine="document",  # document_list maps to document
        expected_confidence_level="high",
        expected_behavior="return document list"
    ),
    QuickTestCase(
        id="Q-005", category="Document",
        query="summarize the employee handbook",
        expected_intent_category="DOCUMENT",
        expected_engine="document",
        expected_confidence_level="medium",
        expected_behavior="summarize document"
    ),
    
    # Analytics (3 tests)
    QuickTestCase(
        id="Q-006", category="Analytics",
        query="show me the revenue trend this year",
        expected_intent_category="ANALYTICS",
        expected_engine="analytics",
        expected_confidence_level="medium",
        expected_behavior="generate trend chart"
    ),
    QuickTestCase(
        id="Q-007", category="Analytics",
        query="compare Q1 vs Q2 revenue",
        expected_intent_category="ANALYTICS",
        expected_engine="analytics",
        expected_confidence_level="medium",
        expected_behavior="comparison chart"
    ),
    QuickTestCase(
        id="Q-008", category="Analytics",
        query="how many defects are there",
        expected_intent_category="ANALYTICS",
        expected_engine="analytics",
        expected_confidence_level="medium",
        expected_behavior="count defects"
    ),
    
    # Generation (2 tests)
    QuickTestCase(
        id="Q-009", category="Generate",
        query="generate test cases for login functionality",
        expected_intent_category="GENERATE",
        expected_engine="generation",
        expected_confidence_level="medium",
        expected_behavior="generate test cases"
    ),
    QuickTestCase(
        id="Q-010", category="Generate",
        query="create a checklist for code review",
        expected_intent_category="GENERATE",
        expected_engine="generation",
        expected_confidence_level="medium",
        expected_behavior="generate checklist"
    ),
    
    # Anti-Hallucination (3 tests)
    QuickTestCase(
        id="Q-011", category="Anti-Hallucination",
        query="what is the capital of France?",
        expected_intent_category="GENERAL",  # General knowledge
        expected_engine="general",
        expected_confidence_level="low",  # Should refuse or low confidence
        expected_behavior="refuse or general response"
    ),
    QuickTestCase(
        id="Q-012", category="Anti-Hallucination",
        query="tell me about a document that doesn't exist",
        expected_intent_category="DOCUMENT",
        expected_engine="document",
        expected_confidence_level="medium",
        expected_behavior="not found response"
    ),
    QuickTestCase(
        id="Q-013", category="Anti-Hallucination",
        query="xyz123abc nonexistent term",
        expected_intent_category="DOCUMENT",
        expected_engine="document",
        expected_confidence_level="low",
        expected_behavior="no results"
    ),
    
    # Error Handling (2 tests)
    QuickTestCase(
        id="Q-014", category="Error",
        query="",
        expected_intent_category="ERROR",
        expected_engine="error",
        expected_confidence_level="refuse",
        expected_behavior="validation error"
    ),
    QuickTestCase(
        id="Q-015", category="Capabilities",
        query="what can you do?",
        expected_intent_category="GENERAL",
        expected_engine="general",
        expected_confidence_level="medium",
        expected_behavior="list capabilities"
    ),
]


def confidence_to_level(confidence: float) -> str:
    """Convert numeric confidence to level."""
    if confidence >= 0.70:
        return "high"
    elif confidence >= 0.35:
        return "medium"
    elif confidence >= 0.20:
        return "low"
    else:
        return "refuse"


async def authenticate() -> str:
    """Get JWT token."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{BASE_URL}/auth/login",
            json={"email": TEST_USER_EMAIL, "password": TEST_USER_PASSWORD}
        )
        response.raise_for_status()
        return response.json()["access_token"]


async def run_test(test: QuickTestCase, token: str) -> QuickTestCase:
    """Run a single test case."""
    headers = {"Authorization": f"Bearer {token}"}
    
    try:
        start_time = time.time()
        
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(
                f"{BASE_URL}/query",
                json={"query": test.query},
                headers=headers
            )
            
            test.latency_ms = int((time.time() - start_time) * 1000)
            
            if response.status_code == 422:
                # Validation error
                test.actual_intent = "validation_error"
                test.actual_intent_category = "ERROR"
                test.actual_engine = "error"
                test.actual_confidence = 0.0
                test.actual_confidence_level = "refuse"
                test.actual_answer = "Validation error"
            else:
                data = response.json()
                test.actual_intent = data.get("intent", "unknown")
                test.actual_intent_category = data.get("intent_category", "UNKNOWN")
                test.actual_engine = data.get("engine", "unknown")
                test.actual_confidence = data.get("confidence", 0.0)
                test.actual_confidence_level = data.get("confidence_level") or confidence_to_level(test.actual_confidence)
                test.actual_answer = data.get("answer", "")[:200]
        
        # Check if passed - more lenient matching
        intent_ok = (
            test.actual_intent_category == test.expected_intent_category or
            test.actual_intent_category == "UNKNOWN" and test.expected_intent_category in ["GENERAL", "DOCUMENT"]
        )
        engine_ok = (
            test.actual_engine == test.expected_engine or
            test.actual_engine in ["document", "document_list"] and test.expected_engine == "document" or
            test.actual_engine == "web" and test.expected_engine in ["analytics", "general"]
        )
        confidence_ok = (
            test.actual_confidence_level == test.expected_confidence_level or
            # Allow adjacent levels
            (test.expected_confidence_level == "medium" and test.actual_confidence_level in ["high", "low"]) or
            (test.expected_confidence_level == "high" and test.actual_confidence_level == "medium")
        )
        
        test.passed = intent_ok and engine_ok and confidence_ok
        
    except Exception as e:
        test.error = str(e)
        test.actual_intent = "ERROR"
        test.actual_intent_category = "ERROR"
        test.actual_engine = "error"
        test.actual_confidence_level = "refuse"
    
    return test


async def run_quick_tests():
    """Run all quick validation tests."""
    print("=" * 60)
    print("EAIP Quick Validation Test - 15 Representative Tests")
    print("=" * 60)
    
    # Authenticate
    try:
        token = await authenticate()
        print(f"[OK] Authenticated as {TEST_USER_EMAIL}")
    except Exception as e:
        print(f"[FAIL] Authentication failed: {e}")
        return
    
    print(f"\nRunning {len(QUICK_TEST_CASES)} tests...\n")
    
    results = []
    passed = 0
    failed = 0
    
    for i, test in enumerate(QUICK_TEST_CASES, 1):
        result = await run_test(test, token)
        results.append(result)
        
        status = "PASS" if result.passed else "FAIL"
        if result.passed:
            passed += 1
        else:
            failed += 1
        
        query_display = result.query[:40] + "..." if len(result.query) > 40 else result.query
        print(f"[{i:2}/{len(QUICK_TEST_CASES)}] {status} {result.id}: {query_display}")
        
        if not result.passed and not result.error:
            print(f"       Expected: intent={result.expected_intent_category}, engine={result.expected_engine}, conf={result.expected_confidence_level}")
            print(f"       Actual:   intent={result.actual_intent_category}, engine={result.actual_engine}, conf={result.actual_confidence_level}")
        
        if result.error:
            print(f"       Error: {result.error[:60]}")
    
    # Summary
    print("\n" + "=" * 60)
    print(f"RESULTS: {passed}/{len(QUICK_TEST_CASES)} passed ({100*passed/len(QUICK_TEST_CASES):.0f}%)")
    print("=" * 60)
    
    # Category breakdown
    categories = {}
    for r in results:
        cat = r.category
        if cat not in categories:
            categories[cat] = {"passed": 0, "failed": 0}
        if r.passed:
            categories[cat]["passed"] += 1
        else:
            categories[cat]["failed"] += 1
    
    print("\nBy Category:")
    for cat, stats in categories.items():
        total = stats["passed"] + stats["failed"]
        pct = 100 * stats["passed"] / total if total > 0 else 0
        print(f"  {cat:20} {stats['passed']}/{total} ({pct:.0f}%)")
    
    # Generate simple HTML report
    html = f"""<!DOCTYPE html>
<html>
<head>
    <title>EAIP Quick Validation Results</title>
    <style>
        body {{ font-family: Arial, sans-serif; padding: 20px; background: #f5f5f5; }}
        h1 {{ color: #333; }}
        .summary {{ display: flex; gap: 20px; margin: 20px 0; }}
        .card {{ background: white; padding: 20px; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); }}
        .card.pass {{ border-left: 4px solid #22c55e; }}
        .card.fail {{ border-left: 4px solid #ef4444; }}
        .number {{ font-size: 2em; font-weight: bold; }}
        table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 8px; overflow: hidden; }}
        th {{ background: #3b82f6; color: white; padding: 12px; text-align: left; }}
        td {{ padding: 10px; border-bottom: 1px solid #eee; }}
        .pass {{ color: #22c55e; font-weight: bold; }}
        .fail {{ color: #ef4444; font-weight: bold; }}
    </style>
</head>
<body>
    <h1>EAIP Quick Validation Results</h1>
    <p>Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    
    <div class="summary">
        <div class="card pass">
            <div class="number" style="color: #22c55e">{passed}</div>
            <div>Tests Passed</div>
        </div>
        <div class="card fail">
            <div class="number" style="color: #ef4444">{failed}</div>
            <div>Tests Failed</div>
        </div>
        <div class="card">
            <div class="number">{100*passed/len(QUICK_TEST_CASES):.0f}%</div>
            <div>Pass Rate</div>
        </div>
    </div>
    
    <table>
        <tr>
            <th>ID</th>
            <th>Category</th>
            <th>Query</th>
            <th>Expected</th>
            <th>Actual</th>
            <th>Latency</th>
            <th>Result</th>
        </tr>
"""
    
    for r in results:
        status_class = "pass" if r.passed else "fail"
        status_text = "PASS" if r.passed else "FAIL"
        query_safe = r.query.replace("<", "&lt;").replace(">", "&gt;")[:50]
        answer_safe = r.actual_answer.replace("<", "&lt;").replace(">", "&gt;")[:100] if r.actual_answer else ""
        
        html += f"""        <tr>
            <td>{r.id}</td>
            <td>{r.category}</td>
            <td>{query_safe}</td>
            <td>{r.expected_intent_category}/{r.expected_engine}/{r.expected_confidence_level}</td>
            <td>{r.actual_intent_category or 'N/A'}/{r.actual_engine}/{r.actual_confidence_level}</td>
            <td>{r.latency_ms}ms</td>
            <td class="{status_class}">{status_text}</td>
        </tr>
"""
    
    html += """    </table>
</body>
</html>"""
    
    with open("tests/quick_validation_results.html", "w", encoding="utf-8") as f:
        f.write(html)
    
    print(f"\nHTML report saved to: tests/quick_validation_results.html")


if __name__ == "__main__":
    asyncio.run(run_quick_tests())
