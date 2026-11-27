"""
Hallucination Detection & "I Don't Know" Module

Phase 11: Enhanced hallucination prevention and honest "I don't know" responses.

This module provides:
1. Pre-generation check: Does the KB have relevant information for this query?
2. Post-generation check: Is the response grounded in retrieved chunks?
3. Confidence calibration: Numeric confidence with explanation
4. "I don't know" detection: Honest responses when KB lacks information

Research shows these techniques reduce hallucinations by 40-60% while
maintaining user trust through transparency.

References:
- Manakul et al., "SelfCheckGPT: Zero-Resource Black-Box Hallucination Detection" (2023)
- Mundler et al., "Self-contradictory Hallucinations of Large Language Models" (2024)
"""

import re
import json
from typing import Optional
from dataclasses import dataclass
import structlog

from .llm_client import call_haiku, LLMMessage
from ..config import get_settings

logger = structlog.get_logger()


# ─────────────────────────────────────────────────────────────────────────────
# Configuration
# ─────────────────────────────────────────────────────────────────────────────

# Thresholds for decision-making
KB_COVERAGE_THRESHOLD = 0.35  # Min relevance for KB to "have" the answer
GROUNDING_THRESHOLD = 0.70    # Min confidence for response to be considered grounded
REFUSE_THRESHOLD = 0.20       # Below this, refuse to answer
                               # ENTERPRISE: Raised from 0.12 to 0.20 for better anti-hallucination.
                               # Previous value (0.12) was too permissive and allowed answers
                               # with minimal KB coverage. ChatGPT/Claude use ~0.70 for strict RAG,
                               # but 0.20 balances UX with anti-hallucination for EAIP's use case.
HIGH_CONFIDENCE_THRESHOLD = 0.85  # Above this, no caveats needed

# Enable/disable features
ENABLE_PRE_CHECK = True       # Check KB coverage before generation
ENABLE_POST_CHECK = True      # Check grounding after generation
ENABLE_I_DONT_KNOW = True     # Allow "I don't know" responses


# ─────────────────────────────────────────────────────────────────────────────
# Data Structures
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class KBCoverageResult:
    """Result of checking if KB covers a query."""
    has_coverage: bool
    coverage_score: float  # 0-1
    best_match_score: float
    relevant_chunks: int
    explanation: str
    should_refuse: bool


@dataclass
class GroundingResult:
    """Result of checking if response is grounded."""
    is_grounded: bool
    confidence: float  # 0-1
    supported_claims: int
    unsupported_claims: int
    partial_claims: int
    hallucinated_facts: list[str]
    recommendation: str  # "PASS", "WARN", "REVISE", "REFUSE"
    explanation: str


@dataclass
class ConfidenceReport:
    """Calibrated confidence with explanation."""
    overall_confidence: float  # 0-1
    retrieval_confidence: float
    grounding_confidence: float
    confidence_level: str  # "high", "medium", "low", "very_low"
    factors: list[str]  # Factors affecting confidence
    user_message: str  # User-facing confidence message


# ─────────────────────────────────────────────────────────────────────────────
# "I Don't Know" Templates
# ─────────────────────────────────────────────────────────────────────────────

I_DONT_KNOW_TEMPLATES = {
    "no_relevant_docs": """I couldn't find information about **{topic}** in the knowledge base.

**What this means:**
- The topic may not be covered in the uploaded documents
- The relevant document may not be indexed yet
- You might need different search terms

**Suggestions:**
- Try rephrasing your question with specific policy or document names
- Ask "What documents do you have about [topic]?" to see available content
- Contact your administrator if this information should be available""",

    "low_relevance": """I found some documents, but they don't appear to directly address your question about **{topic}**.

**Best matches found:**
{best_matches}

**What you can try:**
- Be more specific: mention exact policy names, section titles, or document names
- Ask a more focused question about one of the documents above
- Rephrase using terminology from your organization's documents""",

    "partial_coverage": """I found partial information about **{topic}**, but the knowledge base may not have complete coverage.

{partial_answer}

---
⚠️ **Note:** This answer is based on limited information. The knowledge base may not contain all relevant policies or the most current version. Please verify with your team or the original documents.""",

    "conflicting_info": """I found information about **{topic}**, but there appear to be **conflicting statements** in the documents.

**Conflict detected:**
{conflict_details}

**Recommendation:** Please review the original documents to determine which information is current and authoritative.""",
}


# ─────────────────────────────────────────────────────────────────────────────
# Pre-Generation: KB Coverage Check
# ─────────────────────────────────────────────────────────────────────────────

