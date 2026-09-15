"""
EAIP Citation Verification & Source Attribution — Phase 17.

Ensures LLM responses are properly grounded in retrieved documents.

Problems this solves:
1. LLM may generate plausible-sounding but unsupported claims
2. Users don't know which document a fact came from
3. Audit requirements need source traceability

Features:
1. **Sentence-level grounding check**: Verify each response sentence against sources
2. **Inline citations**: Add [Source] references to responses
3. **Claim verification**: Flag unsupported claims with confidence
4. **Attribution mapping**: Map response claims to specific source passages

Example:
    Input answer: "The leave policy allows 20 days annual leave plus 10 sick days."
    
    After verification:
    "The leave policy allows 20 days annual leave [HR Policy, p.12] plus 
     10 sick days [HR Policy, p.15]."
    
    Grounding: 95% (both claims verified)
"""

import asyncio
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Minimum similarity for a claim to be considered "supported"
SUPPORT_THRESHOLD = 0.5

# Minimum grounding score to consider response reliable
MIN_GROUNDING_SCORE = 0.3

# Maximum sentences to verify (for performance)
MAX_SENTENCES_TO_VERIFY = 10

# Cost per citation verification call (for tracking)
CITATION_COST_PER_CALL = 0.0005


# ═══════════════════════════════════════════════════════════════════════════════
# DATA MODELS
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class Citation:
    """A citation linking a claim to a source."""
    
    claim: str
    source_text: str
    source_doc_id: str
    source_doc_name: str
    source_chunk_id: str = ""
    confidence: float = 0.0
    page_or_section: str = ""
    
    def to_dict(self) -> dict:
        return {
            "claim": self.claim,
            "source_text": self.source_text[:200] + "..." if len(self.source_text) > 200 else self.source_text,
            "source_doc_id": self.source_doc_id,
            "source_doc_name": self.source_doc_name,
            "source_chunk_id": self.source_chunk_id,
            "confidence": round(self.confidence, 3),
            "page_or_section": self.page_or_section,
        }


@dataclass
class VerificationResult:
    """Result of verifying a response against sources."""
    
    # Overall grounding score (0-1)
    grounding_score: float = 0.0
    
    # Sentences that are well-supported by sources
    supported_claims: list[Citation] = field(default_factory=list)
    
    # Sentences that couldn't be verified
    unsupported_claims: list[str] = field(default_factory=list)
    
    # Response with inline citations added
    attributed_response: str = ""
    
    # Original response
    original_response: str = ""
    
    # Verification cost
    cost_usd: float = 0.0
    
    # Summary
    total_claims: int = 0
    verified_claims: int = 0
    
    @property
    def verification_rate(self) -> float:
        if self.total_claims == 0:
            return 1.0
        return self.verified_claims / self.total_claims
    
    def to_dict(self) -> dict:
        return {
            "grounding_score": round(self.grounding_score, 3),
            "verification_rate": round(self.verification_rate, 3),
            "total_claims": self.total_claims,
            "verified_claims": self.verified_claims,
            "unsupported_count": len(self.unsupported_claims),
            "supported_claims": [c.to_dict() for c in self.supported_claims[:5]],
            "unsupported_claims": self.unsupported_claims[:5],
            "cost_usd": round(self.cost_usd, 6),
        }


# ═══════════════════════════════════════════════════════════════════════════════
# SENTENCE SPLITTING
# ═══════════════════════════════════════════════════════════════════════════════


