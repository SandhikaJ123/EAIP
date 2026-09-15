"""
EAIP Chunk-Level Feedback System — Phase 24.

Enables machine learning at the chunk level:
- Track user feedback on individual chunks (helpful/unhelpful)
- Compute and cache chunk quality scores
- Apply retrieval boosting based on feedback history
- Identify low-quality chunks for review
- Provide analytics for KB improvement

Usage:
    from eaip.core.chunk_feedback import (
        record_chunk_feedback,
        get_chunk_boost_scores,
        apply_feedback_boost,
        get_chunk_analytics,
    )
    
    # Record feedback
    await record_chunk_feedback(
        db, chunk_id="abc123", doc_id="doc-456",
        rating=1, query_text="how to reset password"
    )
    
    # Apply boost to search results
    boosted_results = apply_feedback_boost(results, boost_scores)
"""

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Optional

from sqlalchemy import func, desc
from sqlalchemy.orm import Session

from ..db.models import ChunkFeedback, ChunkQualityScore, Document, QueryLog

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Feedback reasons
class FeedbackReason(str, Enum):
    RELEVANT = "relevant"
    IRRELEVANT = "irrelevant"
    OUTDATED = "outdated"
    WRONG = "wrong"
    PARTIAL = "partial"
    DUPLICATE = "duplicate"
    TOO_VERBOSE = "too_verbose"
    TOO_BRIEF = "too_brief"


# Quality thresholds
MIN_FEEDBACK_FOR_BOOST = 3  # Minimum feedback count to apply boosting
LOW_QUALITY_THRESHOLD = 0.3  # Below this → flag for review
HIGH_QUALITY_THRESHOLD = 0.7  # Above this → eligible for promotion

# Boost multipliers
MAX_POSITIVE_BOOST = 1.3  # Maximum boost for high-quality chunks
MAX_NEGATIVE_PENALTY = 0.5  # Maximum penalty for low-quality chunks
NEUTRAL_BOOST = 1.0  # No boost

# Time decay (older feedback counts less)
RECENT_WINDOW_DAYS = 30
RECENT_WEIGHT = 2.0  # Recent feedback weighted 2x more


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class ChunkBoost:
    """Boost score for a chunk."""
    chunk_id: str
    boost_multiplier: float  # 0.5 - 1.3
    confidence: float  # 0-1 based on feedback count
    reason: str


@dataclass
class ChunkAnalytics:
    """Analytics for a single chunk."""
    chunk_id: str
    doc_id: str
    doc_title: Optional[str]
    helpfulness_score: float
    positive_count: int
    negative_count: int
    total_impressions: int
    trend: str  # "improving", "declining", "stable"
    common_feedback: list[str]
    is_flagged: bool
    flag_reason: Optional[str]


@dataclass
class FeedbackSummary:
    """Summary of feedback for analytics dashboard."""
    total_feedback_count: int
    positive_count: int
    negative_count: int
    unique_chunks: int
    flagged_chunks: int
    avg_helpfulness: float
    top_helpful_chunks: list[ChunkAnalytics]
    top_unhelpful_chunks: list[ChunkAnalytics]
    recent_trend: str  # "improving", "declining", "stable"
    feedback_by_reason: dict[str, int]


@dataclass
class FeedbackResult:
    """Result of recording feedback."""
    success: bool
    feedback_id: Optional[str]
    message: str
    chunk_new_score: Optional[float]


# ═══════════════════════════════════════════════════════════════════════════════
# CORE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def compute_text_hash(text: str) -> str:
    """Compute hash of chunk text for deduplication."""
    normalized = " ".join(text.lower().strip().split())
    return hashlib.sha256(normalized.encode()).hexdigest()[:64]


