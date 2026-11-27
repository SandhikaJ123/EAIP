"""
Citation Extraction & Verification

Extracts inline citations from LLM responses and verifies they match source content.
Improves answer transparency and allows users to verify claims.

Enhanced Features:
- Sentence-level citation mapping
- Unsourced sentence flagging
- Structured evidence data for frontend "Show evidence" toggle
"""

import re
import structlog
from typing import Optional
from difflib import SequenceMatcher

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


CITATION_EXTRACTION_PROMPT = """Extract all factual claims from this response and match them to their source numbers.

Response:
{answer}

Sources Available: [Source 1], [Source 2], [Source 3], [Source 4], [Source 5]

For each distinct factual claim, output in this format:
- "claim text" → [Source N]

If a claim has no clear source, mark it: "claim text" → [UNSOURCED]

Output only the claim mappings, nothing else."""


async def extract_citations(
    answer: str,
    sources: list[dict],
) -> tuple[list[dict], float]:
    """
    Extract citations from an answer and map to sources.
    
    Args:
        answer: LLM-generated answer (may contain [Source N] refs)
        sources: List of source chunks
    
    Returns:
        (list of citation dicts, cost in USD)
    """
    citations = []
    
    # First, extract existing inline citations
    existing_citations = re.findall(r'\[Source\s*(\d+)\]', answer)
    
    if existing_citations:
        # Map existing citations to sources
        for source_num in set(existing_citations):
            idx = int(source_num) - 1
            if 0 <= idx < len(sources):
                source = sources[idx]
                citations.append({
                    "source_num": int(source_num),
                    "doc_id": source.get("doc_id"),
                    "doc_name": source.get("doc_name"),
                    "section": source.get("section"),
                    "quote": _extract_relevant_quote(answer, source.get("text", ""), int(source_num)),
                })
    
    # If no inline citations, try to extract claims and match
    if not citations and len(answer) > 100:
        try:
            prompt = CITATION_EXTRACTION_PROMPT.format(answer=answer[:1500])
            messages = [LLMMessage(role="user", content=prompt)]
            response, cost = await call_haiku(messages, max_tokens=500, temperature=0.1)
            
            # Parse claim mappings
            for line in response.strip().split('\n'):
                match = re.search(r'"([^"]+)"\s*→\s*\[Source\s*(\d+)\]', line)
                if match:
                    claim = match.group(1)
                    source_num = int(match.group(2))
                    idx = source_num - 1
                    if 0 <= idx < len(sources):
                        source = sources[idx]
                        citations.append({
                            "claim": claim,
                            "source_num": source_num,
                            "doc_id": source.get("doc_id"),
                            "doc_name": source.get("doc_name"),
                            "verified": True,
                        })
                elif "[UNSOURCED]" in line:
                    claim_match = re.search(r'"([^"]+)"', line)
                    if claim_match:
                        citations.append({
                            "claim": claim_match.group(1),
                            "source_num": None,
                            "doc_id": None,
                            "doc_name": None,
                            "verified": False,
                        })
            
            return citations, cost
            
        except Exception as e:
            logger.warning("citation_extraction_failed", error=str(e))
    
    return citations, 0.0


def _extract_relevant_quote(answer: str, source_text: str, source_num: int) -> Optional[str]:
    """
    Extract a relevant quote from source that supports the citation.
    
    Finds the sentence in the source that best matches the claim context.
    """
    if not source_text:
        return None
    
    # Find where [Source N] appears in answer
    pattern = rf'\[Source\s*{source_num}\]'
    matches = list(re.finditer(pattern, answer))
    
    if not matches:
        return source_text[:150] + "..." if len(source_text) > 150 else source_text
    
    # Get sentence before the citation
    match = matches[0]
    start = max(0, match.start() - 200)
    context_before = answer[start:match.start()]
    
    # Extract the last sentence
    sentences = re.split(r'(?<=[.!?])\s+', context_before)
    if sentences:
        claim_sentence = sentences[-1].strip()
        
        # Find matching content in source
        claim_words = set(claim_sentence.lower().split())
        source_sentences = re.split(r'(?<=[.!?])\s+', source_text)
        
        best_match = None
        best_score = 0
        
        for sent in source_sentences:
            sent_words = set(sent.lower().split())
            overlap = len(claim_words & sent_words)
            if overlap > best_score:
                best_score = overlap
                best_match = sent
        
        if best_match:
            return best_match[:200] if len(best_match) > 200 else best_match
    
    return source_text[:150] + "..." if len(source_text) > 150 else source_text


