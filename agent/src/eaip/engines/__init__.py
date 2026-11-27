"""
EAIP Intelligence Engines - Maximum AI Power

Five engines power the EAIP chatbot:
1. Document Intelligence (RAG) - Retrieval-augmented generation
2. Data Analytics - SQL queries, charts, forecasting
3. Content Generation - Test cases, letters, summaries
4. File Generation - Excel, PDF, Word exports
5. Web Search - Search banking/financial websites

Enhanced with AI Intelligence:
- Smart entity extraction
- Query understanding & rewriting
- Context-aware suggestions
- Response quality assessment
- Proactive insights
"""

import time
import asyncio
from typing import Optional, Callable, Any
from sqlalchemy.orm import Session
import structlog
import re


# ═══════════════════════════════════════════════════════════════════════════════
# STATUS CALLBACK HELPER - Enables real-time progress updates like Copilot
# ═══════════════════════════════════════════════════════════════════════════════
async def emit_progress(status_queue: Optional[asyncio.Queue], message: str, detail: str = None):
    """Safely emit a progress status to the queue if provided."""
    if status_queue is not None:
        try:
            status_queue.put_nowait({"status": message, "detail": detail})
        except asyncio.QueueFull:
            pass  # Queue full, skip this update

from .intent_classifier import classify_intent, analyze_query_complexity
from .document_engine import document_query
from .analytics_engine import analytics_query
from .generation_engine import generation_query
from .file_engine import file_query
from .web_search_engine import web_query, search_banking_sites, list_banking_sites, add_banking_site
from .excel_query_engine import ExcelQueryEngine  # Excel Query Engine

# Unified LLM-powered query understanding (replaces 100+ patterns)
from ..core.query_understanding import (
    understand_query, 
    QueryUnderstanding,
    # Enhanced query understanding
    understand_query_enhanced,
    ClarificationRequest,
    SlotFillRequest,
    UnderstandingQuality,
    score_complexity,
    generate_followup_suggestions,
    get_conversation_memory,
    update_conversation_memory,
    get_conversation_state,
    resolve_pronouns,
    QueryResult,
)

# Phase 16: Semantic Cache for response caching
from ..core.semantic_cache import get_semantic_cache

# Excel context builder for Excel Query Engine
from ..services.excel_context_builder import build_excel_context

# Enterprise: LLM fallback tracking for user visibility
from ..core.llm_client import get_fallback_info, clear_fallback_context

# ═══════════════════════════════════════════════════════════════════════════════
# INTENT CATEGORY MAPPING (ENHANCEMENT FOR API COMPATIBILITY)
# ═══════════════════════════════════════════════════════════════════════════════
# Maps granular intents to broader categories for backward compatibility.
# The API returns both `intent` (granular) and `intent_category` (broad).
# This allows existing integrations to work with coarse categories while
# new integrations can use granular intents for precise routing.

INTENT_TO_CATEGORY = {
    # Document intents → DOCUMENT category
    "document": "DOCUMENT",
    "doc_qa": "DOCUMENT",
    "doc_summarise": "DOCUMENT",
    "doc_compare": "DOCUMENT",
    "doc_extract": "DOCUMENT",
    "doc_gap": "DOCUMENT",
    "doc_list": "DOCUMENT",
    "keyword_search": "DOCUMENT",
    
    # Analytics intents → ANALYTICS category
    "analytics": "ANALYTICS",
    "data_query": "ANALYTICS",
    "data_kpi": "ANALYTICS",
    "data_compare": "ANALYTICS",
    "data_trend": "ANALYTICS",
    "data_forecast": "ANALYTICS",
    "data_ageing": "ANALYTICS",
    "data_headcount": "ANALYTICS",
    
    # Generation intents → GENERATE category
    "generate": "GENERATE",
    "generate_testcases": "GENERATE",
    "generate_testplan": "GENERATE",
    "generate_draft": "GENERATE",
    "generate_checklist": "GENERATE",
    
    # General/conversational intents → GENERAL category
    "general": "GENERAL",
    "greeting": "GENERAL",
    "chitchat": "GENERAL",
    "conversational": "GENERAL",
    "followup_simple": "GENERAL",
    
    # Export intents → EXPORT category
    "export": "EXPORT",
    "export_excel": "EXPORT",
    "export_pdf": "EXPORT",
    "export_word": "EXPORT",
    
    # Web search → WEB category
    "web": "WEB",
    "web_search": "WEB",
    
    # Excel-specific → EXCEL category  
    "excel": "EXCEL",
    "excel_query": "EXCEL",
    
    # Database-specific → DATABASE category
    "database": "DATABASE",
    "db_query": "DATABASE",
    "nl2sql": "DATABASE",
    
    # Error/unknown → ERROR category
    "error": "ERROR",
    "unknown": "UNKNOWN",
    "clarification": "CLARIFICATION",
    "timeout": "ERROR",
    "service_unavailable": "ERROR",
    "connection": "ERROR",
    "validation": "ERROR",
}


def get_intent_category(intent: str) -> str:
    """
    Get the broad category for a granular intent.
    
    ENHANCEMENT: This enables backward compatibility with systems expecting
    coarse intent categories (DOCUMENT, ANALYTICS, GENERATE, GENERAL, etc.)
    while EAIP internally uses granular intents for precise routing.
    
    Args:
        intent: Granular intent string (e.g., "doc_qa", "keyword_search")
        
    Returns:
        Broad category string (e.g., "DOCUMENT", "ANALYTICS")
    """
    return INTENT_TO_CATEGORY.get(intent.lower(), "UNKNOWN")


# AI intelligence functions - used selectively for performance
# from ..core.ai_intelligence import (
#     extract_entities,
#     understand_query,
#     generate_smart_suggestions,
#     enhance_response,
#     assess_answer_quality,
#     analyze_conversation_context,
# )

logger = structlog.get_logger()


def _extract_topic_from_text(text: str) -> str | None:
    """
    Extract the main topic being discussed from text.
    Uses multiple strategies to find the subject.
    """
    text_lower = text.lower()
    
    # Strategy 1: Look for explicit title/header patterns (most reliable)
    title_patterns = [
        r'^(?:here (?:are|is) (?:the |some )?)?(.+?)(?:\s*:|\s*-)',  # "Here are the X:" or "X:"
        r'(?:information|details|criteria|requirements|process) (?:for|about|on) ([^?.!:\n]+)',
        r'(?:eligibility|documentation|fees) (?:for|of) ([^?.!:\n]+)',
    ]
    for pattern in title_patterns:
        match = re.search(pattern, text_lower)
        if match:
            topic = match.group(1).strip()
            # Clean up common prefixes
            topic = re.sub(r'^(the\s+|some\s+|these\s+|those\s+)', '', topic)
            # Skip if it's just filler words
            filler = ['here', 'following', 'below', 'above', 'information', 'details']
            if topic and topic not in filler and len(topic) > 3 and len(topic.split()) <= 8:
                return topic
    
    # Strategy 2: Look for "about X" or "regarding X" patterns
    about_patterns = [
        r'(?:about|regarding|related to|for) (?:the )?([a-z\s]+(?:loan|policy|criteria|requirements?|process|rate|product|document)s?)',
        r'(?:information on|details about|explanation of) (?:the )?([^?.!,\n]{3,40})',
    ]
    for pattern in about_patterns:
        match = re.search(pattern, text_lower)
        if match:
            topic = match.group(1).strip()
            topic = re.sub(r'^(the|a|an)\s+', '', topic)
            if len(topic) > 3 and len(topic.split()) <= 6:
                return topic
    
    # Strategy 3: Look for compound topics like "home loan eligibility"
    compound_patterns = [
        r'\b((?:home|car|personal|gold|education|business)\s+loan(?:s)?(?:\s+eligibility|\s+criteria|\s+process|\s+documents)?)\b',
        r'\b((?:fixed|floating|variable)\s+(?:interest\s+)?rate(?:s)?)\b',
        r'\b((?:kyc|verification|identity|income)\s+(?:requirements?|documents?|process))\b',
        r'\b((?:application|approval|disbursement|repayment)\s+process)\b',
    ]
    for pattern in compound_patterns:
        match = re.search(pattern, text_lower)
        if match:
            return match.group(1).strip()
    
    # Strategy 4: Look for keywords that indicate the main subject
    keyword_topics = {
        r'\bhome\s*loan': 'home loans',
        r'\bcar\s*loan': 'car loans',
        r'\bpersonal\s*loan': 'personal loans',
        r'\beducation\s*loan': 'education loans',
        r'\bbusiness\s*loan': 'business loans',
        r'\bmortgage': 'mortgage loans',
        r'\beligibility': 'eligibility criteria',
        r'\bdocument(?:ation)?': 'required documents',
        r'\binterest\s*rate|apr': 'interest rates',
        r'\bfee|charge|cost': 'fees and charges',
        r'\bprocess|procedure': 'the process',
        r'\bpolicy|policies': 'the policy',
        r'\bkyc|verification': 'KYC requirements',
    }
    for pattern, topic in keyword_topics.items():
        if re.search(pattern, text_lower):
            return topic
    
    return None


class ConversationalIntent:
    """Represents the detected conversational intent from a short query."""
    def __init__(self, intent_type: str, modifier: str = None, reference: str = None):
        self.intent_type = intent_type  # e.g., "proceed", "skip", "select", "detail_level"
        self.modifier = modifier  # e.g., "brief", "all", "step 2"
        self.reference = reference  # What the intent refers to


def _detect_conversational_intent(query: str) -> ConversationalIntent | None:
    """
    Detect conversational intents from short queries.
    Returns intent type and any modifiers.
    """
    q = query.lower().strip()
    
    # === PROCEED / CONTINUE ===
    proceed_patterns = [
        "proceed", "continue", "next", "go ahead", "go on", "carry on",
        "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "alright",
        "please", "please do", "do it", "let's do it", "sounds good",
        "correct", "right", "exactly", "that's right", "perfect",
        "affirmative", "confirmed", "approve", "accepted"
    ]
    if q in proceed_patterns or any(q.startswith(p + " ") or q.startswith(p + ",") for p in proceed_patterns):
        return ConversationalIntent("proceed")
    
    # === SKIP / DECLINE ===
    skip_patterns = [
        "skip", "pass", "later", "not now", "next one", "move on",
        "no", "nope", "nah", "no thanks", "not that", "wrong",
        "different", "something else", "other", "cancel", "nevermind",
        "never mind", "forget it", "don't", "stop"
    ]
    if q in skip_patterns or any(q.startswith(p + " ") for p in skip_patterns):
        return ConversationalIntent("skip")
    
    # === MORE INFO / ELABORATE ===
    # First check for "tell me more about X" pattern - preserve the specific topic X
    more_about_match = re.search(r'(?:tell me more|more info|more details|elaborate|explain more)\s+(?:about|on|regarding)\s+(.+)', q)
    if more_about_match:
        specific_topic = more_about_match.group(1).strip()
        return ConversationalIntent("more_info", modifier=specific_topic)
    
    # Generic "more info" without specific topic
    more_patterns = [
        "more", "more info", "more information", "more details",
        "tell me more", "elaborate", "explain more", "expand",
        "what else", "go deeper", "in depth", "detailed",
        "details please", "can you explain", "explain that"
    ]
    if q in more_patterns or any(p in q for p in more_patterns):
        return ConversationalIntent("more_info")
    
    # === STEP/ITEM SELECTION (step 2, option A, the first one, etc.) ===
    step_match = re.match(r'^(?:step|option|item|number|choice|point|part)\s*[#]?\s*(\d+|[a-z])(?:\s|$|\.)', q)
    if step_match:
        return ConversationalIntent("select", modifier=step_match.group(1))
    
    ordinal_map = {
        "first": "1", "1st": "1", "second": "2", "2nd": "2",
        "third": "3", "3rd": "3", "fourth": "4", "4th": "4",
        "fifth": "5", "5th": "5", "last": "last", "final": "last"
    }
    for ordinal, num in ordinal_map.items():
        if q == ordinal or q == f"the {ordinal}" or q == f"the {ordinal} one" or q.startswith(f"{ordinal} "):
            return ConversationalIntent("select", modifier=num)
    
    # "that one", "this one", "the one about X"
    if q in ["that one", "this one", "that", "this"]:
        return ConversationalIntent("select", modifier="last_mentioned")
    
    # === DETAIL LEVEL PREFERENCES ===
    brief_patterns = ["brief", "short", "summary", "summarize", "quick", "concise", "tldr", "tl;dr", "overview", "briefly"]
    if q in brief_patterns or any(q.startswith(p + " ") for p in brief_patterns):
        return ConversationalIntent("detail_level", modifier="brief")
    
    comprehensive_patterns = ["all", "everything", "complete", "full", "comprehensive", "detailed", "in detail", "exhaustive", "thorough"]
    if q in comprehensive_patterns or any(q.startswith(p + " ") for p in comprehensive_patterns):
        return ConversationalIntent("detail_level", modifier="comprehensive")
    
    # === NAVIGATION ===
    back_patterns = ["back", "previous", "go back", "start over", "restart", "beginning", "from the start"]
    if q in back_patterns:
        return ConversationalIntent("navigate", modifier="back")
    
    # === CLARIFICATION with partial agreement ===
    if q.startswith("yes but") or q.startswith("yes, but") or q.startswith("no, i meant") or q.startswith("no i meant"):
        return ConversationalIntent("clarify", modifier="partial")
    
    # === EXAMPLES ===
    example_patterns = ["example", "examples", "show me", "give me an example", "for instance", "like what", "such as"]
    if q in example_patterns or any(p in q for p in example_patterns):
        return ConversationalIntent("example")
    
    # === COMPARISON ===
    compare_patterns = ["compare", "comparison", "difference", "differences", "vs", "versus", "which is better", "pros and cons"]
    if any(p in q for p in compare_patterns):
        return ConversationalIntent("compare")
    
    return None


