"""
Knowledge Freshness Scoring Module

Applies time-decay to document relevance scores to favor recent information.
Formula: freshness_factor = exp(-lambda * days_since_update)

Configuration:
- FRESHNESS_LAMBDA: decay rate (0.01 = gentle decay, 0.1 = aggressive)
- FRESHNESS_MAX_AGE_DAYS: cap age for calculation (default 365)
"""

import math
import structlog
from datetime import datetime, timedelta
from typing import Optional

logger = structlog.get_logger()

# Configuration
FRESHNESS_LAMBDA = 0.005  # Decay rate - 0.005 means ~50% weight at 140 days old
FRESHNESS_MAX_AGE_DAYS = 365  # Cap at 1 year for calculation
FRESHNESS_MIN_FACTOR = 0.3  # Minimum freshness factor (never completely demote old docs)


def calculate_freshness_factor(
    updated_at: Optional[datetime | str],
    lambda_decay: float = FRESHNESS_LAMBDA,
) -> float:
    """
    Calculate freshness decay factor for a document.
    
    Args:
        updated_at: Document's last update timestamp (datetime or ISO string)
        lambda_decay: Decay rate (higher = faster decay)
    
    Returns:
        Freshness factor between FRESHNESS_MIN_FACTOR and 1.0
        1.0 = just updated, lower = older document
    """
    if not updated_at:
        # No date available - return neutral factor
        return 0.8
    
    # Parse if string
    if isinstance(updated_at, str):
        try:
            updated_at = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        except ValueError:
            logger.warning("invalid_date_format", date=updated_at)
            return 0.8
    
    # Calculate days since update
    now = datetime.utcnow()
    if updated_at.tzinfo:
        now = datetime.now(updated_at.tzinfo)
    
    delta = now - updated_at
    days_old = max(0, delta.days)
    
    # Cap at max age
    days_old = min(days_old, FRESHNESS_MAX_AGE_DAYS)
    
    # Calculate decay: exp(-lambda * days)
    freshness = math.exp(-lambda_decay * days_old)
    
    # Apply minimum floor
    return max(FRESHNESS_MIN_FACTOR, freshness)


def calculate_age_days(updated_at: Optional[datetime | str]) -> int:
    """Get age in days for display purposes."""
    if not updated_at:
        return -1  # Unknown
    
    if isinstance(updated_at, str):
        try:
            updated_at = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
        except ValueError:
            return -1
    
    now = datetime.utcnow()
    if updated_at.tzinfo:
        now = datetime.now(updated_at.tzinfo)
    
    return max(0, (now - updated_at).days)


def format_age_string(days: int) -> str:
    """Format age as human-readable string."""
    if days < 0:
        return "unknown age"
    elif days == 0:
        return "today"
    elif days == 1:
        return "yesterday"
    elif days < 7:
        return f"{days} days ago"
    elif days < 30:
        weeks = days // 7
        return f"{weeks} week{'s' if weeks > 1 else ''} ago"
    elif days < 365:
        months = days // 30
        return f"{months} month{'s' if months > 1 else ''} ago"
    else:
        years = days // 365
        return f"{years} year{'s' if years > 1 else ''} ago"


def apply_freshness_to_chunks(
    chunks: list[dict],
    freshness_weight: float = 0.15,
) -> list[dict]:
    """
    Apply freshness scoring to reranked chunks.
    
    Modifies rerank_score by mixing in freshness factor:
    final_score = (1 - weight) * rerank_score + weight * freshness_factor
    
    Args:
        chunks: List of chunks with 'rerank_score' and optionally 'updated_at'
        freshness_weight: How much freshness affects final score (0-1)
    
    Returns:
        Chunks with updated scores and freshness metadata
    """
    if not chunks:
        return chunks
    
    for chunk in chunks:
        # Get freshness data
        updated_at = chunk.get("updated_at")
        freshness_factor = calculate_freshness_factor(updated_at)
        age_days = calculate_age_days(updated_at)
        
        # Calculate blended score
        original_score = chunk.get("rerank_score", chunk.get("vector_score", 0.5))
        blended_score = (1 - freshness_weight) * original_score + freshness_weight * freshness_factor
        
        # Update chunk
        chunk["rerank_score"] = blended_score
        chunk["freshness_factor"] = freshness_factor
        chunk["age_days"] = age_days
        chunk["age_display"] = format_age_string(age_days)
    
    # Re-sort by updated score
    chunks.sort(key=lambda x: x.get("rerank_score", 0), reverse=True)
    
    logger.debug(
        "freshness_applied",
        chunk_count=len(chunks),
        top_freshness=chunks[0].get("freshness_factor") if chunks else None,
        top_age=chunks[0].get("age_display") if chunks else None,
    )
    
    return chunks


def get_freshness_summary(chunks: list[dict]) -> str:
    """
    Generate a freshness summary message for the answer.
    
    Returns a markdown string showing document ages if relevant.
    """
    if not chunks:
        return ""
    
    # Get unique documents with ages
    doc_ages = {}
    for chunk in chunks:
        doc_name = chunk.get("doc_name", "Unknown")
        if doc_name not in doc_ages:
            age_days = chunk.get("age_days", -1)
            doc_ages[doc_name] = {
                "days": age_days,
                "display": chunk.get("age_display", "unknown"),
            }
    
    # Check if any documents are notably old (> 90 days)
    old_docs = [
        (name, info) for name, info in doc_ages.items() 
        if info["days"] > 90
    ]
    
    if not old_docs:
        return ""
    
    # Format warning
    if len(old_docs) == 1:
        name, info = old_docs[0]
        return f"\n\n---\n📅 *Source document **{name}** was last updated {info['display']}. Consider verifying this information is still current.*"
    else:
        doc_list = ", ".join([f"**{name}** ({info['display']})" for name, info in old_docs[:3]])
        return f"\n\n---\n📅 *Some source documents may be outdated: {doc_list}. Consider verifying this information is still current.*"
