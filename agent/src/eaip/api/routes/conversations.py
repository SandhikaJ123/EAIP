"""
Conversation Endpoints

GET    /api/v1/conversations           - List user's conversations
POST   /api/v1/conversations           - Create new conversation
GET    /api/v1/conversations/{id}      - Get conversation with messages
DELETE /api/v1/conversations/{id}      - Delete conversation
POST   /api/v1/conversations/{id}/messages - Send message (SSE stream)
"""

import asyncio
import time
import json
import structlog
import markdown2
from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...config import settings
from ...db.database import get_db, SessionLocal
from ...db.models import Conversation, ConversationTurn, AuditLog, Document
from .auth import get_current_user, UserContext
from ...core.context_manager import ConversationContext, compress_context, estimate_tokens
from ...core.user_memory import process_conversation_for_memories
from ...core.query_analytics import submit_feedback as log_feedback  # Feedback fix: analytics


def _safe_json_default(obj):
    """Handle non-JSON-serializable types from SQL results (Decimal, datetime, bytes)."""
    import decimal
    import datetime as _dt
    if isinstance(obj, decimal.Decimal):
        return float(obj)
    if isinstance(obj, (_dt.datetime, _dt.date)):
        return obj.isoformat()
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    return str(obj)


def markdown_to_html(text: str) -> str:
    """
    Convert Markdown text to HTML for rich display in the frontend.
    
    Handles common Markdown elements:
    - Headers, bold, italic
    - Lists (ordered/unordered)
    - Code blocks (with syntax highlighting class)
    - Tables
    - Links
    - Blockquotes
    """
    if not text:
        return text
    
    # Check if already HTML (starts with common HTML tags)
    text_stripped = text.strip()
    if text_stripped.startswith(('<!DOCTYPE', '<html', '<div', '<p>', '<h1', '<h2', '<h3', '<ul', '<ol', '<table')):
        return text
    
    # Convert markdown to HTML using markdown2 with useful extras
    html = markdown2.markdown(
        text,
        extras=[
            'fenced-code-blocks',  # ```code``` blocks
            'tables',              # | table | syntax |
            'header-ids',          # IDs for headers
            'break-on-newline',    # <br> on single newline
            'cuddled-lists',       # Lists without blank line before
            'footnotes',           # [^1] footnotes
            'strike',              # ~~strikethrough~~
            'task_list',           # - [ ] checkboxes
        ]
    )
    
    return html

log = structlog.get_logger()

# Memory extraction trigger interval (every N turns)
MEMORY_EXTRACTION_INTERVAL = 5


async def _extract_memories_background(conversation_id: str, user_id: str) -> None:
    """
    Background task to extract user memories from conversation.
    
    Uses a new db session since the original request's session may be closed.
    """
    try:
        db = SessionLocal()
        memories_count, cost = await process_conversation_for_memories(
            conversation_id=conversation_id,
            user_id=user_id,
            db=db,
        )
        if memories_count > 0:
            log.info(
                "memories_extracted_background",
                conversation_id=conversation_id,
                user_id=user_id,
                count=memories_count,
                cost=cost,
            )
    except Exception as e:
        log.warning("memory_extraction_background_failed", error=str(e))
    finally:
        db.close()


router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class SelectedDocument(BaseModel):
    """Selected document for filter context."""
    doc_id: str
    title: str
    department: str
    file_type: Optional[str] = None


class SelectedDBView(BaseModel):
    """Selected database view for filter context."""
    view_id: str
    view_name: str
    department: str = ""   # Optional — DBViewSource has no department field; defaults to empty
    row_count: Optional[int] = None


class FilterContext(BaseModel):
    """Filter context for conversation-specific document/filter selection."""
    documents: list[SelectedDocument] = []
    department: Optional[str] = None
    locked: bool = False
    selected_sheet: Optional[str] = None
    source_filter: Optional[str] = "auto"  # "auto", "documents", "database", "all"
    db_views: list[SelectedDBView] = []  # Selected database views


class ConversationCreate(BaseModel):
    """Create conversation request."""
    title: Optional[str] = Field(default=None, max_length=255)
    context_doc_id: Optional[str] = Field(default=None, description="Document ID to scope conversation to")
    filter_context: Optional[FilterContext] = Field(default=None, description="Initial filter context")


class ConversationResponse(BaseModel):
    """Conversation response schema."""
    id: str
    title: str
    context_doc_id: Optional[str] = None
    context_doc_name: Optional[str] = None
    filter_context: Optional[FilterContext] = None
    is_pinned: bool
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    turn_count: int = 0
    last_message_preview: Optional[str] = None


