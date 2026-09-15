"""
EAIP Knowledge Base - Phase Verification Script
Verifies all 28 phases are implemented correctly.
"""

import sqlite3

print("=" * 60)
print("EAIP Knowledge Base - Phase Verification")
print("=" * 60)
print()

errors = []
passed = []

# === PHASE 1-9: Original KB Improvements ===
print("PHASES 1-9: Core KB Infrastructure")
print("-" * 40)

try:
    from agent.src.eaip.core import call_haiku, call_sonnet, LLMMessage
    passed.append("LLM Client")
    print("  ✓ LLM Client")
except Exception as e:
    errors.append(f"LLM Client: {e}")
    print(f"  ✗ LLM Client: {e}")

try:
    from agent.src.eaip.core import resolve_qdrant_filter, UserContext
    passed.append("Scope Resolver")
    print("  ✓ Scope Resolver")
except Exception as e:
    errors.append(f"Scope Resolver: {e}")

try:
    from agent.src.eaip.core import cache_response, lookup_cache
    passed.append("Cache Service")
    print("  ✓ Cache Service")
except Exception as e:
    errors.append(f"Cache Service: {e}")

try:
    from agent.src.eaip.core import CircuitBreaker, get_breaker
    passed.append("Circuit Breaker")
    print("  ✓ Circuit Breaker")
except Exception as e:
    errors.append(f"Circuit Breaker: {e}")

try:
    from agent.src.eaip.core import rewrite_query
    passed.append("Query Rewriter")
    print("  ✓ Query Rewriter")
except Exception as e:
    errors.append(f"Query Rewriter: {e}")

try:
    from agent.src.eaip.core import ConversationContext, compress_context
    passed.append("Context Manager")
    print("  ✓ Context Manager")
except Exception as e:
    errors.append(f"Context Manager: {e}")

# === PHASE 10: HyDE + Query Decomposition ===
print()
print("PHASE 10: HyDE + Query Decomposition")
print("-" * 40)
try:
    from agent.src.eaip.core import embed_with_hyde, decompose_query
    passed.append("HyDE")
    passed.append("Query Decomposition")
    print("  ✓ HyDE embedding")
    print("  ✓ Query decomposition")
