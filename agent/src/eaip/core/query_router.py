"""
Intelligent Query Router

Routes different query types to optimal retrieval strategies.
Improves efficiency by using specialized approaches for different intents.

Query Types:
- FACTUAL: Specific facts → High-precision vector + rerank
- SUMMARY: Document overviews → Parent chunks, less reranking
- COMPARISON: Multiple docs → Multi-query, aggregate results
- PROCEDURAL: How-to questions → Sequential chunk retrieval
- EXPLORATORY: Open-ended → Broader search, more context
"""

import re
import structlog
from typing import Optional, Literal
from dataclasses import dataclass

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


QueryType = Literal["factual", "summary", "comparison", "procedural", "exploratory", "metadata"]


@dataclass
class RetrievalStrategy:
    """Configuration for a retrieval strategy."""
    query_type: QueryType
    top_k: int
    use_hyde: bool
    use_multi_query: bool
    use_decomposition: bool  # Phase 10: Query decomposition for complex queries
    rerank_method: str  # "cohere", "llm", "hybrid", "none"
    compression_enabled: bool
    parent_retrieval: bool
    vector_weight: float
    bm25_weight: float


# Predefined strategies for each query type
STRATEGIES = {
    "factual": RetrievalStrategy(
        query_type="factual",
        top_k=8,
        use_hyde=True,
        use_multi_query=False,
        use_decomposition=True,  # Phase 10: Enable decomposition for compound factual queries
        rerank_method="cohere",
        compression_enabled=True,
        parent_retrieval=False,
        vector_weight=0.7,
        bm25_weight=0.3,
    ),
    "summary": RetrievalStrategy(
        query_type="summary",
        top_k=15,
        use_hyde=False,
        use_multi_query=False,
        use_decomposition=False,  # Summaries need full context, not sub-queries
        rerank_method="hybrid",
        compression_enabled=False,  # Need full context for summaries
        parent_retrieval=True,
        vector_weight=0.5,
        bm25_weight=0.5,
    ),
    "comparison": RetrievalStrategy(
        query_type="comparison",
        top_k=12,
        use_hyde=False,
        use_multi_query=True,  # Search for each item separately
        use_decomposition=True,  # Phase 10: Decompose comparisons into separate queries
        rerank_method="cohere",
        compression_enabled=True,
        parent_retrieval=False,
        vector_weight=0.6,
        bm25_weight=0.4,
    ),
    "procedural": RetrievalStrategy(
        query_type="procedural",
        top_k=10,
        use_hyde=True,
        use_multi_query=False,
        use_decomposition=True,  # Phase 10: Decompose multi-step procedural queries
        rerank_method="llm",
        compression_enabled=False,  # Steps need full context
        parent_retrieval=True,
        vector_weight=0.65,
        bm25_weight=0.35,
    ),
    "exploratory": RetrievalStrategy(
        query_type="exploratory",
        top_k=15,
        use_hyde=False,
        use_multi_query=True,
        use_decomposition=True,  # Phase 10: Decompose broad exploratory queries
        rerank_method="hybrid",
        compression_enabled=True,
        parent_retrieval=False,
        vector_weight=0.55,
        bm25_weight=0.45,
    ),
    "metadata": RetrievalStrategy(
        query_type="metadata",
        top_k=5,
        use_hyde=False,
        use_multi_query=False,
        use_decomposition=False,  # Metadata queries are typically simple
        rerank_method="none",
        compression_enabled=False,
        parent_retrieval=False,
        vector_weight=0.3,
        bm25_weight=0.7,  # Keywords matter more for metadata
    ),
}


def classify_query_fast(query: str) -> QueryType:
    """
    Fast heuristic classification without LLM.
    
    Uses keyword patterns to determine query type.
    """
    query_lower = query.lower().strip()
    
    # Metadata queries (document existence, listing)
    metadata_patterns = [
        r'^(what|which) (documents?|files?|policies)',
        r'^(list|show|find) (all|the)? ?(documents?|files?|policies)',
        r'available (documents?|policies)',
        r'^do (we|you) have',
        r'^is there a',
    ]
    if any(re.search(p, query_lower) for p in metadata_patterns):
        return "metadata"
    
    # Summary queries
    summary_patterns = [
        r'^summarize', r'^summary of', r'^give me (a |an )?overview',
        r'^what does .+ (say|cover|contain)', r'^what is .+ about',
        r'key points', r'main takeaways', r'executive summary',
    ]
    if any(re.search(p, query_lower) for p in summary_patterns):
        return "summary"
    
    # Comparison queries
    comparison_patterns = [
        r'difference between', r'compare', r'vs\.?', r'versus',
        r'how does .+ differ', r'contrast', r'similarities',
    ]
    if any(re.search(p, query_lower) for p in comparison_patterns):
        return "comparison"
    
    # Procedural queries (how-to)
    procedural_patterns = [
        r'^how (do|can|to|should)', r'^what (are the |is the )?(steps|process|procedure)',
        r'^walk me through', r'^explain how to', r'step by step',
        r'process for', r'procedure to',
    ]
    if any(re.search(p, query_lower) for p in procedural_patterns):
        return "procedural"
    
    # Factual queries (specific questions)
    factual_patterns = [
        r'^what is (the|a)', r'^when (is|was|will)',
        r'^where (is|can|do)', r'^who (is|are|was)',
        r'^how (much|many|long|often)', r'^\d+',
        r'maximum', r'minimum', r'limit', r'deadline',
        r'requirement', r'criteria', r'eligibility',
    ]
    if any(re.search(p, query_lower) for p in factual_patterns):
        return "factual"
    
    # Default to exploratory for complex/open questions
    if len(query.split()) > 15 or query.count('?') > 1:
        return "exploratory"
    
    # Default for most queries
    return "factual"


