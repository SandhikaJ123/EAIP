"""
EAIP Citation Generator — Phase 14

Generates inline citations and reference lists.
Links claims to source documents for verification.
"""

from typing import Optional
import re
import structlog
from difflib import SequenceMatcher

logger = structlog.get_logger()


def add_inline_citations(answer: str, sources: list[dict]) -> str:
    """
    Add inline citations to an answer based on source matching.
    
    Args:
        answer: Generated answer text
        sources: List of source chunks with text and doc_name
        
    Returns:
        Answer with [1], [2] etc. citations added
    """
    if not sources:
        return answer
    
    # Build citation map
    citation_map = {}
    for i, source in enumerate(sources[:5], 1):
        source_text = source.get("text", "").lower()
        citation_map[i] = {
            "text": source_text,
            "doc_name": source.get("doc_name", f"Source {i}"),
            "key_phrases": _extract_key_phrases(source_text),
        }
    
    # Split answer into sentences
    sentences = re.split(r'(?<=[.!?])\s+', answer)
    cited_sentences = []
    
    for sentence in sentences:
        sentence_lower = sentence.lower()
        matched_sources = []
        
        # Find which sources this sentence matches
        for idx, source_info in citation_map.items():
            # Check key phrase overlap
            for phrase in source_info["key_phrases"]:
                if phrase in sentence_lower:
                    matched_sources.append(idx)
                    break
            
            # Also check semantic similarity
            if idx not in matched_sources:
                similarity = SequenceMatcher(None, sentence_lower, source_info["text"][:500]).ratio()
                if similarity > 0.3:
                    matched_sources.append(idx)
        
        # Add citations
        if matched_sources:
            citations = ", ".join(f"[{idx}]" for idx in sorted(set(matched_sources)))
            # Add citation before final punctuation
            if sentence.rstrip()[-1] in ".!?":
                sentence = sentence.rstrip()[:-1] + f" {citations}" + sentence.rstrip()[-1]
            else:
                sentence = sentence + f" {citations}"
        
        cited_sentences.append(sentence)
    
    return " ".join(cited_sentences)


def _extract_key_phrases(text: str, min_length: int = 4) -> list[str]:
    """Extract key phrases from text for matching."""
    # Simple: extract multi-word phrases
    words = text.lower().split()
    phrases = []
    
    # Bigrams and trigrams
    for i in range(len(words) - 1):
        bigram = " ".join(words[i:i+2])
        if len(bigram) >= min_length * 2:
            phrases.append(bigram)
    
    for i in range(len(words) - 2):
        trigram = " ".join(words[i:i+3])
        if len(trigram) >= min_length * 3:
            phrases.append(trigram)
    
    return phrases[:20]  # Limit to top 20


def generate_reference_list(sources: list[dict]) -> str:
    """
    Generate a formatted reference list.
    
    Args:
        sources: List of source chunks
        
    Returns:
        Formatted reference list string
    """
    if not sources:
        return ""
    
    lines = ["", "**References:**"]
    
    for i, source in enumerate(sources[:5], 1):
        doc_name = source.get("doc_name", "Unknown Document")
        section = source.get("section", "")
        confidence = source.get("score", source.get("confidence", 0))
        
        line = f"[{i}] **{doc_name}**"
        if section:
            line += f", Section: {section}"
        if confidence:
            line += f" — Relevance: {confidence:.0%}"
        
        lines.append(line)
    
    return "\n".join(lines)


def format_with_citations(answer: str, sources: list[dict], include_references: bool = True) -> str:
    """
    Format answer with inline citations and optional reference list.
    
    Args:
        answer: Generated answer
        sources: Source chunks
        include_references: Whether to append reference list
        
    Returns:
        Formatted answer with citations
    """
    cited_answer = add_inline_citations(answer, sources)
    
    if include_references:
        reference_list = generate_reference_list(sources)
        return cited_answer + reference_list
    
    return cited_answer


def verify_citations(answer: str, sources: list[dict]) -> dict:
    """
    Verify that citations in the answer are accurate.
    
    Returns:
        Verification report
    """
    # Find all citations in answer
    citation_pattern = r'\[(\d+)\]'
    cited_indices = set(int(m) for m in re.findall(citation_pattern, answer))
    
    available_indices = set(range(1, len(sources) + 1))
    
    return {
        "cited_sources": list(cited_indices),
        "available_sources": list(available_indices),
        "invalid_citations": list(cited_indices - available_indices),
        "unused_sources": list(available_indices - cited_indices),
        "all_valid": cited_indices <= available_indices,
    }