def _extract_numbered_items(text: str) -> list:
    """Extract numbered or bulleted items from text."""
    items = []
    # Match patterns like "1.", "1)", "- ", "• ", "a.", "a)"
    patterns = [
        r'(?:^|\n)\s*(\d+)[.)\s]+([^\n]+)',  # 1. or 1)
        r'(?:^|\n)\s*([a-z])[.)\s]+([^\n]+)',  # a. or a)
        r'(?:^|\n)\s*[-•*]\s+([^\n]+)',  # - or • or *
    ]
    for pattern in patterns:
        matches = re.findall(pattern, text, re.IGNORECASE)
        if matches:
            for match in matches:
                if isinstance(match, tuple):
                    items.append({"key": match[0], "content": match[1].strip()})
                else:
                    items.append({"key": str(len(items) + 1), "content": match.strip()})
    return items


def _extract_questions_from_assistant(text: str) -> list:
    """Extract questions the assistant asked."""
    questions = []
    # Look for sentences ending with ?
    sentences = re.split(r'(?<=[.!?])\s+', text)
    for s in sentences:
        if s.strip().endswith('?'):
            questions.append(s.strip())
    return questions


def _get_conversation_context(conversation_history: list) -> dict:
    """
    Extract rich context from conversation history.
    Returns topic, last items mentioned, pending questions, etc.
    """
    context = {
        "topic": None,
        "last_assistant_msg": None,
        "last_user_query": None,
        "numbered_items": [],
        "pending_questions": [],
        "mentioned_topics": [],
    }
    
    if not conversation_history:
        return context
    
    # Find recent messages
    for msg in reversed(conversation_history):
        role = msg.get("role", "")
        content = msg.get("content", "")
        
        if role == "assistant" and not context["last_assistant_msg"]:
            context["last_assistant_msg"] = content
            context["numbered_items"] = _extract_numbered_items(content)
            context["pending_questions"] = _extract_questions_from_assistant(content)
            
        elif role == "user" and not context["last_user_query"]:
            context["last_user_query"] = content
            
        if context["last_assistant_msg"] and context["last_user_query"]:
            break
    
    # Extract topic from context
    if context["last_assistant_msg"]:
        context["topic"] = _extract_topic_from_text(context["last_assistant_msg"])
    if not context["topic"] and context["last_user_query"]:
        context["topic"] = _extract_topic_from_text(context["last_user_query"])
    
    return context


def _expand_short_query(query: str, conversation_history: list) -> str:
    """
    Expand short conversational responses using conversation history.
    
    Handles contextual commands like:
    - "Yes", "Proceed", "Continue" -> Continue with suggested action
    - "No", "Skip", "Pass" -> Decline/skip current item
    - "More info", "Details" -> Elaborate on the topic
    - "Step 2", "Option A", "The first one" -> Select specific item
    - "All", "Brief" -> Set detail level preference
    - "Back", "Start over" -> Navigate conversation
    - "Example" -> Request examples
    
    The key is understanding WHAT the user is responding to.
    """
    query_lower = query.lower().strip()
    
    # Don't expand if query is already detailed (more than 6 words)
    if len(query.split()) > 6:
        return query
    
    # Detect the conversational intent
    intent = _detect_conversational_intent(query_lower)
    
    if not intent:
        # Not a recognized conversational pattern
        return query
    
    # Get rich context from conversation
    context = _get_conversation_context(conversation_history)
    
    if not context["last_assistant_msg"]:
        # No conversation history to reference
        return query
    
    topic = context["topic"] or "the topic we were discussing"
    
    # === Build expanded query based on intent ===
    expanded = None
    reason = None
    
    if intent.intent_type == "proceed":
        # User confirms/agrees - understand what they're agreeing to
        if context["pending_questions"]:
            # There was a question - they're answering it positively
            question = context["pending_questions"][0][:100]
            expanded = f"Yes, regarding your question '{question}' - please proceed with that"
            reason = "answering_question"
        elif context["numbered_items"]:
            # There were options - they might want to proceed with all or first
            expanded = f"Yes, please proceed with the information about {topic}"
            reason = "confirming_options"
        else:
            expanded = f"Yes, please continue explaining about {topic}"
            reason = "general_confirmation"
    
    elif intent.intent_type == "skip":
        if context["numbered_items"]:
            expanded = f"Skip this option and show me alternative information about {topic}"
            reason = "skip_option"
        else:
            expanded = f"Let's move on from {topic}. What else can you help me with?"
            reason = "skip_topic"
    
    elif intent.intent_type == "more_info":
        # Use specific topic from query if provided, otherwise fall back to context topic
        specific_topic = intent.modifier if intent.modifier else topic
        expanded = f"Please provide more detailed information about {specific_topic}"
        reason = "request_details"
    
    elif intent.intent_type == "select":
        selector = intent.modifier
        if context["numbered_items"]:
            # Find the selected item
            selected_item = None
            if selector == "last_mentioned":
                selected_item = context["numbered_items"][-1] if context["numbered_items"] else None
            elif selector == "last":
                selected_item = context["numbered_items"][-1] if context["numbered_items"] else None
            else:
                # Try to match by key
                for item in context["numbered_items"]:
                    if str(item["key"]).lower() == str(selector).lower():
                        selected_item = item
                        break
                # Try numeric index
                if not selected_item:
                    try:
                        idx = int(selector) - 1
                        if 0 <= idx < len(context["numbered_items"]):
                            selected_item = context["numbered_items"][idx]
                    except (ValueError, TypeError):
                        pass
            
            if selected_item:
                expanded = f"Tell me more about option {selector}: {selected_item['content'][:80]}"
                reason = f"select_item_{selector}"
            else:
                expanded = f"Please explain item {selector} from the list about {topic}"
                reason = "select_item_generic"
        else:
            expanded = f"Please focus on point {selector} regarding {topic}"
            reason = "select_point"
    
    elif intent.intent_type == "detail_level":
        if intent.modifier == "brief":
            expanded = f"Please give me a brief summary of {topic} in 2-3 sentences"
            reason = "request_brief"
        elif intent.modifier == "comprehensive":
            expanded = f"Please provide comprehensive details about {topic}, covering all aspects"
            reason = "request_comprehensive"
    
    elif intent.intent_type == "navigate":
        if intent.modifier == "back":
            expanded = f"Let's go back. Can you restart the explanation about {topic} from the beginning?"
            reason = "navigate_back"
    
    elif intent.intent_type == "clarify":
        # Keep original but add context
        expanded = f"Regarding {topic}: {query}"
        reason = "clarification"
    
    elif intent.intent_type == "example":
        expanded = f"Please give me practical examples related to {topic}"
        reason = "request_example"
    
    elif intent.intent_type == "compare":
        expanded = f"Please compare the different options or aspects of {topic}"
        reason = "request_comparison"
    
    # Log and return
    if expanded:
        logger.info(
            "query_expanded",
            original=query,
            expanded=expanded,
            intent_type=intent.intent_type,
            modifier=intent.modifier,
            reason=reason,
            topic=topic
        )
        return expanded
    
    # Fallback: If we couldn't expand but have context, reference it
    if context["last_user_query"]:
        prev_query_short = " ".join(context["last_user_query"].split()[:8])
        if len(context["last_user_query"].split()) > 8:
            prev_query_short += "..."
        expanded = f"Regarding my question about {prev_query_short} - {query}"
        logger.info("query_expanded", original=query, expanded=expanded, reason="fallback_reference")
        return expanded
    
    return query


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENT LIST REQUEST HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def _is_document_list_request(query: str) -> bool:
    """
    Detect if user is asking for a list of documents in the system.
    
    Examples that should match:
    - "list all documents"
    - "show me uploaded documents"
    - "what documents do I have access to"
    - "show available documents"
    - "list files in EAIP"
    - "what documents are uploaded"
    - "display all documents"
    """
    q = query.lower().strip()
    
    # Direct list requests — patterns require document/file to be the SUBJECT of the request,
    # not a reference to content inside a document (e.g. "schemes in the SRS document").
    # Key guard: document/file must appear early (within ~25 chars of list/show verb) or
    # the verb must be immediately followed by the document noun with no intervening content nouns.
    list_patterns = [
        # "list/show/see all [the] documents [in the BA/any department]"
        r'\b(?:list|show|display|view|see)\s+(?:all\s+)?(?:the\s+)?(?:all\s+)?documents?\s*(?:$|\?|in\s+)',
        # "list/show documents" — document is the direct object, nothing content-like follows
        r'\b(?:list|show|display|view)\s+(?:the\s+)?documents?\s*(?:$|\?|in\s+(?:the\s+)?\w+(?:\s+\w+)?\s*(?:department|dept|category|section))',
        # "what documents do I have / what documents are uploaded"
        r'\bwhat\s+documents?\b.*\b(?:uploaded|available|access|have)\b',
        # "what are the available/uploaded documents"
        r'\bwhat\s+(?:are\s+)?(?:the\s+)?(?:available|uploaded|accessible)\s+documents?\b',
        # "documents that I have access to"
        r'\bdocuments?\s+(?:that\s+)?(?:i\s+)?(?:have\s+)?access\s+to\b',
        # "show me the list of documents"
        r'\bshow\s+me\s+(?:the\s+)?(?:list\s+of\s+)?(?:all\s+)?documents?\b',
        # "show me all [HR/BA/dept] documents" - dept name before documents
        r'\bshow\s+me\s+(?:all\s+)?(?:\w+\s+)?documents?\s*(?:$|\?)',
        # "can you list the documents" / "list the documents"
        r'\b(?:can\s+you\s+)?list\s+(?:all\s+)?(?:the\s+)?documents?\s*(?:$|\?)',
        # "get the documents list"
        r'\bget\s+(?:all\s+)?(?:the\s+)?documents?\s+list\b',
        # "document list / listing / inventory"
        r'\bdocuments?\s+(?:list|listing|inventory)\b',
        # "documents in the BA/[dept] department/category"
        r'\bdocuments?\s+in\s+(?:the\s+)?\w+(?:\s+\w+)?\s*(?:department|dept|category)\b',
        # "what documents are in HR/BA/dept?" - short dept name
        r'\bwhat\s+documents?\s+(?:are\s+)?in\s+\w+\s*\?',
        # "documents in HR/BA" - just dept name with no "department" word
        r'\bdocuments?\s+in\s+(?:the\s+)?(?:hr|ba|it|finance|sales|marketing|operations|general)\b',
    ]
    
    for pattern in list_patterns:
        if re.search(pattern, q):
            return True
    
    # Check for exact phrases
    exact_phrases = [
        "list documents",
        "show documents", 
        "list files",
        "show files",
        "uploaded documents",
        "available documents",
        "my documents",
        "all documents",
        "document list",
        "list of documents",
        "documents uploaded",
        "documents available",
    ]
    
    for phrase in exact_phrases:
        if phrase in q:
            return True
    
    return False


