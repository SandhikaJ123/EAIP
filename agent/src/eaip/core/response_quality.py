"""
Response Quality Scoring & Monitoring (Phase 22)

Automatically assess the quality of generated responses:
- Multi-dimensional quality scoring
- Completeness, relevance, coherence metrics
- Source coverage analysis
- Quality trend monitoring
- Low-quality alerts
"""

import re
import structlog
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Quality thresholds
QUALITY_EXCELLENT_THRESHOLD = 0.85
QUALITY_GOOD_THRESHOLD = 0.70
QUALITY_ACCEPTABLE_THRESHOLD = 0.50
QUALITY_POOR_THRESHOLD = 0.30

# Minimum expected response length by intent
MIN_RESPONSE_LENGTH = {
    "factual": 50,
    "summary": 200,
    "procedural": 150,
    "comparison": 200,
    "explanation": 100,
    "default": 30,
}


class QualityLevel(str, Enum):
    """Quality classification levels."""
    EXCELLENT = "excellent"
    GOOD = "good"
    ACCEPTABLE = "acceptable"
    POOR = "poor"
    VERY_POOR = "very_poor"


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class QualityDimension:
    """Score for a single quality dimension."""
    name: str
    score: float  # 0.0 - 1.0
    weight: float  # Contribution to overall score
    details: str = ""


@dataclass
class ResponseQualityScore:
    """Complete quality assessment for a response."""
    overall_score: float
    level: QualityLevel
    dimensions: list[QualityDimension] = field(default_factory=list)
    
    # Individual scores
    completeness_score: float = 0.0
    relevance_score: float = 0.0
    coherence_score: float = 0.0
    source_coverage_score: float = 0.0
    specificity_score: float = 0.0
    
    # Metadata
    response_length: int = 0
    source_count: int = 0
    has_structure: bool = False
    has_examples: bool = False
    
    # Issues detected
    issues: list[str] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)


@dataclass
class QualityMetrics:
    """Aggregated quality metrics for monitoring."""
    period: str  # e.g., "last_7_days"
    total_responses: int
    avg_quality_score: float
    excellent_count: int
    good_count: int
    acceptable_count: int
    poor_count: int
    very_poor_count: int
    
    # Dimension averages
    avg_completeness: float = 0.0
    avg_relevance: float = 0.0
    avg_coherence: float = 0.0
    avg_source_coverage: float = 0.0
    
    # Trends
    quality_trend: str = "stable"  # "improving", "stable", "declining"
    common_issues: list[str] = field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════════════════
# SCORING FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def score_completeness(
    response: str,
    query: str,
    intent: str = "default",
) -> QualityDimension:
    """
    Score how complete the response is.
    
    Checks:
    - Response length vs expected minimum
    - Answered the actual question
    - Covered multiple aspects
    """
    score = 0.0
    details_parts = []
    
    # Length check
    min_length = MIN_RESPONSE_LENGTH.get(intent, MIN_RESPONSE_LENGTH["default"])
    response_length = len(response)
    
    if response_length >= min_length * 2:
        length_score = 1.0
    elif response_length >= min_length:
        length_score = 0.8
    elif response_length >= min_length * 0.5:
        length_score = 0.5
    else:
        length_score = 0.3
    
    score += length_score * 0.4
    details_parts.append(f"length: {length_score:.1f}")
    
    # Question coverage - check if response relates to query keywords
    query_words = set(re.findall(r'\b\w{4,}\b', query.lower()))
    response_lower = response.lower()
    
    if query_words:
        covered = sum(1 for w in query_words if w in response_lower)
        coverage_ratio = covered / len(query_words)
        coverage_score = min(1.0, coverage_ratio * 1.2)  # Bonus for high coverage
    else:
        coverage_score = 0.5
    
    score += coverage_score * 0.4
    details_parts.append(f"coverage: {coverage_score:.1f}")
    
    # Structure check - does it have multiple parts/sections?
    has_bullets = bool(re.search(r'[-•*]\s+\w', response))
    has_numbers = bool(re.search(r'\d+[.)\s]+\w', response))
    has_headers = bool(re.search(r'\n#+\s+\w|\n\*\*\w+\*\*', response))
    
    structure_score = 0.0
    if has_bullets or has_numbers:
        structure_score += 0.5
    if has_headers:
        structure_score += 0.5
    
    score += structure_score * 0.2
    details_parts.append(f"structure: {structure_score:.1f}")
    
    return QualityDimension(
        name="completeness",
        score=min(1.0, score),
        weight=0.25,
        details=", ".join(details_parts),
    )


