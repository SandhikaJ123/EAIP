"""
EAIP Auto-Tuning — Phase 20

Automatically tunes retrieval parameters based on feedback.
Optimizes chunk size, top_k, similarity threshold, etc.
"""

from typing import Optional
from datetime import datetime, timedelta
import structlog
from sqlalchemy.orm import Session
from sqlalchemy import func

logger = structlog.get_logger()


# Default parameters
DEFAULT_PARAMS = {
    "top_k": 5,
    "similarity_threshold": 0.5,
    "chunk_size": 1000,
    "chunk_overlap": 200,
    "rerank_enabled": True,
    "hybrid_alpha": 0.7,  # Weight for semantic vs keyword
}

# Current tuned parameters
_tuned_params = DEFAULT_PARAMS.copy()


def get_current_params() -> dict:
    """Get current tuned parameters."""
    return _tuned_params.copy()


def get_tuning_recommendations(db: Session, days: int = 7) -> list[dict]:
    """
    Analyze recent performance and recommend parameter changes.
    
    Args:
        db: Database session
        days: Days of data to analyze
        
    Returns:
        List of tuning recommendations
    """
    recommendations = []
    cutoff = datetime.utcnow() - timedelta(days=days)
    
    # Analyze retrieval confidence
    confidence_rec = _analyze_confidence(db, cutoff)
    if confidence_rec:
        recommendations.append(confidence_rec)
    
    # Analyze latency
    latency_rec = _analyze_latency(db, cutoff)
    if latency_rec:
        recommendations.append(latency_rec)
    
    # Analyze feedback
    feedback_rec = _analyze_feedback(db, cutoff)
    if feedback_rec:
        recommendations.append(feedback_rec)
    
    return recommendations


def _analyze_confidence(db: Session, cutoff: datetime) -> Optional[dict]:
    """Analyze retrieval confidence and recommend changes."""
    from ..db.models import QueryLog
    
    try:
        avg_conf = db.query(func.avg(QueryLog.retrieval_confidence)).filter(
            QueryLog.created_at >= cutoff,
            QueryLog.retrieval_confidence.isnot(None)
        ).scalar()
        
        if avg_conf is None:
            return None
        
        avg_conf = float(avg_conf)
        
        if avg_conf < 0.4:
            return {
                "type": "retrieval_confidence",
                "current_value": avg_conf,
                "recommendation": "Increase top_k from {} to {}".format(
                    _tuned_params["top_k"],
                    _tuned_params["top_k"] + 2
                ),
                "param": "top_k",
                "suggested_value": _tuned_params["top_k"] + 2,
                "reason": "Low average retrieval confidence suggests more candidates needed",
            }
        elif avg_conf > 0.85:
            return {
                "type": "retrieval_confidence",
                "current_value": avg_conf,
                "recommendation": "Consider decreasing top_k for efficiency",
                "param": "top_k",
                "suggested_value": max(_tuned_params["top_k"] - 1, 3),
                "reason": "High confidence suggests fewer candidates may suffice",
            }
        
        return None
        
    except Exception as e:
        logger.warning("confidence_analysis_failed", error=str(e))
        return None


def _analyze_latency(db: Session, cutoff: datetime) -> Optional[dict]:
    """Analyze latency and recommend changes."""
    from ..db.models import QueryLog
    
    try:
        avg_latency = db.query(func.avg(QueryLog.latency_ms)).filter(
            QueryLog.created_at >= cutoff,
            QueryLog.latency_ms.isnot(None)
        ).scalar()
        
        if avg_latency is None:
            return None
        
        avg_latency = float(avg_latency)
        
        if avg_latency > 5000:  # > 5 seconds
            return {
                "type": "latency",
                "current_value": avg_latency,
                "recommendation": "Reduce chunk_size for faster processing",
                "param": "chunk_size",
                "suggested_value": max(_tuned_params["chunk_size"] - 200, 500),
                "reason": "High latency may be improved with smaller chunks",
            }
        
        return None
        
    except Exception as e:
        logger.warning("latency_analysis_failed", error=str(e))
        return None


def _analyze_feedback(db: Session, cutoff: datetime) -> Optional[dict]:
    """Analyze user feedback and recommend changes."""
    from ..db.models import QueryFeedback
    
    try:
        total = db.query(func.count(QueryFeedback.id)).filter(
            QueryFeedback.created_at >= cutoff
        ).scalar() or 0
        
        if total < 10:  # Not enough data
            return None
        
        negative = db.query(func.count(QueryFeedback.id)).filter(
            QueryFeedback.created_at >= cutoff,
            QueryFeedback.feedback_type.in_(["thumbs_down", "not_helpful", "incorrect"])
        ).scalar() or 0
        
        negative_rate = negative / total
        
        if negative_rate > 0.3:
            return {
                "type": "user_feedback",
                "current_value": negative_rate,
                "recommendation": "Enable reranking to improve relevance",
                "param": "rerank_enabled",
                "suggested_value": True,
                "reason": f"High negative feedback rate ({negative_rate:.0%}) suggests relevance issues",
            }
        
        return None
        
    except Exception as e:
        logger.warning("feedback_analysis_failed", error=str(e))
        return None


def apply_recommendation(recommendation: dict) -> bool:
    """
    Apply a tuning recommendation.
    
    Args:
        recommendation: Dict with 'param' and 'suggested_value'
        
    Returns:
        True if applied successfully
    """
    global _tuned_params
    
    param = recommendation.get("param")
    value = recommendation.get("suggested_value")
    
    if param and param in _tuned_params:
        old_value = _tuned_params[param]
        _tuned_params[param] = value
        
        logger.info(
            "tuning_applied",
            param=param,
            old_value=old_value,
            new_value=value,
            reason=recommendation.get("reason"),
        )
        return True
    
    return False


def auto_tune(db: Session) -> list[dict]:
    """
    Run auto-tuning and apply recommendations.
    
    Returns:
        List of applied changes
    """
    recommendations = get_tuning_recommendations(db)
    applied = []
    
    for rec in recommendations:
        if apply_recommendation(rec):
            applied.append(rec)
    
    return applied
