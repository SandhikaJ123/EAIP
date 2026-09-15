"""
Query Replay Service

From AGENT.md §16 feature 11:
- On document upload/update, offer to re-run past queries
- Allows users to see how answers change with new document version

When a document is uploaded that replaces an existing one,
this service finds past queries that used that document
and offers to replay them against the new version.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

import structlog
from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from ..api.schemas.user import UserContext
from ..db.models import Conversation, ConversationTurn, Document

logger = structlog.get_logger()

# ═══════════════════════════════════════════════════════════════════════════════
# QUERY REPLAY DETECTION
# ═══════════════════════════════════════════════════════════════════════════════


def find_affected_queries(
    db: Session,
    doc_id: str,
    days_back: int = 30,
    limit: int = 20,
) -> list[dict]:
    """
    Find past queries that used a specific document.
    
    Used when document is updated to identify queries
    that might benefit from being re-run.
    
    Args:
        db: Database session
        doc_id: Document ID that was updated
        days_back: How far back to search
        limit: Maximum queries to return
        
    Returns:
        List of query dicts with turn_id, content, timestamp, user_id
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    
    # Find turns that referenced this document in sources
    # Sources is stored as JSON array with doc_id field
    turns = db.query(ConversationTurn).filter(
        ConversationTurn.created_at >= cutoff,
        ConversationTurn.role == "user",
        ConversationTurn.sources.like(f'%"doc_id": "{doc_id}"%'),
    ).order_by(
        ConversationTurn.created_at.desc()
    ).limit(limit).all()
    
    queries = []
    for turn in turns:
        # Get the conversation for user context
        conv = db.query(Conversation).filter(
            Conversation.id == turn.conversation_id
        ).first()
        
        if conv:
            queries.append({
                "turn_id": turn.id,
                "conversation_id": turn.conversation_id,
                "content": turn.content,
                "intent": turn.intent,
                "created_at": turn.created_at.isoformat(),
                "user_id": conv.user_id,
            })
    
    logger.info(
        "affected_queries_found",
        doc_id=doc_id,
        count=len(queries),
    )
    
    return queries


