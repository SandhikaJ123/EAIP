"""
User Memory Module

Long-term memory store for user preferences and context.
Extracts key facts from conversations and injects them into future sessions.

Phase 7 Implementation:
- Extract preferences using LLM (Haiku)
- Upsert into user_memory table
- Retrieve top-5 relevant memories per session
"""

import structlog
from datetime import datetime
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import func, or_

from ..db.models import UserMemory, ConversationTurn, Conversation
from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()

# Memory topic categories
MEMORY_TOPICS = [
    "document_preference",     # Preferred documents/reports
    "department_focus",        # Areas of interest
    "query_pattern",           # Common question types
    "terminology",             # Domain-specific terms used
    "working_context",         # Current projects/tasks
    "communication_style",     # Formal/informal, detail level
]


async def extract_memories_from_conversation(
    conversation_id: str,
    user_id: str,
    turns: list[dict],
    db: Session,
) -> tuple[list[dict], float]:
    """
    Extract user preferences and facts from conversation history.
    
    Args:
        conversation_id: ID of the conversation
        user_id: ID of the user
        turns: List of conversation turns with 'role' and 'content'
        db: Database session
        
    Returns:
        (list of extracted memories, total LLM cost)
    """
    if not turns or len(turns) < 2:
        return [], 0.0
    
    # Build conversation text (only user messages for preference extraction)
    user_messages = []
    for turn in turns:
        if turn.get("role") == "user":
            user_messages.append(turn.get("content", ""))
    
    if not user_messages:
        return [], 0.0
    
    combined_text = "\n---\n".join(user_messages[:20])  # Limit to 20 messages
    
    prompt = f"""Analyze this user's conversation and extract key preferences and context facts.

User Messages:
{combined_text[:4000]}

Extract facts in these categories (only if clearly present):
1. document_preference - Documents, reports, or data sources they frequently ask about
2. department_focus - Departments or business areas they focus on (HR, Finance, IT, etc.)
3. query_pattern - Types of questions they commonly ask (analytics, troubleshooting, policies)
4. terminology - Specific terms, acronyms, or project names they use
5. working_context - Current projects, tasks, or deadlines mentioned
6. communication_style - Preference for detail level (brief vs detailed), formality

Return ONLY a JSON array of objects with:
- "topic": one of the categories above
- "fact": the extracted fact (concise, <100 chars)
- "confidence": 0.0-1.0 how certain this is a persistent preference

Example output:
[
  {{"topic": "department_focus", "fact": "Works primarily with HR data and leave reports", "confidence": 0.9}},
  {{"topic": "terminology", "fact": "Uses 'ADCB' to refer to internal ticketing system", "confidence": 0.85}}
]

If no clear preferences found, return: []

JSON array only:"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(messages, max_tokens=500, temperature=0.2)
        
        # Parse JSON response
        import json
        response = response.strip()
        
        # Handle markdown code blocks
        if response.startswith("```"):
            lines = response.split("\n")
            response = "\n".join(lines[1:-1])
        
        memories = json.loads(response)
        
        if not isinstance(memories, list):
            return [], cost
        
        # Validate and filter
        valid_memories = []
        for mem in memories:
            if (isinstance(mem, dict) and 
                mem.get("topic") in MEMORY_TOPICS and
                mem.get("fact") and
                isinstance(mem.get("confidence", 0), (int, float))):
                valid_memories.append({
                    "topic": mem["topic"],
                    "fact": str(mem["fact"])[:200],  # Limit fact length
                    "confidence": min(1.0, max(0.0, float(mem.get("confidence", 0.8)))),
                    "source_conversation_id": conversation_id,
                })
        
        logger.info(
            "memories_extracted",
            user_id=user_id,
            conversation_id=conversation_id,
            count=len(valid_memories),
        )
        
        return valid_memories, cost
        
    except json.JSONDecodeError as e:
        logger.warning("memory_extraction_json_error", error=str(e), response=response[:200])
        return [], 0.0
    except Exception as e:
        logger.error("memory_extraction_failed", error=str(e))
        return [], 0.0


def upsert_memories(
    user_id: str,
    memories: list[dict],
    db: Session,
) -> int:
    """
    Upsert extracted memories into the database.
    
    Existing memories (same user + topic + fact) have their confidence
    and mention_count updated.
    
    Args:
        user_id: User ID
        memories: List of memory dicts from extract_memories_from_conversation
        db: Database session
        
    Returns:
        Number of memories inserted/updated
    """
    if not memories:
        return 0
    
    count = 0
    
    for mem in memories:
        try:
            # Check for existing memory with same fact
            existing = db.query(UserMemory).filter(
                UserMemory.user_id == user_id,
                UserMemory.topic == mem["topic"],
                UserMemory.fact == mem["fact"],
            ).first()
            
            if existing:
                # Update existing: boost confidence, increment mention count
                existing.confidence = min(1.0, existing.confidence + 0.05)
                existing.mention_count += 1
                existing.last_seen = datetime.utcnow()
                logger.debug("memory_updated", memory_id=existing.id, topic=mem["topic"])
            else:
                # Insert new memory
                new_memory = UserMemory(
                    user_id=user_id,
                    topic=mem["topic"],
                    fact=mem["fact"],
                    confidence=mem.get("confidence", 0.8),
                    source_conversation_id=mem.get("source_conversation_id"),
                    mention_count=1,
                    last_seen=datetime.utcnow(),
                )
                db.add(new_memory)
                logger.debug("memory_created", topic=mem["topic"], fact=mem["fact"][:50])
            
            count += 1
            
        except Exception as e:
            logger.warning("memory_upsert_failed", error=str(e), topic=mem.get("topic"))
            continue
    
    try:
        db.commit()
    except Exception as e:
        logger.error("memory_commit_failed", error=str(e))
        db.rollback()
        return 0
    
    logger.info("memories_upserted", user_id=user_id, count=count)
    return count


def get_relevant_memories(
    user_id: str,
    db: Session,
    topic_filter: Optional[str] = None,
    limit: int = 5,
) -> list[dict]:
    """
    Retrieve the most relevant memories for a user.
    
    Relevance is based on:
    - Recency (last_seen)
    - Confidence score
    - Mention count
    
    Args:
        user_id: User ID
        db: Database session
        topic_filter: Optional filter by topic
        limit: Maximum memories to return
        
    Returns:
        List of memory dicts with topic, fact, confidence
    """
    query = db.query(UserMemory).filter(
        UserMemory.user_id == user_id,
        UserMemory.confidence >= 0.5,  # Only confident memories
    )
    
    if topic_filter:
        query = query.filter(UserMemory.topic == topic_filter)
    
    # Order by relevance: weighted combination of recency, confidence, mentions
    # SQLite-compatible ordering
    memories = query.order_by(
        UserMemory.last_seen.desc(),
        UserMemory.confidence.desc(),
        UserMemory.mention_count.desc(),
    ).limit(limit).all()
    
    return [
        {
            "id": m.id,
            "topic": m.topic,
            "fact": m.fact,
            "confidence": float(m.confidence),
            "mention_count": m.mention_count,
            "last_seen": m.last_seen.isoformat() if m.last_seen else None,
        }
        for m in memories
    ]


def format_memories_for_prompt(memories: list[dict]) -> str:
    """
    Format memories for injection into system prompt.
    
    Args:
        memories: List of memory dicts
        
    Returns:
        Formatted string for system prompt
    """
    if not memories:
        return ""
    
    lines = ["User Context & Preferences:"]
    
    topic_groups = {}
    for mem in memories:
        topic = mem.get("topic", "general")
        if topic not in topic_groups:
            topic_groups[topic] = []
        topic_groups[topic].append(mem.get("fact", ""))
    
    topic_labels = {
        "document_preference": "Preferred Documents",
        "department_focus": "Focus Areas",
        "query_pattern": "Common Queries",
        "terminology": "Known Terms",
        "working_context": "Current Context",
        "communication_style": "Communication",
    }
    
    for topic, facts in topic_groups.items():
        label = topic_labels.get(topic, topic.replace("_", " ").title())
        lines.append(f"- {label}: {'; '.join(facts)}")
    
    return "\n".join(lines)


async def process_conversation_for_memories(
    conversation_id: str,
    user_id: str,
    db: Session,
) -> tuple[int, float]:
    """
    Full pipeline: extract memories from conversation and upsert them.
    
    Should be called after a conversation ends or periodically.
    
    Args:
        conversation_id: Conversation to process
        user_id: User ID
        db: Database session
        
    Returns:
        (memories_count, llm_cost)
    """
    # Get conversation turns
    turns = db.query(ConversationTurn).filter(
        ConversationTurn.conversation_id == conversation_id
    ).order_by(ConversationTurn.created_at).all()
    
    if not turns:
        return 0, 0.0
    
    # Convert to dicts
    turn_dicts = [
        {"role": t.role, "content": t.content}
        for t in turns
    ]
    
    # Extract memories
    memories, cost = await extract_memories_from_conversation(
        conversation_id=conversation_id,
        user_id=user_id,
        turns=turn_dicts,
        db=db,
    )
    
    # Upsert to database
    count = upsert_memories(user_id, memories, db)
    
    return count, cost


def decay_old_memories(db: Session, days_threshold: int = 90) -> int:
    """
    Reduce confidence of memories not seen recently.
    
    Prevents stale preferences from dominating.
    
    Args:
        db: Database session
        days_threshold: Days after which to start decay
        
    Returns:
        Number of memories decayed
    """
    from datetime import timedelta
    
    cutoff = datetime.utcnow() - timedelta(days=days_threshold)
    
    # Get old memories
    old_memories = db.query(UserMemory).filter(
        UserMemory.last_seen < cutoff,
        UserMemory.confidence > 0.3,  # Don't decay below 0.3
    ).all()
    
    count = 0
    for mem in old_memories:
        mem.confidence = max(0.3, mem.confidence - 0.1)
        count += 1
    
    if count > 0:
        db.commit()
        logger.info("memories_decayed", count=count, threshold_days=days_threshold)
    
    return count


def delete_user_memories(user_id: str, db: Session) -> int:
    """
    Delete all memories for a user (GDPR compliance).
    
    Args:
        user_id: User ID
        db: Database session
        
    Returns:
        Number of memories deleted
    """
    count = db.query(UserMemory).filter(
        UserMemory.user_id == user_id
    ).delete()
    
    db.commit()
    logger.info("memories_deleted", user_id=user_id, count=count)
    
    return count