def split_into_sentences(text: str) -> list[str]:
    """
    Split text into sentences for claim-level verification.
    
    Handles:
    - Standard sentence endings (.!?)
    - Abbreviations (Dr., Mr., etc.)
    - Decimal numbers
    - Bullet points and lists
    """
    if not text:
        return []
    
    # Protect common abbreviations and numbers
    protected = text
    abbreviations = [
        "Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "Sr.", "Jr.",
        "vs.", "etc.", "i.e.", "e.g.", "Inc.", "Ltd.", "Corp.",
        "Jan.", "Feb.", "Mar.", "Apr.", "Jun.", "Jul.", "Aug.",
        "Sep.", "Oct.", "Nov.", "Dec.", "St.", "Ave.", "Rd.",
        "p.", "pp.", "vol.", "no.", "fig.", "ref.", "sec.",
    ]
    for abbr in abbreviations:
        protected = protected.replace(abbr, abbr.replace(".", "<<DOT>>"))
    
    # Protect decimal numbers
    protected = re.sub(r'(\d)\.(\d)', r'\1<<DOT>>\2', protected)
    
    # Split on sentence boundaries
    sentences = re.split(r'(?<=[.!?])\s+', protected)
    
    # Restore protected dots and clean up
    sentences = [s.replace("<<DOT>>", ".").strip() for s in sentences]
    
    # Filter out very short or empty sentences
    sentences = [s for s in sentences if len(s) > 10]
    
    # Also split on bullet points / numbered lists
    expanded = []
    for sent in sentences:
        # Check for bullet points within sentence
        if "\n-" in sent or "\n•" in sent or "\n*" in sent:
            parts = re.split(r'\n[-•*]\s*', sent)
            expanded.extend([p.strip() for p in parts if p.strip() and len(p.strip()) > 10])
        elif re.match(r'^\d+\.\s', sent):
            # Numbered item
            expanded.append(sent)
        else:
            expanded.append(sent)
    
    return expanded[:MAX_SENTENCES_TO_VERIFY]


def is_factual_claim(sentence: str) -> bool:
    """
    Determine if a sentence contains a factual claim that needs verification.
    
    Filters out:
    - Introduction phrases ("I found that...")
    - Meta-commentary ("Based on the document...")
    - Questions
    - Acknowledgments
    """
    sentence_lower = sentence.lower()
    
    # Skip questions
    if sentence.strip().endswith("?"):
        return False
    
    # Skip meta-commentary
    meta_phrases = [
        "based on the document",
        "according to my knowledge",
        "i found that",
        "i can help",
        "i understand",
        "let me explain",
        "here's what",
        "here is what",
        "the document mentions",
        "the document states",
        "as mentioned",
        "to summarize",
        "in summary",
        "hope this helps",
        "feel free to ask",
        "if you have any",
        "please let me know",
    ]
    if any(phrase in sentence_lower for phrase in meta_phrases):
        return False
    
    # Skip very short sentences
    if len(sentence.split()) < 4:
        return False
    
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# SEMANTIC SIMILARITY
# ═══════════════════════════════════════════════════════════════════════════════


def compute_text_overlap(claim: str, source: str) -> float:
    """
    Compute text overlap score between claim and source.
    
    Uses token-level Jaccard similarity as a fast heuristic.
    """
    # Tokenize
    claim_tokens = set(re.findall(r'\b\w+\b', claim.lower()))
    source_tokens = set(re.findall(r'\b\w+\b', source.lower()))
    
    # Filter stopwords
    stopwords = {'the', 'a', 'an', 'is', 'are', 'was', 'were', 'be', 'been', 'to', 'of', 'in', 'for', 'on', 'with', 'as', 'by', 'at', 'this', 'that', 'it'}
    claim_tokens -= stopwords
    source_tokens -= stopwords
    
    if not claim_tokens or not source_tokens:
        return 0.0
    
    # Jaccard similarity
    intersection = len(claim_tokens & source_tokens)
    union = len(claim_tokens | source_tokens)
    
    return intersection / union if union > 0 else 0.0


async def compute_semantic_similarity(
    claim: str,
    source: str,
    use_embeddings: bool = True,
) -> float:
    """
    Compute semantic similarity between a claim and source text.
    
    Args:
        claim: The claim to verify
        source: The source passage
        use_embeddings: Whether to use embedding-based similarity
    
    Returns:
        Similarity score 0-1
    """
    # Fast path: text overlap
    overlap = compute_text_overlap(claim, source)
    
    if not use_embeddings:
        return overlap
    
    # Embedding-based similarity for better semantic matching
    try:
        from ..core.llm_client import get_embedding
        import numpy as np
        
        # Get embeddings
        claim_emb = await get_embedding(claim)
        source_emb = await get_embedding(source[:500])  # Limit source length
        
        # Cosine similarity
        claim_arr = np.array(claim_emb)
        source_arr = np.array(source_emb)
        
        dot = np.dot(claim_arr, source_arr)
        norm = np.linalg.norm(claim_arr) * np.linalg.norm(source_arr)
        
        embedding_sim = float(dot / norm) if norm > 0 else 0.0
        
        # Combine text overlap and embedding similarity
        combined = 0.3 * overlap + 0.7 * embedding_sim
        return combined
        
    except Exception as e:
        logger.debug("embedding_similarity_failed", error=str(e))
        return overlap