def score_relevance(
    response: str,
    query: str,
    sources: list[dict],
) -> QualityDimension:
    """
    Score how relevant the response is to the query.
    
    Checks:
    - Query terms in response
    - Topic alignment
    - Not off-topic tangents
    """
    score = 0.0
    details_parts = []
    
    # Extract meaningful words from query (4+ chars)
    query_terms = set(re.findall(r'\b\w{4,}\b', query.lower()))
    response_lower = response.lower()
    
    # Direct term matching
    if query_terms:
        matches = sum(1 for t in query_terms if t in response_lower)
        term_ratio = matches / len(query_terms)
        term_score = min(1.0, term_ratio * 1.2)
    else:
        term_score = 0.5
    
    score += term_score * 0.5
    details_parts.append(f"terms: {term_score:.1f}")
    
    # Source relevance - if we have sources, check they're being used
    if sources:
        source_texts = " ".join([s.get("text", "")[:200] for s in sources[:3]])
        source_terms = set(re.findall(r'\b\w{5,}\b', source_texts.lower()))
        
        if source_terms:
            source_used = sum(1 for t in source_terms if t in response_lower)
            source_ratio = source_used / min(len(source_terms), 20)
            source_score = min(1.0, source_ratio * 2)
        else:
            source_score = 0.5
    else:
        source_score = 0.5  # No sources to check against
    
    score += source_score * 0.3
    details_parts.append(f"source_use: {source_score:.1f}")
    
    # Check for irrelevant filler
    filler_patterns = [
        r"as an ai", r"i cannot", r"i'm not able",
        r"i don't have access", r"please provide more",
    ]
    has_filler = any(re.search(p, response_lower) for p in filler_patterns)
    filler_score = 0.5 if has_filler else 1.0
    
    score += filler_score * 0.2
    details_parts.append(f"no_filler: {filler_score:.1f}")
    
    return QualityDimension(
        name="relevance",
        score=min(1.0, score),
        weight=0.30,
        details=", ".join(details_parts),
    )


def score_coherence(response: str) -> QualityDimension:
    """
    Score the coherence and readability of the response.
    
    Checks:
    - Sentence structure
    - Logical flow indicators
    - No broken/incomplete sentences
    """
    score = 0.0
    details_parts = []
    
    # Sentence count and average length
    sentences = re.split(r'[.!?]+', response)
    sentences = [s.strip() for s in sentences if len(s.strip()) > 10]
    
    if not sentences:
        return QualityDimension(
            name="coherence",
            score=0.2,
            weight=0.20,
            details="no_sentences",
        )
    
    avg_sentence_length = sum(len(s) for s in sentences) / len(sentences)
    
    # Ideal range is 60-150 chars per sentence
    if 60 <= avg_sentence_length <= 150:
        length_score = 1.0
    elif 40 <= avg_sentence_length <= 200:
        length_score = 0.7
    else:
        length_score = 0.4
    
    score += length_score * 0.4
    details_parts.append(f"sentence_len: {length_score:.1f}")
    
    # Flow indicators (transitions, connectors)
    flow_words = [
        "however", "therefore", "additionally", "furthermore",
        "first", "second", "next", "finally", "also", "moreover",
        "for example", "such as", "including", "specifically",
    ]
    response_lower = response.lower()
    flow_count = sum(1 for w in flow_words if w in response_lower)
    flow_score = min(1.0, flow_count * 0.2 + 0.4)
    
    score += flow_score * 0.3
    details_parts.append(f"flow: {flow_score:.1f}")
    
    # Check for broken text
    broken_patterns = [
        r'\.\.\.',  # Trailing ellipsis
        r'\[.*?\]',  # Placeholder brackets
        r'<.*?>',    # HTML tags
        r'\n{3,}',   # Excessive newlines
    ]
    broken_count = sum(len(re.findall(p, response)) for p in broken_patterns)
    broken_score = 1.0 if broken_count == 0 else max(0.3, 1.0 - broken_count * 0.2)
    
    score += broken_score * 0.3
    details_parts.append(f"clean: {broken_score:.1f}")
    
    return QualityDimension(
        name="coherence",
        score=min(1.0, score),
        weight=0.20,
        details=", ".join(details_parts),
    )


