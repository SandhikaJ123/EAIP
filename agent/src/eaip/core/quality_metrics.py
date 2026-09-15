"""
EAIP Quality Metrics — Phase 19

Collects and reports quality metrics for the KB system.
Provides dashboards and insights for administrators.
"""

from enum import Enum
from typing import Optional
from datetime import datetime, timedelta
import structlog
from sqlalchemy.orm import Session
from sqlalchemy import func

logger = structlog.get_logger()


class QualityMetricType(str, Enum):
    """Types of quality metrics."""
    RETRIEVAL_ACCURACY = "retrieval_accuracy"
    RESPONSE_LATENCY = "response_latency"
    USER_SATISFACTION = "user_satisfaction"
    COVERAGE = "coverage"
    FRESHNESS = "freshness"


def get_quality_metrics(db: Session, days: int = 30) -> dict:
    """
    Get comprehensive quality metrics.
    
    Args:
        db: Database session
        days: Number of days to analyze
        
    Returns:
        Dict with all quality metrics
    """
    cutoff = datetime.utcnow() - timedelta(days=days)
    
    metrics = {
        "period_days": days,
        "generated_at": datetime.utcnow().isoformat(),
        "retrieval": _get_retrieval_metrics(db, cutoff),
        "latency": _get_latency_metrics(db, cutoff),
        "satisfaction": _get_satisfaction_metrics(db, cutoff),
        "coverage": _get_coverage_metrics(db),
        "freshness": _get_freshness_metrics(db),
    }
    
    return metrics


def _get_retrieval_metrics(db: Session, cutoff: datetime) -> dict:
    """Get retrieval quality metrics."""
    from ..db.models import QueryLog
    
    try:
        # Query statistics
        total_queries = db.query(func.count(QueryLog.id)).filter(
            QueryLog.created_at >= cutoff
        ).scalar() or 0
        
        # Average retrieval confidence
        avg_confidence = db.query(func.avg(QueryLog.retrieval_confidence)).filter(
            QueryLog.created_at >= cutoff,
            QueryLog.retrieval_confidence.isnot(None)
        ).scalar() or 0
        
        # Low confidence rate
        low_conf_count = db.query(func.count(QueryLog.id)).filter(
            QueryLog.created_at >= cutoff,
            QueryLog.retrieval_confidence < 0.5
        ).scalar() or 0
        
        return {
            "total_queries": total_queries,
            "avg_confidence": round(float(avg_confidence), 3),
            "low_confidence_rate": round(low_conf_count / max(total_queries, 1), 3),
            "high_confidence_queries": total_queries - low_conf_count,
        }
    except Exception as e:
        logger.warning("retrieval_metrics_failed", error=str(e))
        return {"error": str(e)}


def _get_latency_metrics(db: Session, cutoff: datetime) -> dict:
    """Get latency metrics."""
    from ..db.models import QueryLog
    
    try:
        stats = db.query(
            func.avg(QueryLog.latency_ms),
            func.min(QueryLog.latency_ms),
            func.max(QueryLog.latency_ms),
            func.count(QueryLog.id),
        ).filter(
            QueryLog.created_at >= cutoff,
            QueryLog.latency_ms.isnot(None)
        ).first()
        
        return {
            "avg_ms": round(float(stats[0] or 0), 0),
            "min_ms": int(stats[1] or 0),
            "max_ms": int(stats[2] or 0),
            "sample_count": int(stats[3] or 0),
        }
    except Exception as e:
        logger.warning("latency_metrics_failed", error=str(e))
        return {"error": str(e)}


