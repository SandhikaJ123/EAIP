"""
EAIP Streaming Query Processor — Phase 15.

Provides real-time token streaming for chat responses.
Enables progressive rendering in the frontend for better UX.

Components:
1. Streaming RAG pipeline - retrieves context, then streams generation
2. Progress events - retrieval status, source detection
3. Token streaming - real-time LLM output

Event Types (SSE compatible with frontend useEaipSSE):
- text_delta: Streaming text chunk (primary token event)
- intent: Classified intent
- engine: Selected engine
- sources: Source documents used
- error: Error message
- done: Stream complete
- heartbeat: Keep-alive
"""

import json
import logging
import time
from typing import Any, AsyncIterator, Optional

from sqlalchemy.orm import Session

from .llm_client import LLMMessage, stream_haiku, stream_sonnet
from .scope_resolver import UserContext
from .knowledge_loader import get_enhanced_system_prompt, get_conversational_rules

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# SSE EVENT FORMATTING
# ═══════════════════════════════════════════════════════════════════════════════


def _sse_event(event_type: str, data: dict[str, Any], event_id: Optional[str] = None) -> str:
    """
    Format a proper Server-Sent Event with event type.
    
    SSE format:
    event: <event_type>
    id: <optional_event_id>
    data: <json_payload>
    
    This is compatible with the frontend useEaipSSE hook.
    """
    lines = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_type}")
    lines.append(f"data: {json.dumps(data)}")
    lines.append("")  # Empty line to end the event
    return "\n".join(lines) + "\n"


def _text_delta(text: str, index: int = 0) -> str:
    """Emit a text_delta event for streaming tokens."""
    return _sse_event("text_delta", {"text": text, "index": index})


def _sources_event(sources: list[dict]) -> str:
    """Emit sources event with document references."""
    return _sse_event("sources", {"sources": sources})


def _intent_event(intent: str, confidence: float = 1.0) -> str:
    """Emit intent classification event."""
    return _sse_event("intent", {"intent": intent, "confidence": confidence})


def _engine_event(engine: str) -> str:
    """Emit engine selection event."""
    return _sse_event("engine", {"engine": engine})


def _error_event(message: str) -> str:
    """Emit error event."""
    return _sse_event("error", {"message": message})


def _done_event(metadata: dict) -> str:
    """Emit stream completion event."""
    return _sse_event("done", metadata)


def _heartbeat() -> str:
    """Emit heartbeat to keep connection alive."""
    return _sse_event("heartbeat", {"timestamp": time.time()})


# ═══════════════════════════════════════════════════════════════════════════════
# STREAMING QUERY PROCESSOR
# ═══════════════════════════════════════════════════════════════════════════════