async def _handle_document_list_request(
    query: str,
    user,
    db: Session,
    department: Optional[str] = None,
) -> str:
    """
    Fetch and format the list of documents accessible to the user.
    Returns HTML formatted list based on user's access rights.
    """
    from ..db.models import Document
    from sqlalchemy import desc
    
    try:
        # Build query with access control
        doc_query = db.query(Document)
        
        # Apply access control filters based on user permissions
        # '*' means all departments (super admin) - skip department filter in that case
        if hasattr(user, 'permitted_departments') and user.permitted_departments:
            if '*' not in user.permitted_departments:
                doc_query = doc_query.filter(Document.department.in_(user.permitted_departments))
        
        if hasattr(user, 'permitted_levels') and user.permitted_levels:
            # Handle both string ('L1') and integer (1) permitted_levels
            str_levels = [
                lvl if isinstance(lvl, str) and lvl.startswith('L') else f"L{lvl}"
                for lvl in user.permitted_levels
            ]
            doc_query = doc_query.filter(Document.access_level.in_(str_levels))
        
        # Filter by department if specified
        if department:
            doc_query = doc_query.filter(Document.department == department)
        
        # Only show indexed/active documents
        doc_query = doc_query.filter(Document.status == "indexed")
        
        # Order by most recent first
        doc_query = doc_query.order_by(desc(Document.created_at))
        
        # Limit to reasonable number
        documents = doc_query.limit(50).all()
        total_count = doc_query.count()
        
        if not documents:
            if department:
                return f"""<div class="document-list">
<p>No documents found in the <strong>{department}</strong> department that you have access to.</p>
<p>You can upload documents using the <strong>Documents</strong> tab or ask your administrator for access.</p>
</div>"""
            else:
                return """<div class="document-list">
<p>No documents found that you have access to.</p>
<p>You can upload documents using the <strong>Documents</strong> tab on the left sidebar.</p>
</div>"""
        
        # Group documents by department for better organization
        docs_by_dept: dict[str, list] = {}
        for doc in documents:
            dept = doc.department or "GENERAL"
            if dept not in docs_by_dept:
                docs_by_dept[dept] = []
            docs_by_dept[dept].append(doc)
        
        # Build HTML response
        html_parts = []
        html_parts.append(f'<div class="document-list">')
        html_parts.append(f'<p>Found <strong>{total_count}</strong> document{"s" if total_count != 1 else ""} you have access to:</p>')
        
        for dept in sorted(docs_by_dept.keys()):
            dept_docs = docs_by_dept[dept]
            html_parts.append(f'<h4 class="mt-4 mb-2 font-semibold text-gray-700">{dept} ({len(dept_docs)})</h4>')
            html_parts.append('<ul class="list-disc list-inside space-y-1">')
            
            for doc in dept_docs:
                # Format file size
                size_kb = doc.file_size / 1024 if doc.file_size else 0
                size_str = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb/1024:.1f} MB"
                
                # Format date
                date_str = doc.created_at.strftime("%Y-%m-%d") if doc.created_at else "N/A"
                
                # File type badge
                file_type = doc.file_type.upper() if doc.file_type else "DOC"
                
                html_parts.append(
                    f'<li><strong>{doc.title}</strong> '
                    f'<span class="text-xs text-gray-500">({file_type}, {size_str}, {date_str})</span>'
                    f'<span class="text-xs text-blue-500 ml-1">[{doc.access_level}]</span></li>'
                )
            
            html_parts.append('</ul>')
        
        html_parts.append('</div>')
        
        # Add helpful tip
        if total_count > 50:
            html_parts.append(f'<p class="mt-3 text-sm text-gray-500"><em>Showing first 50 of {total_count} documents. Use the Documents panel to see all.</em></p>')
        
        html_parts.append('<p class="mt-3 text-sm text-gray-600"><strong>Tip:</strong> Select a document using [+ Files] to ask questions about it.</p>')
        
        return "\n".join(html_parts)
        
    except Exception as e:
        logger.error("document_list_error", error=str(e))
        return f"""<div class="document-list error">
<p>Sorry, I couldn't retrieve the document list. Please try again or check the Documents panel.</p>
<p class="text-sm text-gray-500">Error: {str(e)}</p>
</div>"""


