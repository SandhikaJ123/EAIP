"""
Conversation Memory Compression

Manages long conversations by intelligently compressing history
while preserving key context for accurate follow-up responses.

Strategies:
1. Sliding window: Keep last N turns
2. Summary compression: Summarize older turns
3. Key information extraction: Extract and retain important facts
4. Hybrid: Sliding window + summarized history
"""

import structlog
from typing import Optional
from datetime import datetime

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


# Token limits (approximate)
MAX_HISTORY_TOKENS = 2000
SUMMARY_TRIGGER_TOKENS = 1500
CHARS_PER_TOKEN = 4


async def compress_conversation_history(
    history: list[dict],
    max_tokens: int = MAX_HISTORY_TOKENS,
    preserve_last_n: int = 4,
) -> tuple[list[dict], float]:
    """
    Compress conversation history to fit token budget.
    
    Args:
        history: List of message dicts with 'role' and 'content'
        max_tokens: Maximum token budget for history
        preserve_last_n: Number of recent turns to keep verbatim
    
    Returns:
        (compressed history, cost in USD)
    """
    if not history:
        return [], 0.0
    
    total_cost = 0.0
    current_tokens = estimate_tokens(history)
    
    # If under budget, return as-is
    if current_tokens <= max_tokens:
        return history, 0.0
    
    # Strategy: Keep last N turns, summarize the rest
    if len(history) <= preserve_last_n * 2:
        # Not enough to compress meaningfully
        return history[-preserve_last_n * 2:], 0.0
    
    # Split: older turns vs recent turns
    older_history = history[:-preserve_last_n * 2]
    recent_history = history[-preserve_last_n * 2:]
    
    # Summarize older history
    summary, cost = await summarize_history(older_history)
    total_cost += cost
    
    # Build compressed history
    compressed = []
    
    if summary:
        compressed.append({
            "role": "system",
            "content": f"Previous conversation summary:\n{summary}",
            "is_summary": True,
        })
    
    compressed.extend(recent_history)
    
    logger.info(
        "history_compressed",
        original_turns=len(history),
        compressed_turns=len(compressed),
        original_tokens=current_tokens,
        compressed_tokens=estimate_tokens(compressed),
    )
    
    return compressed, total_cost