def format_citations_block(citations: list[dict]) -> str:
    """
    Format citations into a readable block for the answer.
    
    Returns markdown-formatted citation list.
    """
    if not citations:
        return ""
    
    # Group by document
    by_doc = {}
    for cit in citations:
        doc_name = cit.get("doc_name", "Unknown")
        if doc_name not in by_doc:
            by_doc[doc_name] = []
        by_doc[doc_name].append(cit)
    
    lines = ["\n\n---\n**Sources:**"]
    
    for doc_name, cits in by_doc.items():
        sections = set(c.get("section") for c in cits if c.get("section"))
        section_str = f" ({', '.join(sections)})" if sections else ""
        lines.append(f"- {doc_name}{section_str}")
    
    return "\n".join(lines)


def add_citation_links(
    answer: str,
    sources: list[dict],
) -> str:
    """
    Convert [Source N] references to clickable links if doc_id available.
    
    Replaces [Source 1] with [Source 1: Document Name]
    """
    def replace_citation(match):
        source_num = int(match.group(1))
        idx = source_num - 1
        if 0 <= idx < len(sources):
            doc_name = sources[idx].get("doc_name", "")
            if doc_name:
                short_name = doc_name[:30] + "..." if len(doc_name) > 30 else doc_name
                return f"[Source {source_num}: {short_name}]"
        return match.group(0)
    
    return re.sub(r'\[Source\s*(\d+)\]', replace_citation, answer)


def verify_citation_accuracy(
    answer: str,
    sources: list[dict],
) -> dict:
    """
    Verify that citations in the answer are accurate.
    
    Returns verification report.
    """
    report = {
        "total_citations": 0,
        "valid_citations": 0,
        "invalid_citations": [],
        "missing_citations": [],
        "accuracy_score": 1.0,
    }
    
    # Find all citations
    citation_refs = re.findall(r'\[Source\s*(\d+)\]', answer)
    report["total_citations"] = len(citation_refs)
    
    for ref in citation_refs:
        source_num = int(ref)
        idx = source_num - 1
        
        if 0 <= idx < len(sources):
            # Citation is valid (refers to existing source)
            report["valid_citations"] += 1
        else:
            report["invalid_citations"].append(source_num)
    
    # Check for sentences that should have citations but don't
    sentences = re.split(r'(?<=[.!?])\s+', answer)
    factual_indicators = [
        r'\d+%', r'\d+ days?', r'\d+ years?', r'\$\d+',
        'must', 'requires', 'mandatory', 'according to',
        'the policy states', 'the document says',
    ]
    
    for sentence in sentences:
        # Check if sentence has factual claims without citation
        has_factual = any(re.search(pat, sentence.lower()) for pat in factual_indicators)
        has_citation = bool(re.search(r'\[Source\s*\d+\]', sentence))
        
        if has_factual and not has_citation and len(sentence) > 50:
            report["missing_citations"].append(sentence[:100])
    
    # Calculate accuracy
    if report["total_citations"] > 0:
        report["accuracy_score"] = report["valid_citations"] / report["total_citations"]
    
    return report


# ═══════════════════════════════════════════════════════════════════════════════
# ENHANCED INLINE CITATION HIGHLIGHTING (Phase 3)
# ═══════════════════════════════════════════════════════════════════════════════

# Minimum similarity score to consider a sentence supported by a chunk
SUPPORT_THRESHOLD = 0.25

# Indicators that suggest a sentence contains factual claims
FACTUAL_INDICATORS = [
    r'\d+%',           # Percentages
    r'\d+ days?',      # Time periods
    r'\d+ years?',
    r'\d+ months?',
    r'\$[\d,]+',       # Currency
    r'\d+\.\d+',       # Decimal numbers
    'must', 'requires', 'mandatory', 'required',
    'according to', 'states that', 'policy says',
    'the document', 'the policy', 'the procedure',
    'deadline', 'effective', 'compliance',
]


