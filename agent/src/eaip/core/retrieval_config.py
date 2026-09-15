"""
Retrieval Configuration

Centralized configuration for document retrieval settings.
From AGENT.md §5 and §17 layer 10.

This module defines:
- Adaptive top-K values by intent
- Retrieval thresholds
- Chunk processing limits
"""

from typing import Final

# ═══════════════════════════════════════════════════════════════════════════════
# ADAPTIVE TOP-K BY INTENT (from AGENT.md §5)
# ═══════════════════════════════════════════════════════════════════════════════

TOP_K_BY_INTENT: Final[dict[str, int]] = {
    # Document intelligence intents
    "doc_qa": 3,         # definition / lookup — answer in one chunk
    "doc_summarise": 8,  # summary — full document coverage
    "doc_compare": 6,    # comparison — 6 per doc (12 total)
    "doc_extract": 6,    # extraction — good coverage
    "doc_gap": 8,        # gap analysis — both docs fully
    
    # Content generation intents (need more context)
    "generate_testcases": 10,
    "generate_testplan": 10,
    "generate_draft": 10,
    "generate_checklist": 5,
    
    # Analytics intents (k=0, no Qdrant call)
    "data_query": 0,
    "data_kpi": 0,
    "data_compare": 0,
    "data_trend": 0,
    "data_forecast": 0,
    "data_ageing": 0,
    "data_headcount": 0,
    
    # Default fallback for unknown intents
    "default": 5,
    "unknown": 3,
    "conversational": 0,
}


def get_top_k(intent: str) -> int:
    """
    Get adaptive top-K value for an intent.
    
    Analytics intents return 0 (no Qdrant call needed).
    """
    return TOP_K_BY_INTENT.get(intent, TOP_K_BY_INTENT["default"])


def needs_retrieval(intent: str) -> bool:
    """Check if an intent requires document retrieval."""
    return get_top_k(intent) > 0


# ═══════════════════════════════════════════════════════════════════════════════
# RETRIEVAL THRESHOLDS
# ═══════════════════════════════════════════════════════════════════════════════

# Minimum confidence score to include a chunk in response
MIN_RELEVANCE_SCORE: Final[float] = 0.3

# Rerank threshold - chunks below this are dropped
RERANK_THRESHOLD: Final[float] = 0.2

# Maximum chunks to send to reranker
RERANK_INPUT_LIMIT: Final[int] = 25

# Maximum total tokens in retrieved context
MAX_CONTEXT_TOKENS: Final[int] = 8000


# ═══════════════════════════════════════════════════════════════════════════════
# CHUNK PROCESSING
# ═══════════════════════════════════════════════════════════════════════════════

# Target chunk size during ingestion
CHUNK_SIZE: Final[int] = 500  # tokens

# Overlap between adjacent chunks
CHUNK_OVERLAP: Final[int] = 50  # tokens

# Maximum chunks to process from a single document
MAX_CHUNKS_PER_DOC: Final[int] = 100


# ═══════════════════════════════════════════════════════════════════════════════
# HYBRID SEARCH WEIGHTS
# ═══════════════════════════════════════════════════════════════════════════════

# RRF (Reciprocal Rank Fusion) parameter
RRF_K: Final[int] = 60

# Dense search multiplier (oversample for fusion)
DENSE_OVERSAMPLE: Final[float] = 2.0

# Sparse search multiplier
SPARSE_OVERSAMPLE: Final[float] = 2.0

