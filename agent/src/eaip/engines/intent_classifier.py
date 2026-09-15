"""
Intent Classification - AI-Powered

Three-pass intelligent classification:
1. Keyword rules for fast routing
2. Entity extraction for context
3. LLM classification for complex/ambiguous queries
"""

import re
import json
from typing import Optional
import structlog

from ..core.llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


# Intent patterns - keyword-based fast routing
INTENT_PATTERNS = {
    # NEGATIVE PATTERNS - These should NOT route to document search
    "general": [
        r"^(hi|hello|hey|good\s+(morning|afternoon|evening)|greetings)\b",
        r"^(thanks|thank\s+you|bye|goodbye|see\s+you)\b",
        r"\b(what\s+can\s+you\s+do|how\s+do\s+you\s+work|your\s+capabilities)\b",
        r"\b(who\s+are\s+you|what\s+are\s+you|introduce\s+yourself)\b",
        r"^(help|assist|support)\s*$",  # Just "help" without context
    ],
    
    # Document/Policy queries
    "document": [
        r"\b(policy|policies|procedure|guideline|manual|handbook)\b",
        r"\bwhat\s+(is|are)\s+(the|our)\b.*\b(policy|procedure)\b",
        r"\bfind\s+(the|a)?\s*(document|policy|procedure)\b",
        r"\bshow\s+me\s+(the|a)?\s*(document|policy)\b",
        r"\bsummarize\b",
        r"\bsummary\b",
        r"\bbrief\b",
        r"\bkey\s+points\b",
        r"\bmain\s+topics\b",
        r"\boverview\b",
        r"\bwhat\s+does\s+.*\s+say\s+about\b",  # More specific than "what is X about"
        r"\baccording\s+to\b",
        r"\bin\s+the\s+document\b",
        r"\b(vela|xtenda)\s+(policy|policies|product|document)\b",  # More specific
        r"\b(the\s+)?(selected|current|attached|chosen|picked|this)\s+(document|doc|file)s?\b",  # Selected doc reference
    ],
    "faq": [
        r"\bhow\s+(do|can|to)\s+\w+",  # Require at least one word after
        r"\bwhat\s+(is|are|does)\s+\w{3,}",  # Require a real word (3+ chars)
        r"\bwhere\s+(is|can|do)\s+\w+",
        r"\bwhen\s+(is|do|can)\s+\w+",
        r"\bwhy\s+(is|do|does)\s+\w+",
    ],
    
    # Analytics queries
    "analytics": [
        r"\b(revenue|income|expense|cost|profit|loss|budget)\b",
        r"\b(count|total|sum|average|mean|median)\b",
        r"\bhow\s+much\b",
        r"\bhow\s+many\b",
        r"\b(this|last)\s+(month|quarter|year|week)\b",
        r"\b(monthly|quarterly|yearly|weekly)\b",
        r"\bstatistics\b",
        r"\busage\b",
    ],
    "chart": [
        r"\b(chart|graph|plot|visualize|visualization|trend)\b",
        r"\bshow\s+(me\s+)?(a\s+)?(chart|graph|plot|trend)\b",
    ],
    "forecast": [
        r"\b(forecast|predict|projection|estimate)\b",
        r"\bnext\s+(month|quarter|year|week)\b",
        r"\bwhat\s+will\b",
    ],
    
    # Extract intent - pulling specific info FROM documents (NOT generating new content)
    "extract": [
        r"\b(email\s*(id|address|ids|addresses)?|mail\s*id|contact|phone|number|address)\s*(of|from|in|for)\b",
        r"\bshare\s+(the|me)?\s*(email|contact|phone|details|info)\b",
        r"\b(extract|find|get|list|show)\s+(the|all)?\s*(email|contact|phone|name|date|amount|number)\b",
        r"\bwhat\s+(is|are)\s+(the|their)?\s*(email|contact|phone|deadline|date)\b",
        r"\b(who|whom)\s+(to|should)\s+(contact|email|call|send|submit)\b",
        r"\b(contact\s*person|point\s*of\s*contact|poc|submission\s*(email|address))\b",
        r"\b(deadline|due\s*date|submission\s*date|last\s*date)\b",
        r"\bfrom\s+(the|this)?\s*document\b",
        r"\bin\s+(the|this)?\s*(rfp|rfq|document|file)\b",
    ],
    
    # Generation queries (create NEW content)
    "generate": [
        r"\b(generate|create|write|draft|compose)\s+(a|an|the|new|my)?\s*(letter|email|memo|report|document)\b",
        r"\b(test\s+case|test\s+plan|test\s+script)\b",
        r"\b(offer\s+letter|joining\s+letter)\b",
        r"\bhelp\s+me\s+write\b",
        r"\b(write|draft)\s+(an?\s+)?(email|letter|memo|report)\s+(to|for)\b",
    ],
    
    # File export queries
    "export": [
        r"\b(export|download|save\s+as)\b",
        r"\b(excel|xlsx|spreadsheet|pdf|word|docx|csv)\b",
    ],
}