def check_kb_coverage(
    query: str,
    retrieved_chunks: list[dict],
    top_n: int = 5,
) -> KBCoverageResult:
    """
    Check if the KB has sufficient coverage to answer a query.
    
    This is a PRE-generation check that determines whether we should:
    1. Proceed with normal generation
    2. Generate with low-confidence caveat
    3. Return "I don't know" response
    
    Args:
        query: User's question
        retrieved_chunks: Chunks from vector search
        top_n: Number of top chunks to consider
    
    Returns:
        KBCoverageResult with coverage assessment
    """
    if not retrieved_chunks:
        return KBCoverageResult(
            has_coverage=False,
            coverage_score=0.0,
            best_match_score=0.0,
            relevant_chunks=0,
            explanation="No documents retrieved from the knowledge base.",
            should_refuse=True,
        )
    
    # Extract scores from chunks
    top_chunks = retrieved_chunks[:top_n]
    
    # Get relevance scores (try multiple score fields)
    scores = []
    for chunk in top_chunks:
        score = (
            chunk.get("rerank_score") or 
            chunk.get("vector_score") or 
            chunk.get("rrf_score") or 
            chunk.get("hybrid_score") or 
            0.0
        )
        scores.append(score)
    
    best_score = max(scores) if scores else 0.0
    
    # Count chunks above relevance threshold
    relevant_count = sum(1 for s in scores if s >= KB_COVERAGE_THRESHOLD)
    
    # Calculate coverage score (weighted average favoring top results)
    if scores:
        weights = [1.0 / (i + 1) for i in range(len(scores))]
        weighted_sum = sum(s * w for s, w in zip(scores, weights))
        coverage_score = weighted_sum / sum(weights)
    else:
        coverage_score = 0.0
    
    # Determine coverage assessment
    has_coverage = coverage_score >= KB_COVERAGE_THRESHOLD and relevant_count >= 1
    should_refuse = best_score < REFUSE_THRESHOLD
    
    # Build explanation
    if should_refuse:
        explanation = f"Best match score ({best_score:.0%}) is below minimum threshold."
    elif not has_coverage:
        explanation = f"Found {relevant_count} potentially relevant chunks, but relevance is low (avg: {coverage_score:.0%})."
    elif coverage_score >= HIGH_CONFIDENCE_THRESHOLD:
        explanation = f"Good coverage: {relevant_count} highly relevant chunks (best: {best_score:.0%})."
    else:
        explanation = f"Moderate coverage: {relevant_count} relevant chunks (best: {best_score:.0%})."
    
    logger.info(
        "kb_coverage_check",
        query=query[:50],
        coverage_score=round(coverage_score, 3),
        best_score=round(best_score, 3),
        relevant_chunks=relevant_count,
        has_coverage=has_coverage,
        should_refuse=should_refuse,
    )
    
    return KBCoverageResult(
        has_coverage=has_coverage,
        coverage_score=coverage_score,
        best_match_score=best_score,
        relevant_chunks=relevant_count,
        explanation=explanation,
        should_refuse=should_refuse,
    )


def build_i_dont_know_response(
    query: str,
    coverage: KBCoverageResult,
    chunks: list[dict],
) -> str:
    """
    Build an appropriate "I don't know" response based on coverage analysis.
    
    Args:
        query: Original user query
        coverage: Result from check_kb_coverage()
        chunks: Retrieved chunks (may be low relevance)
    
    Returns:
        User-friendly "I don't know" response
    """
    # Extract topic from query (first 5 words or until punctuation)
    topic = " ".join(query.split()[:7])
    if len(query.split()) > 7:
        topic += "..."
    
    if coverage.coverage_score < REFUSE_THRESHOLD:
        # No relevant documents at all
        return I_DONT_KNOW_TEMPLATES["no_relevant_docs"].format(topic=topic)
    
    elif not coverage.has_coverage:
        # Found some docs but low relevance
        best_matches = []
        for i, chunk in enumerate(chunks[:3]):
            doc_name = chunk.get("doc_name", "Unknown document")
            score = chunk.get("rerank_score") or chunk.get("vector_score", 0)
            best_matches.append(f"- **{doc_name}** (relevance: {score:.0%})")
        
        matches_str = "\n".join(best_matches) if best_matches else "- No close matches"
        
        return I_DONT_KNOW_TEMPLATES["low_relevance"].format(
            topic=topic,
            best_matches=matches_str,
        )
    
    # Shouldn't reach here, but fallback
    return I_DONT_KNOW_TEMPLATES["no_relevant_docs"].format(topic=topic)


# ─────────────────────────────────────────────────────────────────────────────
# Post-Generation: Grounding Verification
# ─────────────────────────────────────────────────────────────────────────────

