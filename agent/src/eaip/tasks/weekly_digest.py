"""
Weekly Digest Task

From AGENT.md §16 feature 10:
- Friday 17:00 — week-over-week diff
- Haiku generates narrative summary
- Covers: new docs, top queries, trending topics, cost summary

Runs via Celery Beat on Friday 17:00.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

import structlog
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..core.llm_client import call_haiku
from ..db.database import get_db_session
from ..db.models import AuditLog, Conversation, ConversationTurn, Document

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# DATA COLLECTION
# ═══════════════════════════════════════════════════════════════════════════════


def collect_weekly_metrics(
    db: Session,
    end_date: Optional[datetime] = None,
) -> dict:
    """
    Collect metrics for the past week.
    
    Returns:
        Dict with queries, docs, costs, and trends
    """
    if end_date is None:
        end_date = datetime.now(timezone.utc)
    
    start_date = end_date - timedelta(days=7)
    prev_start = start_date - timedelta(days=7)
    
    # This week's queries
    this_week_queries = db.query(func.count(AuditLog.audit_id)).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 0
    
    # Previous week's queries (for comparison)
    prev_week_queries = db.query(func.count(AuditLog.audit_id)).filter(
        AuditLog.timestamp >= prev_start,
        AuditLog.timestamp < start_date,
    ).scalar() or 0
    
    # This week's cost
    this_week_cost = db.query(func.sum(AuditLog.response_cost)).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 0.0
    
    # Top intents
    top_intents = db.query(
        AuditLog.intent_detected,
        func.count(AuditLog.audit_id).label("count"),
    ).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).group_by(
        AuditLog.intent_detected,
    ).order_by(
        func.count(AuditLog.audit_id).desc()
    ).limit(5).all()
    
    # New documents this week
    new_docs = db.query(Document).filter(
        Document.created_at >= start_date,
        Document.created_at < end_date,
        Document.status == "active",
    ).all()
    
    # Cache hit rate
    total_queries = db.query(func.count(AuditLog.audit_id)).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 1
    
    cache_hits = db.query(func.count(AuditLog.audit_id)).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
        AuditLog.cache_hit == True,
    ).scalar() or 0
    
    cache_rate = (cache_hits / total_queries * 100) if total_queries > 0 else 0
    
    # Active users
    active_users = db.query(func.count(func.distinct(AuditLog.user_id))).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 0
    
    # Low confidence queries (training gaps)
    low_confidence = db.query(func.count(AuditLog.audit_id)).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
        AuditLog.confidence < 0.4,
    ).scalar() or 0
    
    return {
        "period": {
            "start": start_date.isoformat(),
            "end": end_date.isoformat(),
        },
        "queries": {
            "this_week": this_week_queries,
            "prev_week": prev_week_queries,
            "change_pct": _calc_change_pct(this_week_queries, prev_week_queries),
        },
        "cost_usd": round(this_week_cost, 2),
        "top_intents": [
            {"intent": row.intent_detected, "count": row.count}
            for row in top_intents
        ],
        "new_documents": [
            {"title": doc.title, "doc_id": doc.doc_id}
            for doc in new_docs[:10]
        ],
        "cache_hit_rate_pct": round(cache_rate, 1),
        "active_users": active_users,
        "low_confidence_queries": low_confidence,
    }


def _calc_change_pct(current: int, previous: int) -> float:
    """Calculate percentage change."""
    if previous == 0:
        return 100.0 if current > 0 else 0.0
    return round((current - previous) / previous * 100, 1)


# ═══════════════════════════════════════════════════════════════════════════════
# NARRATIVE GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_digest_narrative(metrics: dict) -> str:
    """
    Generate natural language summary using Haiku.
    
    Creates a brief, executive-friendly summary of the week.
    """
    system_prompt = """You are an AI assistant summarizing weekly platform usage.
Write a brief, professional summary (3-4 paragraphs) covering:
1. Query volume and trends
2. Most popular use cases
3. New content added
4. Cost and efficiency metrics

Be concise and highlight notable changes from the previous week.
Use bullet points where appropriate."""

    metrics_text = f"""
Weekly Metrics:
- Queries: {metrics['queries']['this_week']} (vs {metrics['queries']['prev_week']} last week, {metrics['queries']['change_pct']}% change)
- Total cost: ${metrics['cost_usd']}
- Active users: {metrics['active_users']}
- Cache hit rate: {metrics['cache_hit_rate_pct']}%
- Low confidence queries: {metrics['low_confidence_queries']}

Top intents:
{chr(10).join(f"- {i['intent']}: {i['count']} queries" for i in metrics['top_intents'])}

New documents ({len(metrics['new_documents'])}):
{chr(10).join(f"- {d['title']}" for d in metrics['new_documents'][:5])}
"""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": metrics_text},
    ]
    
    try:
        narrative, cost = await call_haiku(messages, max_tokens=500)
        return narrative
    except Exception as e:
        logger.error("digest_narrative_failed", error=str(e))
        return _fallback_narrative(metrics)


def _fallback_narrative(metrics: dict) -> str:
    """Generate simple fallback if Haiku fails."""
    return f"""Weekly Digest Summary

This week saw {metrics['queries']['this_week']} queries ({metrics['queries']['change_pct']}% vs last week).

Top use cases: {', '.join(i['intent'] for i in metrics['top_intents'][:3])}

{len(metrics['new_documents'])} new documents were added.

Cache efficiency: {metrics['cache_hit_rate_pct']}% | Cost: ${metrics['cost_usd']}"""


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN DIGEST FUNCTION
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_weekly_digest() -> dict:
    """
    Generate and store the weekly digest.
    
    Called by Celery Beat on Friday 17:00.
    
    Returns:
        Dict with digest content and metadata
    """
    log = logger.bind(task="weekly_digest")
    log.info("weekly_digest_started")
    
    with get_db_session() as db:
        # Collect metrics
        metrics = collect_weekly_metrics(db)
        log.info("metrics_collected", query_count=metrics["queries"]["this_week"])
        
        # Generate narrative
        narrative = await generate_digest_narrative(metrics)
        log.info("narrative_generated", length=len(narrative))
        
        digest = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "period": metrics["period"],
            "metrics": metrics,
            "narrative": narrative,
        }
        
        # TODO: Store digest and send notifications
        # Could store in a weekly_digests table
        # Could send via webhook or email
        
        log.info("weekly_digest_complete")
        
        return digest


# ═══════════════════════════════════════════════════════════════════════════════
# DIGEST RETRIEVAL
# ═══════════════════════════════════════════════════════════════════════════════


def get_latest_digest(db: Session) -> Optional[dict]:
    """
    Get the most recent weekly digest.
    
    Returns None if no digest available.
    """
    # TODO: Implement digest storage and retrieval
    return None


def get_digests_for_period(
    db: Session,
    start_date: datetime,
    end_date: datetime,
) -> list[dict]:
    """
    Get all digests in a date range.
    
    Useful for trend analysis.
    """
    # TODO: Implement
    return []