def _get_satisfaction_metrics(db: Session, cutoff: datetime) -> dict:
    """Get user satisfaction metrics."""
    from ..db.models import QueryFeedback
    
    try:
        total = db.query(func.count(QueryFeedback.id)).filter(
            QueryFeedback.created_at >= cutoff
        ).scalar() or 0
        
        positive = db.query(func.count(QueryFeedback.id)).filter(
            QueryFeedback.created_at >= cutoff,
            QueryFeedback.feedback_type.in_(["thumbs_up", "helpful"])
        ).scalar() or 0
        
        return {
            "total_feedback": total,
            "positive_feedback": positive,
            "negative_feedback": total - positive,
            "satisfaction_rate": round(positive / max(total, 1), 3),
        }
    except Exception as e:
        logger.warning("satisfaction_metrics_failed", error=str(e))
        return {"error": str(e)}


def _get_coverage_metrics(db: Session) -> dict:
    """Get knowledge base coverage metrics."""
    from ..db.models import Document, KBGap
    
    try:
        total_docs = db.query(func.count(Document.doc_id)).scalar() or 0
        indexed_docs = db.query(func.count(Document.doc_id)).filter(
            Document.status == "indexed"
        ).scalar() or 0
        
        total_gaps = db.query(func.count(KBGap.id)).filter(
            KBGap.status == "open"
        ).scalar() or 0
        
        return {
            "total_documents": total_docs,
            "indexed_documents": indexed_docs,
            "indexing_rate": round(indexed_docs / max(total_docs, 1), 3),
            "open_gaps": total_gaps,
        }
    except Exception as e:
        logger.warning("coverage_metrics_failed", error=str(e))
        return {"error": str(e)}


def _get_freshness_metrics(db: Session) -> dict:
    """Get document freshness metrics."""
    from ..db.models import Document
    
    try:
        now = datetime.utcnow()
        
        # Documents by age
        fresh = db.query(func.count(Document.doc_id)).filter(
            Document.updated_at >= now - timedelta(days=30)
        ).scalar() or 0
        
        stale = db.query(func.count(Document.doc_id)).filter(
            Document.updated_at < now - timedelta(days=90)
        ).scalar() or 0
        
        total = db.query(func.count(Document.doc_id)).scalar() or 0
        
        return {
            "fresh_docs_30d": fresh,
            "stale_docs_90d": stale,
            "total_docs": total,
            "freshness_rate": round(fresh / max(total, 1), 3),
        }
    except Exception as e:
        logger.warning("freshness_metrics_failed", error=str(e))
        return {"error": str(e)}


def generate_quality_report(db: Session, format: str = "markdown") -> str:
    """Generate a quality report."""
    metrics = get_quality_metrics(db)
    
    if format == "markdown":
        return _format_markdown_report(metrics)
    else:
        return str(metrics)


def _format_markdown_report(metrics: dict) -> str:
    """Format metrics as markdown report."""
    lines = [
        "# EAIP Quality Report",
        f"Generated: {metrics['generated_at']}",
        f"Period: Last {metrics['period_days']} days",
        "",
        "## Retrieval Quality",
        f"- Total Queries: {metrics['retrieval'].get('total_queries', 'N/A')}",
        f"- Avg Confidence: {metrics['retrieval'].get('avg_confidence', 'N/A')}",
        f"- Low Confidence Rate: {metrics['retrieval'].get('low_confidence_rate', 'N/A')}",
        "",
        "## Response Latency",
        f"- Average: {metrics['latency'].get('avg_ms', 'N/A')}ms",
        f"- Min: {metrics['latency'].get('min_ms', 'N/A')}ms",
        f"- Max: {metrics['latency'].get('max_ms', 'N/A')}ms",
        "",
        "## User Satisfaction",
        f"- Satisfaction Rate: {metrics['satisfaction'].get('satisfaction_rate', 'N/A')}",
        f"- Total Feedback: {metrics['satisfaction'].get('total_feedback', 'N/A')}",
        "",
        "## Coverage",
        f"- Indexed Documents: {metrics['coverage'].get('indexed_documents', 'N/A')}",
        f"- Open KB Gaps: {metrics['coverage'].get('open_gaps', 'N/A')}",
    ]
    
    return "\n".join(lines)