async def process_query(
    query: str,
    user,
    db: Session,
    conversation_id: Optional[str] = None,
    output_format: str = "auto",
    context_doc_id: Optional[str] = None,
    context_doc_ids: Optional[list[str]] = None,
    context_department: Optional[str] = None,
    conversation_history: Optional[list] = None,
    excel_sheet_filter: Optional[str] = None,
    source_filter: str = "auto",  # NEW: "auto", "documents", "database", "all"
    db_view_ids: Optional[list[str]] = None,  # NEW: Selected database view IDs
    status_queue: Optional[asyncio.Queue] = None,  # Real-time progress updates
) -> dict:
    """
    Optimized Query Processing Pipeline.
    
    Fast path for simple queries, AI enhancement only when needed.
    
    Args:
        query: User's question/message
        user: Current user context
        db: Database session
        conversation_id: Optional conversation ID for multi-turn
        output_format: "auto", "text", "chart", "file"
        context_doc_id: Legacy - single document ID to query against
        context_doc_ids: Multiple document IDs to scope query to
        context_department: Department to scope query to
        conversation_history: Previous messages (may be compressed for long conversations)
        excel_sheet_filter: Optional sheet name to filter Excel queries
        source_filter: Source routing - "auto", "documents", "database", "all"
        db_view_ids: Optional list of database view IDs to query
    """
    # Phase 13: Start timing for analytics
    query_start_time = time.time()
    
    # ENTERPRISE: Clear fallback context for this request
    clear_fallback_context()

    # ── Diagnostic: log all routing inputs so logs immediately show what drives routing ──
    logger.info(
        "process_query_start",
        query=query[:80],
        source_filter=source_filter,
        db_view_ids=db_view_ids,
        context_doc_ids=context_doc_ids,
        context_doc_id=context_doc_id,
        context_department=context_department,
        conversation_id=conversation_id,
    )

    # ═══════════════════════════════════════════════════════════════════════════
    # FAST PATH: Document List Request Detection (BEFORE any LLM calls!)
    # "list all documents", "show HR documents", etc. should be instant
    # This avoids 30-50s of query understanding for a simple DB query
    # ═══════════════════════════════════════════════════════════════════════════
    if _is_document_list_request(query) and not context_doc_ids and not context_doc_id and not db_view_ids:
        logger.info("doc_list_fast_path", query=query[:50], department=context_department)
        doc_list_response = await _handle_document_list_request(
            query=query,
            user=user,
            db=db,
            department=context_department,
        )
        return {
            "intent": "doc_list",
            "confidence": 0.95,
            "answer": doc_list_response,
            "sources": [],
            "followups": [
                "Tell me about a specific document",
                "Filter documents by department",
                "Search for documents by name",
            ],
            "cost_usd": 0.0,  # No LLM cost - instant!
            "engine": "document_list",
        }

    # Prepare history
    history = conversation_history or []

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 0.5: C2 — Compress long conversation history before processing
    # Keeps token budget bounded for multi-turn sessions (>16 turns).
    # Falls through silently on any error — history remains uncompressed.
    # ═══════════════════════════════════════════════════════════════════════════
    if len(history) > 16:
        try:
            from ..core.conversation_memory import compress_conversation_history as _compress_history
            history, _compress_cost = await _compress_history(history, preserve_last_n=4)
            logger.info("c2_history_compressed", compressed_turns=len(history))
        except Exception as _e:
            logger.warning("c2_history_compression_skipped", error=str(_e))

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 0: Get selected document names for context (if any)
    # ═══════════════════════════════════════════════════════════════════════════
    selected_doc_names = []
    if context_doc_ids:
        from ..db.models import Document
        docs = db.query(Document.title).filter(Document.doc_id.in_(context_doc_ids)).all()
        selected_doc_names = [d.title for d in docs]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 1: UNIFIED LLM QUERY UNDERSTANDING
    # Single LLM call replaces: intent classification, format detection,
    # document reference detection, follow-up detection, entity extraction
    # ═══════════════════════════════════════════════════════════════════════════
    await emit_progress(status_queue, "Understanding your query...", "Analyzing intent and entities")
    
    understanding = await understand_query(
        query=query,
        selected_doc_names=selected_doc_names,
        department=context_department or "",
        conversation_history=history,
    )
    
    # Emit status after understanding completes
    await emit_progress(status_queue, "Query analyzed", f"Intent: {understanding.intent}")
    
    # Extract understanding results
    intent = understanding.intent
    sub_intent = understanding.sub_intent
    confidence = understanding.confidence
    entities = understanding.entities
    
    # Use resolved query if follow-up with pronoun resolution
    if understanding.is_followup and understanding.resolved_query:
        original_query = query
        query = understanding.resolved_query
        logger.info("query_resolved", original=original_query, resolved=query)
    
    # Use enriched query for better retrieval
    enriched_query = understanding.enriched_query

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 1.05: B4 — Clarification path for very low-confidence queries
    # Only triggers when confidence < 35% AND no docs/views pre-selected.
    # General/greeting intents are excluded — they are always valid.
    # Full try/except — any failure falls through to normal routing.
    # ═══════════════════════════════════════════════════════════════════════════
    try:
        if (
            confidence < 0.35 and
            not context_doc_ids and not context_doc_id and not db_view_ids and
            intent not in ("general", "greeting", "chitchat", "doc_list")
        ):
            logger.info("b4_clarification_triggered", confidence=confidence, intent=intent)
            return {
                "intent": "clarification",
                "confidence": confidence,
                "answer": (
                    "I'm not sure what you're looking for — could you clarify?\n\n"
                    "**Try one of these:**\n"
                    "- Select a document from the **[+ Files]** panel and ask about it\n"
                    "- Ask a specific question about policies, data, or reports\n"
                    "- Rephrase with more detail (e.g. 'Show me ADCB open defects')"
                ),
                "clarification_options": [
                    "Search in documents",
                    "Query analytics data",
                    "Generate content",
                    "General question",
                ],
                "sources": [],
                "followups": [],
                "cost_usd": understanding.cost_usd,
                "engine": "clarification",
            }
    except Exception as _e:
        logger.warning("b4_clarification_skipped", error=str(_e))

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 1.1: COREFERENCE RESOLUTION + ENTITY TRACKING (A2 / A4)
    # Both wrapped in try/except — any failure leaves query and context unchanged
    # ═══════════════════════════════════════════════════════════════════════════
    _entity_context: dict = {}

    if history:
        # A2: Resolve pronouns / references using conversation history
        try:
            from ..core.coreference_resolver import resolve_coreferences as _resolve_coreferences
            _coref_query, _coref_resolved = await _resolve_coreferences(query, history)
            if _coref_resolved:
                logger.info("coreference_resolved",
                            original=query[:60], resolved=_coref_query[:60])
                query = _coref_query
        except Exception as _e:
            logger.warning("coreference_resolution_skipped", error=str(_e))

        # A4: Extract entity context from history for richer downstream retrieval
        try:
            from ..core.conversation_memory import extract_key_entities as _extract_key_entities
            _entity_context, _ = await _extract_key_entities(history)
            if _entity_context:
                logger.info("entity_context_extracted",
                            docs=len(_entity_context.get("documents_mentioned", [])),
                            topics=len(_entity_context.get("topics", [])))
        except Exception as _e:
            logger.warning("entity_extraction_skipped", error=str(_e))

    logger.info(
        "unified_query_understanding",
        original_query=query[:50],
        enriched_query=enriched_query[:100],
        intent=intent,
        sub_intent=sub_intent,
        confidence=confidence,
        output_format=understanding.output_format,
        is_followup=understanding.is_followup,
        references_selected=understanding.references_selected_docs,
        from_cache=understanding.from_cache,
        selected_doc_names=selected_doc_names,
    )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 1.5: Handle "selected document" reference when none selected
    # Check for documents OR database views - either counts as "selection"
    # EXCEPTION: If user mentions a document BY NAME (document_keywords), proceed
    # with lookup instead of showing error - the document engine will find it
    # ═══════════════════════════════════════════════════════════════════════════
    document_keywords = understanding.entities.get("document_keywords", [])
    has_document_name = bool(document_keywords)
    
    if understanding.references_selected_docs and not context_doc_ids and not context_doc_id and not db_view_ids:
        # If user mentioned a document by name, proceed with lookup instead of erroring
        if has_document_name:
            logger.info("references_selected_docs_but_has_name", 
                       keywords=document_keywords, 
                       query=query[:50])
            # Continue processing - the document engine will find the document by name
        else:
            # True "selected document" reference with no selection - show error
            return {
                "intent": intent,
                "confidence": confidence,
                "answer": """I understand you're asking about a selected source, but **no documents or database views are currently selected**.

**To select sources:**
1. Click the **[+ Files]** button below the chat input
2. Select document(s) from the **Documents** tab OR database views from the **Database** tab
3. Then ask your question again

Once you select sources, I'll focus my answers on those specific files or database views.

_Tip: You can also ask about a document by name, like "Tell me about the PNB-RFQ document"_""",
                "sources": [],
                "followups": [],
                "cost_usd": understanding.cost_usd,
                "engine": "document",
            }
    
    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 1.6: SEMANTIC CACHE CHECK (Phase 16)
    # Check for cached response from semantically similar queries
    # ═══════════════════════════════════════════════════════════════════════════
    await emit_progress(status_queue, "Checking response cache...")
    
    semantic_cache = get_semantic_cache()

    # Cache scope: a cached answer is only reused for the SAME user with the SAME
    # permissions and the same department filter. The cache check runs BEFORE the
    # permission-filtered search, so without this an answer built from a
    # Confidential document could be returned to a user who may not see it.
    _cache_user_id = str(getattr(user, "user_id", None) or getattr(user, "id", None) or "")
    _cache_perm_depts = ",".join(sorted(str(d) for d in (getattr(user, "permitted_departments", None) or [])))
    _cache_perm_levels = ",".join(sorted(str(l) for l in (getattr(user, "permitted_levels", None) or [])))
    _cache_scope = (
        f"{context_department or ''}|user:{_cache_user_id}"
        f"|depts:{_cache_perm_depts}|levels:{_cache_perm_levels}"
    )
    cache_hit = None
    
    # Get embedding from understanding if available, otherwise generate it
    query_embedding = getattr(understanding, "embedding", None)
    if query_embedding is None:
        # Generate embedding for cache lookup
        try:
            from .document_engine import embed_query
            query_embedding = await embed_query(query)
            logger.info("cache_embedding_generated", dims=len(query_embedding) if query_embedding else 0)
        except Exception as e:
            logger.warning("cache_embedding_failed", error=str(e))
            query_embedding = None
    
    # Try cache lookup (skip for file generation intents, DB view queries, and database source_filter)
    # DB queries must never be cached — data changes and cache key doesn't include view IDs
    _skip_cache = (
        bool(db_view_ids) or
        source_filter == "database" or
        intent in ["export", "download", "file", "excel", "pdf", "word"]
    )
    logger.info("cache_lookup_attempt", has_embedding=bool(query_embedding), intent=intent, skip_cache=_skip_cache)
    if query_embedding and not _skip_cache:
        cache_hit = await semantic_cache.get(
            query=query,
            query_embedding=query_embedding,
            department=_cache_scope,  # user + permissions + dept filter (was: dropdown dept only)
            doc_ids=context_doc_ids,
        )
        
        if cache_hit:
            logger.info(
                "semantic_cache_hit",
                query=query[:50],
                hit_count=cache_hit.hit_count,
            )
            # Return cached response with cache metadata
            cached_result = cache_hit.response.copy()
            cached_result["from_cache"] = True
            cached_result["cache_hit_count"] = cache_hit.hit_count
            cached_result["cost_usd"] = 0.0  # No LLM cost on cache hit
            
            # ENTERPRISE: Add cache age and transparency info
            cache_age_seconds = int(time.time() - cache_hit.created_at)
            cached_result["cache_age_seconds"] = cache_age_seconds
            
            # Add cache notice to response for very old cached entries (> 30 min)
            if cache_age_seconds > 1800:  # 30 minutes
                cache_age_min = cache_age_seconds // 60
                original_answer = cached_result.get("answer", "")
                cached_result["cache_notice"] = (
                    f"ℹ️ This response was cached {cache_age_min} minutes ago. "
                    f"For the most current information, please rephrase your question."
                )
                logger.info(
                    "cache_hit_stale",
                    query=query[:50],
                    age_minutes=cache_age_min,
                )
            
            return cached_result
    
    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 1.7: DOCUMENT LIST REQUEST DETECTION
    # Handle "show all documents", "list uploaded documents", etc.
    # Returns formatted list based on user's access rights
    # ═══════════════════════════════════════════════════════════════════════════
    # Skip doc-list detection when user has already selected specific documents/views —
    # in that case, always search the selected content, never show the global list.
    if _is_document_list_request(query) and not context_doc_ids and not context_doc_id and not db_view_ids:
        logger.info("document_list_request_detected", query=query[:50])
        doc_list_response = await _handle_document_list_request(
            query=query,
            user=user,
            db=db,
            department=context_department,
        )
        return {
            "intent": "doc_list",
            "confidence": 0.95,
            "answer": doc_list_response,
            "sources": [],
            "followups": [
                "Tell me about a specific document",
                "Filter documents by department",
                "Search for documents by name",
            ],
            "cost_usd": 0.0,  # No LLM cost for list
            "engine": "document_list",
        }
    
    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 1.8: AGENTIC REASONING FOR COMPLEX / COMPUTATIONAL QUERIES (B1)
    # Semantic cache was already checked (STEP 1.6) — this path is cache-safe.
    # Doc-list requests already returned (STEP 1.7) — routing is not bypassed.
    # Full try/except — any failure falls through to standard routing unchanged.
    # ═══════════════════════════════════════════════════════════════════════════
    try:
        from ..core.agentic_reasoning import (
            should_use_agentic_reasoning as _should_use_agentic,
            run_agentic_reasoning as _run_agentic_reasoning,
            analyze_query_complexity as _analyze_complexity,
            QueryComplexity as _QueryComplexity,
        )
        if _should_use_agentic(query, intent) and not context_doc_ids and not context_doc_id:
            _complexity, _ = await _analyze_complexity(query)
            if _complexity in (_QueryComplexity.COMPLEX, _QueryComplexity.COMPUTATIONAL):
                logger.info("agentic_reasoning_triggered",
                            query=query[:60], complexity=_complexity.value)

                # search_fn mirrors the pattern used inside document_query
                async def _agentic_search_fn(q: str) -> list[dict]:
                    try:
                        from .document_engine import embed_query as _embed_query
                        from ..core.hybrid_search import hybrid_search_with_fusion as _hsf
                        _emb = await _embed_query(q)
                        return await _hsf(
                            query=q,
                            query_embedding=_emb,
                            department_filter=user.permitted_departments,
                            access_level_filter=user.permitted_levels,
                            top_k=8,
                        )
                    except Exception:
                        return []

                _agent_result = await _run_agentic_reasoning(
                    query=query,
                    search_fn=_agentic_search_fn,
                )

                if _agent_result and _agent_result.answer and len(_agent_result.answer.strip()) > 50:
                    logger.info("agentic_reasoning_succeeded",
                                steps=_agent_result.steps_taken,
                                confidence=_agent_result.confidence)
                    return {
                        "intent": intent,
                        "confidence": min(confidence, _agent_result.confidence),
                        "answer": _agent_result.answer,
                        "sources": [],
                        "followups": [],
                        "cost_usd": understanding.cost_usd,
                        "engine": "agentic",
                        "agentic_trace": _agent_result.reasoning_trace,
                        "steps_taken": _agent_result.steps_taken,
                    }
    except Exception as _e:
        logger.warning("agentic_reasoning_skipped", error=str(_e))

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 2: Determine output format (from LLM understanding or auto-detect)
    # ═══════════════════════════════════════════════════════════════════════════
    if output_format == "auto":
        # Use LLM-detected format
        output_format = understanding.output_format
    
    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 2.5: Override intent when user has explicitly selected documents
    # If user selected specific documents, ALWAYS route to document engine
    # regardless of what intent classifier says
    # ═══════════════════════════════════════════════════════════════════════════
    if context_doc_ids or context_doc_id:
        # User explicitly selected document(s) - force document engine
        if intent not in ["document", "policy", "procedure", "faq", "summary", 
                          "comparison", "doc_summarise", "doc_compare", "doc_qa", 
                          "doc_list", "doc_extract", "doc_gap"]:
            logger.info(
                "intent_override_for_selected_docs",
                original_intent=intent,
                doc_ids=context_doc_ids or context_doc_id,
            )
            intent = "doc_qa"  # Override to document Q&A
        
    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 3: Route to engine based on intent
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Get quality indicator - helps frontend show confidence level
    quality_value = understanding.quality.value if hasattr(understanding, 'quality') else "llm_full"
    
    # Get quality warning if fallback was used
    quality_warning = getattr(understanding, 'quality_warning', None)
    timeout_fallback = getattr(understanding, 'timeout_fallback', False)
    
    # Add low confidence warning if needed
    if confidence < 0.50 and not quality_warning:
        quality_warning = "Low confidence response. Results may not be fully accurate."
    
    result = {
        "intent": intent,
        "sub_intent": sub_intent,
        "confidence": confidence,
        "sources": [],
        "followups": [],
        "cost_usd": understanding.cost_usd,
        "entities": entities,
        "output_format": output_format,
        "is_followup": understanding.is_followup,
        "references_selected_docs": understanding.references_selected_docs,
        # Query understanding display (like Copilot's "User wants to...")
        "understood_as": enriched_query if enriched_query != query else None,
        # Store understanding object for memory updates
        "understanding": understanding,
        # Enhanced fields
        "quality": quality_value,
        "quality_warning": quality_warning,  # User-facing warning if any
        "timeout_fallback": timeout_fallback,  # True if LLM timed out
        "complexity_score": getattr(understanding, 'complexity_score', 0.0),
        "complexity_factors": getattr(understanding, 'complexity_factors', []),
        "secondary_intent": getattr(understanding, 'secondary_intent', None),
        "secondary_output_format": getattr(understanding, 'secondary_output_format', None),
        "chained": getattr(understanding, 'chained', False),
        "temporal_start": understanding.temporal_start.isoformat() if understanding.temporal_start else None,
        "temporal_end": understanding.temporal_end.isoformat() if understanding.temporal_end else None,
    }

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 3.0: DATABASE ENGINE ROUTING (when user selects database source)
    # Route to dedicated Database Query Engine when user selects database views
    # This is a HARD ROUTE - if db_view_ids is set, we ONLY use database engine
    # ═══════════════════════════════════════════════════════════════════════════
    if db_view_ids:
        await emit_progress(status_queue, "Querying database...", "Executing SQL query")
        
        logger.info(
            "db_engine_hard_route",
            db_view_ids=db_view_ids,
            source_filter=source_filter,
            query=query[:60],
        )
        try:
            from .database_query_engine import DatabaseQueryEngine, build_database_context

            # Build database context from selected views
            db_context = build_database_context(
                db_view_ids=db_view_ids,
                department=context_department,
                user=user,
                db=db,
            )
            
            if db_context and db_context.views:
                logger.info(
                    "database_engine_routing",
                    view_count=len(db_context.views),
                    view_names=[v.view_name for v in db_context.views],
                    query=query[:50],
                )
                
                # Route to Database Query Engine
                db_engine = DatabaseQueryEngine(db)
                db_payload = await db_engine.query(
                    question=enriched_query,
                    db_context=db_context,
                    user=user,
                )
                
                # Use the LLM-generated answer from payload
                answer = db_payload.answer or db_payload.summary_text or \
                         f"Found {db_payload.row_count} records from database."
                
                # Build sources list from ViewInfo objects
                sources = [{
                    "doc_id": f"db_view:{view.view_id}",
                    "doc_name": view.display_name or view.view_name,
                    "section": db_payload.source_view,
                    "confidence": db_payload.confidence,
                    "summary": f"Database query: {db_payload.row_count} rows",
                    "access_level": db_payload.access_level,
                } for view in db_context.views]
                
                result.update({
                    "answer": answer,
                    "engine": "database",
                    "intent": db_payload.intent,
                    "confidence": db_payload.confidence,
                    "database_response": db_payload.model_dump() if hasattr(db_payload, 'model_dump') else db_payload.__dict__,
                    "sources": sources,
                    "sql_executed": db_payload.sql_executed or db_payload.sql_used,
                    "audit_id": db_payload.audit_id,
                })
                
                # IMPORTANT: Return early - Database engine handled the query
                # Do NOT fall through to document RAG
                return result
            else:
                # No valid views found - return error, don't fall back to documents
                return {
                    **result,
                    "answer": "The selected database view(s) could not be loaded. Please check if the views are still registered and active.",
                    "engine": "database",
                    "error": "No valid views found",
                }
                
        except ImportError as e:
            logger.warning("database_engine_not_available", error=str(e))
            return {
                **result,
                "answer": "Database query engine is not available. Please contact support.",
                "engine": "database",
                "error": str(e),
            }
        except Exception as e:
            logger.error("database_engine_error", error=str(e), exc_info=True)
            # Return database error - don't fall back to document RAG
            return {
                **result,
                "answer": f"An error occurred while querying the database: {str(e)}",
                "engine": "database",
                "error": str(e),
            }

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 3.1: EXCEL ENGINE ROUTING (highest priority when Excel files selected)
    # Route to dedicated Excel Query Engine when user selects Excel files
    # ═══════════════════════════════════════════════════════════════════════════
    doc_ids_to_check = context_doc_ids or ([context_doc_id] if context_doc_id else [])
    excel_context = None
    
    if doc_ids_to_check:
        # Build Excel context - returns None if no Excel files in selection
        excel_context = build_excel_context(doc_ids_to_check, db)
        
        if excel_context and excel_context.doc_ids:
            await emit_progress(status_queue, "Processing Excel data...", f"Analyzing {', '.join(excel_context.doc_names[:2])}")
            
            logger.info(
                "excel_engine_routing",
                doc_ids=excel_context.doc_ids,
                doc_names=excel_context.doc_names,
                query=query[:50],
            )
            
            try:
                # Route to Excel Query Engine
                # IMPORTANT: Use original query, not enriched_query -
                # Excel engine has its own ID detection that needs raw query
                excel_engine = ExcelQueryEngine(db)
                excel_payload = await excel_engine.query(
                    question=query,
                    excel_context=excel_context,
                    sheet_filter=excel_sheet_filter,
                    user=user,
                )
                
                # Build response from Excel payload
                answer = excel_payload.insights[0] if excel_payload.insights else \
                         f"Found {excel_payload.row_count} records in the Excel file."
                
                result.update({
                    "answer": answer,
                    "engine": "excel",
                    "confidence": 0.95,
                    "excel_response": excel_payload.model_dump() if hasattr(excel_payload, 'model_dump') else excel_payload.__dict__,
                    "sources": [{
                        "doc_id": doc_id,
                        "doc_name": doc_name,
                        "section": excel_payload.source_view,
                        "confidence": 0.95,
                        "summary": f"Excel data: {excel_payload.row_count} rows",
                        "access_level": "L1",
                    } for doc_id, doc_name in zip(excel_context.doc_ids, excel_context.doc_names)],
                })
                
                # Return early - Excel engine handled the query
                return result
                
            except Exception as e:
                logger.error("excel_engine_error", error=str(e))
                # Fall through to document engine on error

    # ═══════════════════════════════════════════════════════════════════════════
    # STEP 3.3: DOCUMENT TRANSFORMATION (convert to HTML/Markdown/JSON)
    # Handle "convert to HTML", "render as markdown", "format as JSON" requests
    # ═══════════════════════════════════════════════════════════════════════════
    is_transform = getattr(understanding, 'is_transform', False) or sub_intent == "transform"
    logger.info("transform_check_debug",
                is_transform=is_transform,
                understanding_is_transform=getattr(understanding, 'is_transform', False),
                sub_intent=sub_intent,
                output_format=understanding.output_format,
                context_doc_ids=context_doc_ids,
                context_doc_id=context_doc_id,
                has_context_docs=bool(context_doc_ids or context_doc_id))
    if is_transform and (context_doc_ids or context_doc_id):
        try:
            transform_result = await _handle_document_transform(
                query=query,
                format_type=understanding.output_format,
                context_doc_id=context_doc_id,
                context_doc_ids=context_doc_ids,
                user=user,
                db=db,
            )
            result.update(transform_result)
            result["engine"] = "transform"
            result["intent"] = "transform"
            return result
        except Exception as e:
            logger.error("transform_engine_error", error=str(e))
            # Fall through to document engine on error

    try:
        # Check for web search FIRST (RBI, SEBI, market data queries)
        if False:  # DISABLED: hardcoded Feb-2024 banking data, intercepts document questions
            # Web Search - for banking/financial web queries
            engine_result = await web_query(
                query=enriched_query,  # Use LLM-enriched query
                user=user,
            )
            result.update(engine_result)
            result["engine"] = "web"

        elif intent in [
            "document", "policy", "procedure", "faq", "summary", "comparison",
            "doc_summarise", "doc_compare", "doc_qa", "doc_list", "doc_extract",
            "doc_gap", "keyword_search",  # keyword_search: short bare-term searches
        ]:
            # Document Intelligence (RAG)
            # Use sub_intent for specific behaviors (extract, summary, etc.)
            # Also pass through query understanding intents directly if they're document-related
            if intent in ["summary", "doc_summarise"]:
                doc_intent = "summary"
            elif intent in ["comparison", "doc_compare"]:
                doc_intent = "comparison"
            elif intent == "keyword_search":
                doc_intent = "keyword_search"
            elif sub_intent in ["extract", "summary", "comparison", "extraction", "qa"]:
                doc_intent = sub_intent
            else:
                doc_intent = "doc_qa"

            await emit_progress(status_queue, "Searching knowledge base...", "Finding relevant documents")

            engine_result = await document_query(
                query=enriched_query,  # Use LLM-enriched query for better RAG retrieval
                user=user,
                db=db,
                context_doc_id=context_doc_id,
                context_doc_ids=context_doc_ids,
                context_department=context_department,
                intent=doc_intent,
                conversation_history=history,
                raw_query=query,  # original query for discovery metadata/phrase matching
                discovery_topic=getattr(understanding, 'search_topic', None),
                document_keywords=entities.get("document_keywords", []) if entities else [],  # NEW: LLM-extracted doc title keywords
                status_queue=status_queue,  # Pass through for granular progress
            )
            result.update(engine_result)
            result["engine"] = "document"

            # ── Excel redirect: document_query detected all-Excel context ────────
            # document_query cannot RAG-search Excel files (no text chunks in Qdrant).
            # It returns _redirect_to_excel=True; we re-route to ExcelQueryEngine.
            if engine_result.get("_redirect_to_excel"):
                _redir_doc_ids = context_doc_ids or ([context_doc_id] if context_doc_id else [])
                try:
                    _redir_ctx = build_excel_context(_redir_doc_ids, db)
                    if _redir_ctx and _redir_ctx.doc_ids:
                        _redir_engine = ExcelQueryEngine(db)
                        _redir_payload = await _redir_engine.query(
                            question=query,
                            excel_context=_redir_ctx,
                            sheet_filter=excel_sheet_filter,
                            user=user,
                        )
                        _redir_answer = (
                            _redir_payload.insights[0]
                            if _redir_payload.insights
                            else f"Found {_redir_payload.row_count} records in {_redir_ctx.doc_names[0]}."
                        )
                        result.update({
                            "answer": _redir_answer,
                            "engine": "excel",
                            "confidence": 0.95,
                            "_redirect_to_excel": None,
                            "excel_response": (
                                _redir_payload.model_dump()
                                if hasattr(_redir_payload, "model_dump")
                                else _redir_payload.__dict__
                            ),
                            "sources": [
                                {
                                    "doc_id": did,
                                    "doc_name": dname,
                                    "section": _redir_payload.source_view,
                                    "confidence": 0.95,
                                    "summary": f"Excel data: {_redir_payload.row_count} rows",
                                    "access_level": "L1",
                                }
                                for did, dname in zip(_redir_ctx.doc_ids, _redir_ctx.doc_names)
                            ],
                        })
                        logger.info("excel_redirect_success",
                                    doc_ids=_redir_ctx.doc_ids, query=query[:60])
                except Exception as _re:
                    logger.warning("excel_redirect_failed", error=str(_re))
                    result["answer"] = (
                        "This is an Excel file. Please ask a specific question about its data "
                        "such as totals, comparisons, or specific record lookups."
                    )
                    result["_redirect_to_excel"] = None

            # ── Excel auto-query on keyword_search ──────────────────────────────
            # When keyword search finds an Excel file, immediately query its
            # contents rather than showing a discovery card.
            # Only triggers when no file was pre-selected (keyword discovery path).
            if doc_intent == "keyword_search" and not context_doc_ids and not context_doc_id:
                _kw_sources = engine_result.get("sources", [])
                _excel_doc_ids = [
                    s["doc_id"] for s in _kw_sources
                    if s.get("doc_id") and (
                        str(s.get("doc_name", "")).lower().endswith((".xlsx", ".xls", ".xlsm", ".xlsb"))
                    )
                ]
                if _excel_doc_ids:
                    try:
                        _excel_ctx = build_excel_context(_excel_doc_ids, db)
                        if _excel_ctx and _excel_ctx.doc_ids:
                            logger.info(
                                "keyword_search_excel_auto_query",
                                query=query[:60],
                                doc_ids=_excel_ctx.doc_ids,
                                doc_names=_excel_ctx.doc_names,
                            )
                            _excel_engine = ExcelQueryEngine(db)
                            _excel_payload = await _excel_engine.query(
                                question=query,
                                excel_context=_excel_ctx,
                                sheet_filter=excel_sheet_filter,
                                user=user,
                            )
                            _excel_answer = (
                                _excel_payload.insights[0]
                                if _excel_payload.insights
                                else f"Found {_excel_payload.row_count} records in {_excel_ctx.doc_names[0]}."
                            )
                            result.update({
                                "answer": _excel_answer,
                                "engine": "excel",
                                "confidence": 0.95,
                                "excel_response": (
                                    _excel_payload.model_dump()
                                    if hasattr(_excel_payload, "model_dump")
                                    else _excel_payload.__dict__
                                ),
                                "sources": [
                                    {
                                        "doc_id": did,
                                        "doc_name": dname,
                                        "section": _excel_payload.source_view,
                                        "confidence": 0.95,
                                        "summary": f"Excel data: {_excel_payload.row_count} rows",
                                        "access_level": "L1",
                                    }
                                    for did, dname in zip(_excel_ctx.doc_ids, _excel_ctx.doc_names)
                                ],
                            })
                    except Exception as _xe:
                        logger.warning("keyword_search_excel_auto_query_failed", error=str(_xe))
                        # Keep the discovery-card result already in result{}

        elif intent in ["analytics", "data", "metrics", "forecast", "chart"]:
            # Data Analytics
            engine_result = await analytics_query(
                query=enriched_query,  # Use LLM-enriched query
                user=user,
                db=db,
                conversation_history=history,
            )
            result.update(engine_result)
            result["engine"] = "analytics"

        elif intent in ["generate", "write", "create", "draft"]:
            # Content Generation
            engine_result = await generation_query(
                query=enriched_query,  # Use LLM-enriched query
                user=user,
                db=db,
                conversation_history=history,
            )
            result.update(engine_result)
            result["engine"] = "generation"

        elif intent in ["export", "download", "file", "excel", "pdf", "word"]:
            # File Generation
            engine_result = await file_query(
                query=enriched_query,  # Use LLM-enriched query
                user=user,
                db=db,
                output_format=output_format,
                conversation_history=history,
            )
            result.update(engine_result)
            result["engine"] = "file"

        else:
            # ── "All" mode fallback: try document engine before giving up ────
            # When source_filter='auto' (All button), an unrecognised intent
            # (general / unclassified) should still search the knowledge base.
            # Short bare-keyword queries ("PNB", "SBI revenue", "ADCB policy")
            # often land here because the LLM picks 'general' or 'analytics'
            # for entity names.  We attempt document_query first; if it comes
            # back empty we fall through to the general assistant.
            _tried_doc_fallback = False
            if source_filter in ("auto", "all") and not context_doc_ids and not context_doc_id:
                _query_words = [w for w in query.strip().split() if w.lower() not in {
                    "hi","hello","hey","thanks","thank","bye","goodbye","what","who",
                    "can","you","do","are","is","the","a","an","me","my","please",
                }]
                _is_short_keyword = len(_query_words) <= 4
                _is_general_greeting = intent == "general" and len(query.strip().split()) <= 2

                if not _is_general_greeting:
                    try:
                        _tried_doc_fallback = True
                        engine_result = await document_query(
                            query=enriched_query,
                            user=user,
                            db=db,
                            context_doc_id=None,
                            context_doc_ids=None,
                            context_department=context_department,
                            intent="keyword_search" if _is_short_keyword else "doc_qa",
                            conversation_history=history,
                            raw_query=query,  # original for discovery metadata matching
                            status_queue=status_queue,  # Pass through for granular progress
                        )
                        # Only use doc result if it actually found something
                        _has_answer = bool(
                            engine_result.get("answer") or
                            engine_result.get("doc_candidates") or
                            engine_result.get("sources")
                        )
                        _ans_lower = engine_result.get("answer", "").lower()
                        _is_no_results = (
                            engine_result.get("answer", "").startswith("I searched") or
                            "couldn't find" in _ans_lower or
                            "no results" in _ans_lower or
                            "no documents found" in _ans_lower or
                            "no matching documents" in _ans_lower  # _NO_RESULTS_TEMPLATE
                        )
                        if _has_answer and not _is_no_results:
                            result.update(engine_result)
                            result["engine"] = "document"
                            logger.info(
                                "all_mode_doc_fallback_success",
                                intent=intent,
                                query=query[:60],
                            )
                        else:
                            _tried_doc_fallback = False  # fall through to general
                    except Exception as _fe:
                        logger.warning("all_mode_doc_fallback_failed", error=str(_fe))
                        _tried_doc_fallback = False

            if not _tried_doc_fallback:
                # ═══════════════════════════════════════════════════════════════════════════
                # ENHANCEMENT: Anti-hallucination safeguard for document-related queries
                # If the intent suggests document content was expected but not found,
                # return a proper "not found" message instead of generating generic content.
                # This prevents hallucination of "industry standard" or "best practices" content.
                # ═══════════════════════════════════════════════════════════════════════════
                _doc_related_intents = {"doc_qa", "doc_summarise", "doc_extract", "doc_compare", 
                                         "policy", "procedure", "guidelines", "compliance"}
                _doc_keywords = {"policy", "procedure", "guidelines", "code of", "ethics", 
                                 "leave", "manual", "handbook", "srs", "document", "rules"}
                _query_lower = query.lower()
                _is_doc_related = (
                    intent in _doc_related_intents or
                    any(kw in _query_lower for kw in _doc_keywords)
                )
                
                if _is_doc_related:
                    # Document content was expected but not found - return proper "not found" message
                    # Do NOT generate generic content as this would be hallucination
                    logger.info("doc_related_no_results_anti_hallucination", 
                               query=query[:60], intent=intent)
                    result["answer"] = f"""<h2><strong>Information Not Found</strong></h2>

<p>I could not find specific information about <strong>"{query[:80]}"</strong> in the available documents.</p>

<h3><strong>Possible Reasons</strong></h3>
<ul>
  <li>The relevant document may not be uploaded to the knowledge base</li>
  <li>The document may need to be reprocessed (reindexed)</li>
  <li>Try rephrasing your question with different keywords</li>
</ul>

<h3><strong>Suggested Actions</strong></h3>
<ul>
  <li>📤 <strong>Upload the document</strong> if you have access to it</li>
  <li>🔍 <strong>Try searching</strong> with different terms (e.g., "leave" instead of "vacation")</li>
  <li>📧 <strong>Contact your administrator</strong> to check document availability</li>
</ul>

<hr>
<p>📌 <em>I only provide information from verified documents - I do not generate content that isn't in my knowledge base.</em></p>"""
                    result["engine"] = "document"
                    result["low_confidence"] = True
                    result["i_dont_know"] = True
                else:
                    # General/greeting/capability query - safe to use intelligent response
                    result["answer"] = await _intelligent_general_response(enriched_query, user, history, conversation_id)
                    result["engine"] = "general"

    except Exception as e:
        logger.exception("engine_error", error=str(e), intent=intent)
        result["answer"] = f"I apologize, but I encountered an error: {str(e)}"
        result["engine"] = "error"

    # Step 4: Simple quality heuristics (no AI call)
    if result.get("answer") and result["engine"] != "error":
        result["quality_score"] = confidence
        result["needs_clarification"] = result.get("low_confidence", False)

    # Step 5: Generate follow-up suggestions (LLM-based, response-specific)
    if result.get("answer") and result["engine"] not in ["error", "clarification"]:
        llm_followups = await _generate_followups_llm(query, result["answer"], result.get("sources"))
        if llm_followups:
            result["followups"] = llm_followups
        else:
            # Fallback to heuristic if LLM returns nothing
            topic_context = _extract_topic_for_followups(query, history, result.get("sources", []))
            result["followups"] = _generate_followups(query, intent, result["answer"], result.get("sources"), topic_context)
        logger.info("followups_in_result", followups=result.get("followups", []))
    else:
        logger.debug("followups_skipped", has_answer=bool(result.get("answer")), engine=result.get("engine"))

    # ═══════════════════════════════════════════════════════════════════════════
    # Step 5.5: STORE IN SEMANTIC CACHE (Phase 16)
    # Cache successful responses for future similar queries
    # ═══════════════════════════════════════════════════════════════════════════
    logger.info("cache_store_check", 
                has_embedding=bool(query_embedding),
                has_answer=bool(result.get("answer")),
                engine=result.get("engine"),
                low_conf=result.get("low_confidence", False),
                i_dont_know=result.get("i_dont_know", False))
    if query_embedding and result.get("answer") and result["engine"] not in ["error", "clarification"]:
        # Don't cache low-confidence or "I don't know" responses
        if not result.get("low_confidence") and not result.get("i_dont_know"):
            try:
                # Calculate latency so far for cache savings tracking
                latency_ms = int((time.time() - query_start_time) * 1000)
                
                # Store in cache
                await semantic_cache.put(
                    query=query,
                    query_embedding=query_embedding,
                    response=result,
                    department=_cache_scope,  # user + permissions + dept filter (was: dropdown dept only)
                    doc_ids=context_doc_ids,
                    latency_ms=latency_ms,
                    cost_usd=result.get("cost_usd", 0.0),
                )
                logger.debug("semantic_cache_put", query=query[:50], latency_ms=latency_ms)
            except Exception as e:
                logger.debug("semantic_cache_put_failed", error=str(e))

    # ═══════════════════════════════════════════════════════════════════════════
    # ENTERPRISE: Add LLM Fallback Warning to Result
    # If a fallback provider was used, add warning to the result for user visibility
    # ═══════════════════════════════════════════════════════════════════════════
    fallback_info = get_fallback_info()
    if fallback_info.get('used_fallback'):
        result['fallback_warning'] = fallback_info.get('warning')
        result['actual_provider'] = fallback_info.get('actual_provider')
        logger.info(
            "llm_fallback_in_result",
            primary=fallback_info.get('primary_provider'),
            actual=fallback_info.get('actual_provider'),
            reason=fallback_info.get('fallback_reason'),
        )

    # ═══════════════════════════════════════════════════════════════════════════
    # Phase 13: Query Analytics Logging
    # ═══════════════════════════════════════════════════════════════════════════
    try:
        from ..core.query_analytics import (
            log_query,
            RESPONSE_TYPE_NORMAL,
            RESPONSE_TYPE_I_DONT_KNOW,
            RESPONSE_TYPE_LOW_CONFIDENCE,
            RESPONSE_TYPE_ERROR,
            RESPONSE_TYPE_AGENTIC,
        )
        
        # Calculate latency
        total_latency_ms = int((time.time() - query_start_time) * 1000)
        
        # Determine response type
        response_type = RESPONSE_TYPE_NORMAL
        if result.get("engine") == "error":
            response_type = RESPONSE_TYPE_ERROR
        elif result.get("i_dont_know"):
            response_type = RESPONSE_TYPE_I_DONT_KNOW
        elif result.get("low_confidence"):
            response_type = RESPONSE_TYPE_LOW_CONFIDENCE
        elif result.get("used_agentic"):
            response_type = RESPONSE_TYPE_AGENTIC
        
        # Extract doc IDs from sources
        docs_used = [s.get("doc_id") for s in result.get("sources", []) if s.get("doc_id")]
        
        # Log the query and get the log ID for feedback tracking
        query_log = log_query(
            db,
            query_text=query,
            user_id=getattr(user, "user_id", None),
            conversation_id=conversation_id,
            intent=intent,
            department=context_department or getattr(user, "department", None),
            retrieval_confidence=result.get("retrieval_confidence"),
            grounding_confidence=result.get("confidence_details", {}).get("grounding"),
            response_type=response_type,
            latency_ms=total_latency_ms,
            docs_used=docs_used if docs_used else None,
            chunks_retrieved=len(result.get("sources", [])),
            used_agentic=result.get("used_agentic", False),
            agentic_steps=result.get("agentic_steps", 0),
            tools_used=result.get("tools_used"),
            cost_usd=result.get("cost_usd", 0.0),
            was_rewritten=result.get("was_rewritten", False),
            rewritten_query=result.get("rewritten_query"),
        )
        
        # Add query_log_id to result for feedback tracking
        # Frontend can use this to submit thumbs up/down feedback
        result["query_log_id"] = query_log.id
        
    except Exception as e:
        # Don't fail the query if logging fails
        logger.warning("query_analytics_logging_failed", error=str(e))

    return result