async def classify_query_with_llm(query: str) -> tuple[QueryType, float]:
    """
    LLM-based query classification for ambiguous cases.
    
    Returns (query_type, cost_in_usd)
    """
    prompt = f"""Classify this search query into exactly ONE category:

Query: "{query}"

Categories:
- FACTUAL: Looking for specific facts, numbers, dates, requirements
- SUMMARY: Wants an overview or summary of a document/topic
- COMPARISON: Comparing multiple items, documents, or concepts
- PROCEDURAL: How-to questions, step-by-step processes
- EXPLORATORY: Open-ended research, broad topic exploration
- METADATA: Asking about what documents exist, document listings

Output only the category name in CAPS:"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(messages, max_tokens=20, temperature=0.0)
        
        response = response.strip().upper()
        
        # Map response to type
        type_map = {
            "FACTUAL": "factual",
            "SUMMARY": "summary",
            "COMPARISON": "comparison",
            "PROCEDURAL": "procedural",
            "EXPLORATORY": "exploratory",
            "METADATA": "metadata",
        }
        
        query_type = type_map.get(response, "factual")
        logger.debug("llm_query_classification", query=query[:50], type=query_type)
        
        return query_type, cost
        
    except Exception as e:
        logger.warning("query_classification_failed", error=str(e))
        return classify_query_fast(query), 0.0


def get_retrieval_strategy(query_type: QueryType) -> RetrievalStrategy:
    """Get the optimal retrieval strategy for a query type."""
    return STRATEGIES.get(query_type, STRATEGIES["factual"])


async def route_query(
    query: str,
    use_llm_classification: bool = False,
) -> tuple[RetrievalStrategy, float]:
    """
    Main routing function.
    
    Analyzes query and returns optimal retrieval strategy.
    
    Args:
        query: User's search query
        use_llm_classification: Whether to use LLM for ambiguous queries
    
    Returns:
        (RetrievalStrategy, cost_in_usd)
    """
    cost = 0.0
    
    # Fast heuristic classification
    query_type = classify_query_fast(query)
    
    # Use LLM for ambiguous cases if enabled
    if use_llm_classification:
        # Only use LLM if heuristic result seems uncertain
        ambiguous_indicators = [
            len(query.split()) > 20,  # Long queries
            query.count('and') > 1,   # Multiple parts
            '?' not in query and len(query) > 50,  # Statement-like
        ]
        
        if any(ambiguous_indicators):
            query_type, cost = await classify_query_with_llm(query)
    
    strategy = get_retrieval_strategy(query_type)
    
    logger.info(
        "query_routed",
        query=query[:50],
        query_type=query_type,
        strategy={
            "top_k": strategy.top_k,
            "use_hyde": strategy.use_hyde,
            "rerank": strategy.rerank_method,
        },
    )
    
    return strategy, cost


def adjust_strategy_for_context(
    strategy: RetrievalStrategy,
    doc_count: int = 0,
    has_cohere: bool = True,
    is_local_mode: bool = False,
    selected_doc_ids: Optional[list[str]] = None,
) -> RetrievalStrategy:
    """
    Adjust strategy based on runtime context.
    
    Phase 18: Enhanced with adaptive retrieval integration.
    
    Args:
        strategy: Base strategy from routing
        doc_count: Number of documents in scope
        has_cohere: Whether Cohere API is available
        is_local_mode: Running in local-only mode
        selected_doc_ids: Documents explicitly selected by user
    """
    # Create a copy to avoid mutating original
    adjusted = RetrievalStrategy(
        query_type=strategy.query_type,
        top_k=strategy.top_k,
        use_hyde=strategy.use_hyde,
        use_multi_query=strategy.use_multi_query,
        use_decomposition=strategy.use_decomposition,
        rerank_method=strategy.rerank_method,
        compression_enabled=strategy.compression_enabled,
        parent_retrieval=strategy.parent_retrieval,
        vector_weight=strategy.vector_weight,
        bm25_weight=strategy.bm25_weight,
    )
    
    # Adjust for document count
    if doc_count == 1:
        # Single document - reduce top_k, disable multi-query
        adjusted.top_k = min(adjusted.top_k, 8)
        adjusted.use_multi_query = False
    elif doc_count < 5:
        adjusted.top_k = min(adjusted.top_k, 10)
    
    # Phase 18: Adjust for selected documents (deeper search within selected)
    if selected_doc_ids:
        num_selected = len(selected_doc_ids)
        if num_selected == 1:
            # Single doc selected - comprehensive search within it
            adjusted.top_k = max(adjusted.top_k, 10)
            adjusted.parent_retrieval = True
        elif num_selected <= 3:
            # Few docs selected - balanced search
            adjusted.top_k = max(adjusted.top_k, 8)
    
    # Adjust for API availability
    if not has_cohere or is_local_mode:
        if adjusted.rerank_method == "cohere":
            adjusted.rerank_method = "llm"
        adjusted.use_hyde = False  # HyDE adds latency
    
    return adjusted
