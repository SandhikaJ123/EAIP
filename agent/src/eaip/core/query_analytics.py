"""
EAIP Query Analytics & Gap Detection — Phase 13.

Provides:
- Query logging for all interactions
- Automatic gap detection from low-confidence responses
- Feedback collection and aggregation
- Analytics dashboard data
- Trend analysis for KB improvement
"""

import hashlib
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import desc, func, Integer
from sqlalchemy.orm import Session

from ..db.models import Document, KBGap, QueryFeedback, QueryLog

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Confidence thresholds for gap detection
GAP_CONFIDENCE_THRESHOLD = 0.35  # Below this → flag as gap
LOW_CONFIDENCE_THRESHOLD = 0.50  # Below this → low confidence warning

# Response types
RESPONSE_TYPE_NORMAL = "normal"
RESPONSE_TYPE_I_DONT_KNOW = "i_dont_know"
RESPONSE_TYPE_LOW_CONFIDENCE = "low_confidence"
RESPONSE_TYPE_ERROR = "error"
RESPONSE_TYPE_AGENTIC = "agentic"


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY LOGGING
# ═══════════════════════════════════════════════════════════════════════════════


def compute_query_hash(query_text: str) -> str:
    """Compute a normalized hash for query grouping/deduplication."""
    # Normalize: lowercase, strip, remove extra whitespace
    normalized = " ".join(query_text.lower().strip().split())
    return hashlib.sha256(normalized.encode()).hexdigest()[:64]


def log_query(
    db: Session,
    *,
    query_text: str,
    user_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    intent: Optional[str] = None,
    department: Optional[str] = None,
    retrieval_confidence: Optional[float] = None,
    grounding_confidence: Optional[float] = None,
    response_type: str = RESPONSE_TYPE_NORMAL,
    latency_ms: Optional[int] = None,
    retrieval_latency_ms: Optional[int] = None,
    llm_latency_ms: Optional[int] = None,
    docs_used: Optional[list[str]] = None,
    chunks_retrieved: int = 0,
    used_agentic: bool = False,
    agentic_steps: int = 0,
    tools_used: Optional[list[str]] = None,
    cost_usd: Optional[float] = None,
    was_rewritten: bool = False,
    rewritten_query: Optional[str] = None,
) -> QueryLog:
    """
    Log a query interaction for analytics.
    
    Args:
        db: Database session
        query_text: The user's query
        user_id: Optional user ID
        conversation_id: Optional conversation ID
        intent: Detected intent (doc_qa, comparison, calculation, etc.)
        department: Detected department context
        retrieval_confidence: RAG retrieval confidence (0-1)
        grounding_confidence: Response grounding confidence (0-1)
        response_type: normal, i_dont_know, low_confidence, error, agentic
        latency_ms: Total response time in milliseconds
        retrieval_latency_ms: RAG retrieval latency
        llm_latency_ms: LLM generation latency
        docs_used: List of document IDs used
        chunks_retrieved: Number of chunks retrieved
        used_agentic: Whether agentic reasoning was used
        agentic_steps: Number of agentic reasoning steps
        tools_used: List of tools used in agentic reasoning
        cost_usd: Estimated cost in USD
        was_rewritten: Phase 14 - Whether query was rewritten for retrieval
        rewritten_query: Phase 14 - The rewritten query (if was_rewritten=True)
        
    Returns:
        The created QueryLog entry
    """
    # Compute query hash for grouping
    query_hash = compute_query_hash(query_text)
    
    # Determine if this should be flagged as a gap
    is_gap = False
    gap_topic = None
    
    # Check for gap indicators
    if response_type == RESPONSE_TYPE_I_DONT_KNOW:
        is_gap = True
        gap_topic = _extract_gap_topic(query_text)
    elif retrieval_confidence is not None and retrieval_confidence < GAP_CONFIDENCE_THRESHOLD:
        is_gap = True
        gap_topic = _extract_gap_topic(query_text)
    elif grounding_confidence is not None and grounding_confidence < GAP_CONFIDENCE_THRESHOLD:
        is_gap = True
        gap_topic = _extract_gap_topic(query_text)
    
    # Create query log entry
    query_log = QueryLog(
        user_id=user_id,
        conversation_id=conversation_id,
        query_text=query_text,
        query_hash=query_hash,
        intent=intent,
        department=department,
        retrieval_confidence=retrieval_confidence,
        grounding_confidence=grounding_confidence,
        response_type=response_type,
        latency_ms=latency_ms,
        retrieval_latency_ms=retrieval_latency_ms,
        llm_latency_ms=llm_latency_ms,
        docs_used=json.dumps(docs_used) if docs_used else None,
        chunks_retrieved=chunks_retrieved,
        used_agentic=used_agentic,
        agentic_steps=agentic_steps,
        tools_used=",".join(tools_used) if tools_used else None,
        cost_usd=cost_usd,
        is_gap=is_gap,
        gap_topic=gap_topic,
        was_rewritten=was_rewritten,
        rewritten_query=rewritten_query,
    )
    
    db.add(query_log)
    db.commit()
    db.refresh(query_log)
    
    # If flagged as gap, update gap tracking
    if is_gap and gap_topic:
        _update_gap_tracking(db, gap_topic, query_text, retrieval_confidence or grounding_confidence, user_id)
    
    logger.debug(f"Logged query: {query_log.id[:8]}... (gap={is_gap})")
    return query_log