def find_queries_by_intent(
    db: Session,
    doc_id: str,
    intents: list[str],
    days_back: int = 30,
    limit: int = 10,
) -> list[dict]:
    """
    Find queries for specific intents that referenced a document.
    
    Useful for finding summarize/compare queries that might
    give different results with updated content.
    
    Args:
        db: Database session
        doc_id: Document ID
        intents: List of intents to filter (e.g., ["doc_summarise", "doc_compare"])
        days_back: How far back to search
        limit: Maximum queries per intent
        
    Returns:
        List of query dicts
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    
    turns = db.query(ConversationTurn).filter(
        ConversationTurn.created_at >= cutoff,
        ConversationTurn.role == "user",
        ConversationTurn.intent.in_(intents),
        ConversationTurn.sources.like(f'%"doc_id": "{doc_id}"%'),
    ).order_by(
        ConversationTurn.created_at.desc()
    ).limit(limit).all()
    
    queries = []
    for turn in turns:
        conv = db.query(Conversation).filter(
            Conversation.id == turn.conversation_id
        ).first()
        
        if conv:
            queries.append({
                "turn_id": turn.id,
                "conversation_id": turn.conversation_id,
                "content": turn.content,
                "intent": turn.intent,
                "created_at": turn.created_at.isoformat(),
                "user_id": conv.user_id,
            })
    
    return queries


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY REPLAY EXECUTION
# ═══════════════════════════════════════════════════════════════════════════════


async def replay_query(
    db: Session,
    original_turn_id: str,
    user: UserContext,
) -> dict:
    """
    Replay a past query against current document versions.
    
    Creates a new turn in the same conversation with rerun_of_turn_id
    set to track the relationship.
    
    Args:
        db: Database session
        original_turn_id: ID of the original turn to replay
        user: User context for access control
        
    Returns:
        dict with new turn_id and status
    """
    # Get original turn
    original = db.query(ConversationTurn).filter(
        ConversationTurn.id == original_turn_id,
    ).first()
    
    if not original:
        return {
            "status": "error",
            "error": "Original query not found",
        }
    
    # Verify user owns this conversation
    conv = db.query(Conversation).filter(
        Conversation.id == original.conversation_id,
    ).first()
    
    if not conv or conv.user_id != user.user_id:
        return {
            "status": "error",
            "error": "Conversation not found or access denied",
        }
    
    # Create replay turn
    replay_turn = ConversationTurn(
        conversation_id=original.conversation_id,
        role="user",
        content=original.content,
        intent=original.intent,
        rerun_of_turn_id=original_turn_id,
        is_followup=False,
        channel=original.channel,
    )
    db.add(replay_turn)
    db.commit()
    db.refresh(replay_turn)
    
    logger.info(
        "query_replay_created",
        original_turn_id=original_turn_id,
        new_turn_id=replay_turn.id,
        conversation_id=conv.id,
    )
    
    return {
        "status": "created",
        "turn_id": replay_turn.id,
        "conversation_id": conv.id,
        "original_content": original.content,
    }


def get_replay_suggestions(
    db: Session,
    doc_id: str,
    user_id: str,
    max_suggestions: int = 5,
) -> list[dict]:
    """
    Get suggested queries to replay for a user after document update.
    
    Filters to only queries from this user's conversations.
    
    Args:
        db: Database session
        doc_id: Updated document ID
        user_id: User to get suggestions for
        max_suggestions: Maximum number of suggestions
        
    Returns:
        List of suggested queries to replay
    """
    all_affected = find_affected_queries(db, doc_id, limit=50)
    
    # Filter to user's queries
    user_queries = [q for q in all_affected if q["user_id"] == user_id]
    
    # Prioritize by:
    # 1. Summarize intents (most affected by content changes)
    # 2. Recent queries
    def priority_score(q):
        intent_priority = {
            "doc_summarise": 3,
            "doc_compare": 2,
            "doc_qa": 1,
            "doc_extract": 1,
        }
        return intent_priority.get(q.get("intent", ""), 0)
    
    sorted_queries = sorted(user_queries, key=priority_score, reverse=True)
    
    return sorted_queries[:max_suggestions]


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT VERSION TRACKING
# ═══════════════════════════════════════════════════════════════════════════════


def get_document_update_history(
    db: Session,
    doc_id: str,
) -> list[dict]:
    """
    Get update history for a document.
    
    Useful for showing users when document was last updated
    and how many queries might be affected.
    """
    document = db.query(Document).filter(Document.doc_id == doc_id).first()
    
    if not document:
        return []
    
    # Count affected queries
    affected_count = len(find_affected_queries(db, doc_id, days_back=90, limit=100))
    
    return [{
        "doc_id": doc_id,
        "title": document.title,
        "last_updated": document.updated_at.isoformat() if document.updated_at else None,
        "status": document.status,
        "affected_query_count": affected_count,
    }]


def should_suggest_replay(
    db: Session,
    doc_id: str,
    user_id: str,
) -> bool:
    """
    Determine if we should suggest query replay to the user.
    
    Returns True if:
    - Document was recently updated (within 7 days)
    - User has at least one affected query
    """
    document = db.query(Document).filter(Document.doc_id == doc_id).first()
    
    if not document or not document.updated_at:
        return False
    
    # Check if recently updated
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    if document.updated_at < week_ago:
        return False
    
    # Check if user has affected queries
    affected = find_affected_queries(db, doc_id, days_back=30, limit=1)
    user_affected = [q for q in affected if q["user_id"] == user_id]
    
    return len(user_affected) > 0


# ═══════════════════════════════════════════════════════════════════════════════
# BULK REPLAY
# ═══════════════════════════════════════════════════════════════════════════════


async def create_bulk_replay_batch(
    db: Session,
    doc_id: str,
    user: UserContext,
    max_queries: int = 10,
) -> dict:
    """
    Create a batch of replay queries for a user after document update.
    
    Returns a batch ID that can be used to check replay status.
    
    Args:
        db: Database session
        doc_id: Updated document ID
        user: User context
        max_queries: Maximum queries to replay
        
    Returns:
        dict with batch_id and replays list
    """
    suggestions = get_replay_suggestions(db, doc_id, user.user_id, max_queries)
    
    replays = []
    for query in suggestions:
        result = await replay_query(db, query["turn_id"], user)
        if result["status"] == "created":
            replays.append({
                "original_turn_id": query["turn_id"],
                "new_turn_id": result["turn_id"],
                "content": query["content"],
            })
    
    logger.info(
        "bulk_replay_created",
        doc_id=doc_id,
        user_id=user.user_id,
        count=len(replays),
    )
    
    return {
        "doc_id": doc_id,
        "total_suggestions": len(suggestions),
        "replays_created": len(replays),
        "replays": replays,
    }