async def _handle_document_transform(
    query: str,
    format_type: str,
    context_doc_id: str | None,
    context_doc_ids: list[str] | None,
    user,
    db,
) -> dict:
    """
    Handle document transformation requests (convert to HTML/Markdown/JSON).
    
    This function retrieves the full document content and converts it to
    the requested format using LLM-based transformation.
    
    Args:
        query: User's query (for context)
        format_type: Target format (html, markdown, json, text)
        context_doc_id: Single document ID
        context_doc_ids: List of document IDs
        user: Current user
        db: Database session
        
    Returns:
        dict with answer, sources, cost_usd
    """
    from ..core.hybrid_search import get_all_chunks_for_documents
    from ..core.llm_client import call_llm
    from ..db.models import Document
    
    # Get document IDs
    doc_ids = context_doc_ids if context_doc_ids else [context_doc_id] if context_doc_id else []
    
    if not doc_ids:
        return {
            "answer": "Please select a document to convert. Use the **[+ Files]** button to select documents.",
            "sources": [],
            "cost_usd": 0.0,
        }
    
    # Get document metadata
    docs = db.query(Document).filter(Document.doc_id.in_(doc_ids)).all()
    doc_names = [d.title for d in docs]
    
    logger.info("document_transform_start", 
                format_type=format_type, 
                doc_ids=doc_ids, 
                doc_names=doc_names)
    
    # Get all chunks from selected documents
    chunks = await get_all_chunks_for_documents(
        doc_ids=doc_ids,
        max_chunks_per_doc=100,  # Get more chunks for full document
    )
    
    if not chunks:
        return {
            "answer": f"""The selected document(s) have not been indexed yet.

**Document(s):** {', '.join(doc_names)}

**To fix:**
1. Go to **Documents** page
2. Find the document and click **Reprocess**""",
            "sources": [],
            "cost_usd": 0.0,
        }
    
    # Reconstruct document content from chunks (ordered by chunk_index if available)
    sorted_chunks = sorted(chunks, key=lambda c: (c.get("doc_id", ""), c.get("chunk_index", 0)))
    full_text = "\n\n".join([c.get("text", "") for c in sorted_chunks])
    
    # Limit text length to avoid context overflow
    max_chars = 50000  # ~12k tokens
    if len(full_text) > max_chars:
        full_text = full_text[:max_chars] + "\n\n[... Document truncated for length ...]"
    
    # Determine format and build prompt - STRICT/FAITHFUL mode to prevent hallucination
    format_instructions = {
        "html": """Convert the document to clean, semantic HTML.

CRITICAL RULES - YOU MUST FOLLOW THESE EXACTLY:
1. Use ONLY the text that appears in the source document - DO NOT invent, infer, or add ANY data
2. If text is unclear or garbled from OCR, preserve it as-is with a comment <!-- OCR unclear -->
3. DO NOT fill in missing values - if a field is empty in the source, leave it empty or mark as "[Not specified]"
4. DO NOT correct what looks like OCR errors - preserve the exact text
5. If you cannot determine a value from the source, use "[Unable to extract]"

HTML formatting:
- Use appropriate HTML5 tags (<article>, <section>, <header>, <h1>-<h6>, <p>, <ul>, <ol>, <li>, <table>, <tr>, <td>, <th>, <strong>, <em>)
- Preserve document structure (headings, lists, tables)
- Include a <style> block with basic professional styling
- Make tables responsive with proper styling
- Return ONLY the HTML code, no explanations""",
        
        "markdown": """Convert the document to clean Markdown format.

CRITICAL RULES - YOU MUST FOLLOW THESE EXACTLY:
1. Use ONLY the text that appears in the source document - DO NOT invent, infer, or add ANY data
2. If text is unclear or garbled from OCR, preserve it as-is with [?] marker
3. DO NOT fill in missing values - if a field is empty in the source, leave it empty or mark as "[Not specified]"
4. DO NOT correct what looks like OCR errors - preserve the exact text
5. If you cannot determine a value from the source, use "[Unable to extract]"

Markdown formatting:
- Use proper heading levels (# ## ### etc.)
- Format lists properly (- or 1. 2. 3.)
- Use | table | syntax | for tables
- Preserve emphasis (**bold**, *italic*)
- Return ONLY the Markdown content, no explanations""",
        
        "json": """Convert the document to structured JSON format.

CRITICAL RULES - YOU MUST FOLLOW THESE EXACTLY:
1. Use ONLY the text that appears in the source document - DO NOT invent, infer, or add ANY data
2. If text is unclear or garbled from OCR, use null or the garbled text with "_ocr_unclear": true
3. DO NOT fill in missing values - use null for empty fields
4. DO NOT correct what looks like OCR errors - preserve the exact text
5. If you cannot determine a value from the source, use null with "_unable_to_extract": true

JSON formatting:
- Extract key-value pairs, lists, and hierarchical data
- Create logical sections based on document structure
- Include metadata (title, sections, key_points)
- Return ONLY valid JSON, no explanations""",
    }
    
    # Default to markdown if format not recognized
    if format_type not in format_instructions:
        format_type = "markdown"
    
    system_prompt = f"""You are a FAITHFUL document format converter. Your task is to convert the provided document content to {format_type.upper()} format.

IMPORTANT: This document was extracted via OCR from a scanned PDF. The text may contain errors.
- You MUST use ONLY the exact text provided - DO NOT invent or infer any data
- If text appears garbled, preserve it exactly as given
- NEVER add information that is not explicitly in the source text
- If a value is missing, mark it as "[Not in source]" rather than guessing

{format_instructions[format_type]}

Document Source(s): {', '.join(doc_names)}"""

    user_prompt = f"""Convert this document to {format_type.upper()} format:

{full_text}"""

    # Build messages list for call_llm
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]

    # Call LLM for conversion
    response, cost = await call_llm(
        messages=messages,
        intent="doc_extract",  # Use extraction intent for larger token cap
        max_tokens=16000,  # Need room for full document conversion
    )
    
    # Wrap the response appropriately
    format_labels = {
        "html": "HTML",
        "markdown": "Markdown", 
        "json": "JSON",
    }
    
    # File extensions and MIME types for downloads
    file_extensions = {
        "html": "html",
        "markdown": "md",
        "json": "json",
    }
    mime_types = {
        "html": "text/html",
        "markdown": "text/markdown",
        "json": "application/json",
    }
    
    # Generate download filename from document name
    base_name = doc_names[0].rsplit('.', 1)[0] if doc_names else "document"
    download_filename = f"{base_name}_converted.{file_extensions.get(format_type, 'txt')}"
    
    answer = f"""### Document Converted to {format_labels.get(format_type, format_type.upper())}

**Source:** {', '.join(doc_names)}

> **Note:** This conversion is based on OCR-extracted text from a scanned document. Some values may contain OCR errors. Items marked with `[Not in source]` or `[Unable to extract]` indicate data that could not be reliably extracted.

```{format_type}
{response}
```

_Use the **Download** button below to save the converted file._"""

    logger.info("document_transform_complete",
                format_type=format_type,
                input_length=len(full_text),
                output_length=len(response))
    
    return {
        "answer": answer,
        "sources": [{
            "doc_id": doc_ids[0] if doc_ids else None,
            "doc_name": doc_names[0] if doc_names else "Document",
            "section": f"Full Document ({format_type.upper()} conversion)",
            "confidence": 1.0,
            "summary": f"Converted to {format_type.upper()} format",
            "access_level": docs[0].access_level if docs else "L1",
        }],
        "cost_usd": cost,
        # Downloadable file information
        "downloadable_file": {
            "content": response,
            "filename": download_filename,
            "mime_type": mime_types.get(format_type, "text/plain"),
            "format": format_type,
        },
    }