def _extract_gap_topic(query_text: str) -> str:
    """Extract a topic string from a query for gap tracking."""
    # Simple extraction: first 200 chars, normalized
    normalized = " ".join(query_text.lower().strip().split())
    return normalized[:200]


def _update_gap_tracking(
    db: Session,
    topic: str,
    query_text: str,
    confidence: Optional[float],
    user_id: Optional[str],
) -> None:
    """
    Update KB gap tracking when a gap is detected.
    Groups similar gaps and tracks frequency.
    """
    # Check for existing gap with similar topic
    existing_gap = db.query(KBGap).filter(KBGap.topic == topic).first()
    
    if existing_gap:
        # Update existing gap
        existing_gap.query_count += 1
        existing_gap.last_seen = datetime.utcnow()
        
        # Update sample queries (keep last 10)
        samples = json.loads(existing_gap.sample_queries or "[]")
        if query_text not in samples:
            samples.append(query_text)
            samples = samples[-10:]  # Keep last 10
            existing_gap.sample_queries = json.dumps(samples)
        
        # Track unique users
        # Note: Simplified - in production would track user_ids properly
        if user_id:
            existing_gap.unique_users = min(existing_gap.unique_users + 1, 1000)
        
        # Update average confidence
        if confidence is not None:
            old_avg = float(existing_gap.avg_confidence or 0.5)  # Convert Decimal to float
            new_avg = (old_avg * (existing_gap.query_count - 1) + confidence) / existing_gap.query_count
            existing_gap.avg_confidence = new_avg
        
        # Auto-escalate priority based on frequency
        if existing_gap.query_count >= 50 and existing_gap.priority != "critical":
            existing_gap.priority = "critical"
        elif existing_gap.query_count >= 20 and existing_gap.priority == "low":
            existing_gap.priority = "high"
        elif existing_gap.query_count >= 10 and existing_gap.priority == "low":
            existing_gap.priority = "medium"
        
        db.commit()
    else:
        # Create new gap entry
        new_gap = KBGap(
            topic=topic,
            description=f"Auto-detected gap from query: {query_text[:100]}...",
            sample_queries=json.dumps([query_text]),
            query_count=1,
            unique_users=1 if user_id else 0,
            avg_confidence=confidence,
            status="new",
            priority="low",
        )
        db.add(new_gap)
        db.commit()
        logger.info(f"New KB gap detected: {topic[:50]}...")


# ═══════════════════════════════════════════════════════════════════════════════
# FEEDBACK COLLECTION
# ═══════════════════════════════════════════════════════════════════════════════


def submit_feedback(
    db: Session,
    *,
    query_log_id: str,
    rating: int,
    user_id: Optional[str] = None,
    feedback_text: Optional[str] = None,
    feedback_type: Optional[str] = None,
) -> QueryFeedback:
    """
    Submit user feedback for a query response.
    
    Args:
        db: Database session
        query_log_id: ID of the query log entry
        rating: -1 (negative), 0 (neutral), 1 (positive)
        user_id: Optional user ID
        feedback_text: Optional detailed feedback
        feedback_type: Optional type: wrong_answer, missing_info, outdated, helpful, etc.
        
    Returns:
        The created QueryFeedback entry
    """
    if rating not in (-1, 0, 1):
        raise ValueError("Rating must be -1, 0, or 1")
    
    feedback = QueryFeedback(
        query_log_id=query_log_id,
        user_id=user_id,
        rating=rating,
        feedback_text=feedback_text,
        feedback_type=feedback_type,
    )
    
    db.add(feedback)
    db.commit()
    db.refresh(feedback)
    
    # If negative feedback, may indicate a gap
    if rating == -1 and feedback_type in ("wrong_answer", "missing_info", "outdated"):
        query_log = db.query(QueryLog).filter(QueryLog.id == query_log_id).first()
        if query_log and not query_log.is_gap:
            # Mark as gap and track
            query_log.is_gap = True
            query_log.gap_topic = _extract_gap_topic(query_log.query_text)
            db.commit()
            _update_gap_tracking(
                db,
                query_log.gap_topic,
                query_log.query_text,
                query_log.retrieval_confidence,
                user_id,
            )
    
    logger.debug(f"Feedback submitted: {feedback.id[:8]}... (rating={rating})")
    return feedback