def record_chunk_feedback(
    db: Session,
    *,
    chunk_id: str,
    doc_id: str,
    rating: int,  # 1 or -1
    chunk_text: Optional[str] = None,
    query_text: Optional[str] = None,
    query_log_id: Optional[str] = None,
    user_id: Optional[str] = None,
    feedback_reason: Optional[str] = None,
    feedback_text: Optional[str] = None,
    original_rank: Optional[int] = None,
    original_score: Optional[float] = None,
) -> FeedbackResult:
    """
    Record user feedback on a specific chunk.
    
    Args:
        db: Database session
        chunk_id: Qdrant point ID
        doc_id: Document ID the chunk belongs to
        rating: 1 for helpful, -1 for unhelpful
        chunk_text: Optional chunk text for hash computation
        query_text: Query that retrieved this chunk
        query_log_id: Optional link to query log
        user_id: Optional user ID
        feedback_reason: Reason for feedback (from FeedbackReason enum)
        feedback_text: Optional detailed feedback
        original_rank: Position in search results
        original_score: Qdrant similarity score
        
    Returns:
        FeedbackResult with success status and new chunk score
    """
    try:
        # Validate rating
        if rating not in (-1, 1):
            return FeedbackResult(
                success=False,
                feedback_id=None,
                message="Rating must be 1 (helpful) or -1 (unhelpful)",
                chunk_new_score=None,
            )
        
        # Compute text hash if provided
        text_hash = compute_text_hash(chunk_text) if chunk_text else None
        
        # Check for duplicate feedback
        existing = db.query(ChunkFeedback).filter(
            ChunkFeedback.chunk_id == chunk_id,
            ChunkFeedback.user_id == user_id,
            ChunkFeedback.query_log_id == query_log_id,
        ).first()
        
        if existing:
            # Update existing feedback
            existing.rating = rating
            existing.feedback_reason = feedback_reason
            existing.feedback_text = feedback_text
            db.commit()
            
            # Update quality score
            new_score = update_chunk_quality_score(db, chunk_id, doc_id)
            
            return FeedbackResult(
                success=True,
                feedback_id=existing.id,
                message="Feedback updated",
                chunk_new_score=new_score,
            )
        
        # Create new feedback
        feedback = ChunkFeedback(
            chunk_id=chunk_id,
            doc_id=doc_id,
            chunk_text_hash=text_hash,
            query_log_id=query_log_id,
            user_id=user_id,
            query_text=query_text,
            rating=rating,
            feedback_reason=feedback_reason,
            feedback_text=feedback_text,
            original_rank=original_rank,
            original_score=original_score,
        )
        
        db.add(feedback)
        db.commit()
        db.refresh(feedback)
        
        # Update quality score
        new_score = update_chunk_quality_score(db, chunk_id, doc_id)
        
        logger.info(f"Recorded feedback for chunk {chunk_id[:8]}...: rating={rating}")
        
        return FeedbackResult(
            success=True,
            feedback_id=feedback.id,
            message="Feedback recorded",
            chunk_new_score=new_score,
        )
        
    except Exception as e:
        logger.error(f"Error recording chunk feedback: {e}")
        db.rollback()
        return FeedbackResult(
            success=False,
            feedback_id=None,
            message=f"Error: {str(e)}",
            chunk_new_score=None,
        )


