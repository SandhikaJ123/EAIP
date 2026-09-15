"""
EAIP Query Suggestions — Phase 19.

Intelligent query suggestions to improve user experience and KB discovery.

Features:
1. **Autocomplete**: Real-time suggestions as user types
2. **Popular Queries**: Trending questions from query history
3. **Related Queries**: Context-aware suggestions after responses
4. **Starter Prompts**: New user onboarding suggestions
5. **Topic Discovery**: Suggest queries based on KB topics

Example Flow:
    User starts typing: "What is the"
    → Suggestions: ["What is the leave policy?", "What is the interest rate?", ...]
    
    User asks: "Tell me about home loans"
    → Follow-ups: ["What are the eligibility criteria?", "What documents are needed?"]

Usage:
    from query_suggestions import get_autocomplete, get_popular_queries, get_related_queries
    
    # Autocomplete
    suggestions = await get_autocomplete("what is the", limit=5)
    
    # Popular queries
    trending = await get_popular_queries(days=7, limit=10)
    
    # Related queries after response
    related = await get_related_queries(query, response, sources)
"""

import asyncio
import hashlib
import logging
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Optional

import structlog

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Minimum characters before showing autocomplete
MIN_AUTOCOMPLETE_LENGTH = 3

# Maximum suggestions to return
DEFAULT_SUGGESTION_LIMIT = 5

# Cache TTL for suggestions (seconds)
SUGGESTION_CACHE_TTL = 300  # 5 minutes

# Popular query minimum count threshold
POPULAR_QUERY_MIN_COUNT = 2


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class QuerySuggestion:
    """A query suggestion with metadata."""
    
    text: str
    score: float = 0.0
    source: str = "kb"  # "kb", "history", "generated", "starter"
    category: Optional[str] = None
    doc_count: int = 0
    
    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "score": round(self.score, 3),
            "source": self.source,
            "category": self.category,
            "doc_count": self.doc_count,
        }


@dataclass
class SuggestionIndex:
    """In-memory index for fast autocomplete."""
    
    # Prefix -> list of (query, score)
    prefix_index: dict[str, list[tuple[str, float]]] = field(default_factory=dict)
    
    # Topic -> sample queries
    topic_queries: dict[str, list[str]] = field(default_factory=dict)
    
    # Document categories/topics
    doc_topics: list[str] = field(default_factory=list)
    
    # Entities extracted from KB
    entities: dict[str, list[str]] = field(default_factory=dict)  # type -> names
    
    # Last update time
    last_updated: float = 0.0
    
    def is_stale(self, max_age: float = 3600) -> bool:
        """Check if index needs refresh."""
        return time.time() - self.last_updated > max_age


# ═══════════════════════════════════════════════════════════════════════════════
# STARTER PROMPTS
# ═══════════════════════════════════════════════════════════════════════════════

# Default starter prompts for new users
STARTER_PROMPTS = [
    QuerySuggestion("What documents are available?", 1.0, "starter", "discovery"),
    QuerySuggestion("Show me the most recent policies", 0.95, "starter", "discovery"),
    QuerySuggestion("What topics can you help with?", 0.9, "starter", "discovery"),
    QuerySuggestion("Search for loan information", 0.85, "starter", "banking"),
    QuerySuggestion("Summarize a document", 0.8, "starter", "action"),
]

# Domain-specific starter prompts
BANKING_STARTERS = [
    QuerySuggestion("What are the home loan eligibility criteria?", 1.0, "starter", "loans"),
    QuerySuggestion("Compare fixed vs floating interest rates", 0.95, "starter", "loans"),
    QuerySuggestion("What documents are needed for KYC?", 0.9, "starter", "compliance"),
    QuerySuggestion("Explain the loan approval process", 0.85, "starter", "process"),
]


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY TEMPLATES
# ═══════════════════════════════════════════════════════════════════════════════

# Templates for generating related queries
RELATED_QUERY_TEMPLATES = {
    "loan": [
        "What are the eligibility criteria for {topic}?",
        "What documents are required for {topic}?",
        "What is the interest rate for {topic}?",
        "How long does {topic} approval take?",
        "What is the maximum amount for {topic}?",
    ],
    "policy": [
        "What are the key points of the {topic}?",
        "Who does the {topic} apply to?",
        "When was the {topic} last updated?",
        "What are the exceptions to the {topic}?",
    ],
    "process": [
        "What are the steps for {topic}?",
        "How long does {topic} take?",
        "Who needs to approve {topic}?",
        "What are the requirements for {topic}?",
    ],
    "default": [
        "Tell me more about {topic}",
        "What are the details of {topic}?",
        "Are there any exceptions for {topic}?",
        "What is the timeline for {topic}?",
    ],
}


