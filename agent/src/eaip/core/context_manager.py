"""
EAIP Context Management

Handles long conversations without hitting token limits:
- Layer 1 (microcompact): Silently prune old assistant responses
- Layer 2 (context_collapse): Fold long messages (head + tail, collapse middle)
- Layer 3 (auto_compact): LLM-based structured summary when needed
- Token estimation and budget management

Useful for:
- Multi-turn conversations with document retrieval
- Long Q&A sessions
- Context window preservation
"""

import json
from dataclasses import dataclass, field
from typing import Optional

import structlog

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Token threshold for triggering compression
TOKEN_THRESHOLD = 40_000

# Layer 1: Keep most recent N messages intact
KEEP_RECENT = 5

# Layer 2: Context collapse thresholds
COLLAPSE_THRESHOLD = int(TOKEN_THRESHOLD * 0.7)  # 28,000 tokens
COLLAPSE_PRESERVE_RECENT = 6  # Preserve last 6 messages
COLLAPSE_TEXT_MIN = 2400  # Min text length to collapse
COLLAPSE_HEAD = 900  # Characters to keep at head
COLLAPSE_TAIL = 500  # Characters to keep at tail

# Layer 3: Tail protection budget
TAIL_TOKEN_BUDGET = 20_000


# ═══════════════════════════════════════════════════════════════════════════════
# DATA STRUCTURES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class ConversationContext:
    """Manages conversation context for multi-turn sessions.
    
    Tracks messages, token usage, and compression state.
    """
    messages: list[dict] = field(default_factory=list)
    total_tokens: int = 0
    compression_count: int = 0
    previous_summary: str = ""
    
    def add_message(self, role: str, content: str, **kwargs) -> None:
        """Add a message to the context."""
        msg = {"role": role, "content": content, **kwargs}
        self.messages.append(msg)
        self.total_tokens = estimate_tokens(self.messages)
    
    def needs_compression(self) -> bool:
        """Check if context needs compression."""
        return self.total_tokens > TOKEN_THRESHOLD
    
    def to_llm_messages(self) -> list[LLMMessage]:
        """Convert to LLM message format."""
        return [
            LLMMessage(role=m["role"], content=m["content"])
            for m in self.messages
            if m.get("content")
        ]


# ═══════════════════════════════════════════════════════════════════════════════
# TOKEN ESTIMATION
# ═══════════════════════════════════════════════════════════════════════════════


def estimate_tokens(messages: list) -> int:
    """Rough token count estimate (~4 chars/token).
    
    Args:
        messages: Message list.
        
    Returns:
        Estimated token count.
    """
    return len(json.dumps(messages, default=str, ensure_ascii=False)) // 4


def estimate_text_tokens(text: str) -> int:
    """Estimate tokens in a text string."""
    return len(text) // 4


# ═══════════════════════════════════════════════════════════════════════════════
# LAYER 1: MICROCOMPACT
# ═══════════════════════════════════════════════════════════════════════════════


def microcompact(messages: list) -> None:
    """Layer 1: Silently prune old assistant/document responses.
    
    Keeps the most recent N messages intact, clears content of older ones.
    
    Args:
        messages: Message list (mutated in place).
    """
    # Find assistant messages with long content
    long_msgs = [
        (i, m) for i, m in enumerate(messages)
        if m.get("role") == "assistant" 
        and isinstance(m.get("content"), str)
        and len(m["content"]) > 500
    ]
    
    if len(long_msgs) <= KEEP_RECENT:
        return
    
    # Clear older messages
    for i, msg in long_msgs[:-KEEP_RECENT]:
        if msg["content"] != "[cleared]":
            msg["content"] = "[cleared - see conversation summary]"
            logger.debug("microcompact_cleared", message_index=i)


# ═══════════════════════════════════════════════════════════════════════════════
# LAYER 2: CONTEXT COLLAPSE
# ═══════════════════════════════════════════════════════════════════════════════


