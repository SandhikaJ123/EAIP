"""
Stateless Query Endpoint

POST /api/v1/query - Process a one-off query without conversation context
"""

import asyncio
import time
from datetime import datetime, timedelta
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...db.models import AuditLog
from .auth import get_current_user, get_optional_user, UserContext

router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class QueryRequest(BaseModel):
    """Request schema for stateless query."""
    query: str = Field(..., min_length=1, max_length=4000, description="The query to process")
    stream: bool = Field(default=False, description="Whether to stream response")
    output_format: Literal["auto", "chat", "excel", "pdf", "word", "chart"] = Field(
        default="auto",
        description="Output format (auto = detect from query)",
    )
    context_doc_id: Optional[str] = Field(
        default=None,
        description="Optional document ID to scope query to a specific document",
    )
    context_doc_ids: Optional[list[str]] = Field(
        default=None,
        description="Multiple document IDs to scope query to (preferred over context_doc_id)",
    )
    context_department: Optional[str] = Field(
        default=None,
        description="Department scope for query",
    )
    # Excel Engine fields
    selected_doc_type: Optional[str] = Field(
        default=None,
        description="File type of selected document(s): 'xlsx', 'xls', 'csv', 'pdf', 'docx'. When xlsx/xls/csv, routes to ExcelQueryEngine.",
    )
    excel_sheet_filter: Optional[str] = Field(
        default=None,
        description="Optional sheet name to restrict query to (e.g. 'All Defects').",
    )
    # Database Engine fields
    source_filter: Literal["auto", "documents", "database", "all"] = Field(
        default="auto",
        description="Source routing: auto, documents, database, all",
    )
    db_view_ids: Optional[list[str]] = Field(
        default=None,
        description="Database view IDs to query (routes to DatabaseQueryEngine)",
    )


class SourceDetail(BaseModel):
    """Rich source reference with metadata."""
    doc_id: str
    doc_name: str
    section: Optional[str] = None
    confidence: float
    summary: Optional[str] = None
    access_level: Optional[str] = None


class ExcelQueryResponsePayload(BaseModel):
    """Structured response payload for Excel Query Engine results."""
    output_type: str = Field(
        description="Type of output: AGGREGATE | FILTER | TREND | COMPARISON | LOOKUP | GENERAL"
    )
    kpis: list[dict] = Field(
        default_factory=list,
        description="Key metrics extracted (e.g., [{'label': 'Total Defects', 'value': 245}])"
    )
    chart_config: Optional[dict] = Field(
        default=None,
        description="Chart.js config for visualization (if applicable)"
    )
    table_rows: list[dict] = Field(
        default_factory=list,
        description="Filtered/aggregated data rows for table display"
    )
    table_columns: list[str] = Field(
        default_factory=list,
        description="Column names for table display"
    )
    insights: list[str] = Field(
        default_factory=list,
        description="Natural language insights derived from data"
    )
    source_view: str = Field(
        default="",
        description="Sheet name or view that data came from"
    )
    row_count: int = Field(
        default=0,
        description="Number of matching rows (for FILTER queries)"
    )
    filters_applied: dict = Field(
        default_factory=dict,
        description="Filters applied to data (e.g., {'Status': 'Open', 'Priority': 'High'})"
    )
    sql_equivalent: Optional[str] = Field(
        default=None,
        description="SQL-like representation for debugging/transparency"
    )
    confidence_warning: Optional[str] = Field(
        default=None,
        description="User-visible warning when grounding confidence is low"
    )
    grounding_confidence: float = Field(
        default=1.0,
        description="Confidence score for response grounding (0.0-1.0)"
    )


