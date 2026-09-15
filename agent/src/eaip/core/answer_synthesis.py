"""
EAIP Answer Synthesis — Phase 13

Synthesizes coherent answers from multiple source chunks.
Combines information from different sources into unified response.
"""

from typing import Optional
import structlog

logger = structlog.get_logger()


async def synthesize_answer(
    query: str,
    context_chunks: list[dict],
    max_tokens: int = 500,
    include_citations: bool = True,
) -> str:
    """
    Synthesize a coherent answer from multiple context chunks.
    
    Args:
        query: User's question
        context_chunks: Retrieved chunks with text and metadata
        max_tokens: Maximum response length
        include_citations: Whether to include inline citations
        
    Returns:
        Synthesized answer text
    """
    if not context_chunks:
        return "I couldn't find relevant information to answer your question."
    
    from .llm_client import call_haiku, LLMMessage
    
    # Build context from chunks
    context_parts = []
    for i, chunk in enumerate(context_chunks[:5], 1):
        text = chunk.get("text", "")[:1000]
        doc_name = chunk.get("doc_name", f"Source {i}")
        context_parts.append(f"[{i}] {doc_name}:\n{text}")
    
    context = "\n\n".join(context_parts)
    
    system_prompt = """You are a helpful assistant that synthesizes information from multiple sources.
Your task is to:
1. Answer the user's question based ONLY on the provided context
2. Combine information from multiple sources coherently
3. If sources conflict, acknowledge the discrepancy
4. Use [1], [2] etc. to cite which source(s) support each claim
5. If the context doesn't contain the answer, say so clearly"""

    user_prompt = f"""Context:
{context}

Question: {query}

Provide a comprehensive answer using the context above. Include citations [1], [2] etc."""
    
    try:
        response, cost = await call_haiku(
            messages=[
                LLMMessage(role="system", content=system_prompt),
                LLMMessage(role="user", content=user_prompt),
            ],
            max_tokens=max_tokens,
            temperature=0.3,
        )
        
        logger.info("answer_synthesized", query=query[:50], cost=cost)
        return response
        
    except Exception as e:
        logger.error("synthesis_failed", error=str(e))
        # Fallback: return top chunk
        return context_chunks[0].get("text", "Unable to synthesize answer.")


async def multi_hop_synthesis(
    query: str,
    initial_chunks: list[dict],
    follow_up_retriever,
    max_hops: int = 2,
) -> dict:
    """
    Multi-hop reasoning for complex questions.
    
    Iteratively retrieves and synthesizes until answer is complete.
    """
    all_chunks = initial_chunks.copy()
    hop_history = []
    
    for hop in range(max_hops):
        # Synthesize current answer
        current_answer = await synthesize_answer(query, all_chunks)
        
        # Check if answer is complete (simple heuristic)
        if "I don't have" not in current_answer and "couldn't find" not in current_answer:
            break
        
        # Generate follow-up query
        follow_up = await _generate_follow_up_query(query, current_answer)
        if not follow_up:
            break
        
        hop_history.append({
            "hop": hop + 1,
            "follow_up_query": follow_up,
            "partial_answer": current_answer[:200],
        })
        
        # Retrieve more chunks
        new_chunks = await follow_up_retriever(follow_up)
        all_chunks.extend(new_chunks)
    
    final_answer = await synthesize_answer(query, all_chunks)
    
    return {
        "answer": final_answer,
        "hops": len(hop_history),
        "hop_history": hop_history,
        "sources_used": len(all_chunks),
    }


async def _generate_follow_up_query(query: str, partial_answer: str) -> Optional[str]:
    """Generate a follow-up query to fill gaps in the answer."""
    from .llm_client import call_haiku, LLMMessage
    
    try:
        prompt = f"""Original question: {query}
Current partial answer: {partial_answer}

What additional information would help complete this answer?
Generate a specific follow-up search query (or respond with "COMPLETE" if the answer is sufficient)."""
        
        response, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=100,
            temperature=0.3,
        )
        
        if "COMPLETE" in response.upper():
            return None
        
        return response.strip()
        
    except Exception:
        return None