# ═══════════════════════════════════════════════════════════════════════════════
# LLM-BASED VERIFICATION
# ═══════════════════════════════════════════════════════════════════════════════


async def verify_claim_with_llm(
    claim: str,
    sources: list[dict],
) -> tuple[bool, str, float, float]:
    """
    Use LLM to verify if a claim is supported by sources.
    
    Args:
        claim: The claim to verify
        sources: List of source chunks
    
    Returns:
        (is_supported, supporting_source_id, confidence, cost)
    """
    from ..core.llm_client import call_haiku, LLMMessage
    
    # Build sources context
    source_texts = []
    for i, src in enumerate(sources[:5]):  # Limit to top 5 sources
        text = src.get("text", "")[:500]
        doc_name = src.get("doc_name", f"Source {i+1}")
        source_texts.append(f"[{i+1}] {doc_name}:\n{text}")
    
    sources_context = "\n\n".join(source_texts)
    
    prompt = f"""Verify if the following claim is supported by the given sources.

Claim to verify:
"{claim}"

Sources:
{sources_context}

Instructions:
1. If the claim is directly supported or can be inferred from the sources, respond: SUPPORTED [source_number]
2. If the claim is NOT supported by any source, respond: UNSUPPORTED
3. If the claim is partially supported, respond: PARTIAL [source_number]

Respond with ONLY one of the above formats, nothing else."""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(
            messages=messages,
            max_tokens=50,
            temperature=0.0,
        )
        
        response = response.strip().upper()
        
        if "SUPPORTED" in response and "UNSUPPORTED" not in response:
            # Extract source number
            match = re.search(r'\[?(\d+)\]?', response)
            source_idx = int(match.group(1)) - 1 if match else 0
            source_idx = max(0, min(source_idx, len(sources) - 1))
            source_id = sources[source_idx].get("chunk_id", sources[source_idx].get("id", ""))
            
            confidence = 0.9 if "SUPPORTED" == response.split()[0] else 0.7
            return True, source_id, confidence, cost
        
        elif "PARTIAL" in response:
            match = re.search(r'\[?(\d+)\]?', response)
            source_idx = int(match.group(1)) - 1 if match else 0
            source_idx = max(0, min(source_idx, len(sources) - 1))
            source_id = sources[source_idx].get("chunk_id", sources[source_idx].get("id", ""))
            return True, source_id, 0.6, cost
        
        else:
            return False, "", 0.0, cost
            
    except Exception as e:
        logger.debug("llm_verification_failed", error=str(e))
        return False, "", 0.0, 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN VERIFICATION FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