class ConversationListResponse(BaseModel):
    """List of conversations."""
    conversations: list[ConversationResponse]
    total: int


class MessageCreate(BaseModel):
    """Create message request."""
    content: str = Field(..., min_length=1, max_length=4000)
    stream: bool = Field(default=True)
    context_doc_ids: Optional[list[str]] = Field(default=None, description="Document IDs to scope query to")
    context_department: Optional[str] = Field(default=None, description="Department to scope query to")
    selected_doc_type: Optional[str] = Field(default=None, description="File type: xlsx, xls, csv, pdf, docx")
    excel_sheet_filter: Optional[str] = Field(default=None, description="Sheet name for Excel queries")
    source_filter: str = Field(default="auto", description="Source routing: auto, documents, database, all")
    db_view_ids: Optional[list[str]] = Field(default=None, description="Database view IDs to query")


class TurnResponse(BaseModel):
    """Conversation turn response."""
    id: str
    role: str
    content: str
    intent: Optional[str] = None
    engine: Optional[str] = None
    sources: Optional[list] = None
    cost_usd: float = 0
    latency_ms: int = 0
    confidence: Optional[float] = None  # Phase 7: Confidence scoring
    confidence_warning: Optional[str] = None  # Enterprise: User-visible confidence warning
    feedback: Optional[str] = None
    created_at: datetime


class ConversationDetailResponse(BaseModel):
    """Conversation with messages."""
    id: str
    title: str
    context_doc_id: Optional[str] = None
    context_doc_name: Optional[str] = None
    filter_context: Optional[FilterContext] = None
    is_pinned: bool
    is_archived: bool
    created_at: datetime
    updated_at: datetime
    turns: list[TurnResponse]