def context_collapse(messages: list) -> int:
    """Layer 2: Fold long text blocks in older messages without LLM call.
    
    Preserves head + tail of large text, collapses the middle.
    Zero API cost — pure string operation.
    
    Args:
        messages: Message list (mutated in place).
        
    Returns:
        Number of messages collapsed.
    """
    if len(messages) <= COLLAPSE_PRESERVE_RECENT + 1:
        return 0
    
    collapsed_count = 0
    
    # Skip system message (index 0) and recent messages
    for msg in messages[1:-COLLAPSE_PRESERVE_RECENT]:
        content = msg.get("content")
        
        if not isinstance(content, str) or len(content) <= COLLAPSE_TEXT_MIN:
            continue
        
        if content == "[cleared]" or "[collapsed]" in content:
            continue
        
        # Preserve head and tail
        head = content[:COLLAPSE_HEAD]
        tail = content[-COLLAPSE_TAIL:]
        trimmed = len(content) - COLLAPSE_HEAD - COLLAPSE_TAIL
        
        msg["content"] = f"{head}\n\n...[{trimmed} chars collapsed]...\n\n{tail}"
        collapsed_count += 1
    
    if collapsed_count > 0:
        logger.info("context_collapsed", count=collapsed_count)
    
    return collapsed_count


# ═══════════════════════════════════════════════════════════════════════════════
# LAYER 3: AUTO COMPACT (LLM-based summary)
# ═══════════════════════════════════════════════════════════════════════════════


_STRUCTURED_SUMMARY_PROMPT = """\
Summarize this conversation for handoff to a fresh context window.
This summary is the ONLY context available — omitted information is lost.

Use EXACTLY this structure:

## Topic
What the user is asking about.

## Key Information Retrieved
Important facts from documents/data that were found.

## Questions Answered
Questions already answered with brief summaries of answers.

## Pending Questions
Unfinished questions still needing answers.

## Sources Referenced
Document names, sections, or data tables mentioned.

IMPORTANT: This is a handoff summary.
Preserve ALL specific facts, numbers, and document references.

Conversation to summarize:
"""


_ITERATIVE_UPDATE_PROMPT = """\
Update the existing summary with new conversation turns.

PREVIOUS SUMMARY:
{previous_summary}

NEW TURNS TO INCORPORATE:
{new_turns}

Rules:
- PRESERVE all existing information from the previous summary.
- ADD new findings and answered questions.
- Move pending questions to "Questions Answered" when resolved.
- Keep the same section structure.
- Do NOT drop any facts or references.
"""


async def auto_compact(
    messages: list,
    previous_summary: str = "",
) -> tuple[str, float]:
    """Layer 3: Generate LLM-based structured summary.
    
    Used when Layer 1+2 compression isn't enough.
    
    Args:
        messages: Message list to summarize.
        previous_summary: Previous summary to update (iterative mode).
        
    Returns:
        (summary_text, cost_usd)
    """
    # Build conversation text
    turns = []
    for msg in messages[1:]:  # Skip system message
        role = msg.get("role", "unknown")
        content = msg.get("content", "")
        if content and content not in ("[cleared]", "[cleared - see conversation summary]"):
            turns.append(f"{role.upper()}: {content[:1000]}")  # Truncate long messages
    
    conversation_text = "\n\n".join(turns)
    
    # Build prompt
    if previous_summary:
        # Iterative update mode
        prompt = _ITERATIVE_UPDATE_PROMPT.format(
            previous_summary=previous_summary,
            new_turns=conversation_text[-8000:],  # Last 8k chars of new turns
        )
    else:
        # Fresh summary mode
        prompt = f"{_STRUCTURED_SUMMARY_PROMPT}\n\n{conversation_text}"
    
    llm_messages: list[LLMMessage] = [
        {"role": "user", "content": prompt}
    ]
    
    try:
        summary, cost = await call_haiku(llm_messages, max_tokens=800)
        logger.info("auto_compact_generated", summary_length=len(summary), cost_usd=cost)
        return summary, cost
    except Exception as e:
        logger.error("auto_compact_failed", error=str(e))
        return "", 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN COMPRESSION PIPELINE