# ═══════════════════════════════════════════════════════════════════════════════
# AUTOCOMPLETE INDEX
# ═══════════════════════════════════════════════════════════════════════════════

# Global suggestion index
_suggestion_index: Optional[SuggestionIndex] = None
_index_lock = asyncio.Lock()


def _normalize_query(query: str) -> str:
    """Normalize query for indexing."""
    # Lowercase, strip, remove extra spaces
    normalized = " ".join(query.lower().strip().split())
    # Remove trailing punctuation
    normalized = normalized.rstrip("?!.")
    return normalized


def _extract_prefixes(text: str, min_len: int = 2) -> list[str]:
    """Extract all prefixes from text for autocomplete."""
    words = text.lower().split()
    prefixes = []
    
    # Single word prefixes
    for word in words:
        for i in range(min_len, len(word) + 1):
            prefixes.append(word[:i])
    
    # Multi-word prefixes
    for i in range(len(words)):
        phrase = " ".join(words[:i+1])
        for j in range(min_len, len(phrase) + 1):
            if phrase[:j].endswith(" "):
                continue
            prefixes.append(phrase[:j])
    
    return prefixes


async def build_suggestion_index(db_session=None) -> SuggestionIndex:
    """
    Build the autocomplete index from KB content and query history.
    
    Sources:
    1. Document titles and topics
    2. Entity names from documents
    3. Historical queries
    4. Predefined common queries
    """
    global _suggestion_index
    
    async with _index_lock:
        index = SuggestionIndex()
        
        # ═══════════════════════════════════════════════════════════════════════
        # 1. Index document titles/topics
        # ═══════════════════════════════════════════════════════════════════════
        try:
            from ..db.database import SessionLocal
            from ..db.models import Document
            
            db = db_session or SessionLocal()
            docs = db.query(Document).filter(Document.status == "indexed").all()
            
            for doc in docs:
                # Generate queries from document title
                title = doc.title or ""
                if title:
                    # "What is in {title}?"
                    query = f"What is in {title}?"
                    _add_to_prefix_index(index, query, 0.8)
                    
                    # "Summarize {title}"
                    query = f"Summarize {title}"
                    _add_to_prefix_index(index, query, 0.7)
                
                # Track departments as topics
                dept = doc.department
                if dept:
                    if dept not in index.topic_queries:
                        index.topic_queries[dept] = []
                    index.doc_topics.append(dept)
            
            if not db_session:
                db.close()
                
        except Exception as e:
            logger.warning("failed_to_index_documents", error=str(e))
        
        # ═══════════════════════════════════════════════════════════════════════
        # 2. Index historical queries
        # ═══════════════════════════════════════════════════════════════════════
        try:
            from ..db.database import SessionLocal
            from ..db.models import QueryLog
            
            db = db_session or SessionLocal()
            
            # Get recent successful queries
            recent_queries = db.query(QueryLog.query_text).filter(
                QueryLog.response_type != "error"
            ).order_by(QueryLog.created_at.desc()).limit(1000).all()
            
            # Count query frequencies
            query_counts = Counter()
            for (query_text,) in recent_queries:
                normalized = _normalize_query(query_text)
                if len(normalized) > 10:  # Skip very short queries
                    query_counts[normalized] += 1
            
            # Add popular queries to index
            for query, count in query_counts.most_common(100):
                if count >= POPULAR_QUERY_MIN_COUNT:
                    score = min(1.0, 0.5 + (count / 20))  # Scale by frequency
                    _add_to_prefix_index(index, query, score, source="history")
            
            if not db_session:
                db.close()
                
        except Exception as e:
            logger.warning("failed_to_index_queries", error=str(e))
        
        # ═══════════════════════════════════════════════════════════════════════
        # 3. Add common query patterns
        # ═══════════════════════════════════════════════════════════════════════
        common_patterns = [
            ("what is", 0.9),
            ("how to", 0.9),
            ("what are", 0.85),
            ("explain", 0.8),
            ("compare", 0.8),
            ("summarize", 0.75),
            ("list all", 0.75),
            ("show me", 0.7),
        ]
        
        for pattern, score in common_patterns:
            _add_to_prefix_index(index, pattern, score, source="pattern")
        
        index.last_updated = time.time()
        _suggestion_index = index
        
        logger.info(
            "suggestion_index_built",
            prefix_count=len(index.prefix_index),
            topic_count=len(index.topic_queries),
        )
        
        return index