async def stream_document_query(
    query: str,
    user: UserContext,
    db: Session,
    context_doc_id: Optional[str] = None,
    context_doc_ids: Optional[list[str]] = None,
    context_department: Optional[str] = None,
    conversation_history: Optional[list] = None,
) -> AsyncIterator[str]:
    """
    Stream a document query response with real-time token streaming.
    
    Phase 15: Enables progressive rendering in the frontend.
    
    Pipeline:
    1. Emit retrieval_start event
    2. Search documents and retrieve context
    3. Emit retrieval_done event with sources
    4. Emit generation_start event
    5. Stream LLM response tokens one by one
    6. Emit generation_done event with metadata
    
    Args:
        query: User's question
        user: User context for access control
        db: Database session
        context_doc_id: Legacy single document context
        context_doc_ids: Multiple document scope
        context_department: Department filter
        conversation_history: Previous messages
        
    Yields:
        SSE events as strings
    """
    start_time = time.time()
    total_tokens = 0
    sources = []
    retrieval_time = 0
    
    try:
        # Emit intent and engine events first
        yield _intent_event("doc_qa", confidence=0.9)
        yield _engine_event("document")
        
        # ═══════════════════════════════════════════════════════════════════════
        # STEP 1: Retrieval Phase
        # ═══════════════════════════════════════════════════════════════════════
        
        yield _heartbeat()  # Keep connection alive during search
        
        # Import retrieval components
        from ..engines.document_engine import embed_query, rerank_chunks
        from ..db.models import Document
        from ..config import get_settings
        
        settings = get_settings()
        
        # Get accessible documents
        dept_filter = user.permitted_departments if not user.is_super_admin else None
        query_base = db.query(Document).filter(Document.status == "indexed")
        
        if dept_filter and "*" not in dept_filter:
            query_base = query_base.filter(Document.department.in_(dept_filter))
        
        if user.permitted_levels:
            # Handle both string ('L1') and integer (1) permitted_levels
            str_levels = [
                lvl if isinstance(lvl, str) and lvl.startswith('L') else f"L{lvl}"
                for lvl in user.permitted_levels
            ]
            query_base = query_base.filter(Document.access_level.in_(str_levels))
        
        # Apply document scope filter
        if context_doc_ids:
            query_base = query_base.filter(Document.doc_id.in_(context_doc_ids))
        elif context_doc_id:
            query_base = query_base.filter(Document.doc_id == context_doc_id)
        
        docs = query_base.all()
        doc_ids = [d.doc_id for d in docs]
        
        # Search if we have documents
        chunks = []
        if doc_ids:
            # Embed query
            query_embedding = await embed_query(query)
            
            # Hybrid search
            from qdrant_client import QdrantClient
            from qdrant_client.models import Filter, FieldCondition, MatchAny
            
            client = QdrantClient(url=settings.qdrant_url)
            
            search_filter = Filter(
                must=[
                    FieldCondition(key="doc_id", match=MatchAny(any=doc_ids))
                ]
            )
            
            search_result = client.search(
                collection_name=settings.qdrant_collection_name,
                query_vector=query_embedding,
                query_filter=search_filter,
                limit=10,
                with_payload=True,
            )
            
            chunks = [
                {
                    "doc_id": hit.payload.get("doc_id"),
                    "doc_name": hit.payload.get("doc_name") or hit.payload.get("title", "Unknown"),
                    "text": hit.payload.get("text") or hit.payload.get("content", ""),
                    "parent_content": hit.payload.get("parent_content"),
                    "section": hit.payload.get("section"),
                    "score": hit.score,
                    "access_level": hit.payload.get("access_level"),
                }
                for hit in search_result
            ]
            
            # Rerank if we have chunks
            if chunks and len(chunks) > 3:
                chunks = await rerank_chunks(query, chunks, top_k=5)
        
        # Build sources for response
        sources = [
            {
                "doc_id": c.get("doc_id"),
                "doc_name": c.get("doc_name"),
                "section": c.get("section"),
                "confidence": c.get("rerank_score", c.get("score", 0)),
            }
            for c in chunks[:3]
        ]
        
        retrieval_time = int((time.time() - start_time) * 1000)
        
        # Emit sources immediately after retrieval
        if sources:
            yield _sources_event(sources)
        
        # ═══════════════════════════════════════════════════════════════════════
        # STEP 2: Generation Phase (Streaming)
        # ═══════════════════════════════════════════════════════════════════════
        
        # Build context from chunks
        context_parts = []
        for i, chunk in enumerate(chunks[:5], 1):
            text = chunk.get("parent_content") or chunk.get("text", "")
            doc_name = chunk.get("doc_name", "Document")
            section = chunk.get("section", "")
            
            src_label = f"[Source {i}] {doc_name}"
            if section:
                src_label += f" > {section}"
            
            context_parts.append(f"{src_label}:\n{text}")
        
        context = "\n\n---\n\n".join(context_parts) if context_parts else ""
        
        # Build messages
        system_prompt = get_enhanced_system_prompt(
            user_name=getattr(user, 'name', 'User'),
            user_role=getattr(user, 'role', 'User'),
            user_dept=getattr(user, 'department', 'General'),
            include_conversational_rules=True,
            include_response_guidelines=True,
        )
        
        # Add conversation history
        messages: list[LLMMessage] = [
            {"role": "system", "content": system_prompt}
        ]
        
        if conversation_history:
            for msg in conversation_history[-6:]:  # Last 6 messages
                messages.append({
                    "role": msg.get("role", "user"),
                    "content": msg.get("content", "")
                })
        
        # Build user prompt with context
        if context:
            user_prompt = f"""Based on the following document context, answer the question.

DOCUMENT CONTEXT:
{context}

QUESTION: {query}

Provide a clear, accurate answer based ONLY on the context above. If the context doesn't contain the answer, say so."""
        else:
            user_prompt = query
        
        messages.append({"role": "user", "content": user_prompt})
        
        # Stream response tokens using text_delta events
        full_response = ""
        token_count = 0
        
        # Use Haiku for faster streaming
        async for token in stream_haiku(messages, max_tokens=600, temperature=0.1):
            full_response += token
            token_count += 1
            yield _text_delta(token, token_count)
        
        total_tokens = token_count
        
        # ═══════════════════════════════════════════════════════════════════════
        # STEP 3: Completion
        # ═══════════════════════════════════════════════════════════════════════
        
        total_time = int((time.time() - start_time) * 1000)
        
        yield _done_event({
            "total_tokens": total_tokens,
            "total_ms": total_time,
            "retrieval_ms": retrieval_time,
            "response_length": len(full_response),
        })
        
    except Exception as e:
        logger.error(f"stream_document_query error: {e}")
        yield _error_event(str(e))
        # Yield error message as text_delta for display
        yield _text_delta(f"I apologize, but I encountered an error: {str(e)}")