CLAIM_EXTRACTION_PROMPT = """Extract factual claims from this text. A factual claim is a specific assertion that can be verified.

TEXT:
{text}

For each factual claim, output a JSON array. Only include specific, verifiable facts (numbers, names, policies, procedures, dates).
Skip opinions, general statements, or vague assertions.

Example output:
["The maximum loan amount is 50 lakhs", "Processing takes 3-5 business days", "John Smith is the department head"]

Factual claims (JSON array only):"""


GROUNDING_VERIFICATION_PROMPT = """Verify if each claim is supported by the source text.

CLAIMS TO VERIFY:
{claims}

SOURCE TEXT:
{sources}

For each claim, determine:
- SUPPORTED: The claim is directly stated or clearly implied in the sources
- UNSUPPORTED: The claim is NOT found in the sources (potential hallucination)
- PARTIAL: The claim is partially correct but contains unsupported details

Output JSON:
{{
  "results": [
    {{"claim": "...", "verdict": "SUPPORTED/UNSUPPORTED/PARTIAL", "evidence": "quote or null"}}
  ],
  "summary": {{
    "supported": N,
    "unsupported": N,
    "partial": N,
    "overall_grounded": true/false
  }}
}}"""


async def verify_response_grounding(
    response: str,
    sources: list[dict],
    use_llm: bool = True,
) -> GroundingResult:
    """
    Verify that a generated response is grounded in the source documents.
    
    This is a POST-generation check that determines:
    1. Whether the response makes unsupported claims
    2. Which specific claims are hallucinated
    3. Whether to add caveats or revise the response
    
    Args:
        response: The LLM-generated response to verify
        sources: Retrieved chunks that should support the response
        use_llm: Whether to use LLM for verification (slower but more accurate)
    
    Returns:
        GroundingResult with detailed grounding analysis
    """
    # Quick checks
    if not response or len(response) < 50:
        return GroundingResult(
            is_grounded=True,
            confidence=1.0,
            supported_claims=0,
            unsupported_claims=0,
            partial_claims=0,
            hallucinated_facts=[],
            recommendation="PASS",
            explanation="Response too short to verify.",
        )
    
    if not sources:
        return GroundingResult(
            is_grounded=False,
            confidence=0.0,
            supported_claims=0,
            unsupported_claims=1,
            partial_claims=0,
            hallucinated_facts=["Response generated without source documents"],
            recommendation="REFUSE",
            explanation="No source documents available for verification.",
        )
    
    # Build source text for comparison
    source_text = "\n\n".join([
        chunk.get("text", "")  # full chunk (was [:1000], which hid numbers later in a chunk)
        for chunk in sources[:5]
    ])
    
    if use_llm:
        return await _verify_grounding_with_llm(response, source_text)
    else:
        return _verify_grounding_heuristic(response, source_text)


async def _verify_grounding_with_llm(
    response: str,
    source_text: str,
) -> GroundingResult:
    """Use LLM to extract and verify claims."""
    try:
        # Step 1: Extract claims from response
        extract_messages = [
            LLMMessage(role="user", content=CLAIM_EXTRACTION_PROMPT.format(text=response[:1500]))
        ]
        
        claims_response, _ = await call_haiku(
            messages=extract_messages,
            max_tokens=500,
            temperature=0.1,
        )
        
        # Parse claims
        claims = _parse_json_array(claims_response)
        
        if not claims:
            # No specific claims to verify
            return GroundingResult(
                is_grounded=True,
                confidence=0.85,
                supported_claims=0,
                unsupported_claims=0,
                partial_claims=0,
                hallucinated_facts=[],
                recommendation="PASS",
                explanation="No specific factual claims to verify.",
            )
        
        # Step 2: Verify claims against sources
        claims_text = "\n".join([f"- {c}" for c in claims])
        verify_messages = [
            LLMMessage(role="user", content=GROUNDING_VERIFICATION_PROMPT.format(
                claims=claims_text,
                sources=source_text[:3000],
            ))
        ]
        
        verify_response, _ = await call_haiku(
            messages=verify_messages,
            max_tokens=800,
            temperature=0.1,
        )
        
        # Parse verification results
        return _parse_verification_result(verify_response, claims)
    
    except Exception as e:
        logger.warning("grounding_verification_failed", error=str(e))
        # Fallback to heuristic
        return _verify_grounding_heuristic(response, source_text)