def _should_search_web(query: str) -> bool:
    """
    Detect if query should trigger web search for banking/financial info.
    
    Triggered by:
    - Explicit web search requests
    - Banking/financial terminology that suggests external info needed
    - RBI, SEBI, regulatory queries
    """
    query_lower = query.lower()
    
    # Explicit web search triggers - high priority
    web_triggers = [
        "search online", "search web", "search internet", "look up online",
        "find on web", "web search", "search banking sites", "search rbi",
        "what does rbi say", "what does sebi say", "current rate",
        "latest news", "market news", "banking news",
    ]
    if any(trigger in query_lower for trigger in web_triggers):
        return True
    
    # RBI/SEBI/Regulatory queries - these need external data
    rbi_sebi_triggers = [
        "rbi", "reserve bank", "sebi", "central bank",
        "repo rate", "reverse repo", "monetary policy", 
        "inflation rate", "wholesale price", "consumer price",
        "bank rate", "crr", "slr", "mclr", "npa",
        "forex rate", "exchange rate", "dollar rate", "rupee",
        "nifty", "sensex", "bse", "nse", "stock market today",
        "what is repo", "what is npa", "what is mclr", "what is inflation",
    ]
    if any(trigger in query_lower for trigger in rbi_sebi_triggers):
        return True
    
    return False