async def stream_general_response(
    query: str,
    user: UserContext,
    conversation_history: Optional[list] = None,
) -> AsyncIterator[str]:
    """
    Stream a general (non-document) response.
    
    For conversational queries, greetings, etc.
    """
    start_time = time.time()
    
    # Emit intent and engine
    yield _intent_event("general", confidence=0.8)
    yield _engine_event("general")
    
    # Build messages
    system_prompt = get_enhanced_system_prompt(
        user_name=getattr(user, 'name', 'User'),
        user_role=getattr(user, 'role', 'User'),
        user_dept=getattr(user, 'department', 'General'),
        include_conversational_rules=True,
    )
    
    messages: list[LLMMessage] = [{"role": "system", "content": system_prompt}]
    
    if conversation_history:
        for msg in conversation_history[-4:]:
            messages.append({
                "role": msg.get("role", "user"),
                "content": msg.get("content", "")
            })
    
    messages.append({"role": "user", "content": query})
    
    full_response = ""
    token_count = 0
    
    async for token in stream_haiku(messages, max_tokens=300, temperature=0.7):
        full_response += token
        token_count += 1
        yield _text_delta(token, token_count)
    
    total_time = int((time.time() - start_time) * 1000)
    
    yield _done_event({
        "total_tokens": token_count,
        "total_ms": total_time,
        "response_length": len(full_response),
    })


# ═══════════════════════════════════════════════════════════════════════════════
# UNIFIED STREAMING PROCESSOR
# ═══════════════════════════════════════════════════════════════════════════════


async def stream_query(
    query: str,
    user: UserContext,
    db: Session,
    conversation_id: Optional[str] = None,
    context_doc_id: Optional[str] = None,
    context_doc_ids: Optional[list[str]] = None,
    context_department: Optional[str] = None,
    conversation_history: Optional[list] = None,
) -> AsyncIterator[str]:
    """
    Unified streaming query processor.
    
    Automatically routes to document or general response based on context.
    
    Args:
        query: User's question
        user: User context
        db: Database session
        conversation_id: Optional conversation ID
        context_doc_id: Legacy document scope
        context_doc_ids: Multiple document scope
        context_department: Department filter
        conversation_history: Previous messages
        
    Yields:
        SSE events
    """
    # Determine if this is a document query
    has_doc_context = bool(context_doc_id or context_doc_ids)
    
    # Simple intent detection for routing
    query_lower = query.lower().strip()
    is_greeting = any(g in query_lower for g in ["hello", "hi", "hey", "good morning", "good afternoon"])
    is_thank = any(t in query_lower for t in ["thank", "thanks", "appreciate"])
    is_help = query_lower in ["help", "?", "what can you do"]
    
    # Route to appropriate handler
    if is_greeting or is_thank or is_help:
        async for event in stream_general_response(query, user, conversation_history):
            yield event
    elif has_doc_context:
        async for event in stream_document_query(
            query=query,
            user=user,
            db=db,
            context_doc_id=context_doc_id,
            context_doc_ids=context_doc_ids,
            context_department=context_department,
            conversation_history=conversation_history,
        ):
            yield event
    else:
        # For queries without explicit doc context, try document search
        async for event in stream_document_query(
            query=query,
            user=user,
            db=db,
            context_doc_id=context_doc_id,
            context_doc_ids=context_doc_ids,
            context_department=context_department,
            conversation_history=conversation_history,
        ):
            yield event


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    "stream_query",
    "stream_document_query",
    "stream_general_response",
]