def score_source_coverage(
    response: str,
    sources: list[dict],
) -> QualityDimension:
    """
    Score how well the response uses available sources.
    
    Checks:
    - Number of sources cited
    - Source content reflected in response
    - Not fabricating beyond sources
    """
    if not sources:
        return QualityDimension(
            name="source_coverage",
            score=0.5,  # Neutral - no sources to check
            weight=0.15,
            details="no_sources",
        )
    
    score = 0.0
    details_parts = []
    
    # Source count (ideal is 2-5 for most queries)
    source_count = len(sources)
    if 2 <= source_count <= 5:
        count_score = 1.0
    elif source_count == 1:
        count_score = 0.7
    elif source_count <= 8:
        count_score = 0.8
    else:
        count_score = 0.6  # Too many might indicate over-retrieval
    
    score += count_score * 0.3
    details_parts.append(f"count: {count_score:.1f}")
    
    # Check if source content appears in response
    response_lower = response.lower()
    sources_used = 0
    
    for source in sources[:5]:  # Check top 5
        source_text = source.get("text", "")[:300].lower()
        source_words = set(re.findall(r'\b\w{6,}\b', source_text))
        
        if source_words:
            matches = sum(1 for w in source_words if w in response_lower)
            if matches >= 2:  # At least 2 words from source
                sources_used += 1
    
    if sources:
        usage_ratio = sources_used / min(len(sources), 5)
        usage_score = min(1.0, usage_ratio * 1.5)
    else:
        usage_score = 0.5
    
    score += usage_score * 0.5
    details_parts.append(f"usage: {usage_score:.1f}")
    
    # Check for explicit citations
    citation_patterns = [
        r'\[\d+\]', r'\[source', r'according to', r'based on',
        r'from the document', r'the policy states',
    ]
    has_citations = any(re.search(p, response.lower()) for p in citation_patterns)
    citation_score = 1.0 if has_citations else 0.6
    
    score += citation_score * 0.2
    details_parts.append(f"citations: {citation_score:.1f}")
    
    return QualityDimension(
        name="source_coverage",
        score=min(1.0, score),
        weight=0.15,
        details=", ".join(details_parts),
    )