def _detect_output_format(query: str, intent: str) -> str:
    """Detect desired output format from query."""
    query_lower = query.lower()
    
    if any(w in query_lower for w in ["excel", "spreadsheet", "xlsx"]):
        return "excel"
    if any(w in query_lower for w in ["pdf", "report"]):
        return "pdf"
    if any(w in query_lower for w in ["word", "document", "docx"]):
        return "word"
    if any(w in query_lower for w in ["chart", "graph", "plot", "visualize"]):
        return "chart"
    
    return "chat"


# Import knowledge loader for enhanced prompts
from ..core.knowledge_loader import get_enhanced_system_prompt, get_conversational_rules


async def _intelligent_general_response(
    query: str,
    user,
    conversation_history: Optional[list] = None,
    conversation_id: str = None,
) -> str:
    """Generate intelligent response for general/unclassified queries using AI."""
    from ..core.llm_client import call_haiku, LLMMessage
    
    # Check for contextual greeting opportunity
    is_greeting = any(g in query.lower() for g in ["hi", "hello", "hey", "good morning", "good afternoon"])
    memory_context = ""
    
    if is_greeting and conversation_id:
        try:
            memory = get_conversation_memory(conversation_id)
            if memory.turn_count > 0:
                # Return user has history - personalized greeting
                context_parts = []
                if memory.topic_stack:
                    context_parts.append(f"Last topic: {memory.topic_stack[-1]}")
                if memory.selected_docs:
                    context_parts.append(f"Working with: {', '.join(memory.selected_docs[:2])}")
                if memory.last_intent:
                    context_parts.append(f"Last activity: {memory.last_intent}")
                
                if context_parts:
                    memory_context = f"\nUser's recent context: {'; '.join(context_parts)}"
        except Exception as e:
            logger.debug("memory_context_failed", error=str(e))
    
    # Build history context
    history_context = ""
    if conversation_history and len(conversation_history) > 0:
        recent = conversation_history[-3:]
        history_lines = [f"- {msg.get('role', 'user')}: {msg.get('content', '')[:100]}" for msg in recent]
        history_context = "Recent conversation:\n" + "\n".join(history_lines)
    
    # Build enhanced system prompt with knowledge
    system_prompt = get_enhanced_system_prompt(
        user_name=getattr(user, 'name', 'User'),
        user_role=getattr(user, 'role', 'User'),
        user_dept=getattr(user, 'department', 'General'),
        include_conversational_rules=True,
        include_response_guidelines=True,
    )
    
    user_prompt = f"""Query: "{query}"
{history_context}
{memory_context}

IMPORTANT: You do NOT have access to company-specific data without searching documents. 
If asked about specific company information, acknowledge this and suggest searching.

**Response Guidelines:**

For **returning user greetings** (if memory context is provided):
- Warmly welcome them back in 1-2 sentences
- Reference what they were working on: "Welcome back! I see you were exploring [topic]"
- Ask if they'd like to continue: "Would you like to continue where we left off?"

For **greetings** (hi, hello, thanks):
- Respond warmly in 1-2 sentences
- Briefly mention 2-3 things you can help with

For **capability questions** (what can you do):
- Use a clear bulleted list with **bold** category names
- Format: "I can help you with:" followed by bullet points
- Include icons/emoji for visual appeal

For **ambiguous questions** that need clarification:
- Ask ONE clear, specific clarifying question
- Offer 2-3 options in a numbered list
- Example: "Are you asking about: 1) X, 2) Y, or 3) Z?"

For **document-related questions** without access:
- Acknowledge you need to search documents
- Suggest rephrasing: "Try asking: '[specific question about documents]'"

**Formatting Rules:**
- Use **bold** for emphasis
- Use bullet points or numbered lists when presenting options
- Keep responses concise but well-structured
- Maximum 3-4 sentences for simple queries

**CRITICAL FORMATTING:**
- Use HTML <table> for ALL tables, NEVER markdown pipe tables
- Use <ul>/<li> for bullet lists
- Use <strong> for bold, <em> for italics
- Use <h2>/<h3> for headers"""

    try:
        response, cost = await call_haiku(
            messages=[
                LLMMessage(role="system", content=system_prompt),
                LLMMessage(role="user", content=user_prompt)
            ],
            max_tokens=500,
            temperature=0.7,
        )
        return response
    except Exception as e:
        logger.warning("intelligent_response_failed", error=str(e))
    
    # Fallback to template response (with memory context if available)
    welcome_msg = f"Welcome back, {getattr(user, 'name', 'there')}!" if conversation_id and get_conversation_memory(conversation_id).turn_count > 0 else f"Hello {getattr(user, 'name', 'there')}!"
    
    return f"""<h2><strong>👋 {welcome_msg}</strong></h2>

<p>I'm the <strong>EAIP Assistant</strong> — your intelligent enterprise companion.</p>

<h3><strong>What I Can Help With</strong></h3>
<table>
  <thead>
    <tr><th>Capability</th><th>Description</th></tr>
  </thead>
  <tbody>
    <tr><td>📄 Document Search</td><td>Find policies, procedures, FAQs, and documents</td></tr>
    <tr><td>📊 Data Analytics</td><td>Query data, create charts, generate forecasts</td></tr>
    <tr><td>✍️ Content Generation</td><td>Write test cases, letters, summaries, reports</td></tr>
    <tr><td>📁 File Export</td><td>Generate Excel, PDF, and Word documents</td></tr>
  </tbody>
</table>

<hr>
<p>💡 <em>What would you like help with today?</em></p>"""