class QueryResponse(BaseModel):
    """Response schema for stateless query."""
    answer: str
    intent: str
    # ENHANCEMENT: Broad intent category for backward compatibility
    # Maps granular intents (doc_qa, keyword_search) to categories (DOCUMENT)
    intent_category: Optional[str] = Field(
        default=None,
        description="Broad intent category (DOCUMENT, ANALYTICS, GENERATE, GENERAL, etc.) for compatibility"
    )
    engine: str
    confidence: float
    # ENHANCEMENT: Confidence level label for easier integration
    confidence_level: Optional[str] = Field(
        default=None,
        description="Confidence level label: 'high' (0.70+), 'medium' (0.35-0.70), 'low' (0.20-0.35), 'refuse' (<0.20)"
    )
    sources: list[SourceDetail] = []
    file_url: Optional[str] = None
    chart_data: Optional[dict] = None
    cost_usd: float
    followup_suggestions: list[str] = []
    needs_clarification: bool = False
    clarification_options: list[str] = []
    retrieval_confidence: float = 1.0
    low_confidence: bool = False
    confidence_warning: Optional[str] = Field(
        default=None,
        description="User-visible warning when answer has low confidence"
    )
    faithfulness_score: float = 1.0
    hallucination_risk: bool = False
    latency_ms: int = 0
    from_cache: bool = False  # Phase 16: Semantic cache hit indicator
    excel_response: Optional[ExcelQueryResponsePayload] = Field(
        default=None,
        description="Structured payload when Excel Query Engine processes the request"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("", response_model=QueryResponse)
async def stateless_query(
    request: QueryRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> QueryResponse:
    """
    Process a one-off query without conversation context.
    
    This endpoint:
    1. Classifies intent
    2. Routes to appropriate engine
    3. Returns response with metadata
    
    Use for:
    - Simple integrations
    - Webhook callbacks
    - Testing and debugging
    """
    start_time = time.time()

    # Import engines
    from ...engines import process_query, get_intent_category

    # Helper function to compute confidence level label
    def _get_confidence_level(confidence: float) -> str:
        """Convert numeric confidence to level label."""
        if confidence >= 0.70:
            return "high"
        elif confidence >= 0.35:
            return "medium"
        elif confidence >= 0.20:
            return "low"
        else:
            return "refuse"

    try:
        result = await process_query(
            query=request.query,
            user=user,
            output_format=request.output_format,
            context_doc_id=request.context_doc_id,
            context_doc_ids=request.context_doc_ids,
            context_department=request.context_department,
            excel_sheet_filter=request.excel_sheet_filter,
            source_filter=request.source_filter,
            db_view_ids=request.db_view_ids,
            db=db,
        )

        latency_ms = int((time.time() - start_time) * 1000)
        
        # ENHANCEMENT: Compute intent category and confidence level
        intent = result.get("intent", "unknown")
        confidence = result.get("confidence", 0.0)
        intent_category = get_intent_category(intent)
        confidence_level = _get_confidence_level(confidence)

        # Create response
        response = QueryResponse(
            answer=result.get("answer", ""),
            intent=intent,
            intent_category=intent_category,  # ENHANCEMENT: Broad category
            engine=result.get("engine", "unknown"),
            confidence=confidence,
            confidence_level=confidence_level,  # ENHANCEMENT: Level label
            sources=[
                SourceDetail(
                    doc_id=s.get("doc_id", ""),
                    doc_name=s.get("doc_name", ""),
                    section=s.get("section"),
                    confidence=s.get("confidence", 0.0),
                    summary=s.get("summary"),
                    access_level=s.get("access_level"),
                )
                for s in result.get("sources", [])
            ],
            file_url=result.get("file_url"),
            chart_data=result.get("chart_data"),
            cost_usd=result.get("cost_usd", 0.0),
            followup_suggestions=result.get("followups", []),
            needs_clarification=result.get("needs_clarification", False),
            clarification_options=result.get("clarification_options", []),
            retrieval_confidence=result.get("retrieval_confidence", 1.0),
            low_confidence=result.get("low_confidence", False),
            confidence_warning=result.get("confidence_warning"),  # Enterprise: User-visible warning
            faithfulness_score=result.get("faithfulness_score", 1.0),
            hallucination_risk=result.get("hallucination_risk", False),
            latency_ms=latency_ms,
            from_cache=result.get("from_cache", False),
            excel_response=ExcelQueryResponsePayload(**result["excel_response"]) if result.get("excel_response") else None,
        )

        # Audit log
        audit = AuditLog(
            user_id=user.user_id,
            department=user.department,
            action="stateless_query",
            query=request.query,
            intent=response.intent,
            engine=response.engine,
            response_preview=response.answer[:500] if response.answer else None,
            cost_usd=response.cost_usd,
            latency_ms=latency_ms,
        )
        db.add(audit)
        db.commit()

        return response

    except asyncio.TimeoutError:
        # ENHANCEMENT: Specific timeout handling with helpful message
        latency_ms = int((time.time() - start_time) * 1000)
        
        audit = AuditLog(
            user_id=user.user_id,
            department=user.department,
            action="stateless_query",
            query=request.query,
            error="timeout",
            latency_ms=latency_ms,
        )
        db.add(audit)
        db.commit()
        
        return QueryResponse(
            answer=(
                "⏱️ **Request Timeout**\n\n"
                "The query took too long to process. This can happen when:\n"
                "- Processing complex document searches\n"
                "- AI service is experiencing high load\n\n"
                "**Try these alternatives:**\n"
                "- Simplify your question\n"
                "- Select specific documents first\n"
                "- Try again in a few moments"
            ),
            intent="timeout",
            engine="error",
            confidence=0.0,
            cost_usd=0.0,
            latency_ms=latency_ms,
            confidence_warning="Request timed out - please try again",
        )

    except Exception as e:
        latency_ms = int((time.time() - start_time) * 1000)
        
        # ENHANCEMENT: Categorize errors for better user feedback
        error_str = str(e).lower()
        
        if "timeout" in error_str or "timed out" in error_str:
            error_category = "timeout"
            user_message = (
                "⏱️ **Processing Timeout**\n\n"
                "Your request took too long. Try a simpler question or select specific documents."
            )
        elif "billing" in error_str or "credit" in error_str or "quota" in error_str:
            error_category = "service_unavailable"
            user_message = (
                "🔧 **Service Temporarily Unavailable**\n\n"
                "The AI service is temporarily unavailable. Please try again in a few moments."
            )
        elif "connection" in error_str or "network" in error_str:
            error_category = "connection"
            user_message = (
                "🌐 **Connection Issue**\n\n"
                "Unable to connect to AI services. Please check your connection and try again."
            )
        elif "validation" in error_str:
            error_category = "validation"
            user_message = f"❌ **Invalid Request**\n\n{str(e)}"
        else:
            error_category = "unknown"
            user_message = (
                "⚠️ **Processing Error**\n\n"
                f"An unexpected error occurred: {str(e)[:200]}\n\n"
                "Please try rephrasing your question or contact support if the issue persists."
            )

        # Audit error
        audit = AuditLog(
            user_id=user.user_id,
            department=user.department,
            action="stateless_query",
            query=request.query,
            error=f"{error_category}: {str(e)[:500]}",
            latency_ms=latency_ms,
        )
        db.add(audit)
        db.commit()

        return QueryResponse(
            answer=user_message,
            intent=error_category,
            engine="error",
            confidence=0.0,
            cost_usd=0.0,
            latency_ms=latency_ms,
            confidence_warning=f"Error occurred: {error_category}",
        )


# ═══════════════════════════════════════════════════════════════════════════════
# STREAMING QUERY ENDPOINT — Phase 15
# ═══════════════════════════════════════════════════════════════════════════════

from fastapi.responses import StreamingResponse


class StreamingQueryRequest(BaseModel):
    """Request schema for streaming query."""
    query: str = Field(..., min_length=1, max_length=4000, description="The query to process")
    context_doc_id: str | None = Field(default=None, description="Document ID scope")
    context_doc_ids: list[str] | None = Field(default=None, description="Multiple document IDs scope")
    context_department: str | None = Field(default=None, description="Department scope")


@router.post("/stream")
async def streaming_query(
    request: StreamingQueryRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> StreamingResponse:
    """
    Stream a query response with real-time token streaming.
    
    Phase 15: Enables progressive rendering in the frontend.
    
    Event types:
    - retrieval_start: Starting document search
    - retrieval_done: Search complete, includes source count
    - generation_start: Starting LLM generation
    - token: Individual response token (stream these to UI)
    - sources: Source documents used
    - generation_done: Complete with metadata
    - error: Error occurred
    
    Example SSE events:
    ```
    data: {"type": "retrieval_start", "data": {"query": "..."}}
    data: {"type": "retrieval_done", "data": {"sources_count": 3}}
    data: {"type": "generation_start", "data": {"model": "streaming"}}
    data: {"type": "token", "data": {"text": "The", "index": 1}}
    data: {"type": "token", "data": {"text": " answer", "index": 2}}
    ...
    data: {"type": "sources", "data": {"sources": [...]}}
    data: {"type": "generation_done", "data": {"total_tokens": 150}}
    ```
    """
    from ...core.streaming_query import stream_query
    
    async def event_generator():
        try:
            async for event in stream_query(
                query=request.query,
                user=user,
                db=db,
                context_doc_id=request.context_doc_id,
                context_doc_ids=request.context_doc_ids,
                context_department=request.context_department,
            ):
                yield event
        except Exception as e:
            import json
            yield f"data: {json.dumps({'type': 'error', 'data': {'message': str(e)}})}\n\n"
    
    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # Disable nginx buffering
        },
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SUGGESTIONS ENDPOINT
# ═══════════════════════════════════════════════════════════════════════════════


class SuggestionsResponse(BaseModel):
    """Response with contextual suggestions based on user's documents."""
    document_suggestions: list[dict] = Field(default_factory=list, description="Document-based suggestions")
    quick_actions: list[dict] = Field(default_factory=list, description="Quick action prompts")


@router.get("/suggestions", response_model=SuggestionsResponse)
async def get_suggestions(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> SuggestionsResponse:
    """
    Get contextual suggestions based on user's accessible documents.
    
    Returns:
    - Document-based suggestions (summarize, find info in specific docs)
    - Quick actions relevant to the user's role and department
    """
    from ...db.models import Document
    from sqlalchemy import desc

    # Get user's accessible documents (most recent, indexed)
    # Handle both string ('L1') and integer (1) permitted_levels
    str_levels = [
        lvl if isinstance(lvl, str) and lvl.startswith('L') else f"L{lvl}"
        for lvl in user.permitted_levels
    ]
    documents = db.query(Document).filter(
        Document.department.in_(user.permitted_departments),
        Document.access_level.in_(str_levels),
        Document.status == "indexed",
    ).order_by(desc(Document.created_at)).limit(10).all()

    document_suggestions = []
    
    if documents:
        # Generate suggestions based on actual documents
        for i, doc in enumerate(documents[:4]):
            short_title = doc.title[:40] + "..." if len(doc.title) > 40 else doc.title
            
            if i == 0:
                document_suggestions.append({
                    "icon": "FileText",
                    "label": f"Summarize: {short_title}",
                    "prompt": f"Summarize the key points of {doc.title}",
                    "engine": "document",
                    "doc_id": doc.doc_id,
                })
            elif i == 1:
                document_suggestions.append({
                    "icon": "Search",
                    "label": f"Search in: {short_title}",
                    "prompt": f"What are the main topics covered in {doc.title}?",
                    "engine": "document",
                    "doc_id": doc.doc_id,
                })
            elif i == 2:
                document_suggestions.append({
                    "icon": "FileText",
                    "label": f"Details: {short_title}",
                    "prompt": f"Give me an overview of {doc.title}",
                    "engine": "document",
                    "doc_id": doc.doc_id,
                })
            else:
                document_suggestions.append({
                    "icon": "FileText",
                    "label": f"About: {short_title}",
                    "prompt": f"What is {doc.title} about?",
                    "engine": "document",
                    "doc_id": doc.doc_id,
                })
    else:
        # No documents - show upload prompt
        document_suggestions.append({
            "icon": "Upload",
            "label": "Upload Documents",
            "prompt": "How do I upload a document?",
            "engine": "general",
        })

    # ═══════════════════════════════════════════════════════════════════════════
    # Behavior-Based Quick Actions — Personalized based on user's query history
    # ═══════════════════════════════════════════════════════════════════════════
    from ...db.models import QueryLog, QueryFeedback
    from sqlalchemy import func
    from collections import Counter
    import re
    
    quick_actions = []
    
    # Get user's recent successful queries (last 30 days, high confidence)
    cutoff = datetime.utcnow() - timedelta(days=30)
    
    recent_queries = db.query(QueryLog).filter(
        QueryLog.user_id == user.user_id,
        QueryLog.created_at >= cutoff,
        QueryLog.response_type == "normal",
        QueryLog.retrieval_confidence >= 0.5,  # Only successful queries
    ).order_by(desc(QueryLog.created_at)).limit(50).all()
    
    if recent_queries:
        # Analyze user's query patterns
        intents = Counter([q.intent for q in recent_queries if q.intent])
        departments = Counter([q.department for q in recent_queries if q.department])
        
        # Extract common keywords from query texts
        all_text = " ".join([q.query_text.lower() for q in recent_queries])
        
        # Common business keywords to detect patterns
        keyword_patterns = {
            "summary": ["summary", "summarize", "summarise", "overview", "brief"],
            "finance": ["finance", "financial", "revenue", "invoice", "payment", "budget", "cost"],
            "policy": ["policy", "policies", "procedure", "guideline", "rule"],
            "report": ["report", "reporting", "analysis", "statistics", "data"],
            "compare": ["compare", "comparison", "difference", "versus", "vs"],
            "employee": ["employee", "staff", "hr", "leave", "attendance", "payroll"],
            "contract": ["contract", "agreement", "nda", "terms", "legal"],
        }
        
        detected_interests = []
        for category, keywords in keyword_patterns.items():
            if any(kw in all_text for kw in keywords):
                detected_interests.append(category)
        
        # Generate personalized quick actions based on detected interests
        interest_actions = {
            "summary": {
                "icon": "FileText",
                "label": "Summarize Document",
                "prompt": "Give me a summary of the document",
                "engine": "document",
            },
            "finance": {
                "icon": "DollarSign",
                "label": "Financial Info",
                "prompt": "Show me the financial details",
                "engine": "document",
            },
            "policy": {
                "icon": "Book",
                "label": "Find Policy",
                "prompt": "What does the policy say about",
                "engine": "document",
            },
            "report": {
                "icon": "BarChart3",
                "label": "Generate Report",
                "prompt": "Create a report on",
                "engine": "analytics",
            },
            "compare": {
                "icon": "GitCompare",
                "label": "Compare Documents",
                "prompt": "Compare these documents",
                "engine": "document",
            },
            "employee": {
                "icon": "Users",
                "label": "HR Information",
                "prompt": "What are the employee policies for",
                "engine": "document",
            },
            "contract": {
                "icon": "FileSignature",
                "label": "Contract Details",
                "prompt": "What does the contract say about",
                "engine": "document",
            },
        }
        
        # Add actions based on user's interests (most frequent first)
        for interest in detected_interests[:3]:
            if interest in interest_actions:
                quick_actions.append(interest_actions[interest])
        
        # Add most used intent as action
        if intents:
            top_intent = intents.most_common(1)[0][0]
            intent_labels = {
                "doc_qa": ("Search Documents", "Search", "Find information about"),
                "doc_summarise": ("Summarize", "FileText", "Summarize"),
                "doc_compare": ("Compare", "GitCompare", "Compare documents about"),
                "doc_extract": ("Extract Data", "Table", "Extract data from"),
                "calculation": ("Calculate", "Calculator", "Calculate"),
            }
            if top_intent in intent_labels and len(quick_actions) < 4:
                label, icon, prompt = intent_labels[top_intent]
                quick_actions.append({
                    "icon": icon,
                    "label": label,
                    "prompt": prompt,
                    "engine": "document",
                })
    
    # Fallback: If no behavior data, use role-based defaults
    if not quick_actions:
        if user.is_super_admin or user.is_dept_admin:
            quick_actions.append({
                "icon": "Shield",
                "label": "Admin Overview",
                "prompt": "Show system usage statistics",
                "engine": "analytics",
            })
        
        # Department-based fallbacks
        if user.department == "HR" or "HR" in user.permitted_departments:
            quick_actions.append({
                "icon": "Users",
                "label": "HR Policies",
                "prompt": "What are the current HR policies?",
                "engine": "document",
            })
        
        if user.department == "FIN" or "FIN" in user.permitted_departments:
            quick_actions.append({
                "icon": "DollarSign",
                "label": "Financial Info",
                "prompt": "Show me financial information",
                "engine": "document",
            })
    
    # Always add a "Help" action if space allows
    if len(quick_actions) < 4:
        quick_actions.append({
            "icon": "HelpCircle",
            "label": "What can you do?",
            "prompt": "What kind of questions can you answer?",
            "engine": "general",
        })

    return SuggestionsResponse(
        document_suggestions=document_suggestions,
        quick_actions=quick_actions[:4],  # Limit to 4 quick actions
    )


# ═══════════════════════════════════════════════════════════════════════════════
# AUTOCOMPLETE ENDPOINT — Phase 19
# ═══════════════════════════════════════════════════════════════════════════════


class AutocompleteResponse(BaseModel):
    """Autocomplete suggestions for query input."""
    suggestions: list[dict] = Field(default_factory=list, description="Query suggestions")
    from_cache: bool = Field(default=False, description="Whether suggestions came from cache")


@router.get("/autocomplete")
async def get_autocomplete(
    q: str = Query(..., min_length=1, description="Partial query text"),
    limit: int = Query(default=5, ge=1, le=10, description="Max suggestions"),
    user: UserContext = Depends(get_current_user),
) -> AutocompleteResponse:
    """
    Get autocomplete suggestions as user types.
    
    Phase 19: Real-time query suggestions based on:
    - KB indexed content
    - Popular historical queries
    - Common query patterns
    """
    from ...core.query_suggestions import get_autocomplete as get_suggestions
    
    suggestions = await get_suggestions(q, limit=limit)
    
    return AutocompleteResponse(
        suggestions=[s.to_dict() for s in suggestions],
        from_cache=False,
    )


class RelatedQueriesResponse(BaseModel):
    """Related query suggestions after a response."""
    related: list[dict] = Field(default_factory=list, description="Related queries")
    starters: list[dict] = Field(default_factory=list, description="Starter prompts")


@router.get("/related-queries")
async def get_related_queries_endpoint(
    query: str = Query(..., description="Current query"),
    user: UserContext = Depends(get_current_user),
    limit: int = Query(default=3, ge=1, le=5),
) -> RelatedQueriesResponse:
    """
    Get related query suggestions based on current query.
    
    Phase 19: Context-aware follow-up suggestions.
    """
    from ...core.query_suggestions import get_related_queries, get_starter_suggestions
    
    related = await get_related_queries(query, limit=limit)
    starters = await get_starter_suggestions(department=user.department, limit=3)
    
    return RelatedQueriesResponse(
        related=[s.to_dict() for s in related],
        starters=[s.to_dict() for s in starters],
    )


@router.get("/popular-queries")
async def get_popular_queries_endpoint(
    days: int = Query(default=7, ge=1, le=30, description="Lookback period"),
    limit: int = Query(default=10, ge=1, le=20),
    user: UserContext = Depends(get_current_user),
) -> dict:
    """
    Get popular/trending queries from recent history.
    
    Phase 19: Shows what others are asking.
    """
    from ...core.query_suggestions import get_popular_queries
    
    popular = await get_popular_queries(days=days, limit=limit, department=user.department)
    
    return {
        "period_days": days,
        "queries": [s.to_dict() for s in popular],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# FEEDBACK ENDPOINT — Phase 13
# ═══════════════════════════════════════════════════════════════════════════════


class FeedbackRequest(BaseModel):
    """User feedback on a query response."""
    query_log_id: str = Field(..., description="ID of the query log entry")
    rating: int = Field(..., ge=-1, le=1, description="-1=negative, 0=neutral, 1=positive")
    feedback_text: str | None = Field(default=None, description="Optional detailed feedback")
    feedback_type: str | None = Field(
        default=None,
        description="Feedback type: wrong_answer, missing_info, outdated, helpful, other"
    )


class FeedbackResponse(BaseModel):
    """Feedback submission response."""
    id: str
    query_log_id: str
    rating: int
    message: str


@router.post("/feedback", response_model=FeedbackResponse)
async def submit_query_feedback(
    request: FeedbackRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> FeedbackResponse:
    """
    Submit feedback for a query response (thumbs up/down).
    
    Phase 13: Enables active learning loop to improve KB and responses.
    
    Args:
        request: Feedback details including rating (-1, 0, 1)
        
    Returns:
        Confirmation of feedback submission
    """
    from ...core.query_analytics import submit_feedback
    
    feedback = submit_feedback(
        db,
        query_log_id=request.query_log_id,
        rating=request.rating,
        user_id=user.user_id,
        feedback_text=request.feedback_text,
        feedback_type=request.feedback_type,
    )
    
    rating_messages = {
        1: "Thank you for your positive feedback!",
        0: "Thank you for your feedback.",
        -1: "Thank you for your feedback. We'll use this to improve.",
    }
    
    return FeedbackResponse(
        id=feedback.id,
        query_log_id=feedback.query_log_id,
        rating=feedback.rating,
        message=rating_messages.get(feedback.rating, "Feedback received."),
    )