def resolve_feedback(
    db: Session,
    feedback_id: str,
    resolved_by: str,
    resolution_notes: Optional[str] = None,
) -> QueryFeedback:
    """Mark feedback as resolved."""
    feedback = db.query(QueryFeedback).filter(QueryFeedback.id == feedback_id).first()
    if not feedback:
        raise ValueError(f"Feedback not found: {feedback_id}")
    
    feedback.is_resolved = True
    feedback.resolved_by = resolved_by
    feedback.resolution_notes = resolution_notes
    feedback.resolved_at = datetime.utcnow()
    db.commit()
    
    return feedback


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS QUERIES
# ═══════════════════════════════════════════════════════════════════════════════


def get_query_analytics(
    db: Session,
    days: int = 7,
    user_id: Optional[str] = None,
) -> dict[str, Any]:
    """
    Get aggregated query analytics for dashboard.
    
    Args:
        db: Database session
        days: Number of days to analyze
        user_id: Optional user filter
        
    Returns:
        Analytics summary dictionary
    """
    cutoff = datetime.utcnow() - timedelta(days=days)
    
    # Base query
    base_query = db.query(QueryLog).filter(QueryLog.created_at >= cutoff)
    if user_id:
        base_query = base_query.filter(QueryLog.user_id == user_id)
    
    # Total queries
    total_queries = base_query.count()
    
    # Response type breakdown
    response_types = (
        base_query.with_entities(
            QueryLog.response_type,
            func.count(QueryLog.id).label("count"),
        )
        .group_by(QueryLog.response_type)
        .all()
    )
    response_breakdown = {rt: count for rt, count in response_types}
    
    # Gap queries
    gap_count = base_query.filter(QueryLog.is_gap == True).count()
    
    # Average confidence scores
    avg_confidence = (
        base_query.with_entities(
            func.avg(QueryLog.retrieval_confidence).label("avg_retrieval"),
            func.avg(QueryLog.grounding_confidence).label("avg_grounding"),
        )
        .first()
    )
    
    # Average latency
    avg_latency = (
        base_query.with_entities(
            func.avg(QueryLog.latency_ms).label("avg_total"),
            func.avg(QueryLog.retrieval_latency_ms).label("avg_retrieval"),
            func.avg(QueryLog.llm_latency_ms).label("avg_llm"),
        )
        .first()
    )
    
    # Intent breakdown
    intents = (
        base_query.filter(QueryLog.intent.isnot(None))
        .with_entities(
            QueryLog.intent,
            func.count(QueryLog.id).label("count"),
        )
        .group_by(QueryLog.intent)
        .order_by(desc("count"))
        .limit(10)
        .all()
    )
    
    # Top departments
    departments = (
        base_query.filter(QueryLog.department.isnot(None))
        .with_entities(
            QueryLog.department,
            func.count(QueryLog.id).label("count"),
        )
        .group_by(QueryLog.department)
        .order_by(desc("count"))
        .limit(10)
        .all()
    )
    
    # Agentic usage
    agentic_queries = base_query.filter(QueryLog.used_agentic == True).count()
    
    # Daily trend
    daily_trend = (
        base_query.with_entities(
            func.date(QueryLog.created_at).label("date"),
            func.count(QueryLog.id).label("count"),
        )
        .group_by(func.date(QueryLog.created_at))
        .order_by("date")
        .all()
    )
    
    return {
        "period_days": days,
        "total_queries": total_queries,
        "response_breakdown": response_breakdown,
        "gap_queries": gap_count,
        "gap_rate": gap_count / total_queries if total_queries > 0 else 0,
        "avg_retrieval_confidence": float(avg_confidence.avg_retrieval or 0),
        "avg_grounding_confidence": float(avg_confidence.avg_grounding or 0),
        "avg_latency_ms": int(avg_latency.avg_total or 0),
        "avg_retrieval_latency_ms": int(avg_latency.avg_retrieval or 0),
        "avg_llm_latency_ms": int(avg_latency.avg_llm or 0),
        "intents": [{"intent": i, "count": c} for i, c in intents],
        "departments": [{"department": d, "count": c} for d, c in departments],
        "agentic_queries": agentic_queries,
        "agentic_rate": agentic_queries / total_queries if total_queries > 0 else 0,
        "daily_trend": [{"date": str(d), "count": c} for d, c in daily_trend],
    }