async def classify_intent(
    query: str,
    conversation_history: Optional[list] = None,
    use_ai: bool = True,
) -> dict:
    """
    AI-powered intent classification with three-pass approach.
    
    Returns:
        dict with keys:
        - intent: str (document, analytics, generate, export, general)
        - confidence: float (0.0-1.0)
        - sub_intent: Optional[str] (more specific intent)
        - entities: dict (extracted entities from query)
        - reasoning: str (why this intent was chosen)
    """
    query_lower = query.lower().strip()
    word_count = len(query_lower.split())
    
    # Pass 0: Check for greetings/meta questions FIRST (should not search documents)
    general_patterns = INTENT_PATTERNS.get("general", [])
    for pattern in general_patterns:
        if re.search(pattern, query_lower, re.IGNORECASE):
            logger.debug("general_intent_matched", query=query[:30], pattern=pattern)
            return {
                "intent": "general",
                "sub_intent": "greeting" if "hi" in query_lower or "hello" in query_lower else "meta",
                "confidence": 0.90,
                "entities": {},
                "reasoning": f"Greeting/meta pattern match: {pattern}"
            }
    
    # Pass 0.5: Short queries (1-3 words) that aren't greetings should search documents
    # Users typing "SysArc", "home loan", "VELA product" are likely searching for info
    if word_count <= 3 and not any(w in query_lower for w in ["hi", "hello", "hey", "thanks", "bye", "help"]):
        # Check if it looks like a search term (proper noun, product name, topic)
        # Indicators: capitalized word, specific term, no question words
        is_keyword_search = (
            query[0].isupper() or  # Starts with capital (proper noun)
            "_" in query or  # Contains underscore (product code)
            any(c.isdigit() for c in query) or  # Contains numbers (version, code)
            word_count == 1 or  # Single word - definitely a search
            not any(w in query_lower for w in ["what", "how", "why", "when", "where", "is", "are"])  # Not a question
        )
        
        if is_keyword_search:
            logger.info("short_query_document_search", query=query, word_count=word_count)
            return {
                "intent": "document",
                "sub_intent": "keyword_search",
                "confidence": 0.75,
                "entities": {"search_term": query},
                "reasoning": f"Short query ({word_count} words) treated as document/keyword search"
            }
    
    # Pass 1: Keyword pattern matching (fast path) - skip "general" as it's handled above
    best_intent = None
    best_score = 0
    matched_patterns = []
    
    for intent, patterns in INTENT_PATTERNS.items():
        if intent == "general":  # Already handled above
            continue
        for pattern in patterns:
            if re.search(pattern, query_lower, re.IGNORECASE):
                score = len(re.findall(pattern, query_lower, re.IGNORECASE))
                matched_patterns.append((intent, pattern))
                if score > best_score:
                    best_score = score
                    best_intent = intent
    
    if best_intent and best_score >= 2:
        # High confidence from patterns - use fast path
        intent_mapping = {
            "faq": "document",
            "chart": "analytics",
            "forecast": "analytics",
            "extract": "document",
        }
        main_intent = intent_mapping.get(best_intent, best_intent)
        
        return {
            "intent": main_intent,
            "sub_intent": best_intent if best_intent != main_intent else None,
            "confidence": min(0.7 + (best_score * 0.1), 0.95),
            "entities": {},
            "reasoning": f"Pattern match: {matched_patterns[0][1]}"
        }
    
    # Pass 2: AI-powered classification for complex/ambiguous queries
    if use_ai:
        ai_result = await classify_with_llm(query, conversation_history)
        
        # Combine pattern and AI results
        if best_intent and ai_result["intent"] == best_intent:
            ai_result["confidence"] = min(ai_result["confidence"] + 0.15, 0.98)
        elif best_intent and ai_result["confidence"] < 0.6:
            # Patterns disagree with low-confidence AI - use pattern
            intent_mapping = {
                "faq": "document",
                "chart": "analytics",
                "forecast": "analytics",
                "extract": "document",
            }
            main_intent = intent_mapping.get(best_intent, best_intent)
            return {
                "intent": main_intent,
                "sub_intent": best_intent if best_intent != main_intent else None,
                "confidence": min(0.5 + (best_score * 0.1), 0.75),
                "entities": ai_result.get("entities", {}),
                "reasoning": f"Pattern fallback (AI uncertain): {matched_patterns[0][1] if matched_patterns else 'none'}"
            }
        
        return ai_result
    
    # Fallback: use pattern match or general
    if best_intent:
        intent_mapping = {
            "faq": "document",
            "chart": "analytics", 
            "forecast": "analytics",
            "extract": "document",
        }
        main_intent = intent_mapping.get(best_intent, best_intent)
        
        return {
            "intent": main_intent,
            "sub_intent": best_intent if best_intent != main_intent else None,
            "confidence": min(0.5 + (best_score * 0.1), 0.75),
            "entities": {},
            "reasoning": "Pattern match only"
        }
    
    return {
        "intent": "general",
        "sub_intent": None,
        "confidence": 0.4,
        "entities": {},
        "reasoning": "No pattern match, AI disabled"
    }


