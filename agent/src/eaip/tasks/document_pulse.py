"""
EAIP Document Pulse Task

Weekly Celery task that computes pulse scores for all documents.

Pulse score formula (AGENT.md §16 feature 2):
- Recency: 30% (based on last update)
- Usage: 30% (query references in past 30 days)
- Feedback: 20% (positive feedback ratio)
- Completeness: 20% (has summary, sections, metadata)

Badge thresholds:
- ≥70: Green (healthy)
- 40-69: Amber (needs attention)
- <40: Red (stale/problematic)

Run manually:
    celery -A tasks.celery_app call tasks.document_pulse.compute_pulse_scores
"""

from datetime import datetime, timedelta
from typing import Optional

import structlog
from celery import shared_task
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db.database import SessionLocal
from ..db.models import AuditLog, ConversationTurn, Document

logger = structlog.get_logger()


# Badge thresholds
BADGE_GREEN = 70
BADGE_AMBER = 40

# Weight factors
WEIGHT_RECENCY = 0.30
WEIGHT_USAGE = 0.30
WEIGHT_FEEDBACK = 0.20
WEIGHT_COMPLETENESS = 0.20


@shared_task(
    name="tasks.document_pulse.compute_pulse_scores",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
    acks_late=True,
)
def compute_pulse_scores(self) -> dict:
    """
    Compute pulse scores for all active documents.
    
    Returns:
        dict with keys: total, updated, green, amber, red
    """
    log = logger.bind(task_id=self.request.id)
    log.info("pulse_computation_started")
    
    db = SessionLocal()
    stats = {
        "total": 0,
        "updated": 0,
        "green": 0,
        "amber": 0,
        "red": 0,
    }
    
    try:
        # Get all active documents
        documents = db.query(Document).filter(Document.status == "active").all()
        stats["total"] = len(documents)
        
        for doc in documents:
            try:
                score = _compute_document_pulse(db, doc)
                doc.pulse_score = score
                stats["updated"] += 1
                
                # Count by badge
                if score >= BADGE_GREEN:
                    stats["green"] += 1
                elif score >= BADGE_AMBER:
                    stats["amber"] += 1
                else:
                    stats["red"] += 1
                    
            except Exception as e:
                log.warning("pulse_doc_failed", doc_id=doc.doc_id, error=str(e))
        
        db.commit()
        
        log.info(
            "pulse_computation_complete",
            **stats,
        )
        
    except Exception as e:
        db.rollback()
        log.error("pulse_computation_failed", error=str(e))
        raise self.retry(exc=e)
    finally:
        db.close()
    
    return stats


def _compute_document_pulse(db: Session, doc: Document) -> int:
    """
    Compute pulse score for a single document.
    
    Returns score 0-100.
    """
    now = datetime.utcnow()
    past_30_days = now - timedelta(days=30)
    
    # 1. Recency score (30%)
    # Full score if updated within 7 days, decays over 90 days
    if doc.updated_at:
        days_since_update = (now - doc.updated_at).days
        recency_score = max(0, 100 - (days_since_update * 100 / 90))
    else:
        recency_score = 0
    
    # 2. Usage score (30%)
    # Based on how many times doc was cited in past 30 days
    # Normalize: 0 refs = 0, 10+ refs = 100
    usage_count = (
        db.query(func.count(ConversationTurn.id))
        .filter(
            ConversationTurn.created_at >= past_30_days,
            ConversationTurn.sources.contains(doc.doc_id),
        )
        .scalar()
    ) or 0
    usage_score = min(100, usage_count * 10)
    
    # 3. Feedback score (20%)
    # Ratio of positive feedback on queries citing this doc
    positive = (
        db.query(func.count(ConversationTurn.id))
        .filter(
            ConversationTurn.sources.contains(doc.doc_id),
            ConversationTurn.feedback == 1,
        )
        .scalar()
    ) or 0
    
    negative = (
        db.query(func.count(ConversationTurn.id))
        .filter(
            ConversationTurn.sources.contains(doc.doc_id),
            ConversationTurn.feedback == -1,
        )
        .scalar()
    ) or 0
    
    total_feedback = positive + negative
    if total_feedback > 0:
        feedback_score = (positive / total_feedback) * 100
    else:
        feedback_score = 50  # Neutral if no feedback
    
    # 4. Completeness score (20%)
    # Has: summary (25), description (25), sections (25), valid dates (25)
    completeness_score = 0
    if doc.cached_summary:
        completeness_score += 25
    if doc.description:
        completeness_score += 25
    if doc.chunk_count and doc.chunk_count > 0:
        completeness_score += 25
    if doc.valid_from and doc.valid_until and doc.valid_until > now:
        completeness_score += 25
    
    # Weighted total
    total_score = (
        recency_score * WEIGHT_RECENCY +
        usage_score * WEIGHT_USAGE +
        feedback_score * WEIGHT_FEEDBACK +
        completeness_score * WEIGHT_COMPLETENESS
    )
    
    return int(round(total_score))


def get_pulse_badge(score: int) -> str:
    """Get badge color for pulse score."""
    if score >= BADGE_GREEN:
        return "green"
    elif score >= BADGE_AMBER:
        return "amber"
    else:
        return "red"


def get_pulse_summary(db: Session) -> dict:
    """
    Get summary of all document pulse scores.
    
    Returns dict with counts per badge and overall health.
    """
    documents = db.query(Document).filter(Document.status == "active").all()
    
    summary = {
        "total": len(documents),
        "green": 0,
        "amber": 0,
        "red": 0,
        "no_score": 0,
        "average_score": 0,
    }
    
    total_score = 0
    scored_count = 0
    
    for doc in documents:
        if doc.pulse_score is not None:
            total_score += doc.pulse_score
            scored_count += 1
            
            if doc.pulse_score >= BADGE_GREEN:
                summary["green"] += 1
            elif doc.pulse_score >= BADGE_AMBER:
                summary["amber"] += 1
            else:
                summary["red"] += 1
        else:
            summary["no_score"] += 1
    
    if scored_count > 0:
        summary["average_score"] = round(total_score / scored_count, 1)
    
    # Overall health percentage
    if summary["total"] > 0:
        summary["health_percent"] = round(summary["green"] / summary["total"] * 100, 1)
    else:
        summary["health_percent"] = 0
    
    return summary