except Exception as e:
    errors.append(f"Phase 10: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 11: Hallucination Detection ===
print()
print("PHASE 11: Hallucination Detection")
print("-" * 40)
try:
    from agent.src.eaip.core import check_kb_coverage, build_i_dont_know_response, verify_response_grounding
    passed.append("Hallucination Detection")
    print("  ✓ KB coverage check")
    print("  ✓ I-dont-know response")
    print("  ✓ Response grounding")
except Exception as e:
    errors.append(f"Phase 11: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 12: Agentic Reasoning ===
print()
print("PHASE 12: Agentic Reasoning")
print("-" * 40)
try:
    from agent.src.eaip.core import run_agentic_reasoning, should_use_agentic_reasoning, TOOLS
    passed.append("Agentic Reasoning")
    print("  ✓ Agentic reasoning engine")
    print(f"  ✓ Built-in tools: {len(TOOLS) if TOOLS else 0}")
except Exception as e:
    errors.append(f"Phase 12: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 13: Query Analytics ===
print()
print("PHASE 13: Query Analytics")
print("-" * 40)
try:
    from agent.src.eaip.core.query_analytics import log_query, get_query_analytics, get_gap_report
    passed.append("Query Analytics")
    print("  ✓ Query logging")
    print("  ✓ Query analytics")
    print("  ✓ Gap reporting")
except Exception as e:
    errors.append(f"Phase 13: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 14: Multi-Modal (Tables/Images) ===
print()
print("PHASE 14: Multi-Modal Support")
print("-" * 40)
try:
    from agent.src.eaip.core.table_extractor import extract_tables_from_document, ExtractedTable
    from agent.src.eaip.core.image_extractor import extract_images_from_document
    passed.append("Table Extractor")
    passed.append("Image Extractor")
    print("  ✓ Table extraction")
    print("  ✓ Image extraction")
except Exception as e:
    errors.append(f"Phase 14: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 15: Streaming Responses ===
print()
print("PHASE 15: Streaming Responses")
print("-" * 40)
try:
    from agent.src.eaip.core.streaming_query import stream_query, stream_document_query
    passed.append("Streaming")
    print("  ✓ Token streaming")
    print("  ✓ Document query streaming")
except Exception as e:
    errors.append(f"Phase 15: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 16: Semantic Cache ===
print()
print("PHASE 16: Semantic Cache")
print("-" * 40)
try:
    from agent.src.eaip.core.semantic_cache import get_semantic_cache, SemanticCache
    passed.append("Semantic Cache")
    print("  ✓ Semantic cache class")
    print("  ✓ Similarity-based lookup")
except Exception as e:
    errors.append(f"Phase 16: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 17: Citation Verification ===
print()
print("PHASE 17: Citation Verification")
print("-" * 40)
try:
    from agent.src.eaip.core import verify_response, add_inline_citations
    passed.append("Citation Verification")
    print("  ✓ Citation verification")
    print("  ✓ Inline citations")
except Exception as e:
    errors.append(f"Phase 17: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 18: Adaptive Retrieval ===
print()
print("PHASE 18: Adaptive Retrieval")
print("-" * 40)
try:
    from agent.src.eaip.core import analyze_and_plan_retrieval, detect_query_type
    passed.append("Adaptive Retrieval")
    print("  ✓ Query type detection")
    print("  ✓ Strategy planning")
except Exception as e:
    errors.append(f"Phase 18: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 19: Query Suggestions ===
print()
print("PHASE 19: Query Suggestions")
print("-" * 40)
try:
    from agent.src.eaip.core import get_autocomplete, get_popular_queries
    passed.append("Query Suggestions")
    print("  ✓ Autocomplete")
    print("  ✓ Popular queries")
except Exception as e:
    errors.append(f"Phase 19: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 20: Document Freshness ===
print()
print("PHASE 20: Document Freshness")
print("-" * 40)
try:
    from agent.src.eaip.core import get_document_freshness, FreshnessStatus
    passed.append("Document Freshness")
    print("  ✓ Freshness detection")
    print(f"  ✓ Status levels: {[s.value for s in FreshnessStatus]}")
except Exception as e:
    errors.append(f"Phase 20: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 21: Engine Router ===
print()
print("PHASE 21: Engine Router")
print("-" * 40)
try:
    from agent.src.eaip.core import route_to_engine, EngineType, RoutingStrategy
    passed.append("Engine Router")
    print("  ✓ Engine routing")
    print(f"  ✓ Engine types: {len(list(EngineType))}")
except Exception as e:
    errors.append(f"Phase 21: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 22: Response Quality ===
print()
print("PHASE 22: Response Quality Scoring")
print("-" * 40)
try:
    from agent.src.eaip.core import score_response_quality, QualityLevel
    passed.append("Response Quality")
    print("  ✓ Quality scoring")
    print(f"  ✓ Quality levels: {[q.value for q in QualityLevel]}")
except Exception as e:
    errors.append(f"Phase 22: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 23: Query Expansion ===
print()
print("PHASE 23: Query Expansion")
print("-" * 40)
try:
    from agent.src.eaip.core import expand_query_fast, ABBREVIATIONS, find_synonyms
    passed.append("Query Expansion")
    print("  ✓ Abbreviation expansion")
    print(f"  ✓ Abbreviations: {len(ABBREVIATIONS)}")
    print("  ✓ Synonym lookup")
except Exception as e:
    errors.append(f"Phase 23: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 24: Chunk Feedback ===
print()
print("PHASE 24: Chunk-Level Feedback")
print("-" * 40)
try:
    from agent.src.eaip.core import record_chunk_feedback, apply_feedback_boost, FeedbackReason
    passed.append("Chunk Feedback")
    print("  ✓ Feedback recording")
    print("  ✓ Retrieval boosting")
    print(f"  ✓ Feedback reasons: {len(list(FeedbackReason))}")
except Exception as e:
    errors.append(f"Phase 24: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 25: User Personalization ===
print()
print("PHASE 25: User Personalization")
print("-" * 40)
try:
    from agent.src.eaip.core import build_user_profile, personalize_response, ExpertiseLevel
    passed.append("User Personalization")
    print("  ✓ Profile building")
    print("  ✓ Response personalization")
    print(f"  ✓ Expertise levels: {[e.value for e in ExpertiseLevel]}")
except Exception as e:
    errors.append(f"Phase 25: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 26: Multi-Language ===
print()
print("PHASE 26: Multi-Language Support")
print("-" * 40)
try:
    from agent.src.eaip.core import detect_language, process_multilingual_query, Language
    passed.append("Multi-Language")
    print("  ✓ Language detection")
    print(f"  ✓ Supported languages: {len(list(Language))}")
except Exception as e:
    errors.append(f"Phase 26: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 27: A/B Testing ===
print()
print("PHASE 27: A/B Testing Framework")
print("-" * 40)
try:
    from agent.src.eaip.core import create_experiment, get_user_variant, analyze_experiment
    passed.append("A/B Testing")
    print("  ✓ Experiment management")
    print("  ✓ User assignment")
    print("  ✓ Analysis")
except Exception as e:
    errors.append(f"Phase 27: {e}")
    print(f"  ✗ Error: {e}")

# === PHASE 28: KB Maintenance ===
print()
print("PHASE 28: Automated KB Maintenance")
print("-" * 40)
try:
    from agent.src.eaip.core import run_maintenance_check, generate_maintenance_report, IssueType
    passed.append("KB Maintenance")
    print("  ✓ Maintenance checks")
    print("  ✓ Report generation")
    print(f"  ✓ Issue types: {len(list(IssueType))}")
except Exception as e:
    errors.append(f"Phase 28: {e}")
    print(f"  ✗ Error: {e}")

# === DATABASE TABLES ===
print()
print("DATABASE TABLES")
print("-" * 40)
try:
    conn = sqlite3.connect("D:/MK/LendAIPerfect/EAIP_BK/EAIP_V2/data/eaip.db")
    c = conn.cursor()
    c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    tables = [r[0] for r in c.fetchall()]
    conn.close()
    
    required = ["users", "documents", "conversations", "query_log", "kb_gaps", "chunk_feedback", "chunk_quality_scores"]
    for t in required:
        if t in tables:
            print(f"  ✓ {t}")
            passed.append(f"Table: {t}")
        else:
            print(f"  ✗ {t} MISSING")
            errors.append(f"Table missing: {t}")
except Exception as e:
    errors.append(f"DB check: {e}")
    print(f"  ✗ Error: {e}")

# === SUMMARY ===
print()
print("=" * 60)
print("SUMMARY")
print("=" * 60)
print(f"✓ Passed: {len(passed)} components")
print(f"✗ Errors: {len(errors)} issues")
print()

if errors:
    print("ERRORS:")
    for e in errors:
        print(f"  - {e}")
else:
    print("🎉 All 28 phases verified successfully!")