async def verify_response(
    response: str,
    sources: list[dict],
    use_llm: bool = True,
    use_embeddings: bool = True,
) -> VerificationResult:
    """
    Verify a response against retrieved sources.
    
    Args:
        response: The LLM-generated response
        sources: Retrieved source chunks
        use_llm: Whether to use LLM for verification (more accurate but costly)
        use_embeddings: Whether to use embeddings for similarity
    
    Returns:
        VerificationResult with grounding score and citations
    """
    result = VerificationResult(original_response=response)
    
    if not response or not sources:
        result.grounding_score = 0.0
        return result
    
    # Split response into claims
    sentences = split_into_sentences(response)
    factual_claims = [s for s in sentences if is_factual_claim(s)]
    
    result.total_claims = len(factual_claims)
    
    if not factual_claims:
        # No factual claims to verify
        result.grounding_score = 1.0
        result.attributed_response = response
        return result
    
    # Verify each claim
    total_cost = 0.0
    supported_count = 0
    confidence_sum = 0.0
    
    for claim in factual_claims:
        # First, try fast semantic similarity matching
        best_source = None
        best_similarity = 0.0
        
        for source in sources:
            source_text = source.get("text", "")
            similarity = await compute_semantic_similarity(claim, source_text, use_embeddings)
            
            if similarity > best_similarity:
                best_similarity = similarity
                best_source = source
        
        # If similarity is high enough, mark as supported
        if best_similarity >= SUPPORT_THRESHOLD and best_source:
            citation = Citation(
                claim=claim,
                source_text=best_source.get("text", "")[:300],
                source_doc_id=best_source.get("doc_id", ""),
                source_doc_name=best_source.get("doc_name", "Unknown"),
                source_chunk_id=best_source.get("chunk_id", best_source.get("id", "")),
                confidence=best_similarity,
                page_or_section=best_source.get("section", ""),
            )
            result.supported_claims.append(citation)
            supported_count += 1
            confidence_sum += best_similarity
            result.verified_claims += 1
        
        # If similarity is borderline and LLM verification is enabled, use LLM
        elif use_llm and best_similarity >= SUPPORT_THRESHOLD - 0.2:
            is_supported, source_id, confidence, cost = await verify_claim_with_llm(claim, sources)
            total_cost += cost
            
            if is_supported:
                # Find the source
                matched_source = next((s for s in sources if s.get("chunk_id", s.get("id", "")) == source_id), best_source)
                if matched_source:
                    citation = Citation(
                        claim=claim,
                        source_text=matched_source.get("text", "")[:300],
                        source_doc_id=matched_source.get("doc_id", ""),
                        source_doc_name=matched_source.get("doc_name", "Unknown"),
                        source_chunk_id=source_id,
                        confidence=confidence,
                        page_or_section=matched_source.get("section", ""),
                    )
                    result.supported_claims.append(citation)
                    supported_count += 1
                    confidence_sum += confidence
                    result.verified_claims += 1
            else:
                result.unsupported_claims.append(claim)
        else:
            result.unsupported_claims.append(claim)
    
    # Calculate grounding score
    if result.total_claims > 0:
        result.grounding_score = confidence_sum / result.total_claims
    else:
        result.grounding_score = 1.0
    
    result.cost_usd = total_cost
    
    # Generate attributed response with inline citations
    result.attributed_response = add_inline_citations(response, result.supported_claims)
    
    logger.info(
        "citation_verification_complete",
        total_claims=result.total_claims,
        verified=result.verified_claims,
        grounding_score=round(result.grounding_score, 3),
        cost=round(total_cost, 6),
    )
    
    return result


def add_inline_citations(response: str, citations: list[Citation]) -> str:
    """
    Add inline citations to a response.
    
    Finds the best place to insert [Source Name] references.
    """
    if not citations:
        return response
    
    attributed = response
    
    # Sort citations by claim length (longer first) to avoid substring issues
    sorted_citations = sorted(citations, key=lambda c: len(c.claim), reverse=True)
    
    # Track which sources have been cited
    cited_sources = set()
    
    for citation in sorted_citations:
        claim = citation.claim
        doc_name = citation.source_doc_name
        
        # Create citation marker
        marker = f" [{doc_name}]" if doc_name not in cited_sources else ""
        
        # Find the claim in the response
        if claim in attributed and marker:
            # Add citation after the claim
            # Find the end of the sentence containing the claim
            claim_end = attributed.find(claim) + len(claim)
            
            # Look for sentence end
            next_period = attributed.find(".", claim_end)
            next_newline = attributed.find("\n", claim_end)
            
            insert_pos = claim_end
            if next_period != -1 and (next_newline == -1 or next_period < next_newline):
                insert_pos = next_period
            elif next_newline != -1:
                insert_pos = next_newline
            
            # Insert citation
            attributed = attributed[:insert_pos] + marker + attributed[insert_pos:]
            cited_sources.add(doc_name)
    
    return attributed


async def quick_grounding_check(
    response: str,
    sources: list[dict],
) -> tuple[float, bool]:
    """
    Quick grounding check without full citation extraction.
    
    Returns (grounding_score, is_reliable)
    
    Use this for fast checks in the response pipeline.
    """
    if not response or not sources:
        return 0.0, False
    
    # Combine all source texts
    all_source_text = " ".join([s.get("text", "") for s in sources])
    
    # Check overall text overlap
    overlap = compute_text_overlap(response, all_source_text)
    
    is_reliable = overlap >= MIN_GROUNDING_SCORE
    
    return overlap, is_reliable


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    "verify_response",
    "quick_grounding_check",
    "add_inline_citations",
    "Citation",
    "VerificationResult",
    "SUPPORT_THRESHOLD",
    "MIN_GROUNDING_SCORE",
]