def score_specificity(
    response: str,
    query: str,
) -> QualityDimension:
    """
    Score how specific and actionable the response is.
    
    Checks:
    - Contains specific values/numbers
    - Has concrete examples
    - Avoids vague language
    """
    score = 0.0
    details_parts = []
    response_lower = response.lower()
    
    # Check for specific values (numbers, percentages, dates)
    has_numbers = bool(re.search(r'\b\d+(?:\.\d+)?%?\b', response))
    has_dates = bool(re.search(r'\b(?:january|february|march|april|may|june|july|august|september|october|november|december|\d{1,2}/\d{1,2}/\d{2,4}|\d{4})\b', response_lower))
    has_amounts = bool(re.search(r'\$[\d,]+|\d+(?:,\d{3})*(?:\.\d{2})?', response))
    
    specifics_score = 0.4
    if has_numbers:
        specifics_score += 0.2
    if has_dates:
        specifics_score += 0.2
    if has_amounts:
        specifics_score += 0.2
    
    score += specifics_score * 0.4
    details_parts.append(f"specifics: {specifics_score:.1f}")
    
    # Check for examples
    example_patterns = [
        "for example", "such as", "including", "like",
        "e.g.", "for instance", "to illustrate",
    ]
    has_examples = any(p in response_lower for p in example_patterns)
    example_score = 1.0 if has_examples else 0.5
    
    score += example_score * 0.3
    details_parts.append(f"examples: {example_score:.1f}")
    
    # Penalize vague language
    vague_patterns = [
        r"\bmight\b", r"\bmaybe\b", r"\bperhaps\b", r"\bpossibly\b",
        r"\bgenerally\b", r"\busually\b", r"\bsometimes\b",
        r"\bit depends\b", r"\bvaries\b",
    ]
    vague_count = sum(len(re.findall(p, response_lower)) for p in vague_patterns)
    vague_score = max(0.3, 1.0 - vague_count * 0.15)
    
    score += vague_score * 0.3
    details_parts.append(f"concrete: {vague_score:.1f}")
    
    return QualityDimension(
        name="specificity",
        score=min(1.0, score),
        weight=0.10,
        details=", ".join(details_parts),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN SCORING FUNCTION
# ═══════════════════════════════════════════════════════════════════════════════


def score_response_quality(
    response: str,
    query: str,
    sources: Optional[list[dict]] = None,
    intent: str = "default",
    confidence: float = 0.5,
) -> ResponseQualityScore:
    """
    Calculate comprehensive quality score for a response.
    
    Args:
        response: The generated response text
        query: Original user query
        sources: Retrieved source documents
        intent: Query intent type
        confidence: Retrieval confidence (0-1)
    
    Returns:
        ResponseQualityScore with overall score and breakdowns
    """
    sources = sources or []
    
    # Calculate individual dimensions
    completeness = score_completeness(response, query, intent)
    relevance = score_relevance(response, query, sources)
    coherence = score_coherence(response)
    source_coverage = score_source_coverage(response, sources)
    specificity = score_specificity(response, query)
    
    dimensions = [completeness, relevance, coherence, source_coverage, specificity]
    
    # Calculate weighted overall score
    total_weight = sum(d.weight for d in dimensions)
    overall_score = sum(d.score * d.weight for d in dimensions) / total_weight
    
    # Factor in retrieval confidence
    overall_score = overall_score * 0.8 + confidence * 0.2
    overall_score = min(1.0, max(0.0, overall_score))
    
    # Determine quality level
    if overall_score >= QUALITY_EXCELLENT_THRESHOLD:
        level = QualityLevel.EXCELLENT
    elif overall_score >= QUALITY_GOOD_THRESHOLD:
        level = QualityLevel.GOOD
    elif overall_score >= QUALITY_ACCEPTABLE_THRESHOLD:
        level = QualityLevel.ACCEPTABLE
    elif overall_score >= QUALITY_POOR_THRESHOLD:
        level = QualityLevel.POOR
    else:
        level = QualityLevel.VERY_POOR
    
    # Collect issues and suggestions
    issues = []
    suggestions = []
    
    if completeness.score < 0.5:
        issues.append("Response may be incomplete")
        suggestions.append("Consider providing more detail")
    
    if relevance.score < 0.5:
        issues.append("Response may not fully address the query")
        suggestions.append("Verify query understanding")
    
    if coherence.score < 0.5:
        issues.append("Response structure could be improved")
        suggestions.append("Add transitions and organize into sections")
    
    if source_coverage.score < 0.5 and sources:
        issues.append("Sources not well utilized")
        suggestions.append("Better integrate source content")
    
    if specificity.score < 0.5:
        issues.append("Response lacks specific details")
        suggestions.append("Include concrete examples or values")
    
    # Check for structural elements
    has_structure = bool(re.search(r'[-•*]\s+\w|\d+[.)\s]+\w|\n#+\s+\w', response))
    has_examples = bool(re.search(r'for example|such as|e\.g\.|for instance', response.lower()))
    
    result = ResponseQualityScore(
        overall_score=round(overall_score, 3),
        level=level,
        dimensions=dimensions,
        completeness_score=round(completeness.score, 3),
        relevance_score=round(relevance.score, 3),
        coherence_score=round(coherence.score, 3),
        source_coverage_score=round(source_coverage.score, 3),
        specificity_score=round(specificity.score, 3),
        response_length=len(response),
        source_count=len(sources),
        has_structure=has_structure,
        has_examples=has_examples,
        issues=issues,
        suggestions=suggestions,
    )
    
    logger.info(
        "response_quality_scored",
        overall=round(overall_score, 2),
        level=level.value,
        completeness=round(completeness.score, 2),
        relevance=round(relevance.score, 2),
        coherence=round(coherence.score, 2),
    )
    
    return result


def get_quality_level_color(level: QualityLevel) -> str:
    """Get UI color for quality level."""
    return {
        QualityLevel.EXCELLENT: "green",
        QualityLevel.GOOD: "blue",
        QualityLevel.ACCEPTABLE: "yellow",
        QualityLevel.POOR: "orange",
        QualityLevel.VERY_POOR: "red",
    }.get(level, "gray")


def format_quality_for_display(score: ResponseQualityScore) -> dict:
    """
    Format quality score for API response.
    
    Returns dict suitable for JSON serialization.
    """
    return {
        "overall_score": score.overall_score,
        "level": score.level.value,
        "level_color": get_quality_level_color(score.level),
        "dimensions": [
            {
                "name": d.name,
                "score": round(d.score, 3),
                "weight": d.weight,
                "details": d.details,
            }
            for d in score.dimensions
        ],
        "scores": {
            "completeness": score.completeness_score,
            "relevance": score.relevance_score,
            "coherence": score.coherence_score,
            "source_coverage": score.source_coverage_score,
            "specificity": score.specificity_score,
        },
        "metadata": {
            "response_length": score.response_length,
            "source_count": score.source_count,
            "has_structure": score.has_structure,
            "has_examples": score.has_examples,
        },
        "issues": score.issues,
        "suggestions": score.suggestions,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# QUALITY ALERTS
# ═══════════════════════════════════════════════════════════════════════════════


def should_alert_low_quality(score: ResponseQualityScore) -> bool:
    """Check if quality is low enough to warrant an alert."""
    return score.level in [QualityLevel.POOR, QualityLevel.VERY_POOR]


def get_quality_alert_message(score: ResponseQualityScore) -> Optional[str]:
    """
    Generate alert message for low-quality response.
    
    Returns None if quality is acceptable.
    """
    if not should_alert_low_quality(score):
        return None
    
    issues = score.issues or ["Response quality is below acceptable threshold"]
    
    return (
        f"⚠️ **Quality Alert**: This response scored {score.overall_score:.0%} "
        f"({score.level.value}). Issues: {'; '.join(issues)}"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# QUALITY COMPARISON
# ═══════════════════════════════════════════════════════════════════════════════


def compare_quality_scores(
    score1: ResponseQualityScore,
    score2: ResponseQualityScore,
) -> dict:
    """
    Compare two quality scores (e.g., before/after refinement).
    
    Returns dict with comparison metrics.
    """
    diff = score2.overall_score - score1.overall_score
    
    dimension_diffs = {}
    for d1 in score1.dimensions:
        for d2 in score2.dimensions:
            if d1.name == d2.name:
                dimension_diffs[d1.name] = round(d2.score - d1.score, 3)
                break
    
    return {
        "overall_improvement": round(diff, 3),
        "improved": diff > 0.05,
        "level_change": f"{score1.level.value} → {score2.level.value}",
        "dimension_changes": dimension_diffs,
        "new_issues_resolved": len(score1.issues) - len(score2.issues),
    }
