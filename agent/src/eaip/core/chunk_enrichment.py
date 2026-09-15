"""
Contextual Chunk Enrichment Module

Based on Anthropic research showing ~20% recall improvement.

For each chunk at ingest time:
1. Gather surrounding context (previous/next chunks)
2. Call LLM to generate a 1-2 sentence contextual summary
3. Prepend the summary to the chunk text

The enriched text (summary + original) is what gets indexed in Qdrant.
This helps retrieve semantically relevant chunks even when the query
uses different terminology than the chunk text.
"""

import asyncio
import structlog
from typing import Optional

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Default: enrichment enabled but can be disabled for quick indexing
ENRICHMENT_ENABLED = True

# How many surrounding chunks to include as context
CONTEXT_WINDOW = 1  # 1 chunk before + 1 chunk after

# Maximum context to send to LLM (to control costs)
MAX_CONTEXT_CHARS = 3000

# Prompt for generating contextual summaries
ENRICHMENT_PROMPT = """You are helping improve document search. Given a document chunk and its surrounding context, write a 1-2 sentence summary that:
1. Describes what specific topic/information this chunk contains
2. Notes the document name and section if apparent

Document: {doc_name}
Section/Sheet: {section}

Previous context:
{prev_context}

CURRENT CHUNK TO SUMMARIZE:
{chunk_text}

Next context:
{next_context}

Write a brief contextual summary (1-2 sentences only). Start directly with the summary, no prefixes like "This chunk..." or "Summary:".
"""


# ═══════════════════════════════════════════════════════════════════════════════
# ENRICHMENT FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_chunk_summary(
    chunk_text: str,
    doc_name: str,
    section: str = "",
    prev_context: str = "",
    next_context: str = "",
) -> tuple[str, float]:
    """
    Generate a contextual summary for a chunk.
    
    Args:
        chunk_text: The chunk text to summarize
        doc_name: Document title
        section: Section name if known (e.g., sheet name, chapter)
        prev_context: Text from previous chunk(s)
        next_context: Text from next chunk(s)
    
    Returns:
        (summary_text, cost_usd)
    """
    try:
        # Truncate contexts to control costs
        chunk_text_truncated = chunk_text[:1500]
        prev_context_truncated = prev_context[:750] if prev_context else "(start of document)"
        next_context_truncated = next_context[:750] if next_context else "(end of document)"
        
        prompt = ENRICHMENT_PROMPT.format(
            doc_name=doc_name,
            section=section or "Unknown",
            prev_context=prev_context_truncated,
            chunk_text=chunk_text_truncated,
            next_context=next_context_truncated,
        )
        
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(
            messages=messages,
            max_tokens=150,
            temperature=0.1,
        )
        
        summary = response.strip()
        
        # Clean up common prefixes the LLM might add
        for prefix in ["Summary:", "This chunk", "The chunk", "Here's"]:
            if summary.lower().startswith(prefix.lower()):
                summary = summary[len(prefix):].strip()
                if summary.startswith(":"):
                    summary = summary[1:].strip()
        
        logger.debug(
            "chunk_summary_generated",
            doc_name=doc_name[:30],
            summary_length=len(summary),
            cost=cost,
        )
        
        return summary, cost
        
    except Exception as e:
        logger.warning("chunk_summary_failed", error=str(e), doc_name=doc_name[:30])
        return "", 0.0


def create_enriched_chunk(
    original_text: str,
    summary: str,
) -> str:
    """
    Create enriched chunk text by prepending summary.
    
    Format:
    [Context: <summary>]
    <original chunk text>
    """
    if not summary:
        return original_text
    
    # Format summary as a context block
    enriched = f"[Context: {summary}]\n\n{original_text}"
    return enriched


async def enrich_chunks(
    chunks: list[dict],
    doc_name: str,
    enabled: bool = ENRICHMENT_ENABLED,
    batch_size: int = 5,
) -> tuple[list[dict], float]:
    """
    Enrich a list of chunks with contextual summaries.
    
    Args:
        chunks: List of chunk dicts with 'text' and 'index' keys
        doc_name: Document title
        enabled: Whether to actually enrich (for quick indexing, can be False)
        batch_size: Number of chunks to process in parallel
    
    Returns:
        (enriched_chunks, total_cost_usd)
    """
    if not enabled or not chunks:
        return chunks, 0.0
    
    total_cost = 0.0
    enriched_chunks = []
    
    # Extract section info from chunks (for Excel, look for sheet names)
    def get_section(chunk_text: str) -> str:
        """Extract section name from chunk if present."""
        if "=== Sheet:" in chunk_text:
            lines = chunk_text.split('\n')
            for line in lines:
                if line.startswith("=== Sheet:"):
                    return line.replace("=== Sheet:", "").strip().rstrip(" ===")
        return ""
    
    # Process in batches
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i:i + batch_size]
        tasks = []
        
        for j, chunk in enumerate(batch):
            chunk_idx = i + j
            chunk_text = chunk.get("text", "")
            
            # Get surrounding context
            prev_context = ""
            next_context = ""
            
            if chunk_idx > 0:
                prev_context = chunks[chunk_idx - 1].get("text", "")[:500]
            if chunk_idx < len(chunks) - 1:
                next_context = chunks[chunk_idx + 1].get("text", "")[:500]
            
            section = get_section(chunk_text)
            
            # Create enrichment task
            tasks.append(
                generate_chunk_summary(
                    chunk_text=chunk_text,
                    doc_name=doc_name,
                    section=section,
                    prev_context=prev_context,
                    next_context=next_context,
                )
            )
        
        # Run batch in parallel
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Process results
        for j, result in enumerate(results):
            chunk = batch[j].copy()
            
            if isinstance(result, Exception):
                logger.warning("enrichment_task_failed", error=str(result))
                enriched_chunks.append(chunk)
            else:
                summary, cost = result
                total_cost += cost
                
                # Create enriched text
                if summary:
                    chunk["text"] = create_enriched_chunk(chunk["text"], summary)
                    chunk["enrichment_summary"] = summary
                
                enriched_chunks.append(chunk)
    
    logger.info(
        "chunks_enriched",
        doc_name=doc_name[:30],
        total_chunks=len(chunks),
        enriched_count=len([c for c in enriched_chunks if c.get("enrichment_summary")]),
        total_cost=total_cost,
    )
    
    return enriched_chunks, total_cost


def should_enrich_document(doc_type: str, chunk_count: int) -> bool:
    """
    Determine if a document should be enriched based on type and size.
    
    Skip enrichment for very large documents (cost) or very small ones (not needed).
    """
    # Skip enrichment for documents with too many chunks (cost control)
    if chunk_count > 100:
        logger.info("skipping_enrichment_too_many_chunks", chunk_count=chunk_count)
        return False
    
    # Skip for very small documents (1-2 chunks don't benefit much)
    if chunk_count < 3:
        return False
    
    return True