def _add_to_prefix_index(
    index: SuggestionIndex,
    query: str,
    score: float,
    source: str = "kb",
) -> None:
    """Add a query to the prefix index."""
    normalized = _normalize_query(query)
    prefixes = _extract_prefixes(normalized, min_len=MIN_AUTOCOMPLETE_LENGTH)
    
    for prefix in prefixes:
        if prefix not in index.prefix_index:
            index.prefix_index[prefix] = []
        
        # Check if query already exists
        existing = [q for q, _ in index.prefix_index[prefix] if q == query]
        if not existing:
            index.prefix_index[prefix].append((query, score))
            
            # Keep sorted by score, limit to top 20
            index.prefix_index[prefix].sort(key=lambda x: x[1], reverse=True)
            index.prefix_index[prefix] = index.prefix_index[prefix][:20]


def get_suggestion_index() -> SuggestionIndex:
    """Get the global suggestion index."""
    global _suggestion_index
    if _suggestion_index is None:
        _suggestion_index = SuggestionIndex()
    return _suggestion_index


# ═══════════════════════════════════════════════════════════════════════════════
# AUTOCOMPLETE
# ═══════════════════════════════════════════════════════════════════════════════


async def get_autocomplete(
    prefix: str,
    limit: int = DEFAULT_SUGGESTION_LIMIT,
    include_starters: bool = True,
) -> list[QuerySuggestion]:
    """
    Get autocomplete suggestions for a partial query.
    
    Args:
        prefix: Partial query text
        limit: Maximum suggestions to return
        include_starters: Include starter prompts for short prefixes
    
    Returns:
        List of QuerySuggestion objects
    """
    prefix = prefix.strip().lower()
    
    # Return starters for very short input
    if len(prefix) < MIN_AUTOCOMPLETE_LENGTH:
        if include_starters:
            return STARTER_PROMPTS[:limit]
        return []
    
    # Get or build index
    index = get_suggestion_index()
    
    # Build index if empty (first time) - wait for it
    if not index.prefix_index:
        index = await build_suggestion_index()
    elif index.is_stale():
        # Refresh in background for performance
        asyncio.create_task(build_suggestion_index())
    
    # Look up prefix
    suggestions = []
    
    if prefix in index.prefix_index:
        for query, score in index.prefix_index[prefix][:limit * 2]:
            suggestions.append(QuerySuggestion(
                text=query,
                score=score,
                source="kb",
            ))
    
    # Also try word-by-word prefix matching
    if len(suggestions) < limit:
        for key, entries in index.prefix_index.items():
            if key.startswith(prefix) and key != prefix:
                for query, score in entries[:3]:
                    if not any(s.text == query for s in suggestions):
                        suggestions.append(QuerySuggestion(
                            text=query,
                            score=score * 0.9,  # Slightly lower score
                            source="kb",
                        ))
    
    # Sort by score and limit
    suggestions.sort(key=lambda x: x.score, reverse=True)
    return suggestions[:limit]


# ═══════════════════════════════════════════════════════════════════════════════
# POPULAR QUERIES
# ═══════════════════════════════════════════════════════════════════════════════


async def get_popular_queries(
    days: int = 7,
    limit: int = 10,
    department: Optional[str] = None,
) -> list[QuerySuggestion]:
    """
    Get popular/trending queries from history.
    
    Args:
        days: Look back period
        limit: Maximum queries to return
        department: Filter by department
    
    Returns:
        List of popular queries
    """
    try:
        from ..db.database import SessionLocal
        from ..db.models import QueryLog
        from datetime import datetime, timedelta
        
        db = SessionLocal()
        
        cutoff = datetime.utcnow() - timedelta(days=days)
        
        query = db.query(QueryLog.query_text).filter(
            QueryLog.created_at >= cutoff,
            QueryLog.response_type != "error",
        )
        
        if department:
            query = query.filter(QueryLog.department == department)
        
        recent = query.all()
        db.close()
        
        # Count and normalize
        counts = Counter()
        for (text,) in recent:
            normalized = _normalize_query(text)
            if len(normalized) > 10:
                counts[normalized] += 1
        
        # Convert to suggestions
        suggestions = []
        for query_text, count in counts.most_common(limit):
            if count >= POPULAR_QUERY_MIN_COUNT:
                suggestions.append(QuerySuggestion(
                    text=query_text,
                    score=min(1.0, count / 10),
                    source="history",
                    category="popular",
                ))
        
        return suggestions
        
    except Exception as e:
        logger.warning("failed_to_get_popular_queries", error=str(e))
        return []


