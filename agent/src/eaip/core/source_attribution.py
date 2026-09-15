"""
EAIP Source Attribution — Phase 6

Provides source citations and attribution for RAG responses.
Helps users verify information by linking to original documents.
"""

from typing import Optional
import structlog

logger = structlog.get_logger()


def generate_citations(sources: list[dict]) -> list[dict]:
    """
    Generate citation references from source documents.
    
    Args:
        sources: List of source chunks with doc_id, doc_name, text, score
        
    Returns:
        List of formatted citations
    """
    citations = []
    for i, source in enumerate(sources, 1):
        citations.append({
            "index": i,
            "doc_id": source.get("doc_id", ""),
            "doc_name": source.get("doc_name", "Unknown"),
            "text_preview": source.get("text", "")[:200] + "..." if len(source.get("text", "")) > 200 else source.get("text", ""),
            "confidence": source.get("score", source.get("confidence", 0.0)),
            "section": source.get("section", source.get("metadata", {}).get("section")),
        })
    return citations


def format_sources_for_display(sources: list[dict], max_sources: int = 5) -> str:
    """
    Format sources for display in chat response.
    
    Args:
        sources: List of source chunks
        max_sources: Maximum number of sources to show
        
    Returns:
        Formatted string for display
    """
    if not sources:
        return ""
    
    lines = ["**Sources:**"]
    for i, source in enumerate(sources[:max_sources], 1):
        doc_name = source.get("doc_name", "Unknown Document")
        confidence = source.get("score", source.get("confidence", 0))
        section = source.get("section", "")
        
        line = f"{i}. **{doc_name}**"
        if section:
            line += f" — {section}"
        if confidence:
            line += f" (confidence: {confidence:.0%})"
        lines.append(line)
    
    if len(sources) > max_sources:
        lines.append(f"_...and {len(sources) - max_sources} more sources_")
    
    return "\n".join(lines)


def attribute_answer_to_sources(answer: str, sources: list[dict]) -> dict:
    """
    Attribute parts of the answer to specific sources.
    
    Returns the answer with inline citations and source mapping.
    """
    # Simple implementation - just add citations at the end
    from .citation_extraction import generate_inline_citations
    
    try:
        cited_answer = generate_inline_citations(answer, sources)
        return {
            "answer": cited_answer,
            "citations": generate_citations(sources),
            "source_count": len(sources),
        }
    except Exception as e:
        logger.warning("citation_generation_failed", error=str(e))
        return {
            "answer": answer,
            "citations": generate_citations(sources),
            "source_count": len(sources),
        }