def update_chunk_quality_score(
    db: Session,
    chunk_id: str,
    doc_id: str,
) -> float:
    """
    Update the aggregated quality score for a chunk.
    
    Args:
        db: Database session
        chunk_id: Qdrant point ID
        doc_id: Document ID
        
    Returns:
        New helpfulness score (0-1)
    """
    # Get all feedback for this chunk
    all_feedback = db.query(ChunkFeedback).filter(
        ChunkFeedback.chunk_id == chunk_id
    ).all()
    
    # Calculate scores
    positive = sum(1 for f in all_feedback if f.rating == 1)
    negative = sum(1 for f in all_feedback if f.rating == -1)
    total = positive + negative
    
    # Recent feedback (last 30 days)
    recent_cutoff = datetime.utcnow() - timedelta(days=RECENT_WINDOW_DAYS)
    recent_feedback = [f for f in all_feedback if f.created_at >= recent_cutoff]
    recent_positive = sum(1 for f in recent_feedback if f.rating == 1)
    recent_negative = sum(1 for f in recent_feedback if f.rating == -1)
    
    # Calculate weighted helpfulness score
    if total == 0:
        helpfulness = 0.5  # Neutral if no feedback
    else:
        # Weight recent feedback more heavily
        old_positive = positive - recent_positive
        old_negative = negative - recent_negative
        
        weighted_positive = old_positive + (recent_positive * RECENT_WEIGHT)
        weighted_negative = old_negative + (recent_negative * RECENT_WEIGHT)
        weighted_total = weighted_positive + weighted_negative
        
        helpfulness = weighted_positive / weighted_total
    
    # Determine if should be flagged
    is_flagged = False
    flag_reason = None
    
    if total >= MIN_FEEDBACK_FOR_BOOST:
        if helpfulness < LOW_QUALITY_THRESHOLD:
            is_flagged = True
            # Determine reason from feedback
            reasons = [f.feedback_reason for f in all_feedback if f.feedback_reason and f.rating == -1]
            if reasons:
                most_common = max(set(reasons), key=reasons.count)
                flag_reason = f"Low quality: {most_common} (score: {helpfulness:.2f})"
            else:
                flag_reason = f"Low quality score: {helpfulness:.2f}"
    
    # Update or create quality score record
    quality_score = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.chunk_id == chunk_id
    ).first()
    
    if quality_score:
        quality_score.helpfulness_score = helpfulness
        quality_score.positive_count = positive
        quality_score.negative_count = negative
        quality_score.recent_positive = recent_positive
        quality_score.recent_negative = recent_negative
        quality_score.is_flagged = is_flagged
        quality_score.flag_reason = flag_reason
        quality_score.last_feedback_at = datetime.utcnow()
    else:
        quality_score = ChunkQualityScore(
            chunk_id=chunk_id,
            doc_id=doc_id,
            helpfulness_score=helpfulness,
            positive_count=positive,
            negative_count=negative,
            recent_positive=recent_positive,
            recent_negative=recent_negative,
            is_flagged=is_flagged,
            flag_reason=flag_reason,
            last_feedback_at=datetime.utcnow(),
        )
        db.add(quality_score)
    
    db.commit()
    
    return helpfulness


def record_chunk_impression(
    db: Session,
    chunk_id: str,
    doc_id: str,
) -> None:
    """
    Record that a chunk was shown in search results (impression).
    Used for CTR-style analytics.
    """
    quality_score = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.chunk_id == chunk_id
    ).first()
    
    if quality_score:
        quality_score.total_impressions += 1
    else:
        quality_score = ChunkQualityScore(
            chunk_id=chunk_id,
            doc_id=doc_id,
            total_impressions=1,
        )
        db.add(quality_score)
    
    db.commit()


# ═══════════════════════════════════════════════════════════════════════════════
# RETRIEVAL BOOSTING
# ═══════════════════════════════════════════════════════════════════════════════