def _verify_grounding_heuristic(
    response: str,
    source_text: str,
) -> GroundingResult:
    """
    Fast heuristic grounding verification without LLM.
    
    Checks for potentially hallucinated patterns:
    - Specific numbers not in sources
    - Names not in sources
    - Dates not in sources
    """
    response_lower = response.lower()
    source_lower = source_text.lower()
    
    hallucinated = []
    
    # Check for numbers (potential policy figures).
    # Compare the NUMBER itself, ignoring thousands separators and spacing, on both
    # sides. The old check turned "14 days" into "14days" and looked for that in the
    # source (which says "14 days"), so most correct answers were flagged.
    response_nc = response_lower.replace(",", "")
    source_nc = source_lower.replace(",", "")
    _unit_re = r'\s*(%|percent|lakhs?|crores?|days?|hours?|weeks?|months?|years?)?'
    _seen_numbers = set()
    for m in re.finditer(r'(?<![\d.])(\d+(?:\.\d+)?)(?![\d.])' + _unit_re, response_nc):
        num, unit = m.group(1), m.group(2)
        if len(num) < 2 and not unit:
            continue  # bare single digits (e.g. "[Source 1]") are too common to check
        if num in _seen_numbers:
            continue
        _seen_numbers.add(num)
        if not re.search(r'(?<![\d.])' + re.escape(num) + r'(?![\d.])', source_nc):
            hallucinated.append(f"Number '{m.group(0).strip()}' not found in sources")
    
    # Check for specific names (potential hallucinated people)
    # Look for "name + title" patterns
    name_patterns = re.findall(r'\b[A-Z][a-z]+ (?:Singh|Kumar|Sharma|Johnson|Smith|Khan)\b', response)
    for name in name_patterns:
        if name.lower() not in source_lower:
            hallucinated.append(f"Name '{name}' not found in sources")
    
    # Calculate grounding score
    if not hallucinated:
        confidence = 0.85
        is_grounded = True
        recommendation = "PASS"
    elif len(hallucinated) <= 2:
        confidence = 0.65
        is_grounded = True
        recommendation = "WARN"
    else:
        confidence = 0.4
        is_grounded = False
        recommendation = "REVISE"
    
    return GroundingResult(
        is_grounded=is_grounded,
        confidence=confidence,
        supported_claims=0,  # Unknown in heuristic mode
        unsupported_claims=len(hallucinated),
        partial_claims=0,
        hallucinated_facts=hallucinated,
        recommendation=recommendation,
        explanation=f"Heuristic check found {len(hallucinated)} potential issues.",
    )


def _parse_json_array(text: str) -> list[str]:
    """Parse a JSON array from LLM response."""
    try:
        # Find JSON array
        match = re.search(r'\[[\s\S]*?\]', text)
        if match:
            return json.loads(match.group())
    except json.JSONDecodeError:
        pass
    return []


def _parse_verification_result(
    response: str,
    original_claims: list[str],
) -> GroundingResult:
    """Parse verification response into GroundingResult."""
    try:
        # Find JSON in response
        match = re.search(r'\{[\s\S]*\}', response)
        if match:
            data = json.loads(match.group())
            
            summary = data.get("summary", {})
            results = data.get("results", [])
            
            supported = summary.get("supported", 0)
            unsupported = summary.get("unsupported", 0)
            partial = summary.get("partial", 0)
            
            # Extract hallucinated facts
            hallucinated = [
                r.get("claim", "")
                for r in results
                if r.get("verdict") == "UNSUPPORTED"
            ]
            
            total = supported + unsupported + partial
            if total > 0:
                confidence = (supported + 0.5 * partial) / total
            else:
                confidence = 0.85
            
            is_grounded = confidence >= GROUNDING_THRESHOLD
            
            if unsupported >= 3:
                recommendation = "REVISE"
            elif unsupported >= 1:
                recommendation = "WARN"
            else:
                recommendation = "PASS"
            
            return GroundingResult(
                is_grounded=is_grounded,
                confidence=confidence,
                supported_claims=supported,
                unsupported_claims=unsupported,
                partial_claims=partial,
                hallucinated_facts=hallucinated,
                recommendation=recommendation,
                explanation=f"Verified {total} claims: {supported} supported, {unsupported} unsupported.",
            )
    
    except (json.JSONDecodeError, KeyError) as e:
        logger.debug("verification_parse_failed", error=str(e))
    
    # Fallback
    return GroundingResult(
        is_grounded=True,
        confidence=0.7,
        supported_claims=len(original_claims),
        unsupported_claims=0,
        partial_claims=0,
        hallucinated_facts=[],
        recommendation="WARN",
        explanation="Could not parse verification result; using fallback.",
    )