class ConversationUpdate(BaseModel):
    """Update conversation request."""
    title: Optional[str] = Field(default=None, max_length=255)
    is_pinned: Optional[bool] = None
    is_archived: Optional[bool] = None
    filter_context: Optional[FilterContext] = Field(default=None, description="Update filter context")


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("", response_model=ConversationListResponse)
async def list_conversations(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    search: Optional[str] = Query(default=None, max_length=100),
    include_archived: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> ConversationListResponse:
    """List user's conversations."""
    query = db.query(Conversation).filter(Conversation.user_id == user.user_id)

    if not include_archived:
        query = query.filter(Conversation.is_archived == False)

    if search:
        query = query.filter(Conversation.title.ilike(f"%{search}%"))

    total = query.count()
    conversations = query.order_by(
        desc(Conversation.is_pinned),
        desc(Conversation.updated_at),
    ).offset(offset).limit(limit).all()

    result = []
    for conv in conversations:
        turn_count = db.query(ConversationTurn).filter(
            ConversationTurn.conversation_id == conv.id
        ).count()
        
        last_turn = db.query(ConversationTurn).filter(
            ConversationTurn.conversation_id == conv.id
        ).order_by(desc(ConversationTurn.created_at)).first()

        # Get context document name if set
        context_doc_name = None
        if conv.context_doc_id:
            context_doc = db.query(Document).filter(Document.doc_id == conv.context_doc_id).first()
            context_doc_name = context_doc.title if context_doc else None
        
        # Parse filter_context from JSON if present
        filter_context = None
        if conv.filter_context:
            try:
                filter_context = FilterContext(**conv.filter_context)
            except Exception:
                filter_context = None
        
        result.append(ConversationResponse(
            id=conv.id,
            title=conv.title,
            context_doc_id=conv.context_doc_id,
            context_doc_name=context_doc_name,
            filter_context=filter_context,
            is_pinned=conv.is_pinned,
            is_archived=conv.is_archived,
            created_at=conv.created_at,
            updated_at=conv.updated_at,
            turn_count=turn_count,
            last_message_preview=last_turn.content[:100] if last_turn else None,
        ))

    return ConversationListResponse(conversations=result, total=total)


@router.post("", response_model=ConversationResponse)
async def create_conversation(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    request: Optional[ConversationCreate] = None,
) -> ConversationResponse:
    """Create a new conversation."""
    # Prepare filter_context as dict for JSON storage
    filter_context_dict = None
    if request and request.filter_context:
        filter_context_dict = request.filter_context.model_dump()
    
    conversation = Conversation(
        user_id=user.user_id,
        title=request.title if request and request.title else "New Conversation",
        context_doc_id=request.context_doc_id if request else None,
        filter_context=filter_context_dict,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    
    # Get context document name if set
    context_doc_name = None
    if conversation.context_doc_id:
        context_doc = db.query(Document).filter(Document.doc_id == conversation.context_doc_id).first()
        context_doc_name = context_doc.title if context_doc else None
    
    # Parse back filter_context for response
    filter_context = None
    if conversation.filter_context:
        try:
            filter_context = FilterContext(**conversation.filter_context)
        except Exception:
            filter_context = None

    return ConversationResponse(
        id=conversation.id,
        title=conversation.title,
        context_doc_id=conversation.context_doc_id,
        context_doc_name=context_doc_name,
        filter_context=filter_context,
        is_pinned=conversation.is_pinned,
        is_archived=conversation.is_archived,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        turn_count=0,
    )


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConversationDetailResponse:
    """Get a conversation with all messages."""
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.user_id == user.user_id,
    ).first()

    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    turns = db.query(ConversationTurn).filter(
        ConversationTurn.conversation_id == conversation_id
    ).order_by(ConversationTurn.created_at).all()
    
    # Get context document name if set
    context_doc_name = None
    if conversation.context_doc_id:
        context_doc = db.query(Document).filter(Document.doc_id == conversation.context_doc_id).first()
        context_doc_name = context_doc.title if context_doc else None
    
    # Parse filter_context from JSON if present
    filter_context = None
    if conversation.filter_context:
        try:
            filter_context = FilterContext(**conversation.filter_context)
        except Exception:
            filter_context = None

    return ConversationDetailResponse(
        id=conversation.id,
        title=conversation.title,
        context_doc_id=conversation.context_doc_id,
        context_doc_name=context_doc_name,
        filter_context=filter_context,
        is_pinned=conversation.is_pinned,
        is_archived=conversation.is_archived,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        turns=[
            TurnResponse(
                id=turn.id,
                role=turn.role,
                content=turn.content,
                intent=turn.intent,
                engine=turn.engine,
                sources=json.loads(turn.sources) if turn.sources else None,
                cost_usd=float(turn.cost_usd or 0),
                latency_ms=turn.latency_ms or 0,
                confidence=float(turn.confidence) if turn.confidence else None,
                feedback=turn.feedback,
                created_at=turn.created_at,
            )
            for turn in turns
        ],
    )


@router.patch("/{conversation_id}", response_model=ConversationResponse)
async def update_conversation(
    conversation_id: str,
    request: ConversationUpdate,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConversationResponse:
    """Update conversation (title, pinned, archived)."""
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.user_id == user.user_id,
    ).first()

    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    if request.title is not None:
        conversation.title = request.title
    if request.is_pinned is not None:
        conversation.is_pinned = request.is_pinned
    if request.is_archived is not None:
        conversation.is_archived = request.is_archived
    if request.filter_context is not None:
        conversation.filter_context = request.filter_context.model_dump()

    conversation.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(conversation)

    turn_count = db.query(ConversationTurn).filter(
        ConversationTurn.conversation_id == conversation.id
    ).count()
    
    # Get context document name if set
    context_doc_name = None
    if conversation.context_doc_id:
        context_doc = db.query(Document).filter(Document.doc_id == conversation.context_doc_id).first()
        context_doc_name = context_doc.title if context_doc else None
    
    # Parse filter_context for response
    filter_context = None
    if conversation.filter_context:
        try:
            filter_context = FilterContext(**conversation.filter_context)
        except Exception:
            filter_context = None

    return ConversationResponse(
        id=conversation.id,
        title=conversation.title,
        context_doc_id=conversation.context_doc_id,
        context_doc_name=context_doc_name,
        filter_context=filter_context,
        is_pinned=conversation.is_pinned,
        is_archived=conversation.is_archived,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        turn_count=turn_count,
    )


@router.delete("/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Delete a conversation."""
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.user_id == user.user_id,
    ).first()

    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    db.delete(conversation)
    db.commit()

    return {"message": "Conversation deleted"}


@router.get("/{conversation_id}/export")
async def export_conversation(
    conversation_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    format: str = Query(default="json", enum=["json", "markdown", "txt"]),
) -> dict:
    """
    Export conversation history in various formats.
    
    Formats:
    - json: Full structured data with metadata
    - markdown: Human-readable markdown format
    - txt: Plain text format
    """
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.user_id == user.user_id,
    ).first()
    
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    
    turns = db.query(ConversationTurn).filter(
        ConversationTurn.conversation_id == conversation_id
    ).order_by(ConversationTurn.created_at).all()
    
    if format == "json":
        return {
            "conversation": {
                "id": conversation.id,
                "title": conversation.title,
                "created_at": conversation.created_at.isoformat(),
                "updated_at": conversation.updated_at.isoformat(),
            },
            "messages": [
                {
                    "role": t.role,
                    "content": t.content,
                    "engine": t.engine,
                    "intent": t.intent,
                    "sources": json.loads(t.sources) if t.sources else None,
                    "timestamp": t.created_at.isoformat(),
                }
                for t in turns
            ],
            "exported_at": datetime.utcnow().isoformat(),
        }
    
    elif format == "markdown":
        lines = [
            f"# {conversation.title}",
            f"*Exported: {datetime.utcnow().strftime('%Y-%m-%d %H:%M')} UTC*",
            "",
            "---",
            "",
        ]
        for t in turns:
            role_label = "**You:**" if t.role == "user" else "**EAIP:**"
            lines.append(role_label)
            lines.append(t.content)
            if t.sources:
                sources = json.loads(t.sources)
                if sources:
                    lines.append("\n*Sources:*")
                    for s in sources[:3]:
                        lines.append(f"- {s.get('doc_name', 'Unknown')}")
            lines.append("")
            lines.append("---")
            lines.append("")
        return {"content": "\n".join(lines), "filename": f"{conversation.title[:50]}.md"}
    
    else:  # txt
        lines = [
            f"Conversation: {conversation.title}",
            f"Date: {conversation.created_at.strftime('%Y-%m-%d')}",
            "=" * 50,
            "",
        ]
        for t in turns:
            role_label = "You:" if t.role == "user" else "EAIP:"
            lines.append(f"{role_label}")
            lines.append(t.content)
            lines.append("")
            lines.append("-" * 30)
            lines.append("")
        return {"content": "\n".join(lines), "filename": f"{conversation.title[:50]}.txt"}


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: str,
    request: MessageCreate,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """
    Send a message to a conversation.
    
    Returns Server-Sent Events stream with:
    - turn_start: Initial response metadata
    - token: Streamed response tokens
    - sources: Document sources (if applicable)
    - followups: Suggested follow-up questions
    - turn_end: Final response with metrics
    """
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.user_id == user.user_id,
    ).first()

    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    async def generate_stream():
        start_time = time.time()
        response_text = ""
        intent = "unknown"
        engine = "unknown"
        sources = []
        cost_usd = 0.0
        user_turn = None
        compressed_history = []
        
        # Helper to emit status events for progressive UI feedback
        def emit_status(status: str, detail: str = None):
            data = {"status": status}
            if detail:
                data["detail"] = detail
            return f"data: {json.dumps({'type': 'status', 'data': data})}\n\n"
        
        try:
            log.info("generate_stream_start", conversation_id=conversation_id, content=request.content[:50])
            
            # Emit initial status
            yield emit_status("Analyzing your query...")
            
            # Save user message
            user_turn = ConversationTurn(
                conversation_id=conversation_id,
                role="user",
                content=request.content,
            )
            db.add(user_turn)
            db.commit()
            log.info("user_turn_saved", turn_id=user_turn.id)

            # Get conversation history for context
            history_turns = db.query(ConversationTurn).filter(
                ConversationTurn.conversation_id == conversation_id
            ).order_by(ConversationTurn.created_at).all()
            
            # Build conversation history messages
            conversation_history = [
                {"role": turn.role, "content": turn.content}
                for turn in history_turns
                if turn.id != user_turn.id  # exclude the just-added turn
            ]
            
            # Create context for compression check
            ctx = ConversationContext(messages=conversation_history)
            
            # Compress context if too long (use 16000 token default)
            max_tokens = 16000
            compressed_history = conversation_history
            compressed = False
            if estimate_tokens(str(conversation_history)) > max_tokens * 0.7:
                yield emit_status("Compacting conversation history...")
                log.info("context_compression_triggered", 
                         conversation_id=conversation_id,
                         history_tokens=estimate_tokens(str(conversation_history)))
                # compress_context modifies ctx in-place and returns (was_compressed, cost_usd)
                compressed, compress_cost = await compress_context(ctx)
                compressed_history = ctx.messages
                cost_usd += compress_cost

            # Import engines
            from ...engines import process_query

            # ── Department persistence: restore stored department on session resume ──
            # When the frontend resumes a conversation (e.g. page reload, new tab),
            # it may not re-send context_department. Fall back to the department
            # stored in filter_context so BA-dept scoping is never lost mid-session.
            effective_department = request.context_department
            if not effective_department and conversation.filter_context:
                try:
                    _fc = (FilterContext(**conversation.filter_context)
                           if isinstance(conversation.filter_context, dict)
                           else conversation.filter_context)
                    effective_department = _fc.department or None
                    if effective_department:
                        log.info("session_dept_restored",
                                 department=effective_department,
                                 conversation_id=conversation_id)
                except Exception:
                    pass
            # ── End department persistence ───────────────────────────────────

            # ── Session document persistence ────────────────────────────────
            # When the user asks a generic follow-up (no bank/doc named), carry
            # forward the document used in the most recent successful answer.
            # This prevents the disambiguation card for questions like
            # "What is the net income formula?" after a KGB-focused thread.
            # Bypass conditions: user explicitly selected docs, or query names a
            # different bank, or it looks like a cross-doc comparison.
            effective_doc_ids = request.context_doc_ids
            if effective_doc_ids is None:
                _last_sourced = next(
                    (t for t in reversed(history_turns)
                     if t.role == "assistant" and t.sources),
                    None,
                )
                if _last_sourced:
                    try:
                        _last_sources = json.loads(_last_sourced.sources)
                        _last_doc_ids = list({
                            s["doc_id"] for s in _last_sources if s.get("doc_id")
                        })
                        if _last_doc_ids:
                            # Detect if current query references a different bank
                            _entity_map = {
                                "dlb": ["dlb", "dhanlaxmi"],
                                "iob": ["iob", "indian overseas"],
                                "kgb": ["kgb", "karnataka gramin", "karnataka grameena"],
                            }
                            _q_lower = request.content.lower()
                            _named_banks = [
                                code for code, kws in _entity_map.items()
                                if any(kw in _q_lower for kw in kws)
                            ]
                            # Skip persistence for cross-doc comparison queries
                            _compare_words = {"compare", "versus", "vs", "difference", "across all", "both"}
                            _is_comparison = any(w in _q_lower for w in _compare_words)
                            # Skip persistence for document-listing requests — must reach doc-list engine
                            import re as _re
                            _is_doc_list = bool(_re.search(
                                r'\b(?:list|show|display)\s+(?:all\s+)?(?:the\s+)?documents?\b',
                                _q_lower
                            )) or "all documents" in _q_lower or "document list" in _q_lower
                            if not _named_banks and not _is_comparison and not _is_doc_list:
                                effective_doc_ids = _last_doc_ids
                                log.info("session_doc_persistence",
                                         doc_ids=_last_doc_ids,
                                         query=request.content[:50])
                    except Exception:
                        pass  # Fall through to normal discovery
            # ── End session document persistence ────────────────────────────

            log.info("calling_process_query",
                    query=request.content[:50],
                    context_doc_id=conversation.context_doc_id,
                    context_doc_ids=effective_doc_ids,
                    context_department=effective_department,
                    selected_doc_type=request.selected_doc_type,
                    source_filter=request.source_filter,
                    db_view_ids=request.db_view_ids)

            # ═══════════════════════════════════════════════════════════════════════════
            # REAL-TIME PROGRESS UPDATES (like Copilot)
            # Create a queue for status updates, run process_query concurrently
            # ═══════════════════════════════════════════════════════════════════════════
            status_queue = asyncio.Queue(maxsize=50)
            
            # Create task for process_query
            process_task = asyncio.create_task(
                process_query(
                    query=request.content,
                    user=user,
                    conversation_id=conversation_id,
                    db=db,
                    conversation_history=compressed_history,
                    context_doc_id=conversation.context_doc_id,
                    context_doc_ids=effective_doc_ids,
                    context_department=effective_department,
                    excel_sheet_filter=request.excel_sheet_filter,
                    source_filter=request.source_filter,
                    db_view_ids=request.db_view_ids,
                    status_queue=status_queue,  # Pass queue for progress updates
                )
            )
            
            # Poll queue while waiting for process_query to complete
            while not process_task.done():
                try:
                    # Check for status update (wait up to 100ms)
                    status_update = await asyncio.wait_for(
                        status_queue.get(), 
                        timeout=0.1
                    )
                    yield emit_status(status_update["status"], status_update.get("detail"))
                except asyncio.TimeoutError:
                    pass  # No status update, continue waiting
                except Exception:
                    pass  # Queue empty or other error
            
            # Drain any remaining status updates
            while not status_queue.empty():
                try:
                    status_update = status_queue.get_nowait()
                    yield emit_status(status_update["status"], status_update.get("detail"))
                except Exception:
                    break
            
            # Get the result
            result = await process_task
            
            log.info("process_query_completed", result_keys=list(result.keys()))
            
            # ── Discovery Gate: candidates need user confirmation ──────────
            if result.get("doc_candidates") is not None and not result.get("answer"):
                candidates = result["doc_candidates"]

                # Emit structured candidates event for the frontend card
                yield f"data: {json.dumps({'type': 'doc_candidates', 'data': {'candidates': candidates, 'total_found': len(candidates)}})}\n\n"

                # Emit a human-readable token that gets saved to conversation history
                names_preview = ", ".join(c["title"] for c in candidates[:4])
                ellipsis = "…" if len(candidates) > 4 else ""
                hint_text = (
                    f"I found {len(candidates)} relevant document(s): "
                    f"{names_preview}{ellipsis}. "
                    f"Please select which documents to search and confirm."
                )
                yield f"data: {json.dumps({'type': 'token', 'data': {'text': hint_text}})}\n\n"
                response_text = hint_text
                intent  = result.get("intent", "doc_qa")
                engine  = result.get("engine", "document")
                sources = []

                # Jump straight to saving turn + turn_end — skip all RAG emission
                latency_ms = int((time.time() - start_time) * 1000)

                assistant_turn = ConversationTurn(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=response_text,
                    intent=intent,
                    engine=engine,
                    sources=None,
                    cost_usd=0,
                    latency_ms=latency_ms,
                    query_log_id=result.get("query_log_id"),  # Feedback fix: link to analytics
                )
                db.add(assistant_turn)
                db.commit()

                yield f"data: {json.dumps({'type': 'turn_end', 'data': {'turn_id': assistant_turn.id, 'cost_usd': 0, 'latency_ms': latency_ms}})}\n\n"
                return
            # ── End Discovery Gate handling ────────────────────────────────

            # Emit status before formatting response
            yield emit_status("Preparing response...")

            response_text = result.get("answer", "")
            
            # Convert Markdown to HTML for rich frontend display
            response_text = markdown_to_html(response_text)
            
            intent = result.get("intent", "unknown")
            engine = result.get("engine", "unknown")
            sources = result.get("sources", [])
            cost_usd = result.get("cost_usd", 0)
            confidence = result.get("confidence", 0.0)  # Phase 7: Confidence scoring
            confidence_warning = result.get("confidence_warning")  # Enterprise: User-visible warning
            
            # Enterprise: Emit confidence warning to frontend if present
            if confidence_warning:
                yield f"data: {json.dumps({'type': 'confidence_warning', 'data': {'message': confidence_warning, 'low_confidence': True}})}\n\n"
            
            # Enterprise: Emit fallback warning if LLM provider fallback was used
            fallback_warning = result.get("fallback_warning")
            if fallback_warning:
                yield f"data: {json.dumps({'type': 'fallback_warning', 'data': {'message': fallback_warning, 'actual_provider': result.get('actual_provider')}})}\n\n"
            
            # Enterprise: Emit cache notice if returning a stale cached response
            cache_notice = result.get("cache_notice")
            if cache_notice:
                yield f"data: {json.dumps({'type': 'cache_notice', 'data': {'message': cache_notice, 'cache_age_seconds': result.get('cache_age_seconds', 0)}})}\n\n"
            
            # Auto-set document context if not set and we got sources
            context_was_set = False
            if not conversation.context_doc_id and sources:
                # First, check if user mentioned a specific document name in their query
                query_lower = request.content.lower()
                best_source = None
                
                # Strategy 1: Find source where doc_name appears in the query (user explicitly mentioned it)
                for source in sources:
                    doc_name = source.get("doc_name", "")
                    if doc_name:
                        # Check if document name (or key parts) appears in the query
                        doc_name_lower = doc_name.lower()
                        # Check full name or significant words (3+ chars)
                        doc_words = [w for w in doc_name_lower.replace("_", " ").replace("-", " ").split() if len(w) > 2]
                        matches = sum(1 for w in doc_words if w in query_lower)
                        # If at least 2 words match or 50%+ of doc name words, this is likely the intended doc
                        if matches >= 2 or (doc_words and matches / len(doc_words) >= 0.5):
                            best_source = source
                            log.info("context_doc_matched_query", doc_name=doc_name, match_words=matches)
                            break
                
                # Strategy 2: Fall back to highest confidence if no explicit mention
                if not best_source:
                    best_source = max(sources, key=lambda s: s.get("confidence", 0))
                
                if best_source and best_source.get("confidence", 0) >= 0.4 and best_source.get("doc_id"):
                    conversation.context_doc_id = best_source["doc_id"]
                    context_was_set = True
                    log.info(
                        "auto_set_context_doc", 
                        doc_id=best_source["doc_id"],
                        doc_name=best_source.get("doc_name"),
                        confidence=best_source.get("confidence"),
                    )

            # Emit turn_start with confidence score and query understanding (Phase 7)
            understood_as = result.get("understood_as")
            turn_start_data = {
                'turn_id': user_turn.id, 
                'intent': intent, 
                'engine': engine, 
                'confidence': round(confidence, 2),
            }
            if understood_as:
                turn_start_data['understood_as'] = understood_as
            yield f"data: {json.dumps({'type': 'turn_start', 'data': turn_start_data})}\n\n"
            
            # Emit context_set event if document context was auto-detected
            if context_was_set:
                yield f"data: {json.dumps({'type': 'context_set', 'data': {'doc_id': conversation.context_doc_id, 'doc_name': best_source.get('doc_name')}})}\n\n"

            # Emit tokens (for simplicity, emit entire response)
            yield f"data: {json.dumps({'type': 'token', 'data': {'text': response_text}})}\n\n"

            # Emit sources if any
            log.info("sources_check", sources_count=len(sources) if sources else 0, sources_sample=sources[:1] if sources else None)
            if sources:
                yield f"data: {json.dumps({'type': 'sources', 'data': {'sources': sources}})}\n\n"

            # Emit Excel response if available (Excel Query Engine structured data)
            excel_response = result.get("excel_response")
            if excel_response:
                yield f"data: {json.dumps({'type': 'excel_response', 'data': excel_response})}\n\n"

            # Emit Database response if available (Database Query Engine structured data)
            database_response = result.get("database_response")
            if database_response:
                yield f"data: {json.dumps({'type': 'database_response', 'data': database_response}, default=_safe_json_default)}\n\n"

            # Emit follow-ups (only if we have contextual suggestions from the engine)
            followups = result.get("followups", [])
            if followups:
                yield f"data: {json.dumps({'type': 'followups', 'data': {'suggestions': followups}})}\n\n"
            
            # Update conversation memory with this turn
            try:
                from ...engines import update_conversation_memory, get_conversation_memory
                from ...core.query_understanding import QueryUnderstanding
                
                # Get the understanding from result if available
                understanding = result.get("understanding")
                if understanding:
                    # Get document names from sources
                    doc_names = list(set(s.get("doc_name", "") for s in sources if s.get("doc_name")))
                    
                    # Update memory
                    await update_conversation_memory(
                        session_id=conversation_id,
                        understanding=understanding,
                        response_summary=response_text[:100] if response_text else "",
                        selected_docs=doc_names,
                        followups_suggested=followups,
                        query_failed=result.get("i_dont_know", False),
                        failure_reason="no_relevant_docs" if result.get("i_dont_know") else None,
                    )
            except Exception as mem_err:
                log.debug("memory_update_skipped", error=str(mem_err))

            # Emit downloadable file if available (document transformation results)
            downloadable_file = result.get("downloadable_file")
            if downloadable_file:
                yield f"data: {json.dumps({'type': 'downloadable_file', 'data': downloadable_file})}\n\n"

        except Exception as e:
            log.error("generate_stream_error", error=str(e), exc_info=True)
            response_text = f"I apologize, but I encountered an error processing your request: {str(e)}"
            yield f"data: {json.dumps({'type': 'error', 'data': {'message': str(e)}})}\n\n"
            yield f"data: {json.dumps({'type': 'token', 'data': {'text': response_text}})}\n\n"

        # Calculate metrics
        latency_ms = int((time.time() - start_time) * 1000)

        # Save assistant message with confidence (Phase 7)
        assistant_turn = ConversationTurn(
            conversation_id=conversation_id,
            role="assistant",
            content=response_text,
            intent=intent,
            engine=engine,
            sources=json.dumps(sources) if sources else None,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            confidence=confidence,
            query_log_id=result.get("query_log_id") if 'result' in dir() else None,  # Feedback fix: link to analytics
        )
        db.add(assistant_turn)

        # Update conversation timestamp
        conversation.updated_at = datetime.utcnow()

        # ── Persist effective_department into filter_context so session resume works ──
        # If the frontend sent context_department this turn, write it into
        # conversation.filter_context.department so that future resumes (where
        # the frontend may not re-send context_department) can restore it.
        if effective_department:
            try:
                _existing_fc = {}
                if conversation.filter_context and isinstance(conversation.filter_context, dict):
                    _existing_fc = dict(conversation.filter_context)
                if _existing_fc.get("department") != effective_department:
                    _existing_fc["department"] = effective_department
                    conversation.filter_context = _existing_fc
                    log.info("filter_context_dept_persisted",
                             department=effective_department,
                             conversation_id=conversation_id)
            except Exception:
                pass
        # ── End filter_context department persistence ────────────────────────

        # Auto-title on first message
        turn_count = db.query(ConversationTurn).filter(
            ConversationTurn.conversation_id == conversation_id
        ).count()
        if turn_count <= 2 and conversation.title == "New Conversation":
            conversation.title = request.content[:50] + ("..." if len(request.content) > 50 else "")

        db.commit()

        # Emit turn_end with confidence (Phase 7)
        from_cache = result.get("from_cache", False) if 'result' in dir() else False
        
        # Get conversation state for UI indicators
        try:
            from ...engines import get_conversation_state
            conv_state = get_conversation_state(conversation_id)
        except Exception:
            conv_state = {}
        
        turn_end_data = {
            'turn_id': assistant_turn.id, 
            'latency_ms': latency_ms, 
            'cost_usd': cost_usd, 
            'confidence': round(confidence, 2), 
            'from_cache': from_cache,
            'conversation_state': conv_state,
        }
        yield f"data: {json.dumps({'type': 'turn_end', 'data': turn_end_data})}\n\n"

        # Audit log
        audit = AuditLog(
            user_id=user.user_id,
            department=user.department,
            action="chat_message",
            query=request.content,
            intent=intent,
            engine=engine,
            response_preview=response_text[:500] if response_text else None,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )
        db.add(audit)
        db.commit()

        # Trigger memory extraction in background (every N turns)
        if turn_count % MEMORY_EXTRACTION_INTERVAL == 0:
            if __import__("os").getenv("EAIP_USER_MEMORY", "false").lower() == "true":  # user memory is OFF unless enabled in .env
                asyncio.create_task(_extract_memories_background(
                    conversation_id=conversation_id,
                    user_id=user.user_id,
                ))

    return StreamingResponse(
        generate_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{conversation_id}/turns/{turn_id}/feedback")
async def submit_feedback(
    conversation_id: str,
    turn_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    feedback: str = Query(..., pattern="^(up|down)$"),
) -> dict:
    """Submit feedback for a response."""
    turn = db.query(ConversationTurn).filter(
        ConversationTurn.id == turn_id,
        ConversationTurn.conversation_id == conversation_id,
    ).first()

    if not turn:
        raise HTTPException(status_code=404, detail="Turn not found")

    # Verify conversation ownership
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.user_id == user.user_id,
    ).first()

    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    turn.feedback = feedback
    db.commit()

    # Write to query_feedback table for analytics (Feedback fix: harm detection)
    rating = 1 if feedback == "up" else -1
    if turn.query_log_id:
        try:
            log_feedback(
                db,
                query_log_id=turn.query_log_id,
                rating=rating,
                user_id=user.user_id,
            )
        except Exception:
            pass  # analytics failure must never break the feedback response

    return {"message": "Feedback submitted"}