def get_chunk_boost_scores(
    db: Session,
    chunk_ids: list[str],
) -> dict[str, ChunkBoost]:
    """
    Get boost scores for a list of chunks.
    
    Args:
        db: Database session
        chunk_ids: List of Qdrant point IDs
        
    Returns:
        Dictionary mapping chunk_id to ChunkBoost
    """
    if not chunk_ids:
        return {}
    
    # Get quality scores for all chunks
    quality_scores = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.chunk_id.in_(chunk_ids)
    ).all()
    
    # Build boost map
    boost_map = {}
    for qs in quality_scores:
        total_feedback = qs.positive_count + qs.negative_count
        
        # Only boost if enough feedback
        if total_feedback < MIN_FEEDBACK_FOR_BOOST:
            confidence = total_feedback / MIN_FEEDBACK_FOR_BOOST
            boost_map[qs.chunk_id] = ChunkBoost(
                chunk_id=qs.chunk_id,
                boost_multiplier=NEUTRAL_BOOST,
                confidence=confidence,
                reason=f"Insufficient feedback ({total_feedback}/{MIN_FEEDBACK_FOR_BOOST})",
            )
            continue
        
        # Calculate boost based on helpfulness
        helpfulness = float(qs.helpfulness_score)
        
        if helpfulness >= HIGH_QUALITY_THRESHOLD:
            # Positive boost
            boost_range = MAX_POSITIVE_BOOST - NEUTRAL_BOOST
            boost = NEUTRAL_BOOST + (boost_range * (helpfulness - 0.5) / 0.5)
            boost_map[qs.chunk_id] = ChunkBoost(
                chunk_id=qs.chunk_id,
                boost_multiplier=min(boost, MAX_POSITIVE_BOOST),
                confidence=min(total_feedback / 10, 1.0),
                reason=f"High quality: {helpfulness:.2f}",
            )
        elif helpfulness <= LOW_QUALITY_THRESHOLD:
            # Negative penalty
            penalty_range = NEUTRAL_BOOST - MAX_NEGATIVE_PENALTY
            penalty = NEUTRAL_BOOST - (penalty_range * (0.5 - helpfulness) / 0.5)
            boost_map[qs.chunk_id] = ChunkBoost(
                chunk_id=qs.chunk_id,
                boost_multiplier=max(penalty, MAX_NEGATIVE_PENALTY),
                confidence=min(total_feedback / 10, 1.0),
                reason=f"Low quality: {helpfulness:.2f}",
            )
        else:
            # Neutral
            boost_map[qs.chunk_id] = ChunkBoost(
                chunk_id=qs.chunk_id,
                boost_multiplier=NEUTRAL_BOOST,
                confidence=min(total_feedback / 10, 1.0),
                reason="Average quality",
            )
    
    # Add neutral boosts for chunks without quality data
    for chunk_id in chunk_ids:
        if chunk_id not in boost_map:
            boost_map[chunk_id] = ChunkBoost(
                chunk_id=chunk_id,
                boost_multiplier=NEUTRAL_BOOST,
                confidence=0.0,
                reason="No feedback data",
            )
    
    return boost_map


def apply_feedback_boost(
    results: list[dict[str, Any]],
    boost_scores: dict[str, ChunkBoost],
    score_key: str = "score",
    id_key: str = "id",
) -> list[dict[str, Any]]:
    """
    Apply feedback-based boosting to search results.
    
    Args:
        results: List of search results with scores
        boost_scores: Dictionary of chunk_id to ChunkBoost
        score_key: Key for the score field in results
        id_key: Key for the chunk ID field in results
        
    Returns:
        Re-ranked results with boosted scores
    """
    if not results or not boost_scores:
        return results
    
    # Apply boosts
    boosted = []
    for result in results:
        chunk_id = str(result.get(id_key, ""))
        original_score = result.get(score_key, 0.0)
        
        boost = boost_scores.get(chunk_id)
        if boost and boost.confidence > 0.3:  # Only apply if sufficient confidence
            boosted_score = original_score * boost.boost_multiplier
            result_copy = result.copy()
            result_copy[score_key] = boosted_score
            result_copy["_original_score"] = original_score
            result_copy["_boost_applied"] = boost.boost_multiplier
            result_copy["_boost_reason"] = boost.reason
            boosted.append(result_copy)
        else:
            boosted.append(result)
    
    # Re-sort by boosted score
    boosted.sort(key=lambda x: x.get(score_key, 0), reverse=True)
    
    return boosted


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════


