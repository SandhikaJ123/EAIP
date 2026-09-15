"""
EAIP Confidence Scoring — Phase 7

Calculates confidence scores for retrieval and response grounding.
Helps users understand how reliable the answer is.
"""

from typing import Optional
import structlog
import re

logger = structlog.get_logger()


def calculate_retrieval_confidence(chunks: list[dict]) -> float:
    """
    Calculate confidence based on retrieved chunk quality.
    
    Factors:
    - Top chunk score
    - Score distribution (gap between top and bottom)
    - Number of relevant chunks (above threshold)
    
    Args:
        chunks: List of chunks with 'score' field
        
    Returns:
        Confidence score 0.0-1.0
    """
    if not chunks:
        return 0.0
    
    scores = [c.get("score", c.get("confidence", 0.0)) for c in chunks]
    if not scores:
        return 0.0
    
    # Top score contribution (40%)
    top_score = max(scores)
    top_contribution = top_score * 0.4
    
    # Score concentration (30%) - how many are above 0.5
    relevant_count = sum(1 for s in scores if s >= 0.5)
    concentration = min(relevant_count / 3.0, 1.0) * 0.3  # Ideal: 3+ relevant
    
    # Score consistency (30%) - low variance is good
    avg_score = sum(scores) / len(scores)
    variance = sum((s - avg_score) ** 2 for s in scores) / len(scores)
    consistency = (1 - min(variance, 0.25) / 0.25) * 0.3
    
    confidence = top_contribution + concentration + consistency
    return min(max(confidence, 0.0), 1.0)


def calculate_grounding_confidence(answer: str, chunks: list[dict]) -> float:
    """
    Calculate how well the answer is grounded in source chunks.
    
    Factors:
    - Key terms from chunks appearing in answer
    - Answer length vs context length ratio
    - Presence of hedging language (reduces confidence)
    
    Args:
        answer: Generated answer text
        chunks: Source chunks used to generate answer
        
    Returns:
        Grounding confidence score 0.0-1.0
    """
    if not answer or not chunks:
        return 0.0
    
    # Combine chunk text
    context = " ".join(c.get("text", "") for c in chunks)
    if not context:
        return 0.0
    
    answer_lower = answer.lower()
    context_lower = context.lower()
    
    # Extract key terms from context (simple word-based)
    context_words = set(re.findall(r'\b\w{4,}\b', context_lower))
    answer_words = set(re.findall(r'\b\w{4,}\b', answer_lower))
    
    # Term overlap (50%)
    if context_words:
        overlap = len(answer_words & context_words) / len(context_words)
        term_score = min(overlap * 2, 1.0) * 0.5  # Double weight for overlap
    else:
        term_score = 0.0
    
    # Length ratio (25%) - answer shouldn't be much longer than context
    ratio = len(answer) / max(len(context), 1)
    if ratio <= 1.0:
        length_score = 0.25
    elif ratio <= 2.0:
        length_score = (2.0 - ratio) * 0.25
    else:
        length_score = 0.0
    
    # Hedging detection (25%) - hedging reduces confidence
    hedging_phrases = [
        "i'm not sure", "i think", "possibly", "perhaps", "might be",
        "could be", "may be", "it seems", "appears to", "based on my knowledge",
        "i don't have information", "cannot find", "not mentioned",
    ]
    hedging_count = sum(1 for phrase in hedging_phrases if phrase in answer_lower)
    hedging_penalty = min(hedging_count * 0.1, 0.25)
    hedging_score = 0.25 - hedging_penalty
    
    confidence = term_score + length_score + hedging_score
    return min(max(confidence, 0.0), 1.0)


def calculate_overall_confidence(
    retrieval_confidence: float,
    grounding_confidence: float,
    source_count: int = 0,
) -> dict:
    """
    Calculate overall confidence with breakdown.
    
    Args:
        retrieval_confidence: Score from calculate_retrieval_confidence
        grounding_confidence: Score from calculate_grounding_confidence
        source_count: Number of sources used
        
    Returns:
        Dict with overall score and breakdown
    """
    # Source bonus (up to 0.1 for 3+ sources)
    source_bonus = min(source_count / 30.0, 0.1)
    
    # Weighted average
    overall = (retrieval_confidence * 0.4 + grounding_confidence * 0.5 + source_bonus)
    
    # Determine confidence level
    if overall >= 0.8:
        level = "high"
    elif overall >= 0.6:
        level = "medium"
    elif overall >= 0.4:
        level = "low"
    else:
        level = "very_low"
    
    return {
        "overall": round(overall, 2),
        "level": level,
        "retrieval": round(retrieval_confidence, 2),
        "grounding": round(grounding_confidence, 2),
        "source_count": source_count,
        "is_low": overall < 0.5,
    }


def format_confidence_indicator(confidence: float) -> str:
    """Format confidence as a visual indicator."""
    if confidence >= 0.8:
        return "🟢 High confidence"
    elif confidence >= 0.6:
        return "🟡 Medium confidence"
    elif confidence >= 0.4:
        return "🟠 Low confidence"
    else:
        return "🔴 Very low confidence"
