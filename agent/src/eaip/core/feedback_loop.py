"""
EAIP Feedback Loop — Phase 9

Records and processes user feedback on responses.
Used to improve retrieval quality over time.
"""

from enum import Enum
from typing import Optional
from datetime import datetime
import structlog
from sqlalchemy.orm import Session

logger = structlog.get_logger()


class FeedbackType(str, Enum):
    """Types of feedback."""
    THUMBS_UP = "thumbs_up"
    THUMBS_DOWN = "thumbs_down"
    HELPFUL = "helpful"
    NOT_HELPFUL = "not_helpful"
    INCORRECT = "incorrect"
    OUTDATED = "outdated"


def record_feedback(
    db: Session,
    query_log_id: Optional[str],
    feedback_type: FeedbackType,
    query_text: str = "",
    response_text: str = "",
    user_id: str = "",
    comment: str = "",
    chunk_ids: list[str] = None,
) -> bool:
    """
    Record user feedback on a response.
    
    Args:
        db: Database session
        query_log_id: ID of the query log entry
        feedback_type: Type of feedback
        query_text: Original query
        response_text: Generated response
        user_id: User who provided feedback
        comment: Optional free-text comment
        chunk_ids: List of chunk IDs that were used
        
    Returns:
        True if feedback was recorded
    """
    try:
        from ..db.models import QueryFeedback
        
        feedback = QueryFeedback(
            query_log_id=query_log_id,
            feedback_type=feedback_type.value if isinstance(feedback_type, FeedbackType) else feedback_type,
            comment=comment,
            user_id=user_id,
        )
        db.add(feedback)
        db.commit()
        
        logger.info(
            "feedback_recorded",
            query_log_id=query_log_id,
            feedback_type=feedback_type,
            user_id=user_id,
        )
        return True
        
    except Exception as e:
        logger.error("feedback_recording_failed", error=str(e))
        db.rollback()
        return False


def get_feedback_stats(db: Session, days: int = 30) -> dict:
    """
    Get feedback statistics for the last N days.
    
    Returns:
        Dict with feedback counts and rates
    """
    try:
        from ..db.models import QueryFeedback
        from datetime import timedelta
        from sqlalchemy import func
        
        cutoff = datetime.utcnow() - timedelta(days=days)
        
        # Count by type
        results = db.query(
            QueryFeedback.feedback_type,
            func.count(QueryFeedback.id)
        ).filter(
            QueryFeedback.created_at >= cutoff
        ).group_by(QueryFeedback.feedback_type).all()
        
        counts = {r[0]: r[1] for r in results}
        total = sum(counts.values())
        
        positive = counts.get("thumbs_up", 0) + counts.get("helpful", 0)
        negative = counts.get("thumbs_down", 0) + counts.get("not_helpful", 0) + counts.get("incorrect", 0)
        
        return {
            "total_feedback": total,
            "positive": positive,
            "negative": negative,
            "satisfaction_rate": positive / max(total, 1),
            "by_type": counts,
            "period_days": days,
        }
        
    except Exception as e:
        logger.error("feedback_stats_failed", error=str(e))
        return {"error": str(e)}


def apply_feedback_to_chunks(db: Session, chunk_ids: list[str], feedback_type: FeedbackType) -> None:
    """
    Apply feedback signal to chunk quality scores.
    
    Positive feedback boosts chunk scores, negative decreases.
    """
    from .chunk_feedback import record_chunk_feedback, FeedbackReason
    
    reason = FeedbackReason.HELPFUL if feedback_type in [FeedbackType.THUMBS_UP, FeedbackType.HELPFUL] else FeedbackReason.IRRELEVANT
    feedback = "positive" if feedback_type in [FeedbackType.THUMBS_UP, FeedbackType.HELPFUL] else "negative"
    
    for chunk_id in chunk_ids or []:
        try:
            record_chunk_feedback(
                db=db,
                chunk_id=chunk_id,
                user_id="system",
                feedback_type=feedback,
                reason=reason,
            )
        except Exception as e:
            logger.warning("chunk_feedback_failed", chunk_id=chunk_id, error=str(e))