def _calculate_text_similarity(text1: str, text2: str) -> float:
    """Calculate similarity between two text strings using token overlap + sequence matching."""
    if not text1 or not text2:
        return 0.0
    
    # Normalize texts
    t1 = text1.lower().strip()
    t2 = text2.lower().strip()
    
    # Token overlap (Jaccard-like)
    words1 = set(re.findall(r'\b\w+\b', t1))
    words2 = set(re.findall(r'\b\w+\b', t2))
    
    if not words1 or not words2:
        return 0.0
    
    intersection = len(words1 & words2)
    union = len(words1 | words2)
    jaccard = intersection / union if union > 0 else 0
    
    # Weighted: more weight to longer shared words
    significant_words = {w for w in (words1 & words2) if len(w) > 4}
    significance_bonus = len(significant_words) * 0.05
    
    # SequenceMatcher for substring similarity (weighted less)
    seq_ratio = SequenceMatcher(None, t1[:500], t2[:500]).ratio() * 0.3
    
    return min(1.0, jaccard + significance_bonus + seq_ratio)


def _split_into_sentences(text: str) -> list[str]:
    """Split text into sentences, handling common edge cases."""
    # Handle common abbreviations to avoid false splits
    text = re.sub(r'\b(Mr|Mrs|Ms|Dr|Prof|Inc|Ltd|etc|vs|e\.g|i\.e)\.\s', r'\1<DOT> ', text)
    
    # Split on sentence-ending punctuation
    sentences = re.split(r'(?<=[.!?])\s+', text)
    
    # Restore dots
    sentences = [s.replace('<DOT>', '.') for s in sentences]
    
    # Filter out very short "sentences" (likely fragments)
    return [s.strip() for s in sentences if len(s.strip()) > 20]


def _is_factual_sentence(sentence: str) -> bool:
    """Check if a sentence appears to contain factual claims."""
    sent_lower = sentence.lower()
    
    for pattern in FACTUAL_INDICATORS:
        if re.search(pattern, sent_lower):
            return True
    
    return False


# ─────────────────────────────────────────────────────────────────────────────
# Helpers for generate_inline_citations (false-warning fixes)
# ─────────────────────────────────────────────────────────────────────────────

# Honest statements about what the documents do NOT say. Only reporting verbs are
# matched, so "is not permitted, as stated in the policy" is still a real claim.
_ABSENCE_PATTERNS = [
    re.compile(
        r"\b(?:does|do|did|is|are|was|were)\s*(?:not|n't)\s+"
        r"(?:(?:explicitly|specifically|clearly|directly|further|otherwise)\s+)?"
        r"(?:state|states|stated|mention|mentions|mentioned|specify|specifies|specified|"
        r"address|addresses|addressed|cover|covers|covered|say|says|detail|details|detailed|"
        r"define|defines|defined|clarify|clarifies|clarified|indicate|indicates|indicated|found)\b"
    ),
    re.compile(
        r"\bno\s+(?:\w+\s+){0,6}(?:is|are|was|were)\s+"
        r"(?:(?:explicitly|specifically|clearly)\s+)?"
        r"(?:mentioned|stated|specified|found|provided|given|defined)\b"
    ),
    re.compile(r"\bnot\s+(?:found|mentioned|stated|specified|covered|addressed)\s+in\b"),
    re.compile(r"\bno\s+(?:specific\s+|further\s+|additional\s+)?(?:information|details?)\s+(?:is|are|was|were|about|on|regarding)\b"),
]

_STOPWORDS = {
    "this", "that", "these", "those", "with", "from", "into", "onto", "upon", "have", "having",
    "been", "being", "were", "will", "would", "shall", "should", "could", "about", "above",
    "after", "before", "also", "only", "such", "than", "then", "there", "their", "them",
    "they", "what", "when", "where", "which", "while", "whom", "whose", "your", "within",
    "under", "over", "more", "most", "some", "same", "other", "each", "both", "either",
    "neither", "does", "done", "make", "made", "must", "source", "sources", "document",
    "documents", "policy", "strong", "span", "class", "table", "thead", "tbody",
}