# ─────────────────────────────────────────────────────────────────────────────
# Confidence Calibration
# ─────────────────────────────────────────────────────────────────────────────

def calibrate_confidence(
    retrieval_score: float,
    grounding_result: Optional[GroundingResult] = None,
    coverage_result: Optional[KBCoverageResult] = None,
    chunk_count: int = 0,
) -> ConfidenceReport:
    """
    Calculate calibrated confidence with explanations.
    
    Combines multiple signals into a single confidence score with
    user-friendly explanation.
    
    Args:
        retrieval_score: Best retrieval score (0-1)
        grounding_result: Result from verify_response_grounding()
        coverage_result: Result from check_kb_coverage()
        chunk_count: Number of relevant chunks found
    
    Returns:
        ConfidenceReport with overall confidence and explanation
    """
    factors = []
    
    # Retrieval confidence
    retrieval_conf = min(retrieval_score, 1.0)
    factors.append(f"Retrieval relevance: {retrieval_conf:.0%}")
    
    # Grounding confidence
    if grounding_result:
        grounding_conf = grounding_result.confidence
        factors.append(f"Grounding check: {grounding_conf:.0%}")
    else:
        grounding_conf = 0.75  # Default if not checked
    
    # Coverage factor
    if coverage_result:
        coverage_factor = 1.0 if coverage_result.has_coverage else 0.7
        if coverage_result.relevant_chunks >= 3:
            coverage_factor = min(coverage_factor * 1.1, 1.0)
    else:
        coverage_factor = 0.8
    
    # Chunk count factor
    if chunk_count >= 5:
        chunk_factor = 1.0
    elif chunk_count >= 2:
        chunk_factor = 0.9
    else:
        chunk_factor = 0.75
    
    # Calculate overall confidence (weighted average)
    overall = (
        0.40 * retrieval_conf +
        0.35 * grounding_conf +
        0.15 * coverage_factor +
        0.10 * chunk_factor
    )
    
    # Determine confidence level
    if overall >= HIGH_CONFIDENCE_THRESHOLD:
        level = "high"
        user_message = "✓ High confidence - Answer well-supported by documents"
    elif overall >= GROUNDING_THRESHOLD:
        level = "medium"
        user_message = "○ Moderate confidence - Please verify important details"
    elif overall >= KB_COVERAGE_THRESHOLD:
        level = "low"
        user_message = "⚠ Low confidence - Limited information available"
    else:
        level = "very_low"
        user_message = "⚠ Very low confidence - Please verify with original sources"
    
    return ConfidenceReport(
        overall_confidence=round(overall, 3),
        retrieval_confidence=round(retrieval_conf, 3),
        grounding_confidence=round(grounding_conf, 3),
        confidence_level=level,
        factors=factors,
        user_message=user_message,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Response Processing
# ─────────────────────────────────────────────────────────────────────────────

def add_confidence_indicator(
    response: str,
    confidence: ConfidenceReport,
    show_details: bool = False,
) -> str:
    """
    Add confidence indicator to response.
    
    Args:
        response: Original response
        confidence: Calibrated confidence report
        show_details: Whether to show detailed confidence factors
    
    Returns:
        Response with confidence indicator
    """
    if confidence.confidence_level == "high":
        # No indicator needed for high confidence
        return response
    
    indicator = f"\n\n---\n{confidence.user_message}"
    
    if show_details and confidence.factors:
        indicator += "\n\n<details><summary>Confidence details</summary>\n\n"
        for factor in confidence.factors:
            indicator += f"- {factor}\n"
        indicator += f"\n**Overall: {confidence.overall_confidence:.0%}**\n</details>"
    
    return response + indicator


def add_hallucination_warning(
    response: str,
    grounding: GroundingResult,
) -> str:
    """
    Add warning about potentially hallucinated content.
    
    Args:
        response: Original response
        grounding: Grounding verification result
    
    Returns:
        Response with warning if needed
    """
    if grounding.recommendation == "PASS":
        return response
    
    if grounding.recommendation == "REVISE" or grounding.unsupported_claims >= 3:
        warning = (
            "\n\n---\n"
            "⚠️ **Verification Warning:** Some statements in this response could not be "
            "verified against the source documents. Please check the original documents "
            "before using this information."
        )
        
        if grounding.hallucinated_facts:
            warning += "\n\n**Unverified claims:**\n"
            for fact in grounding.hallucinated_facts[:3]:
                warning += f"- {fact}\n"
        
        return response + warning
    
    elif grounding.recommendation == "WARN":
        warning = (
            "\n\n---\n"
            "ℹ️ *Some details may require verification against original documents.*"
        )
        return response + warning
    
    return response