# AI Classification Prompt
AI_CLASSIFY_PROMPT = """You are an Enterprise AI assistant intent classifier.

Analyze this user query and classify the intent:

Query: "{query}"
{history_context}

Available intents:
1. DOCUMENT - Questions about policies, procedures, documents, FAQs, finding information
2. EXTRACT - Pull specific information FROM documents (email addresses, phone numbers, contact persons, dates, deadlines, amounts). This is extraction, NOT content generation.
3. ANALYTICS - Data analysis, metrics, statistics, charts, forecasts, numbers
4. GENERATE - Create NEW content: test cases, letters, emails, reports (NOT extracting existing info)
5. EXPORT - Download files: Excel, PDF, Word, CSV exports
6. GENERAL - Greetings, help requests, unclear requests

IMPORTANT: If user asks for email/contact/phone/deadline FROM a document or RFP/RFQ, use EXTRACT not GENERATE.
"share the email id" or "what is the contact" = EXTRACT (finding existing info)
"write an email" or "draft a letter" = GENERATE (creating new content)

Also extract key entities from the query.

Return JSON only:
{{
    "intent": "document|extract|analytics|generate|export|general",
    "sub_intent": "specific sub-type or null",
    "confidence": 0.0-1.0,
    "entities": {{
        "topics": ["list of topics"],
        "documents": ["mentioned document names"],
        "actions": ["what user wants to do"],
        "time_periods": ["any dates/periods"],
        "formats": ["requested output formats"]
    }},
    "reasoning": "brief explanation"
}}"""


async def classify_with_llm(query: str, conversation_history: Optional[list] = None) -> dict:
    """
    Use LLM to classify intent with deep understanding.
    
    This provides intelligent classification for:
    - Ambiguous queries
    - Complex multi-intent requests
    - Context-dependent queries
    """
    history_context = ""
    if conversation_history and len(conversation_history) > 0:
        recent = conversation_history[-3:]
        history_lines = [f"- {msg.get('role', 'user')}: {msg.get('content', '')[:100]}" for msg in recent]
        history_context = "Recent conversation:\n" + "\n".join(history_lines)
    
    try:
        response, cost = await call_haiku(
            messages=[LLMMessage(role="user", content=AI_CLASSIFY_PROMPT.format(
                query=query,
                history_context=history_context
            ))],
            max_tokens=500,
            temperature=0.1,  # Low temp for consistent classification
        )
        
        # Parse JSON response
        json_match = re.search(r'\{[\s\S]*\}', response)
        if json_match:
            result = json.loads(json_match.group())
            
            # Validate and normalize
            valid_intents = ["document", "extract", "analytics", "generate", "export", "general"]
            if result.get("intent") not in valid_intents:
                result["intent"] = "general"
            
            # Map "extract" to "document" with sub_intent
            if result.get("intent") == "extract":
                result["intent"] = "document"
                result["sub_intent"] = "extract"
            
            result["confidence"] = float(result.get("confidence", 0.6))
            result["entities"] = result.get("entities", {})
            result["reasoning"] = result.get("reasoning", "AI classification")
            
            logger.debug(
                "ai_classification_complete",
                query=query[:50],
                intent=result["intent"],
                confidence=result["confidence"]
            )
            
            return result
            
    except Exception as e:
        logger.warning("ai_classification_failed", error=str(e), query=query[:50])
    
    # Fallback on AI failure
    return {
        "intent": "general",
        "sub_intent": None,
        "confidence": 0.4,
        "entities": {},
        "reasoning": "AI classification failed - defaulting to general"
    }


async def analyze_query_complexity(query: str) -> dict:
    """
    Analyze query complexity to determine processing strategy.
    """
    # Quick heuristics
    word_count = len(query.split())
    has_multiple_questions = query.count("?") > 1
    has_conjunctions = bool(re.search(r'\b(and|also|additionally|moreover)\b', query.lower()))
    
    if word_count < 5 and not has_multiple_questions:
        return {"complexity": "simple", "strategy": "fast_path"}
    elif word_count > 30 or has_multiple_questions:
        return {"complexity": "complex", "strategy": "deep_analysis"}
    else:
        return {"complexity": "moderate", "strategy": "standard"}