async def _generate_followups_llm(query: str, answer: str, sources: list = None) -> list[str]:
    """
    Use Haiku to generate response-specific follow-up suggestions.
    Replaces keyword heuristics — chips are based on THIS answer, not document type.
    """
    from ..core.llm_client import call_haiku, call_llm, LLMMessage

    doc_context = ""
    if sources:
        doc_names = list(set(s.get("doc_name", "") for s in sources[:3] if s.get("doc_name")))
        if doc_names:
            doc_context = f"Document: {', '.join(doc_names)}"

    # Truncate answer to keep prompt small
    answer_snippet = answer[:600] if answer else ""

    prompt = f"""Generate 2-3 concise follow-up questions a user would naturally ask after this Q&A exchange.

User asked: {query}
Answer excerpt: {answer_snippet}
{doc_context}

Rules:
- Base questions ONLY on what the answer actually covers — no guessing
- Each question must be answerable from the same document
- Keep each question under 55 characters
- Return a JSON array only, e.g. ["Q1?", "Q2?"]
- If no meaningful follow-ups exist, return []"""

    try:
        messages = [LLMMessage(role="user", content=prompt)]
        response_text, _ = await call_llm(messages, intent="followup_suggestions", max_tokens=150, temperature=0.4)

        import json, re
        match = re.search(r'\[.*?\]', response_text, re.DOTALL)
        if match:
            followups = json.loads(match.group())
            return [f.strip() for f in followups if isinstance(f, str) and 5 < len(f) < 80][:3]
    except Exception as e:
        log.warning("llm_followup_generation_failed", error=str(e))

    return []


def _extract_topic_for_followups(query: str, conversation_history: list, sources: list) -> str:
    """
    Extract a concise topic string for contextual follow-ups.
    
    Priority:
    1. Document/scheme name from sources
    2. Key entity from query
    3. Topic from conversation history
    """
    import re
    
    # 1. Try to extract from sources - get the primary document/scheme name
    if sources:
        doc_names = [s.get("doc_name", "") for s in sources[:3] if s.get("doc_name")]
        for doc in doc_names:
            # Extract scheme/product name patterns
            # e.g., "SRS Sign Off Shishu Mudra STP" -> "Shishu Mudra"
            mudra_match = re.search(r'(Shishu|Kishor|Tarun)\s*Mudra', doc, re.IGNORECASE)
            if mudra_match:
                return mudra_match.group(0)
            
            # Extract product/scheme names
            scheme_match = re.search(r'([\w\s]+(?:Scheme|Product|Policy|Loan|Account))', doc, re.IGNORECASE)
            if scheme_match:
                return scheme_match.group(1).strip()[:40]
            
            # Use clean document name if short enough
            clean_doc = re.sub(r'(SRS|Sign Off|Sign-Off|_|-|\.xlsx?|\.pdf)', ' ', doc).strip()
            clean_doc = re.sub(r'\s*\(\d+\)\s*$', '', clean_doc).strip()  # strip trailing "(1)", "(2)" etc.
            clean_doc = ' '.join(clean_doc.split())  # Normalize whitespace
            if 5 < len(clean_doc) < 35:
                return clean_doc
    
    # 2. Extract key topic from query
    query_lower = query.lower()
    
    # Look for scheme/product/document names in query
    product_patterns = [
        r'(shishu|kishor|tarun)\s*mudra',
        r'([\w\s]+(?:scheme|product|policy|loan|process|document))',
    ]
    for pattern in product_patterns:
        match = re.search(pattern, query_lower)
        if match:
            topic = match.group(0).strip()
            if len(topic) > 3:
                return topic.title()
    
    # 3. Try conversation history - look at the first substantive query
    if conversation_history:
        for msg in conversation_history:
            if msg.get("role") == "user":
                user_msg = msg.get("content", "").lower()
                for pattern in product_patterns:
                    match = re.search(pattern, user_msg)
                    if match:
                        topic = match.group(0).strip()
                        if len(topic) > 3:
                            return topic.title()
                break  # Only check first user message
    
    return ""  # No clear topic found


def _generate_followups(query: str, intent: str, answer: str, sources: list = None, topic: str = None) -> list[str]:
    """
    Generate smart, contextual follow-up suggestions based on the query and response.
    Analyzes the actual answer content to suggest relevant drill-down questions.
    
    Args:
        query: The user's original query
        intent: Detected intent type
        answer: The assistant's response
        sources: Document sources used
        topic: Extracted conversation topic for contextual follow-ups
    """
    query_lower = query.lower()
    answer_lower = answer.lower() if answer else ""
    topic_suffix = f" for {topic}" if topic else ""  # e.g., " for Shishu Mudra Scheme"
    
    logger.debug("followup_generation_start", 
                 query_len=len(query), 
                 answer_len=len(answer) if answer else 0,
                 topic=topic,
                 has_sources=bool(sources))
    
    # Don't show chips for greeting/thanks/simple acknowledgments
    simple_queries = ["hello", "hi", "thanks", "thank you", "bye", "goodbye", "ok", "okay", "got it"]
    if any(q == query_lower.strip() for q in simple_queries) or (any(q in query_lower for q in simple_queries) and len(query.split()) <= 3):
        logger.debug("followup_skip_simple_query")
        return []
    
    # Note: We previously skipped followups for "no result" answers, but that's actually 
    # when users need guidance the most. So we now ALWAYS generate followups for
    # substantial answers, even if the answer says "not found".
    
    followups = []
    
    # Get document names from sources
    doc_names = []
    if sources:
        doc_names = list(set(s.get("doc_name", "") for s in sources if s.get("doc_name")))
    
    # SMART EXTRACTION: Find specific topics mentioned in the answer
    # Look for section headers, bullet points, and key terms
    
    # Extract numbered items or bullet points from the answer
    import re
    bullet_items = re.findall(r'[-•*]\s*\*?\*?([^*:\n]+?)(?:\*\*)?(?::|$)', answer)
    numbered_items = re.findall(r'\d+\.\s*\*?\*?([^*:\n]+?)(?:\*\*)?(?::|$)', answer)
    # Extract headers like **Topic** or ### Topic
    header_items = re.findall(r'(?:\*\*|###?\s*)([A-Za-z][^*#\n]{3,30})(?:\*\*)?', answer)
    
    mentioned_topics = []
    for item in (bullet_items + numbered_items + header_items)[:10]:
        # Clean up: remove markdown, numbers, colons
        clean_item = re.sub(r'^\d+\.\s*', '', item.strip())  # Remove leading "1. "
        clean_item = clean_item.rstrip(':').rstrip('*').strip()
        # Filter out common noise
        if (len(clean_item) > 5 and len(clean_item) < 35 and 
            clean_item.lower() not in ['source', 'note', 'important', 'key points', 'overview', 'summary', 'here are']):
            mentioned_topics.append(clean_item)
    
    # Generate follow-ups based on actual mentioned topics
    if mentioned_topics:
        # Take first 2 specific topics mentioned
        for topic in mentioned_topics[:2]:
            if topic.lower() not in query_lower:  # Don't repeat the question
                followups.append(f"Tell me more about {topic}")
    
    # Add topic-based questions — ONLY when the relevant content is present in the answer
    # This prevents chips that lead to "not found" responses
    if "policy" in answer_lower or "policies" in answer_lower:
        # Only suggest prohibited AI uses if the answer actually discusses prohibited/AI content
        if ("ai" in answer_lower or "generative" in answer_lower) and "prohibited" in answer_lower:
            if "prohibited" not in query_lower:
                followups.append(f"What AI uses are prohibited{topic_suffix}?")
        # Only suggest violation consequences if compliance/violation is discussed
        if "compliance" in answer_lower and "violat" in answer_lower:
            followups.append(f"What happens if I violate the policy{topic_suffix}?")
        # Only suggest scope if employee applicability is discussed
        if "employee" in answer_lower and "appli" in answer_lower and "apply" not in query_lower:
            followups.append(f"Who does this policy apply to{topic_suffix}?")

    if "loan" in answer_lower or "product" in answer_lower or "scheme" in answer_lower:
        if "eligib" in answer_lower and "eligibility" not in query_lower:
            followups.append(f"What are the eligibility criteria{topic_suffix}?")
        if "required" in answer_lower and "document" in answer_lower and "document" not in query_lower:
            followups.append(f"What documents are required{topic_suffix}?")
        if "interest" in answer_lower and "rate" in answer_lower and "rate" not in query_lower:
            followups.append(f"What are the interest rates{topic_suffix}?")

    if "process" in answer_lower or "step" in answer_lower:
        if "timeline" not in query_lower and ("day" in answer_lower or "week" in answer_lower or "month" in answer_lower):
            followups.append(f"How long does this process take{topic_suffix}?")
        if "approv" in answer_lower and "approval" not in query_lower:
            followups.append(f"Who approves this{topic_suffix}?")
    
    # If we have sources but few followups, offer to explore more
    if len(followups) < 2 and doc_names and len(answer) > 200:
        primary_doc = doc_names[0][:25]
        followups.append(f"What else is covered in {primary_doc}?")
    
    # ALWAYS generate at least one followup for substantial answers (200+ chars)
    if not followups and len(answer) > 200:
        if topic:
            followups = [
                f"Summarize the key points of {topic}",
                f"What are the key details about {topic}?",
            ]
        elif doc_names:
            primary_doc = doc_names[0][:25]
            followups = [
                f"What else is in {primary_doc}?",
                "Can you explain this in more detail?",
            ]
        else:
            followups = [
                "Can you summarize the key points?",
                "Tell me more about this topic",
            ]
    
    # Limit to 3 suggestions and ensure no duplicates
    seen = set()
    unique_followups = []
    for f in followups:
        f_lower = f.lower()
        if f_lower not in seen and len(unique_followups) < 3:
            seen.add(f_lower)
            unique_followups.append(f)
    
    logger.info("followups_generated", count=len(unique_followups), followups=unique_followups[:3])
    return unique_followups


__all__ = [
    "process_query",
    "classify_intent",
    "document_query",
    "analytics_query",
    "generation_query",
    "file_query",
    "web_query",
    "search_banking_sites",
    "list_banking_sites",
    "add_banking_site",
    # Unified LLM Query Understanding
    "understand_query",
    "QueryUnderstanding",
    # Enhanced Query Understanding
    "understand_query_enhanced",
    "ClarificationRequest",
    "SlotFillRequest",
    "UnderstandingQuality",
    "score_complexity",
    "generate_followup_suggestions",
    "get_conversation_memory",
    "update_conversation_memory",
    "QueryResult",
]