def _is_absence_statement(sentence: str) -> bool:
    """True for honest 'the document does not state X' style sentences."""
    s = re.sub(r"<[^>]+>", " ", sentence).lower()
    return any(p.search(s) for p in _ABSENCE_PATTERNS)


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s", "ly"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 4:
            word = word[: -len(suffix)]
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def _key_words(text: str) -> set:
    t = re.sub(r"<[^>]+>", " ", text.lower())
    t = re.sub(r"\[source[^\]]*\]", " ", t)
    return {_stem(w) for w in re.findall(r"[a-z]{4,}", t) if w not in _STOPWORDS}


def _numbers(text: str) -> set:
    t = re.sub(r"<[^>]+>", " ", text.lower())
    t = re.sub(r"\[source[^\]]*\]", " ", t).replace(",", "")
    return set(re.findall(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])", t))


def _is_contained_in(sentence: str, source_text: str, min_ratio: float = 0.75) -> bool:
    """
    True when at least min_ratio of the sentence's key words appear in source_text
    AND every number in the sentence also appears in source_text.
    """
    if not source_text:
        return False
    words = _key_words(sentence)
    if len(words) < 3:
        return False
    src_words = _key_words(source_text)
    if len(words & src_words) / len(words) < min_ratio:
        return False
    return _numbers(sentence) <= _numbers(source_text)


def generate_inline_citations(
    answer: str,
    sources: list[dict],
    threshold: float = SUPPORT_THRESHOLD,
) -> dict:
    """
    Generate sentence-level citation mapping with support evidence.
    
    For each sentence in the answer:
    1. Find which source chunks support it (similarity-based)
    2. Flag sentences without support if they contain factual claims
    3. Return structured data for frontend "Show evidence" feature
    
    Args:
        answer: The LLM-generated answer text
        sources: List of source chunk dicts with 'text', 'doc_id', 'doc_name'
        threshold: Minimum similarity score to consider supported
    
    Returns:
        {
            "annotated_sentences": [
                {
                    "text": "sentence text",
                    "index": 0,
                    "is_factual": True/False,
                    "has_support": True/False,
                    "supporting_sources": [
                        {"source_num": 1, "doc_name": "...", "similarity": 0.45, "quote": "..."}
                    ],
                    "warning": None or "⚠️ This claim may not be directly supported by the sources."
                }
            ],
            "total_sentences": 5,
            "supported_sentences": 4,
            "unsupported_factual_sentences": 1,
            "evidence_score": 0.8,  # Ratio of supported factual sentences
        }
    """
    result = {
        "annotated_sentences": [],
        "total_sentences": 0,
        "supported_sentences": 0,
        "unsupported_factual_sentences": 0,
        "evidence_score": 1.0,
    }
    
    if not answer or not sources:
        return result
    
    # Split answer into sentences
    sentences = _split_into_sentences(answer)
    result["total_sentences"] = len(sentences)
    
    # Process each sentence
    factual_count = 0
    supported_factual_count = 0
    
    for idx, sentence in enumerate(sentences):
        is_factual = _is_factual_sentence(sentence)
        # An honest "the document does not state X" is not a claim that needs a source
        if is_factual and _is_absence_statement(sentence):
            is_factual = False
        if is_factual:
            factual_count += 1
        
        # Find supporting sources
        supporting = []
        for src_idx, source in enumerate(sources):
            source_text = source.get("text", "")
            similarity = _calculate_text_similarity(sentence, source_text)
            
            if similarity >= threshold:
                # Find best matching quote
                quote = _find_best_quote(sentence, source_text)
                supporting.append({
                    "source_num": src_idx + 1,
                    "doc_id": source.get("doc_id"),
                    "doc_name": source.get("doc_name", "Unknown"),
                    "similarity": round(similarity, 3),
                    "quote": quote,
                })
        
        # Sort by similarity
        supporting.sort(key=lambda x: x["similarity"], reverse=True)
        
        has_support = len(supporting) > 0
        # Jaccard similarity punishes long chunks (a 20-word sentence vs a 300-word
        # chunk scores low even when every word is in the chunk), so ALSO accept a
        # sentence whose key words and numbers are all contained in one source chunk.
        if not has_support and any(_is_contained_in(sentence, s.get("text", "")) for s in sources):
            has_support = True
        if has_support:
            result["supported_sentences"] += 1
            if is_factual:
                supported_factual_count += 1
        
        # Determine warning
        warning = None
        if is_factual and not has_support:
            warning = "⚠️ This claim may not be directly supported by the sources."
            result["unsupported_factual_sentences"] += 1
        
        result["annotated_sentences"].append({
            "text": sentence,
            "index": idx,
            "is_factual": is_factual,
            "has_support": has_support,
            "supporting_sources": supporting[:3],  # Top 3 supporting sources
            "warning": warning,
        })
    
    # Calculate evidence score (ratio of supported factual sentences)
    if factual_count > 0:
        result["evidence_score"] = round(supported_factual_count / factual_count, 2)
    
    logger.debug(
        "inline_citations_generated",
        total_sentences=result["total_sentences"],
        supported=result["supported_sentences"],
        unsupported_factual=result["unsupported_factual_sentences"],
        evidence_score=result["evidence_score"],
    )
    
    return result