@router.delete("/{conversation_id}/turns/{turn_id}")
async def delete_turn(
    conversation_id: str,
    turn_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """
    Delete a message (turn) from a conversation.
    
    If deleting an assistant response, also deletes the preceding user message
    to maintain conversation coherence.
    """
    # Verify conversation ownership
    conversation = db.query(Conversation).filter(
        Conversation.id == conversation_id,
        Conversation.user_id == user.user_id,
    ).first()

    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    turn = db.query(ConversationTurn).filter(
        ConversationTurn.id == turn_id,
        ConversationTurn.conversation_id == conversation_id,
    ).first()

    if not turn:
        raise HTTPException(status_code=404, detail="Turn not found")

    deleted_count = 1
    
    # If deleting an assistant response, also delete the preceding user message
    if turn.role == "assistant":
        # Find the preceding user turn
        preceding_turn = db.query(ConversationTurn).filter(
            ConversationTurn.conversation_id == conversation_id,
            ConversationTurn.created_at < turn.created_at,
            ConversationTurn.role == "user",
        ).order_by(desc(ConversationTurn.created_at)).first()
        
        if preceding_turn:
            db.delete(preceding_turn)
            deleted_count += 1
    
    db.delete(turn)
    db.commit()
    
    return {"message": f"Deleted {deleted_count} message(s)"}