def get_chunk_analytics(
    db: Session,
    chunk_id: str,
) -> Optional[ChunkAnalytics]:
    """Get detailed analytics for a single chunk."""
    quality = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.chunk_id == chunk_id
    ).first()
    
    if not quality:
        return None
    
    # Get document title
    doc = db.query(Document).filter(Document.doc_id == quality.doc_id).first()
    doc_title = doc.title if doc else None
    
    # Get feedback reasons
    feedback = db.query(ChunkFeedback).filter(
        ChunkFeedback.chunk_id == chunk_id
    ).all()
    
    reasons = [f.feedback_reason for f in feedback if f.feedback_reason]
    common_feedback = list(set(reasons))
    
    # Determine trend
    recent_ratio = (quality.recent_positive / max(quality.recent_positive + quality.recent_negative, 1))
    overall_ratio = float(quality.helpfulness_score)
    
    if recent_ratio > overall_ratio + 0.1:
        trend = "improving"
    elif recent_ratio < overall_ratio - 0.1:
        trend = "declining"
    else:
        trend = "stable"
    
    return ChunkAnalytics(
        chunk_id=chunk_id,
        doc_id=quality.doc_id,
        doc_title=doc_title,
        helpfulness_score=float(quality.helpfulness_score),
        positive_count=quality.positive_count,
        negative_count=quality.negative_count,
        total_impressions=quality.total_impressions,
        trend=trend,
        common_feedback=common_feedback,
        is_flagged=quality.is_flagged,
        flag_reason=quality.flag_reason,
    )


def get_feedback_summary(
    db: Session,
    days: int = 30,
    limit: int = 10,
) -> FeedbackSummary:
    """
    Get summary of chunk feedback for analytics dashboard.
    
    Args:
        db: Database session
        days: Number of days to analyze
        limit: Number of top/bottom chunks to return
        
    Returns:
        FeedbackSummary with aggregated analytics
    """
    cutoff = datetime.utcnow() - timedelta(days=days)
    
    # Total feedback
    feedback_query = db.query(ChunkFeedback).filter(
        ChunkFeedback.created_at >= cutoff
    )
    all_feedback = feedback_query.all()
    
    positive = sum(1 for f in all_feedback if f.rating == 1)
    negative = sum(1 for f in all_feedback if f.rating == -1)
    
    # Unique chunks
    unique_chunks = len(set(f.chunk_id for f in all_feedback))
    
    # Flagged chunks
    flagged_count = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.is_flagged == True
    ).count()
    
    # Average helpfulness
    avg_result = db.query(func.avg(ChunkQualityScore.helpfulness_score)).scalar()
    avg_helpfulness = float(avg_result) if avg_result else 0.5
    
    # Top helpful chunks
    top_helpful = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.positive_count + ChunkQualityScore.negative_count >= MIN_FEEDBACK_FOR_BOOST
    ).order_by(desc(ChunkQualityScore.helpfulness_score)).limit(limit).all()
    
    top_helpful_analytics = []
    for qs in top_helpful:
        analytics = get_chunk_analytics(db, qs.chunk_id)
        if analytics:
            top_helpful_analytics.append(analytics)
    
    # Top unhelpful chunks
    top_unhelpful = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.positive_count + ChunkQualityScore.negative_count >= MIN_FEEDBACK_FOR_BOOST
    ).order_by(ChunkQualityScore.helpfulness_score).limit(limit).all()
    
    top_unhelpful_analytics = []
    for qs in top_unhelpful:
        analytics = get_chunk_analytics(db, qs.chunk_id)
        if analytics:
            top_unhelpful_analytics.append(analytics)
    
    # Feedback by reason
    reason_counts = {}
    for f in all_feedback:
        if f.feedback_reason:
            reason_counts[f.feedback_reason] = reason_counts.get(f.feedback_reason, 0) + 1
    
    # Recent trend
    mid_point = cutoff + timedelta(days=days // 2)
    first_half = [f for f in all_feedback if f.created_at < mid_point]
    second_half = [f for f in all_feedback if f.created_at >= mid_point]
    
    first_positive = sum(1 for f in first_half if f.rating == 1) / max(len(first_half), 1)
    second_positive = sum(1 for f in second_half if f.rating == 1) / max(len(second_half), 1)
    
    if second_positive > first_positive + 0.1:
        recent_trend = "improving"
    elif second_positive < first_positive - 0.1:
        recent_trend = "declining"
    else:
        recent_trend = "stable"
    
    return FeedbackSummary(
        total_feedback_count=len(all_feedback),
        positive_count=positive,
        negative_count=negative,
        unique_chunks=unique_chunks,
        flagged_chunks=flagged_count,
        avg_helpfulness=avg_helpfulness,
        top_helpful_chunks=top_helpful_analytics,
        top_unhelpful_chunks=top_unhelpful_analytics,
        recent_trend=recent_trend,
        feedback_by_reason=reason_counts,
    )


def get_flagged_chunks(
    db: Session,
    limit: int = 50,
) -> list[ChunkAnalytics]:
    """Get chunks flagged for review."""
    flagged = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.is_flagged == True
    ).order_by(ChunkQualityScore.helpfulness_score).limit(limit).all()
    
    result = []
    for qs in flagged:
        analytics = get_chunk_analytics(db, qs.chunk_id)
        if analytics:
            result.append(analytics)
    
    return result