async def summarize_history(
    history: list[dict],
    max_summary_tokens: int = 300,
) -> tuple[str, float]:
    """
    Generate a summary of conversation history.
    
    Extracts key topics, user preferences, and important context.
    """
    if not history:
        return "", 0.0
    
    # Build conversation text
    conversation_text = []
    for msg in history:
        role = "User" if msg.get("role") == "user" else "Assistant"
        content = msg.get("content", "")[:500]  # Limit each message
        conversation_text.append(f"{role}: {content}")
    
    combined = "\n".join(conversation_text)
    
    prompt = f"""Summarize this conversation history in 3-5 bullet points.
Focus on:
- Key topics discussed
- User's specific questions/needs
- Important information shared
- Any unresolved queries

Conversation:
{combined[:3000]}

Summary (bullet points):"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response, cost = await call_haiku(messages, max_tokens=max_summary_tokens, temperature=0.3)
        
        return response.strip(), cost
        
    except Exception as e:
        logger.warning("history_summarization_failed", error=str(e))
        # Fallback: extract key phrases
        return _extract_key_phrases(history), 0.0


def _extract_key_phrases(history: list[dict]) -> str:
    """
    Fast extraction of key phrases without LLM.
    
    Fallback when summarization fails.
    """
    key_phrases = set()
    
    for msg in history:
        content = msg.get("content", "").lower()
        
        # Extract question keywords
        if "?" in content:
            # Get words before question mark
            parts = content.split("?")
            for part in parts[:-1]:
                words = part.split()[-5:]  # Last 5 words before ?
                key_phrases.add(" ".join(words))
        
        # Extract quoted terms
        import re
        quotes = re.findall(r'"([^"]+)"', content)
        key_phrases.update(quotes)
        
        # Extract capitalized terms (like document names)
        caps = re.findall(r'\b[A-Z][a-z]*(?:\s+[A-Z][a-z]*)+\b', msg.get("content", ""))
        key_phrases.update(caps)
    
    if key_phrases:
        return "Key topics: " + ", ".join(list(key_phrases)[:10])
    return ""


def estimate_tokens(history: list[dict]) -> int:
    """Estimate total tokens in history."""
    total_chars = sum(len(msg.get("content", "")) for msg in history)
    return total_chars // CHARS_PER_TOKEN


async def extract_key_entities(
    history: list[dict],
) -> tuple[dict, float]:
    """
    Extract key entities and facts from conversation.
    
    Returns dict of extracted information for context.
    """
    entities = {
        "documents_mentioned": [],
        "topics": [],
        "user_intents": [],
        "specific_queries": [],
    }
    
    for msg in history:
        if msg.get("role") != "user":
            continue
        
        content = msg.get("content", "")
        
        # Extract document references
        import re
        doc_patterns = [
            r'(?:document|policy|file|report)\s+(?:called|named)?\s*"?([^"?\n]+)"?',
            r'"([^"]+\.(?:pdf|docx?|xlsx?))"',
        ]
        for pattern in doc_patterns:
            matches = re.findall(pattern, content, re.IGNORECASE)
            entities["documents_mentioned"].extend(matches)
        
        # Identify query type
        if "?" in content:
            entities["specific_queries"].append(content[:100])
        
        # Extract topics via keywords
        topic_keywords = ["loan", "policy", "process", "requirement", "deadline", "approval", "eligibility"]
        for keyword in topic_keywords:
            if keyword in content.lower():
                entities["topics"].append(keyword)
    
    # Deduplicate
    entities["documents_mentioned"] = list(set(entities["documents_mentioned"]))[:5]
    entities["topics"] = list(set(entities["topics"]))[:10]
    entities["specific_queries"] = entities["specific_queries"][:3]
    
    return entities, 0.0


def build_context_summary(
    history: list[dict],
    entities: Optional[dict] = None,
) -> str:
    """
    Build a concise context summary for the LLM.
    
    Used to provide conversation context without full history.
    """
    parts = []
    
    # Add entity context if available
    if entities:
        if entities.get("documents_mentioned"):
            parts.append(f"Documents discussed: {', '.join(entities['documents_mentioned'][:3])}")
        if entities.get("topics"):
            parts.append(f"Topics: {', '.join(entities['topics'][:5])}")
    
    # Add last user question for reference
    for msg in reversed(history):
        if msg.get("role") == "user":
            last_query = msg.get("content", "")[:150]
            parts.append(f"Last question: {last_query}")
            break
    
    if parts:
        return "Conversation context: " + "; ".join(parts)
    return ""


class ConversationMemory:
    """
    Manages conversation memory with automatic compression.
    
    Usage:
        memory = ConversationMemory(max_tokens=2000)
        memory.add_turn("user", "What is the loan policy?")
        memory.add_turn("assistant", "The loan policy states...")
        compressed = await memory.get_compressed_history()
    """
    
    def __init__(
        self,
        max_tokens: int = MAX_HISTORY_TOKENS,
        preserve_last_n: int = 4,
    ):
        self.max_tokens = max_tokens
        self.preserve_last_n = preserve_last_n
        self.history: list[dict] = []
        self.summary: Optional[str] = None
        self.entities: dict = {}
        self.total_cost = 0.0
    
    def add_turn(self, role: str, content: str):
        """Add a conversation turn."""
        self.history.append({
            "role": role,
            "content": content,
            "timestamp": datetime.now().isoformat(),
        })
    
    async def get_compressed_history(self) -> list[dict]:
        """Get compressed history ready for LLM context."""
        compressed, cost = await compress_conversation_history(
            self.history,
            max_tokens=self.max_tokens,
            preserve_last_n=self.preserve_last_n,
        )
        self.total_cost += cost
        return compressed
    
    async def get_entities(self) -> dict:
        """Get extracted entities from conversation."""
        self.entities, cost = await extract_key_entities(self.history)
        self.total_cost += cost
        return self.entities
    
    def get_context_summary(self) -> str:
        """Get a concise context summary."""
        return build_context_summary(self.history, self.entities)
    
    def clear(self):
        """Clear conversation history."""
        self.history = []
        self.summary = None
        self.entities = {}
