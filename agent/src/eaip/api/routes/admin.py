"""
Admin Endpoints

GET  /api/v1/admin/users        - List users
POST /api/v1/admin/users        - Create user
GET  /api/v1/admin/users/{id}   - Get user details
PATCH /api/v1/admin/users/{id}  - Update user
DELETE /api/v1/admin/users/{id} - Delete user

GET  /api/v1/admin/analytics    - Usage analytics
GET  /api/v1/admin/audit-log    - Audit trail
"""

from datetime import datetime, timedelta
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import desc, func
from sqlalchemy.orm import Session

from ...config import settings
from ...db.database import get_db
from ...db.models import User, Document, Conversation, ConversationTurn, AuditLog
from .auth import get_current_user, UserContext, hash_password

router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class UserCreate(BaseModel):
    """Create user request."""
    email: EmailStr
    password: str = Field(..., min_length=8)
    name: str = Field(..., min_length=1, max_length=255)
    department: str = Field(..., max_length=50)
    role_title: str = Field(..., max_length=100)
    role_level: int = Field(..., ge=1, le=5)
    access_level: str = Field(..., pattern="^L[1-4]$")
    is_dept_admin: bool = False
    is_super_admin: bool = False


class UserUpdate(BaseModel):
    """Update user request."""
    name: Optional[str] = Field(default=None, max_length=255)
    department: Optional[str] = Field(default=None, max_length=50)
    role_title: Optional[str] = Field(default=None, max_length=100)
    role_level: Optional[int] = Field(default=None, ge=1, le=5)
    access_level: Optional[str] = Field(default=None, pattern="^L[1-4]$")
    is_active: Optional[bool] = None
    is_dept_admin: Optional[bool] = None
    is_super_admin: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=8)


class AdminUserResponse(BaseModel):
    """Admin user response."""
    id: str
    email: str
    name: str
    department: str
    role_title: str
    role_level: int
    access_level: str
    is_active: bool
    is_dept_admin: bool
    is_super_admin: bool
    created_at: datetime
    updated_at: datetime
    conversation_count: int = 0
    last_active: Optional[datetime] = None


class UserListResponse(BaseModel):
    """List of users."""
    users: list[AdminUserResponse]
    total: int


class AnalyticsResponse(BaseModel):
    """Analytics data."""
    period: str
    total_queries: int
    total_users: int
    total_documents: int
    queries_by_department: dict
    queries_by_engine: dict
    avg_latency_ms: float
    total_cost_usd: float
    cache_hit_rate: float
    top_intents: list[dict]


class AuditLogEntry(BaseModel):
    """Audit log entry."""
    id: str
    user_id: str
    department: str
    channel: str
    action: str
    query: Optional[str]
    intent: Optional[str]
    engine: Optional[str]
    response_preview: Optional[str]
    cost_usd: float
    latency_ms: int
    cache_hit: Optional[str]
    error: Optional[str]
    created_at: datetime


class AuditLogResponse(BaseModel):
    """Audit log list."""
    entries: list[AuditLogEntry]
    total: int


# ═══════════════════════════════════════════════════════════════════════════════
# DEPENDENCIES
# ═══════════════════════════════════════════════════════════════════════════════


async def require_admin(
    user: Annotated[UserContext, Depends(get_current_user)],
) -> UserContext:
    """Require admin privileges."""
    if not user.is_super_admin and not user.is_dept_admin:
        raise HTTPException(status_code=403, detail="Admin privileges required")
    return user


async def require_super_admin(
    user: Annotated[UserContext, Depends(get_current_user)],
) -> UserContext:
    """Require super admin privileges."""
    if not user.is_super_admin:
        raise HTTPException(status_code=403, detail="Super admin privileges required")
    return user