def get_feedback_analytics(
    db: Session,
    days: int = 7,
) -> dict[str, Any]:
    """Get aggregated feedback analytics."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    
    base_query = db.query(QueryFeedback).filter(QueryFeedback.created_at >= cutoff)
    
    total_feedback = base_query.count()
    
    # Rating breakdown
    ratings = (
        base_query.with_entities(
            QueryFeedback.rating,
            func.count(QueryFeedback.id).label("count"),
        )
        .group_by(QueryFeedback.rating)
        .all()
    )
    rating_breakdown = {r: c for r, c in ratings}
    
    # Calculate satisfaction score (-1 to 1 scale, normalized to 0-100)
    positive = rating_breakdown.get(1, 0)
    negative = rating_breakdown.get(-1, 0)
    neutral = rating_breakdown.get(0, 0)
    
    if total_feedback > 0:
        satisfaction_score = ((positive - negative) / total_feedback + 1) / 2 * 100
    else:
        satisfaction_score = 50  # Neutral default
    
    # Feedback type breakdown
    feedback_types = (
        base_query.filter(QueryFeedback.feedback_type.isnot(None))
        .with_entities(
            QueryFeedback.feedback_type,
            func.count(QueryFeedback.id).label("count"),
        )
        .group_by(QueryFeedback.feedback_type)
        .order_by(desc("count"))
        .all()
    )
    
    # Unresolved feedback
    unresolved = base_query.filter(QueryFeedback.is_resolved == False).count()
    
    return {
        "period_days": days,
        "total_feedback": total_feedback,
        "positive": positive,
        "neutral": neutral,
        "negative": negative,
        "satisfaction_score": round(satisfaction_score, 1),
        "feedback_types": [{"type": t, "count": c} for t, c in feedback_types],
        "unresolved_count": unresolved,
    }


def get_rewriter_harm_report(
    db: Session,
    days: int = 7,
) -> dict[str, Any]:
    """
    Correlate was_rewritten flag with feedback ratings to detect rewriter harm.

    Returns negative rates for rewritten vs non-rewritten queries.
    harm_detected=True when rewriter negative rate exceeds non-rewriter rate
    by more than 10 percentage points AND sample size >= 30.
    """
    cutoff = datetime.utcnow() - timedelta(days=days)

    rows = (
        db.query(
            QueryLog.was_rewritten,
            func.count(QueryFeedback.id).label("total"),
            func.sum(
                func.cast(QueryFeedback.rating == -1, Integer)
            ).label("negative_count"),
            func.avg(QueryLog.retrieval_confidence).label("avg_retrieval_conf"),
        )
        .join(QueryFeedback, QueryLog.id == QueryFeedback.query_log_id)
        .filter(QueryLog.created_at >= cutoff)
        .group_by(QueryLog.was_rewritten)
        .all()
    )

    groups = {}
    for row in rows:
        key = "rewritten" if row.was_rewritten else "not_rewritten"
        total = row.total or 0
        negative = int(row.negative_count or 0)
        groups[key] = {
            "total": total,
            "negative_count": negative,
            "negative_rate": round(negative / total, 4) if total > 0 else 0.0,
            "avg_retrieval_confidence": round(float(row.avg_retrieval_conf or 0), 4),
        }

    rewritten = groups.get("rewritten", {"total": 0, "negative_count": 0, "negative_rate": 0.0})
    not_rewritten = groups.get("not_rewritten", {"total": 0, "negative_count": 0, "negative_rate": 0.0})

    delta = round(rewritten["negative_rate"] - not_rewritten["negative_rate"], 4)
    harm_detected = delta > 0.10 and rewritten["total"] >= 30

    return {
        "period_days": days,
        "rewritten": rewritten,
        "not_rewritten": not_rewritten,
        "rewriter_harm_delta": delta,
        "harm_detected": harm_detected,
        "note": "harm_detected=True means rewriter is increasing negative rate by >10pp on >=30 samples",
    }


def get_gap_report(
    db: Session,
    status_filter: Optional[str] = None,
    limit: int = 50,
) -> dict[str, Any]:
    """
    Get KB gap report for content planning.
    
    Returns gaps sorted by priority and frequency.
    """
    query = db.query(KBGap)
    
    if status_filter:
        query = query.filter(KBGap.status == status_filter)
    
    # Order by priority (critical > high > medium > low) and query count
    priority_order = func.case(
        (KBGap.priority == "critical", 1),
        (KBGap.priority == "high", 2),
        (KBGap.priority == "medium", 3),
        (KBGap.priority == "low", 4),
        else_=5,
    )
    
    gaps = query.order_by(priority_order, desc(KBGap.query_count)).limit(limit).all()
    
    # Summary stats
    total_gaps = db.query(KBGap).count()
    new_gaps = db.query(KBGap).filter(KBGap.status == "new").count()
    critical_gaps = db.query(KBGap).filter(KBGap.priority == "critical").count()
    
    return {
        "total_gaps": total_gaps,
        "new_gaps": new_gaps,
        "critical_gaps": critical_gaps,
        "gaps": [
            {
                "id": g.id,
                "topic": g.topic,
                "description": g.description,
                "sample_queries": json.loads(g.sample_queries or "[]"),
                "query_count": g.query_count,
                "unique_users": g.unique_users,
                "avg_confidence": float(g.avg_confidence or 0),
                "status": g.status,
                "priority": g.priority,
                "first_seen": g.first_seen.isoformat() if g.first_seen else None,
                "last_seen": g.last_seen.isoformat() if g.last_seen else None,
            }
            for g in gaps
        ],
    }


def update_gap_status(
    db: Session,
    gap_id: str,
    status: str,
    assigned_to: Optional[str] = None,
    resolution_doc_id: Optional[str] = None,
) -> KBGap:
    """Update KB gap status."""
    gap = db.query(KBGap).filter(KBGap.id == gap_id).first()
    if not gap:
        raise ValueError(f"Gap not found: {gap_id}")
    
    gap.status = status
    if assigned_to:
        gap.assigned_to = assigned_to
    if resolution_doc_id:
        gap.resolution_doc_id = resolution_doc_id
    if status == "resolved":
        gap.resolved_at = datetime.utcnow()
    
    db.commit()
    return gap


# ═══════════════════════════════════════════════════════════════════════════════
# TOP QUERIES & TRENDS
# ═══════════════════════════════════════════════════════════════════════════════


def get_top_queries(
    db: Session,
    days: int = 7,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Get most frequent queries in the period."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    
    top = (
        db.query(QueryLog)
        .filter(QueryLog.created_at >= cutoff)
        .with_entities(
            QueryLog.query_hash,
            func.min(QueryLog.query_text).label("sample_query"),
            func.count(QueryLog.id).label("count"),
            func.avg(QueryLog.retrieval_confidence).label("avg_confidence"),
        )
        .group_by(QueryLog.query_hash)
        .order_by(desc("count"))
        .limit(limit)
        .all()
    )
    
    return [
        {
            "query_hash": q.query_hash,
            "sample_query": q.sample_query,
            "count": q.count,
            "avg_confidence": float(q.avg_confidence or 0),
        }
        for q in top
    ]


def get_low_confidence_queries(
    db: Session,
    days: int = 7,
    limit: int = 50,
    threshold: float = LOW_CONFIDENCE_THRESHOLD,
) -> list[dict[str, Any]]:
    """Get queries with low confidence for review."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    
    low_conf = (
        db.query(QueryLog)
        .filter(
            QueryLog.created_at >= cutoff,
            (QueryLog.retrieval_confidence < threshold)
            | (QueryLog.grounding_confidence < threshold),
        )
        .order_by(desc(QueryLog.created_at))
        .limit(limit)
        .all()
    )
    
    return [
        {
            "id": q.id,
            "query_text": q.query_text,
            "intent": q.intent,
            "retrieval_confidence": float(q.retrieval_confidence or 0),
            "grounding_confidence": float(q.grounding_confidence or 0),
            "response_type": q.response_type,
            "is_gap": q.is_gap,
            "created_at": q.created_at.isoformat(),
        }
        for q in low_conf
    ]


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORT FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    # Logging
    "log_query",
    "RESPONSE_TYPE_NORMAL",
    "RESPONSE_TYPE_I_DONT_KNOW",
    "RESPONSE_TYPE_LOW_CONFIDENCE",
    "RESPONSE_TYPE_ERROR",
    "RESPONSE_TYPE_AGENTIC",
    # Feedback
    "submit_feedback",
    "resolve_feedback",
    # Analytics
    "get_query_analytics",
    "get_feedback_analytics",
    "get_rewriter_harm_report",
    "get_gap_report",
    "update_gap_status",
    "get_top_queries",
    "get_low_confidence_queries",
]