# ═══════════════════════════════════════════════════════════════════════════════
# RELATED QUERIES
# ═══════════════════════════════════════════════════════════════════════════════


async def get_related_queries(
    query: str,
    response: Optional[str] = None,
    sources: Optional[list[dict]] = None,
    limit: int = 3,
) -> list[QuerySuggestion]:
    """
    Generate related query suggestions based on current query/response.
    
    Uses:
    1. Topic extraction from query/response
    2. Template-based generation
    3. Source document analysis
    
    Args:
        query: User's query
        response: LLM response (optional)
        sources: Retrieved source chunks (optional)
        limit: Maximum suggestions
    
    Returns:
        Related query suggestions
    """
    suggestions = []
    
    # Extract topic from query
    topic = _extract_topic(query)
    
    # Determine category for template selection
    category = _detect_category(query)
    templates = RELATED_QUERY_TEMPLATES.get(category, RELATED_QUERY_TEMPLATES["default"])
    
    # Generate from templates
    for template in templates[:limit + 2]:
        text = template.format(topic=topic)
        if text.lower() != query.lower():  # Don't suggest same query
            suggestions.append(QuerySuggestion(
                text=text,
                score=0.8,
                source="generated",
                category=category,
            ))
    
    # Add source-based suggestions
    if sources:
        doc_names = set()
        for src in sources[:3]:
            doc_name = src.get("doc_name", "")
            if doc_name and doc_name not in doc_names:
                doc_names.add(doc_name)
                suggestions.append(QuerySuggestion(
                    text=f"What else is in {doc_name}?",
                    score=0.7,
                    source="generated",
                    category="explore",
                ))
    
    # Deduplicate and limit
    seen = set()
    unique = []
    for s in suggestions:
        if s.text.lower() not in seen:
            seen.add(s.text.lower())
            unique.append(s)
    
    return unique[:limit]


def _extract_topic(query: str) -> str:
    """Extract main topic from query."""
    # Remove common question words
    stopwords = {
        "what", "is", "the", "a", "an", "how", "do", "does", "can", "i",
        "tell", "me", "about", "explain", "show", "list", "all", "are",
        "there", "any", "for", "to", "of", "in", "on", "with", "my",
    }
    
    words = query.lower().strip("?!.").split()
    topic_words = [w for w in words if w not in stopwords]
    
    return " ".join(topic_words) if topic_words else query


def _detect_category(query: str) -> str:
    """Detect query category for template selection."""
    query_lower = query.lower()
    
    if any(w in query_lower for w in ["loan", "interest", "borrow", "mortgage"]):
        return "loan"
    elif any(w in query_lower for w in ["policy", "rule", "guideline"]):
        return "policy"
    elif any(w in query_lower for w in ["process", "procedure", "step", "how to"]):
        return "process"
    
    return "default"


# ═══════════════════════════════════════════════════════════════════════════════
# STARTER SUGGESTIONS
# ═══════════════════════════════════════════════════════════════════════════════


async def get_starter_suggestions(
    department: Optional[str] = None,
    limit: int = 5,
) -> list[QuerySuggestion]:
    """
    Get starter suggestions for new conversations.
    
    Combines:
    1. Generic starters
    2. Domain-specific starters
    3. Recent popular queries
    
    Args:
        department: User's department for personalization
        limit: Maximum suggestions
    
    Returns:
        Starter query suggestions
    """
    suggestions = []
    
    # Add generic starters
    suggestions.extend(STARTER_PROMPTS[:2])
    
    # Add domain starters if banking context detected
    # (Could be expanded based on department or org settings)
    suggestions.extend(BANKING_STARTERS[:2])
    
    # Add recent popular queries
    popular = await get_popular_queries(days=7, limit=2, department=department)
    suggestions.extend(popular)
    
    # Deduplicate and limit
    seen = set()
    unique = []
    for s in suggestions:
        text_lower = s.text.lower()
        if text_lower not in seen:
            seen.add(text_lower)
            unique.append(s)
    
    return unique[:limit]


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    "QuerySuggestion",
    "get_autocomplete",
    "get_popular_queries",
    "get_related_queries",
    "get_starter_suggestions",
    "build_suggestion_index",
]