# ═══════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/users", response_model=UserListResponse)
async def list_users(
    user: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    search: Optional[str] = Query(default=None, max_length=100),
    department: Optional[str] = Query(default=None),
    is_active: Optional[bool] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> UserListResponse:
    """List users (admin only)."""
    query = db.query(User)

    # Dept admins can only see their department
    if not user.is_super_admin:
        query = query.filter(User.department == user.department)

    if search:
        query = query.filter(
            (User.name.ilike(f"%{search}%")) |
            (User.email.ilike(f"%{search}%"))
        )

    if department:
        query = query.filter(User.department == department)

    if is_active is not None:
        query = query.filter(User.is_active == is_active)

    total = query.count()
    users = query.order_by(User.name).offset(offset).limit(limit).all()

    result = []
    for u in users:
        conv_count = db.query(Conversation).filter(
            Conversation.user_id == u.id
        ).count()

        last_audit = db.query(AuditLog).filter(
            AuditLog.user_id == u.id
        ).order_by(desc(AuditLog.created_at)).first()

        result.append(AdminUserResponse(
            id=u.id,
            email=u.email,
            name=u.name,
            department=u.department,
            role_title=u.role_title,
            role_level=u.role_level,
            access_level=u.access_level,
            is_active=u.is_active,
            is_dept_admin=u.is_dept_admin,
            is_super_admin=u.is_super_admin,
            created_at=u.created_at,
            updated_at=u.updated_at,
            conversation_count=conv_count,
            last_active=last_audit.created_at if last_audit else None,
        ))

    return UserListResponse(users=result, total=total)


@router.post("/users", response_model=AdminUserResponse)
async def create_user(
    request: UserCreate,
    admin: Annotated[UserContext, Depends(require_super_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> AdminUserResponse:
    """Create a new user (super admin only)."""
    # Check if email already exists
    existing = db.query(User).filter(User.email == request.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    user = User(
        email=request.email,
        hashed_password=hash_password(request.password),
        name=request.name,
        department=request.department,
        role_title=request.role_title,
        role_level=request.role_level,
        access_level=request.access_level,
        is_dept_admin=request.is_dept_admin,
        is_super_admin=request.is_super_admin,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    return AdminUserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        department=user.department,
        role_title=user.role_title,
        role_level=user.role_level,
        access_level=user.access_level,
        is_active=user.is_active,
        is_dept_admin=user.is_dept_admin,
        is_super_admin=user.is_super_admin,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


@router.get("/users/{user_id}", response_model=AdminUserResponse)
async def get_user(
    user_id: str,
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> AdminUserResponse:
    """Get user details."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Dept admins can only see their department
    if not admin.is_super_admin and user.department != admin.department:
        raise HTTPException(status_code=403, detail="Access denied")

    conv_count = db.query(Conversation).filter(
        Conversation.user_id == user.id
    ).count()

    last_audit = db.query(AuditLog).filter(
        AuditLog.user_id == user.id
    ).order_by(desc(AuditLog.created_at)).first()

    return AdminUserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        department=user.department,
        role_title=user.role_title,
        role_level=user.role_level,
        access_level=user.access_level,
        is_active=user.is_active,
        is_dept_admin=user.is_dept_admin,
        is_super_admin=user.is_super_admin,
        created_at=user.created_at,
        updated_at=user.updated_at,
        conversation_count=conv_count,
        last_active=last_audit.created_at if last_audit else None,
    )


@router.patch("/users/{user_id}", response_model=AdminUserResponse)
async def update_user(
    user_id: str,
    request: UserUpdate,
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> AdminUserResponse:
    """Update user."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Dept admins can only update their department (except super admin fields)
    if not admin.is_super_admin:
        if user.department != admin.department:
            raise HTTPException(status_code=403, detail="Access denied")
        if request.is_super_admin is not None:
            raise HTTPException(status_code=403, detail="Cannot modify super admin status")

    if request.name is not None:
        user.name = request.name
    if request.department is not None:
        user.department = request.department
    if request.role_title is not None:
        user.role_title = request.role_title
    if request.role_level is not None:
        user.role_level = request.role_level
    if request.access_level is not None:
        user.access_level = request.access_level
    if request.is_active is not None:
        user.is_active = request.is_active
    if request.is_dept_admin is not None:
        user.is_dept_admin = request.is_dept_admin
    if request.is_super_admin is not None and admin.is_super_admin:
        user.is_super_admin = request.is_super_admin
    if request.password is not None:
        user.hashed_password = hash_password(request.password)

    user.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(user)

    return AdminUserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        department=user.department,
        role_title=user.role_title,
        role_level=user.role_level,
        access_level=user.access_level,
        is_active=user.is_active,
        is_dept_admin=user.is_dept_admin,
        is_super_admin=user.is_super_admin,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str,
    admin: Annotated[UserContext, Depends(require_super_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Delete user (super admin only)."""
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user.id == admin.user_id:
        raise HTTPException(status_code=400, detail="Cannot delete yourself")

    db.delete(user)
    db.commit()

    return {"message": "User deleted"}


# ═══════════════════════════════════════════════════════════════════════════════
# ANALYTICS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/analytics", response_model=AnalyticsResponse)
async def get_analytics(
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    days: int = Query(default=30, ge=1, le=365),
) -> AnalyticsResponse:
    """Get usage analytics."""
    start_date = datetime.utcnow() - timedelta(days=days)

    # Base query - filter by department for non-super admins
    base_filter = AuditLog.created_at >= start_date
    if not admin.is_super_admin:
        base_filter = (AuditLog.created_at >= start_date) & (AuditLog.department == admin.department)

    # Total queries
    total_queries = db.query(func.count(AuditLog.id)).filter(
        base_filter,
        AuditLog.action.in_(["chat_message", "stateless_query"]),
    ).scalar() or 0

    # Total users
    user_filter = True if admin.is_super_admin else (User.department == admin.department)
    total_users = db.query(func.count(User.id)).filter(
        User.is_active == True,
        user_filter,
    ).scalar() or 0

    # Total documents
    doc_filter = True if admin.is_super_admin else (Document.department == admin.department)
    total_documents = db.query(func.count(Document.doc_id)).filter(
        doc_filter,
    ).scalar() or 0

    # Queries by department
    dept_stats = db.query(
        AuditLog.department,
        func.count(AuditLog.id),
    ).filter(
        base_filter,
        AuditLog.action.in_(["chat_message", "stateless_query"]),
    ).group_by(AuditLog.department).all()
    queries_by_department = {d: c for d, c in dept_stats}

    # Queries by engine
    engine_stats = db.query(
        AuditLog.engine,
        func.count(AuditLog.id),
    ).filter(
        base_filter,
        AuditLog.action.in_(["chat_message", "stateless_query"]),
        AuditLog.engine.isnot(None),
    ).group_by(AuditLog.engine).all()
    queries_by_engine = {e: c for e, c in engine_stats if e}

    # Average latency
    avg_latency = db.query(func.avg(AuditLog.latency_ms)).filter(
        base_filter,
        AuditLog.action.in_(["chat_message", "stateless_query"]),
    ).scalar() or 0

    # Total cost
    total_cost = db.query(func.sum(AuditLog.cost_usd)).filter(
        base_filter,
    ).scalar() or 0

    # Cache hit rate
    cache_hits = db.query(func.count(AuditLog.id)).filter(
        base_filter,
        AuditLog.cache_hit.isnot(None),
    ).scalar() or 0
    cache_hit_rate = (cache_hits / total_queries * 100) if total_queries > 0 else 0

    # Top intents
    intent_stats = db.query(
        AuditLog.intent,
        func.count(AuditLog.id).label("count"),
    ).filter(
        base_filter,
        AuditLog.intent.isnot(None),
    ).group_by(AuditLog.intent).order_by(desc("count")).limit(10).all()
    top_intents = [{"intent": i, "count": c} for i, c in intent_stats if i]

    return AnalyticsResponse(
        period=f"Last {days} days",
        total_queries=total_queries,
        total_users=total_users,
        total_documents=total_documents,
        queries_by_department=queries_by_department,
        queries_by_engine=queries_by_engine,
        avg_latency_ms=float(avg_latency),
        total_cost_usd=float(total_cost),
        cache_hit_rate=round(cache_hit_rate, 2),
        top_intents=top_intents,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# AUDIT LOG
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/audit-log", response_model=AuditLogResponse)
async def get_audit_log(
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    user_id: Optional[str] = Query(default=None),
    action: Optional[str] = Query(default=None),
    department: Optional[str] = Query(default=None),
    start_date: Optional[datetime] = Query(default=None),
    end_date: Optional[datetime] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> AuditLogResponse:
    """Get audit log entries."""
    query = db.query(AuditLog)

    # Department filter for non-super admins
    if not admin.is_super_admin:
        query = query.filter(AuditLog.department == admin.department)

    if user_id:
        query = query.filter(AuditLog.user_id == user_id)
    if action:
        query = query.filter(AuditLog.action == action)
    if department:
        query = query.filter(AuditLog.department == department)
    if start_date:
        query = query.filter(AuditLog.created_at >= start_date)
    if end_date:
        query = query.filter(AuditLog.created_at <= end_date)

    total = query.count()
    entries = query.order_by(desc(AuditLog.created_at)).offset(offset).limit(limit).all()

    return AuditLogResponse(
        entries=[
            AuditLogEntry(
                id=e.id,
                user_id=e.user_id,
                department=e.department,
                channel=e.channel,
                action=e.action,
                query=e.query,
                intent=e.intent,
                engine=e.engine,
                response_preview=e.response_preview,
                cost_usd=float(e.cost_usd or 0),
                latency_ms=e.latency_ms or 0,
                cache_hit=e.cache_hit,
                error=e.error,
                created_at=e.created_at,
            )
            for e in entries
        ],
        total=total,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# WEB SEARCH CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class WebSiteConfig(BaseModel):
    """Web site configuration."""
    key: str
    name: str
    base_url: str
    search_url: str
    topics: list[str]


class WebSiteListResponse(BaseModel):
    """List of configured web sites."""
    sites: list[dict]


@router.get("/web-sites", response_model=WebSiteListResponse)
async def list_web_sites(
    admin: Annotated[UserContext, Depends(require_admin)],
) -> WebSiteListResponse:
    """List configured banking/financial websites for search."""
    from ...engines.web_search_engine import list_banking_sites
    return WebSiteListResponse(sites=list_banking_sites())


@router.post("/web-sites")
async def add_web_site(
    config: WebSiteConfig,
    admin: Annotated[UserContext, Depends(require_super_admin)],
) -> dict:
    """Add a new banking/financial website for search (super admin only)."""
    from ...engines.web_search_engine import add_banking_site
    
    add_banking_site(
        key=config.key,
        name=config.name,
        base_url=config.base_url,
        search_url=config.search_url,
        topics=config.topics,
    )
    
    return {"message": f"Web site '{config.name}' added successfully", "key": config.key}


# ─────────────────────────────────────────────────────────────────────────────
# GraphRAG Knowledge Graph Admin Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@router.get("/graphrag/stats")
async def get_graphrag_stats(
    admin: Annotated[UserContext, Depends(require_admin)],
) -> dict:
    """Get knowledge graph statistics."""
    from ...core.graphrag import get_knowledge_graph
    
    kg = get_knowledge_graph()
    stats = kg.get_stats()
    
    return {
        "nodes": stats["nodes"],
        "edges": stats["edges"],
        "entity_types": stats["entity_types"],
        "relationship_types": stats["relationship_types"],
        "top_entities": stats.get("top_entities", []),
    }


@router.get("/graphrag/entities")
async def search_graphrag_entities(
    admin: Annotated[UserContext, Depends(require_admin)],
    query: str,
    entity_type: str | None = None,
    limit: int = 20,
) -> dict:
    """Search for entities in the knowledge graph."""
    from ...core.graphrag import get_knowledge_graph
    
    kg = get_knowledge_graph()
    entities = kg.search_entities(query, entity_type=entity_type, limit=limit)
    
    return {
        "query": query,
        "entity_type": entity_type,
        "count": len(entities),
        "entities": [
            {
                "id": e.id,
                "name": e.name,
                "entity_type": e.entity_type,
                "source_doc_id": e.source_doc_id,
                "metadata": e.metadata,
            }
            for e in entities
        ],
    }


@router.get("/graphrag/entity/{entity_id}/neighbors")
async def get_entity_neighbors(
    admin: Annotated[UserContext, Depends(require_admin)],
    entity_id: str,
    max_hops: int = 2,
) -> dict:
    """Get neighbors of an entity via multi-hop traversal."""
    from ...core.graphrag import get_knowledge_graph
    
    kg = get_knowledge_graph()
    neighbors = kg.get_neighbors(entity_id, max_hops=max_hops)
    
    return {
        "entity_id": entity_id,
        "max_hops": max_hops,
        "neighbor_count": len(neighbors),
        "neighbors": [
            {
                "entity_id": n["entity_id"],
                "name": n["name"],
                "entity_type": n["entity_type"],
                "depth": n["depth"],
                "relationship": n.get("relationship"),
            }
            for n in neighbors
        ],
    }


@router.post("/graphrag/rebuild")
async def rebuild_graphrag(
    admin: Annotated[UserContext, Depends(require_super_admin)],
    max_chunks_per_doc: int = 10,
) -> dict:
    """Rebuild the knowledge graph from all indexed documents (super admin only).
    
    This triggers LLM calls for entity/relationship extraction.
    """
    from ...core.graphrag import get_knowledge_graph, process_document_for_graph
    from ...core.vector_store import get_qdrant_client
    from qdrant_client.models import Filter
    import logging
    
    logger = logging.getLogger(__name__)
    kg = get_knowledge_graph()
    
    # Get unique document IDs from vector store
    client = get_qdrant_client()
    collection_name = "eaip_docs"
    
    try:
        # Scroll through all points to get unique doc_ids
        doc_ids = set()
        offset = None
        while True:
            results, offset = client.scroll(
                collection_name=collection_name,
                limit=100,
                offset=offset,
                with_payload=["doc_id"],
            )
            for point in results:
                if point.payload and "doc_id" in point.payload:
                    doc_ids.add(point.payload["doc_id"])
            if offset is None:
                break
        
        # Process each document
        total_entities = 0
        total_relationships = 0
        processed_docs = 0
        
        for doc_id in doc_ids:
            try:
                result = process_document_for_graph(doc_id, max_chunks=max_chunks_per_doc)
                total_entities += result.get("entities_added", 0)
                total_relationships += result.get("relationships_added", 0)
                processed_docs += 1
            except Exception as e:
                logger.warning(f"Failed to process doc {doc_id} for graph: {e}")
        
        # Save the graph
        kg.save()
        
        final_stats = kg.get_stats()
        return {
            "message": "Knowledge graph rebuilt",
            "documents_processed": processed_docs,
            "entities_added": total_entities,
            "relationships_added": total_relationships,
            "final_stats": {
                "nodes": final_stats["nodes"],
                "edges": final_stats["edges"],
            },
        }
    except Exception as e:
        logger.error(f"GraphRAG rebuild failed: {e}")
        return {"error": str(e), "message": "Rebuild failed"}


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY ANALYTICS — Phase 13: Analytics Dashboard & Gap Detection
# ═══════════════════════════════════════════════════════════════════════════════


class QueryAnalyticsResponse(BaseModel):
    """Query analytics dashboard data."""
    period_days: int
    total_queries: int
    response_breakdown: dict
    gap_queries: int
    gap_rate: float
    avg_retrieval_confidence: float
    avg_grounding_confidence: float
    avg_latency_ms: int
    avg_retrieval_latency_ms: int
    avg_llm_latency_ms: int
    intents: list[dict]
    departments: list[dict]
    agentic_queries: int
    agentic_rate: float
    daily_trend: list[dict]


class FeedbackRequest(BaseModel):
    """Feedback submission request."""
    query_log_id: str
    rating: int = Field(..., ge=-1, le=1)
    feedback_text: Optional[str] = None
    feedback_type: Optional[str] = None


class FeedbackResponse(BaseModel):
    """Feedback submission response."""
    id: str
    query_log_id: str
    rating: int
    feedback_type: Optional[str]
    created_at: datetime


class FeedbackAnalyticsResponse(BaseModel):
    """Feedback analytics data."""
    period_days: int
    total_feedback: int
    positive: int
    neutral: int
    negative: int
    satisfaction_score: float
    feedback_types: list[dict]
    unresolved_count: int


class GapReportResponse(BaseModel):
    """KB gap report."""
    total_gaps: int
    new_gaps: int
    critical_gaps: int
    gaps: list[dict]


class GapUpdateRequest(BaseModel):
    """Gap status update request."""
    status: str = Field(..., pattern="^(new|investigating|content_planned|resolved|wont_fix)$")
    assigned_to: Optional[str] = None
    resolution_doc_id: Optional[str] = None


@router.get("/query-analytics", response_model=QueryAnalyticsResponse)
async def get_query_analytics_endpoint(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    db: Session = Depends(get_db),
    days: int = Query(default=7, ge=1, le=90),
) -> QueryAnalyticsResponse:
    """
    Get query analytics dashboard data.
    
    Phase 13: Provides aggregated query metrics for monitoring KB health.
    """
    from ...core.query_analytics import get_query_analytics
    
    analytics = get_query_analytics(db, days=days)
    return QueryAnalyticsResponse(**analytics)


@router.get("/feedback-analytics", response_model=FeedbackAnalyticsResponse)
async def get_feedback_analytics_endpoint(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    db: Session = Depends(get_db),
    days: int = Query(default=7, ge=1, le=90),
) -> FeedbackAnalyticsResponse:
    """
    Get feedback analytics for user satisfaction trends.
    
    Phase 13: Tracks thumbs up/down feedback patterns.
    """
    from ...core.query_analytics import get_feedback_analytics
    
    analytics = get_feedback_analytics(db, days=days)
    return FeedbackAnalyticsResponse(**analytics)


@router.get("/kb-gaps", response_model=GapReportResponse)
async def get_kb_gaps_endpoint(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    db: Session = Depends(get_db),
    status: Optional[str] = Query(default=None, pattern="^(new|investigating|content_planned|resolved|wont_fix)$"),
    limit: int = Query(default=50, ge=1, le=200),
) -> GapReportResponse:
    """
    Get KB gaps report for content planning.
    
    Phase 13: Identifies gaps where KB couldn't answer queries.
    Returns gaps sorted by priority and frequency.
    """
    from ...core.query_analytics import get_gap_report
    
    report = get_gap_report(db, status_filter=status, limit=limit)
    return GapReportResponse(**report)


@router.patch("/kb-gaps/{gap_id}")
async def update_kb_gap(
    gap_id: str,
    update: GapUpdateRequest,
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Session = Depends(get_db),
) -> dict:
    """
    Update KB gap status (admin only).
    
    Phase 13: Allows admins to triage and track gap resolution.
    """
    from ...core.query_analytics import update_gap_status
    
    try:
        gap = update_gap_status(
            db,
            gap_id,
            status=update.status,
            assigned_to=update.assigned_to,
            resolution_doc_id=update.resolution_doc_id,
        )
        return {
            "id": gap.id,
            "topic": gap.topic,
            "status": gap.status,
            "priority": gap.priority,
            "assigned_to": gap.assigned_to,
            "resolved_at": gap.resolved_at.isoformat() if gap.resolved_at else None,
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/top-queries")
async def get_top_queries_endpoint(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    db: Session = Depends(get_db),
    days: int = Query(default=7, ge=1, le=90),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict:
    """
    Get most frequent queries.
    
    Phase 13: Identifies common query patterns for KB optimization.
    """
    from ...core.query_analytics import get_top_queries
    
    queries = get_top_queries(db, days=days, limit=limit)
    return {"period_days": days, "queries": queries}


@router.get("/low-confidence-queries")
async def get_low_confidence_queries_endpoint(
    current_user: Annotated[UserContext, Depends(get_current_user)],
    db: Session = Depends(get_db),
    days: int = Query(default=7, ge=1, le=90),
    limit: int = Query(default=50, ge=1, le=200),
    threshold: float = Query(default=0.5, ge=0.0, le=1.0),
) -> dict:
    """
    Get queries with low confidence scores for review.
    
    Phase 13: Identifies queries that may need KB improvements.
    """
    from ...core.query_analytics import get_low_confidence_queries
    
    queries = get_low_confidence_queries(db, days=days, limit=limit, threshold=threshold)
    return {"period_days": days, "threshold": threshold, "queries": queries}


# ═══════════════════════════════════════════════════════════════════════════════
# SEMANTIC CACHE MANAGEMENT — Phase 16: Response Caching for Similar Queries
# ═══════════════════════════════════════════════════════════════════════════════


class CacheStatsResponse(BaseModel):
    """Semantic cache statistics."""
    total_queries: int
    cache_hits: int
    cache_misses: int
    exact_hits: int
    semantic_hits: int
    hit_rate: float
    entries_count: int
    expired_count: int
    total_latency_saved_ms: int
    total_cost_saved_usd: float
    avg_similarity_on_hit: float


@router.get("/cache/stats", response_model=CacheStatsResponse)
async def get_cache_stats(
    current_user: Annotated[UserContext, Depends(get_current_user)],
) -> CacheStatsResponse:
    """
    Get semantic cache performance statistics.
    
    Phase 16: Shows cache hit rates, latency savings, and cost savings.
    """
    from ...core.semantic_cache import get_semantic_cache
    
    cache = get_semantic_cache()
    stats = cache.get_stats()
    
    return CacheStatsResponse(
        total_queries=stats.total_queries,
        cache_hits=stats.cache_hits,
        cache_misses=stats.cache_misses,
        exact_hits=stats.exact_hits,
        semantic_hits=stats.semantic_hits,
        hit_rate=stats.hit_rate,
        entries_count=stats.entries_count,
        expired_count=stats.expired_count,
        total_latency_saved_ms=stats.total_latency_saved_ms,
        total_cost_saved_usd=stats.total_cost_saved_usd,
        avg_similarity_on_hit=stats.avg_similarity_on_hit,
    )


@router.delete("/cache")
async def clear_cache(
    admin: Annotated[UserContext, Depends(require_admin)],
) -> dict:
    """
    Clear the entire semantic cache (admin only).
    
    Phase 16: Forces fresh responses for all queries.
    """
    from ...core.semantic_cache import get_semantic_cache
    
    cache = get_semantic_cache()
    
    # Get stats before clearing for the response
    stats_before = cache.get_stats()
    entries_cleared = stats_before.entries_count
    
    cache.clear()
    
    return {
        "message": "Cache cleared successfully",
        "entries_cleared": entries_cleared,
    }


@router.delete("/cache/document/{doc_id}")
async def invalidate_cache_for_document(
    doc_id: str,
    admin: Annotated[UserContext, Depends(require_admin)],
) -> dict:
    """
    Invalidate cache entries that reference a specific document.
    
    Phase 16: Call this when a document is updated to ensure fresh responses.
    """
    from ...core.semantic_cache import get_semantic_cache
    
    cache = get_semantic_cache()
    invalidated_count = cache.invalidate_for_document(doc_id)
    
    return {
        "message": f"Invalidated cache entries for document {doc_id}",
        "entries_invalidated": invalidated_count,
    }


@router.get("/cache/config")
async def get_cache_config(
    current_user: Annotated[UserContext, Depends(get_current_user)],
) -> dict:
    """
    Get current cache configuration.
    
    Phase 16: Shows similarity threshold, TTL, and max entries settings.
    """
    from ...core.semantic_cache import (
        get_semantic_cache,
        SIMILARITY_THRESHOLD,
        DEFAULT_TTL_SECONDS,
        MAX_CACHE_ENTRIES,
    )
    
    cache = get_semantic_cache()
    
    return {
        "similarity_threshold": cache.similarity_threshold,
        "default_ttl_seconds": cache.default_ttl,
        "max_entries": cache.max_entries,
        "defaults": {
            "similarity_threshold": SIMILARITY_THRESHOLD,
            "default_ttl_seconds": DEFAULT_TTL_SECONDS,
            "max_entries": MAX_CACHE_ENTRIES,
        },
    }


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT FRESHNESS MANAGEMENT — Phase 20: Staleness Detection & Monitoring
# ═══════════════════════════════════════════════════════════════════════════════


class DocumentFreshnessResponse(BaseModel):
    """Document freshness information."""
    doc_id: str
    title: str
    department: str
    file_type: str
    status: str
    age_days: int
    age_display: str
    freshness_factor: float
    last_updated: Optional[datetime]
    created_at: Optional[datetime]
    days_until_stale: int
    review_priority: int
    status_color: str
    status_label: str


class FreshnessDashboardResponse(BaseModel):
    """Admin freshness dashboard."""
    summary: dict
    percentages: dict
    statistics: dict
    alerts: dict
    by_department: dict
    thresholds: dict


class FreshnessAlertResponse(BaseModel):
    """Document freshness alert."""
    doc_id: str
    title: str
    department: str
    status: str
    age_days: int
    message: str
    severity: str


@router.get("/documents/freshness", response_model=list[DocumentFreshnessResponse])
async def get_all_document_freshness(
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    status: Optional[str] = Query(default=None, description="Filter by freshness status: fresh, aging, stale, critical"),
    department: Optional[str] = Query(default=None),
    min_priority: Optional[int] = Query(default=None, ge=1, le=5),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[DocumentFreshnessResponse]:
    """
    Get freshness information for all documents.
    
    Phase 20: Lists documents with their freshness status, age, and review priority.
    """
    from ...core.document_freshness import (
        get_freshness_for_documents,
        format_freshness_for_display,
        FreshnessStatus,
    )
    
    # Query documents
    query = db.query(Document)
    
    # Department filter for non-super admins
    if not admin.is_super_admin:
        query = query.filter(Document.department == admin.department)
    elif department:
        query = query.filter(Document.department == department)
    
    docs = query.all()
    
    # Convert to dicts for freshness calculation
    doc_dicts = [
        {
            "doc_id": d.doc_id,
            "title": d.title,
            "department": d.department,
            "file_type": d.file_type,
            "updated_at": d.updated_at,
            "created_at": d.created_at,
        }
        for d in docs
    ]
    
    # Calculate freshness
    freshness_list = get_freshness_for_documents(doc_dicts)
    
    # Apply filters
    if status:
        try:
            status_enum = FreshnessStatus(status)
            freshness_list = [f for f in freshness_list if f.status == status_enum]
        except ValueError:
            pass  # Invalid status, ignore filter
    
    if min_priority:
        freshness_list = [f for f in freshness_list if f.review_priority >= min_priority]
    
    # Apply pagination
    paginated = freshness_list[offset:offset + limit]
    
    return [
        DocumentFreshnessResponse(**format_freshness_for_display(f))
        for f in paginated
    ]


@router.get("/documents/freshness/dashboard", response_model=FreshnessDashboardResponse)
async def get_freshness_dashboard(
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> FreshnessDashboardResponse:
    """
    Get document freshness dashboard summary.
    
    Phase 20: Provides aggregated freshness statistics for admin monitoring.
    Shows document counts by status, average age, and department breakdown.
    """
    from ...core.document_freshness import (
        build_freshness_dashboard,
        format_dashboard_for_display,
    )
    
    # Query documents
    query = db.query(Document)
    
    # Department filter for non-super admins
    if not admin.is_super_admin:
        query = query.filter(Document.department == admin.department)
    
    docs = query.all()
    
    # Convert to dicts
    doc_dicts = [
        {
            "doc_id": d.doc_id,
            "title": d.title,
            "department": d.department,
            "file_type": d.file_type,
            "updated_at": d.updated_at,
            "created_at": d.created_at,
        }
        for d in docs
    ]
    
    # Build dashboard
    dashboard = build_freshness_dashboard(doc_dicts)
    formatted = format_dashboard_for_display(dashboard)
    
    return FreshnessDashboardResponse(**formatted)


@router.get("/documents/stale", response_model=list[DocumentFreshnessResponse])
async def get_stale_documents_endpoint(
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    include_aging: bool = Query(default=False, description="Include documents in 'aging' status"),
    department: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[DocumentFreshnessResponse]:
    """
    Get documents that need review (stale or critical).
    
    Phase 20: Lists documents sorted by review priority.
    Critical documents appear first, followed by stale ones.
    """
    from ...core.document_freshness import (
        get_stale_documents,
        format_freshness_for_display,
    )
    
    # Query documents
    query = db.query(Document)
    
    # Department filter for non-super admins
    if not admin.is_super_admin:
        query = query.filter(Document.department == admin.department)
    elif department:
        query = query.filter(Document.department == department)
    
    docs = query.all()
    
    # Convert to dicts
    doc_dicts = [
        {
            "doc_id": d.doc_id,
            "title": d.title,
            "department": d.department,
            "file_type": d.file_type,
            "updated_at": d.updated_at,
            "created_at": d.created_at,
        }
        for d in docs
    ]
    
    # Get stale documents
    stale_docs = get_stale_documents(doc_dicts, include_aging=include_aging)
    
    # Apply limit
    stale_docs = stale_docs[:limit]
    
    return [
        DocumentFreshnessResponse(**format_freshness_for_display(f))
        for f in stale_docs
    ]


@router.get("/documents/freshness/alerts", response_model=list[FreshnessAlertResponse])
async def get_freshness_alerts(
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    include_aging: bool = Query(default=False, description="Include alerts for 'aging' documents"),
    severity: Optional[str] = Query(default=None, description="Filter by severity: info, warning, critical"),
) -> list[FreshnessAlertResponse]:
    """
    Get freshness alerts for documents needing attention.
    
    Phase 20: Returns actionable alerts with messages and severity levels.
    """
    from ...core.document_freshness import generate_freshness_alerts
    
    # Query documents
    query = db.query(Document)
    
    # Department filter for non-super admins
    if not admin.is_super_admin:
        query = query.filter(Document.department == admin.department)
    
    docs = query.all()
    
    # Convert to dicts
    doc_dicts = [
        {
            "doc_id": d.doc_id,
            "title": d.title,
            "department": d.department,
            "file_type": d.file_type,
            "updated_at": d.updated_at,
            "created_at": d.created_at,
        }
        for d in docs
    ]
    
    # Generate alerts
    alerts = generate_freshness_alerts(doc_dicts, include_aging=include_aging)
    
    # Filter by severity if specified
    if severity:
        alerts = [a for a in alerts if a.severity == severity]
    
    return [
        FreshnessAlertResponse(
            doc_id=a.doc_id,
            title=a.title,
            department=a.department,
            status=a.status.value,
            age_days=a.age_days,
            message=a.message,
            severity=a.severity,
        )
        for a in alerts
    ]


@router.get("/documents/{doc_id}/freshness", response_model=DocumentFreshnessResponse)
async def get_document_freshness_by_id(
    doc_id: str,
    admin: Annotated[UserContext, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
) -> DocumentFreshnessResponse:
    """
    Get freshness information for a specific document.
    
    Phase 20: Returns detailed freshness metrics for a single document.
    """
    from ...core.document_freshness import (
        get_document_freshness,
        format_freshness_for_display,
    )
    
    # Get document
    doc = db.query(Document).filter(Document.doc_id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
    
    # Check department access for non-super admins
    if not admin.is_super_admin and doc.department != admin.department:
        raise HTTPException(status_code=403, detail="Access denied")
    
    # Calculate freshness
    freshness = get_document_freshness(
        doc_id=doc.doc_id,
        title=doc.title,
        department=doc.department,
        file_type=doc.file_type,
        updated_at=doc.updated_at,
        created_at=doc.created_at,
    )
    
    return DocumentFreshnessResponse(**format_freshness_for_display(freshness))