def _find_best_quote(sentence: str, source_text: str, max_length: int = 150) -> str:
    """Find the most relevant quote from source text that supports the sentence."""
    if not source_text:
        return ""
    
    # Split source into sentences
    source_sentences = _split_into_sentences(source_text)
    
    if not source_sentences:
        return source_text[:max_length] + ("..." if len(source_text) > max_length else "")
    
    # Find best matching source sentence
    best_match = None
    best_score = 0
    
    for src_sent in source_sentences:
        score = _calculate_text_similarity(sentence, src_sent)
        if score > best_score:
            best_score = score
            best_match = src_sent
    
    if best_match:
        if len(best_match) > max_length:
            return best_match[:max_length] + "..."
        return best_match
    
    return source_text[:max_length] + ("..." if len(source_text) > max_length else "")


def highlight_unsupported_claims(
    answer: str,
    inline_citations: dict,
) -> str:
    """
    Add visual markers to the answer for unsupported factual claims.
    
    Wraps unsupported sentences with a marker prefix.
    """
    if not inline_citations.get("annotated_sentences"):
        return answer
    
    # Check if there are any unsupported factual sentences
    unsupported = [s for s in inline_citations["annotated_sentences"] 
                   if s.get("warning")]
    
    if not unsupported:
        return answer
    
    # Add a summary warning at the end
    warning_count = len(unsupported)
    if warning_count == 1:
        warning_msg = "\n\n---\n⚠️ *One claim in this response may not be directly supported by the retrieved documents. See \"Show evidence\" for details.*"
    else:
        warning_msg = f"\n\n---\n⚠️ *{warning_count} claims in this response may not be directly supported by the retrieved documents. See \"Show evidence\" for details.*"
    
    return answer + warning_msg


def format_evidence_for_display(inline_citations: dict) -> str:
    """
    Format inline citation data as a readable markdown block.
    
    Used when user clicks "Show evidence" in the frontend.
    """
    if not inline_citations.get("annotated_sentences"):
        return "*No evidence data available.*"
    
    lines = ["## Evidence Analysis\n"]
    lines.append(f"**Evidence Score:** {inline_citations['evidence_score']:.0%}")
    lines.append(f"**Sentences Analyzed:** {inline_citations['total_sentences']}")
    lines.append(f"**Directly Supported:** {inline_citations['supported_sentences']}")
    
    if inline_citations["unsupported_factual_sentences"] > 0:
        lines.append(f"**⚠️ Unverified Claims:** {inline_citations['unsupported_factual_sentences']}")
    
    lines.append("\n---\n")
    
    for sent in inline_citations["annotated_sentences"]:
        # Sentence header
        status = "✓" if sent["has_support"] else ("⚠️" if sent["is_factual"] else "○")
        lines.append(f"### {status} Sentence {sent['index'] + 1}")
        lines.append(f"> {sent['text']}\n")
        
        if sent["supporting_sources"]:
            lines.append("**Supporting Sources:**")
            for src in sent["supporting_sources"]:
                similarity_pct = f"{src['similarity']:.0%}"
                lines.append(f"- [{src['doc_name']}] (match: {similarity_pct})")
                if src.get("quote"):
                    lines.append(f"  > \"{src['quote']}\"")
            lines.append("")
        elif sent["warning"]:
            lines.append(f"*{sent['warning']}*\n")
        else:
            lines.append("*General statement - no specific source reference needed.*\n")
    
    return "\n".join(lines)