# ═══════════════════════════════════════════════════════════════════════════════


async def compress_context(
    context: ConversationContext,
    force: bool = False,
) -> tuple[bool, float]:
    """Run the full compression pipeline.
    
    Applies layers in order:
    1. Microcompact (free)
    2. Context collapse (free)
    3. Auto compact (LLM cost) - only if still over threshold
    
    Args:
        context: Conversation context to compress.
        force: Force compression even if under threshold.
        
    Returns:
        (was_compressed, cost_usd)
    """
    if not force and not context.needs_compression():
        return False, 0.0
    
    total_cost = 0.0
    
    # Layer 1: Microcompact
    microcompact(context.messages)
    context.total_tokens = estimate_tokens(context.messages)
    
    # Layer 2: Context collapse
    if context.total_tokens > COLLAPSE_THRESHOLD or force:
        context_collapse(context.messages)
        context.total_tokens = estimate_tokens(context.messages)
    
    # Layer 3: Auto compact (only if still over threshold)
    if context.total_tokens > TOKEN_THRESHOLD:
        summary, cost = await auto_compact(
            context.messages,
            context.previous_summary,
        )
        total_cost += cost
        
        if summary:
            # Replace old messages with summary
            system_msg = context.messages[0] if context.messages else None
            recent_msgs = context.messages[-KEEP_RECENT:] if len(context.messages) > KEEP_RECENT else context.messages[1:]
            
            context.messages = []
            if system_msg:
                context.messages.append(system_msg)
            
            # Insert summary as assistant message
            context.messages.append({
                "role": "assistant",
                "content": f"**[Conversation Summary]**\n\n{summary}",
            })
            
            # Add recent messages
            context.messages.extend(recent_msgs)
            
            context.previous_summary = summary
            context.compression_count += 1
            context.total_tokens = estimate_tokens(context.messages)
    
    logger.info(
        "compression_complete",
        final_tokens=context.total_tokens,
        compression_count=context.compression_count,
        cost_usd=total_cost,
    )
    
    return True, total_cost


# ═══════════════════════════════════════════════════════════════════════════════
# EAIP-SPECIFIC HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def build_eaip_context(
    query: str,
    conversation_history: list[dict],
    system_prompt: str = "",
) -> ConversationContext:
    """Build an EAIP conversation context.
    
    Args:
        query: Current user query.
        conversation_history: Previous turns.
        system_prompt: System prompt.
        
    Returns:
        ConversationContext ready for use.
    """
    context = ConversationContext()
    
    # Add system prompt
    if system_prompt:
        context.add_message("system", system_prompt)
    
    # Add history
    for turn in conversation_history:
        context.add_message(
            role=turn.get("role", "user"),
            content=turn.get("content", ""),
        )
    
    # Add current query
    context.add_message("user", query)
    
    return context


def extract_reasoning(response: dict) -> Optional[str]:
    """Extract reasoning content from LLM response.
    
    Useful for showing thinking traces in complex queries.
    
    Args:
        response: Raw LLM response dict.
        
    Returns:
        Reasoning text if present, None otherwise.
    """
    # Check various formats
    if isinstance(response, dict):
        # OpenAI/Anthropic format
        if "reasoning_content" in response:
            return response["reasoning_content"]
        
        # Additional kwargs format
        kwargs = response.get("additional_kwargs", {})
        if "reasoning_content" in kwargs:
            return kwargs["reasoning_content"]
        
        # Choices format
        choices = response.get("choices", [])
        if choices:
            message = choices[0].get("message", {})
            if "reasoning_content" in message:
                return message["reasoning_content"]
    
    return None