def resolve_flagged_chunk(
    db: Session,
    chunk_id: str,
    action: str,  # "keep", "remove", "update"
) -> bool:
    """
    Mark a flagged chunk as reviewed.
    
    Args:
        db: Database session
        chunk_id: Qdrant point ID
        action: Action taken ("keep", "remove", "update")
        
    Returns:
        True if successful
    """
    quality = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.chunk_id == chunk_id
    ).first()
    
    if not quality:
        return False
    
    quality.is_flagged = False
    quality.flag_reason = f"Resolved: {action} at {datetime.utcnow().isoformat()}"
    db.commit()
    
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def format_analytics_for_display(analytics: ChunkAnalytics) -> str:
    """Format chunk analytics for display."""
    lines = [
        f"📊 **Chunk Analytics**",
        f"Document: {analytics.doc_title or analytics.doc_id}",
        f"Helpfulness: {analytics.helpfulness_score:.0%}",
        f"Feedback: +{analytics.positive_count} / -{analytics.negative_count}",
        f"Impressions: {analytics.total_impressions}",
        f"Trend: {analytics.trend}",
    ]
    
    if analytics.is_flagged:
        lines.append(f"⚠️ Flagged: {analytics.flag_reason}")
    
    if analytics.common_feedback:
        lines.append(f"Common feedback: {', '.join(analytics.common_feedback)}")
    
    return "\n".join(lines)


def format_summary_for_display(summary: FeedbackSummary) -> str:
    """Format feedback summary for display."""
    lines = [
        f"📈 **Chunk Feedback Summary**",
        f"",
        f"**Overview:**",
        f"- Total feedback: {summary.total_feedback_count}",
        f"- Positive: {summary.positive_count} ({summary.positive_count/(summary.positive_count+summary.negative_count)*100:.0f}%)" if summary.total_feedback_count > 0 else "- Positive: 0",
        f"- Negative: {summary.negative_count}",
        f"- Unique chunks rated: {summary.unique_chunks}",
        f"- Flagged for review: {summary.flagged_chunks}",
        f"- Average helpfulness: {summary.avg_helpfulness:.0%}",
        f"- Recent trend: {summary.recent_trend}",
    ]
    
    if summary.feedback_by_reason:
        lines.append(f"")
        lines.append(f"**Feedback by Reason:**")
        for reason, count in sorted(summary.feedback_by_reason.items(), key=lambda x: -x[1]):
            lines.append(f"- {reason}: {count}")
    
    if summary.top_helpful_chunks:
        lines.append(f"")
        lines.append(f"**Top Helpful Chunks:**")
        for i, chunk in enumerate(summary.top_helpful_chunks[:5], 1):
            lines.append(f"{i}. {chunk.doc_title or chunk.doc_id[:8]} ({chunk.helpfulness_score:.0%})")
    
    if summary.top_unhelpful_chunks:
        lines.append(f"")
        lines.append(f"**Chunks Needing Review:**")
        for i, chunk in enumerate(summary.top_unhelpful_chunks[:5], 1):
            lines.append(f"{i}. {chunk.doc_title or chunk.doc_id[:8]} ({chunk.helpfulness_score:.0%})")
    
    return "\n".join(lines)
