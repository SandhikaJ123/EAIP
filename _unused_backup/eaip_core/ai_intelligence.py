"""
EAIP AI Intelligence Core

Maximum intelligence capabilities for Enterprise AI Intelligence Platform:
- Smart entity extraction
- Query understanding & rewriting  
- Context-aware suggestions
- Semantic similarity
- Response enhancement
- Proactive insights
"""

import re
import json
from typing import Optional
from datetime import datetime
import structlog

from .llm_client import call_haiku, call_sonnet, LLMMessage
from ..config import get_settings

logger = structlog.get_logger()


# =============================================================================
# ENTITY EXTRACTION
# =============================================================================

ENTITY_EXTRACTION_PROMPT = """Extract entities from this user query. Return JSON only.

Query: "{query}"

Extract:
- document_names: specific document/policy names mentioned
- topics: main topics/subjects
- actions: what user wants to do (search, summarize, compare, generate, export)
- time_references: any dates, periods mentioned
- departments: HR, Finance, Legal, IT, Operations, etc.
- formats: desired output format (excel, pdf, chart, etc.)
- numbers: any quantities or metrics mentioned
- people: names of people or roles mentioned

Return ONLY valid JSON:
{{"document_names": [], "topics": [], "actions": [], "time_references": [], "departments": [], "formats": [], "numbers": [], "people": []}}"""


async def extract_entities(query: str) -> dict:
    """
    Extract structured entities from a user query using AI.
    
    Returns dict with:
    - document_names: list of document/policy names
    - topics: list of topics/subjects
    - actions: list of intended actions
    - time_references: date/time mentions
    - departments: organizational units
    - formats: output format preferences
    - numbers: quantities mentioned
    - people: person/role mentions
    """
    try:
        response, cost = await call_haiku(
            messages=[LLMMessage(role="user", content=ENTITY_EXTRACTION_PROMPT.format(query=query))],
            max_tokens=500,
            temperature=0.1,
        )
        
        # Parse JSON from response
        json_match = re.search(r'\{[\s\S]*\}', response)
        if json_match:
            entities = json.loads(json_match.group())
            logger.debug("entities_extracted", query=query[:50], entities=entities)
            return entities
    except Exception as e:
        logger.warning("entity_extraction_failed", error=str(e))
    
    # Return empty entities on failure
    return {
        "document_names": [],
        "topics": [],
        "actions": [],
        "time_references": [],
        "departments": [],
        "formats": [],
        "numbers": [],
        "people": [],
    }


# =============================================================================
# QUERY UNDERSTANDING & REWRITING
# =============================================================================

QUERY_UNDERSTANDING_PROMPT = """Analyze this user query and provide enhanced understanding.

User Query: "{query}"
{context}

Analyze:
1. TRUE INTENT: What does the user actually want? (be specific)
2. AMBIGUITY: Is this query ambiguous? What clarifications might help?
3. REWRITTEN QUERY: A clearer, more searchable version of the query
4. SEARCH TERMS: Key terms to search for in documents
5. RELATED CONCEPTS: Topics that might also be relevant

Return JSON only:
{{
    "true_intent": "...",
    "is_ambiguous": true/false,
    "clarifying_questions": [],
    "rewritten_query": "...",
    "search_terms": [],
    "related_concepts": [],
    "complexity": "simple|moderate|complex"
}}"""


async def understand_query(
    query: str,
    conversation_history: Optional[list] = None,
    user_department: Optional[str] = None,
) -> dict:
    """
    Deep understanding of user query intent and semantics.
    
    Returns enhanced query understanding with:
    - true_intent: What user actually wants
    - is_ambiguous: Whether query needs clarification
    - clarifying_questions: Questions to ask if ambiguous
    - rewritten_query: Better version for search
    - search_terms: Key search keywords
    - related_concepts: Related topics to consider
    """
    context_parts = []
    if user_department:
        context_parts.append(f"User Department: {user_department}")
    if conversation_history:
        recent = conversation_history[-3:] if len(conversation_history) > 3 else conversation_history
        context_parts.append(f"Recent conversation: {recent}")
    
    context = "\n".join(context_parts) if context_parts else "No additional context"
    
    try:
        response, cost = await call_haiku(
            messages=[LLMMessage(role="user", content=QUERY_UNDERSTANDING_PROMPT.format(
                query=query,
                context=context
            ))],
            max_tokens=800,
            temperature=0.2,
        )
        
        json_match = re.search(r'\{[\s\S]*\}', response)
        if json_match:
            understanding = json.loads(json_match.group())
            logger.debug("query_understood", query=query[:50], intent=understanding.get("true_intent"))
            return understanding
    except Exception as e:
        logger.warning("query_understanding_failed", error=str(e))
    
    return {
        "true_intent": query,
        "is_ambiguous": False,
        "clarifying_questions": [],
        "rewritten_query": query,
        "search_terms": query.split(),
        "related_concepts": [],
        "complexity": "simple",
    }


async def rewrite_for_search(query: str, intent: str) -> str:
    """
    Rewrite query for better search performance.
    Uses AI to expand abbreviations, add synonyms, and clarify terms.
    """
    prompt = f"""Rewrite this query to improve document search results.

Original: "{query}"
Intent: {intent}

Rules:
- Expand abbreviations (e.g., "HR" → "Human Resources HR")
- Add relevant synonyms
- Keep it concise but comprehensive
- Include both formal and informal terms
- Return ONLY the rewritten query, nothing else

Rewritten query:"""

    try:
        response, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=200,
            temperature=0.3,
        )
        rewritten = response.strip().strip('"').strip("'")
        logger.debug("query_rewritten", original=query, rewritten=rewritten)
        return rewritten
    except Exception:
        return query


# =============================================================================
# INTELLIGENT SUGGESTIONS
# =============================================================================

SUGGESTION_PROMPT = """Based on the conversation, generate smart follow-up suggestions.

User Query: "{query}"
Assistant Response: "{response}"
Intent: {intent}
{docs_context}

Generate 3-4 highly relevant follow-up actions the user might want.
Consider: deeper analysis, related topics, exports, comparisons, summaries.

Return JSON array only:
["suggestion 1", "suggestion 2", "suggestion 3"]"""


async def generate_smart_suggestions(
    query: str,
    response: str,
    intent: str,
    sources: Optional[list] = None,
) -> list[str]:
    """
    Generate intelligent, context-aware follow-up suggestions.
    
    Uses AI to understand what the user might want next based on:
    - Original query
    - Response content
    - Available documents
    - Query intent
    """
    docs_context = ""
    if sources:
        doc_names = [s.get("doc_name", "") for s in sources[:3]]
        docs_context = f"Referenced documents: {', '.join(doc_names)}"
    
    try:
        result, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=SUGGESTION_PROMPT.format(
                query=query,
                response=response[:500],  # Truncate for context window
                intent=intent,
                docs_context=docs_context
            ))],
            max_tokens=300,
            temperature=0.7,
        )
        
        # Parse JSON array
        json_match = re.search(r'\[[\s\S]*\]', result)
        if json_match:
            suggestions = json.loads(json_match.group())
            if isinstance(suggestions, list) and len(suggestions) > 0:
                logger.debug("smart_suggestions_generated", count=len(suggestions))
                return suggestions[:4]
    except Exception as e:
        logger.warning("smart_suggestions_failed", error=str(e))
    
    # Fallback to default suggestions based on intent
    return _default_suggestions(intent)


def _default_suggestions(intent: str) -> list[str]:
    """Default suggestions by intent type."""
    defaults = {
        "document": ["What are the key points?", "Show related policies", "Export to PDF"],
        "analytics": ["Show trend chart", "Compare periods", "Export to Excel"],
        "generate": ["Make it more detailed", "Change the tone", "Add examples"],
        "export": ["Include more data", "Change format", "Add charts"],
    }
    return defaults.get(intent, ["Tell me more", "Show examples", "What else should I know?"])


# =============================================================================
# RESPONSE ENHANCEMENT
# =============================================================================

ENHANCE_RESPONSE_PROMPT = """Enhance this response for an Enterprise AI platform.

Original Response: "{response}"
User Query: "{query}"
Context: {context}

Enhance by:
1. Adding clear structure (headers, bullets if appropriate)
2. Highlighting key points
3. Adding relevant caveats or notes
4. Making it more actionable
5. Ensuring professional tone

Keep the core information intact. Return the enhanced response only."""


async def enhance_response(
    response: str,
    query: str,
    intent: str,
    sources: Optional[list] = None,
) -> str:
    """
    Enhance response quality with better formatting, structure, and clarity.
    """
    if len(response) < 100:
        return response  # Don't enhance short responses
    
    context = f"Intent: {intent}"
    if sources:
        context += f", Sources: {len(sources)} documents"
    
    try:
        enhanced, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=ENHANCE_RESPONSE_PROMPT.format(
                response=response,
                query=query,
                context=context
            ))],
            max_tokens=2000,
            temperature=0.3,
        )
        return enhanced
    except Exception:
        return response


# =============================================================================
# PROACTIVE INSIGHTS
# =============================================================================

INSIGHTS_PROMPT = """Analyze this data and provide proactive insights.

Data Summary:
{data_summary}

User Context: {user_context}

Generate 2-3 brief, actionable insights that would be valuable.
Focus on: anomalies, trends, recommendations, risks.

Return JSON:
{{"insights": ["insight 1", "insight 2"], "priority": "high|medium|low"}}"""


async def generate_insights(
    data_summary: str,
    user_context: str,
) -> dict:
    """
    Generate proactive insights from data analysis.
    """
    try:
        result, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=INSIGHTS_PROMPT.format(
                data_summary=data_summary,
                user_context=user_context
            ))],
            max_tokens=500,
            temperature=0.5,
        )
        
        json_match = re.search(r'\{[\s\S]*\}', result)
        if json_match:
            return json.loads(json_match.group())
    except Exception as e:
        logger.warning("insight_generation_failed", error=str(e))
    
    return {"insights": [], "priority": "low"}


# =============================================================================
# SEMANTIC SIMILARITY
# =============================================================================

async def semantic_match_score(text1: str, text2: str) -> float:
    """
    Calculate semantic similarity between two texts using AI.
    Returns score 0.0 - 1.0
    """
    prompt = f"""Rate the semantic similarity between these two texts.

Text 1: "{text1[:500]}"
Text 2: "{text2[:500]}"

Return ONLY a number between 0.0 (completely different) and 1.0 (identical meaning).
Score:"""

    try:
        result, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=10,
            temperature=0.1,
        )
        score = float(re.search(r'[\d.]+', result).group())
        return min(max(score, 0.0), 1.0)
    except Exception:
        return 0.5


# =============================================================================
# SMART DOCUMENT SUMMARIZATION
# =============================================================================

SUMMARY_PROMPT = """Create a comprehensive yet concise summary of this document content.

Document: {doc_name}
Content:
{content}

Generate:
1. EXECUTIVE SUMMARY (2-3 sentences)
2. KEY POINTS (bullet list, 3-5 items)
3. MAIN TOPICS COVERED
4. IMPORTANT DATES/NUMBERS (if any)
5. ACTIONABLE ITEMS (if any)

Return structured summary:"""


async def smart_summarize(
    content: str,
    doc_name: str,
    max_length: int = 500,
) -> str:
    """
    Generate an intelligent, structured summary of document content.
    """
    try:
        summary, cost = await call_sonnet(
            messages=[LLMMessage(role="user", content=SUMMARY_PROMPT.format(
                doc_name=doc_name,
                content=content[:8000]  # Context window limit
            ))],
            max_tokens=max_length,
            temperature=0.3,
        )
        logger.debug("smart_summary_generated", doc=doc_name, cost=cost)
        return summary
    except Exception as e:
        logger.warning("smart_summarize_failed", error=str(e))
        return content[:max_length] + "..."


# =============================================================================
# CONVERSATION INTELLIGENCE
# =============================================================================

async def analyze_conversation_context(history: list) -> dict:
    """
    Analyze conversation history to understand context and user needs.
    """
    if not history or len(history) < 2:
        return {"context_type": "new", "topics": [], "user_goal": "unknown"}
    
    prompt = f"""Analyze this conversation history.

History:
{json.dumps(history[-6:], indent=2)}

Determine:
1. Main topics discussed
2. User's apparent goal
3. Conversation progression (exploring, narrowing, resolving)
4. Any unresolved questions

Return JSON:
{{"topics": [], "user_goal": "...", "progression": "...", "unresolved": []}}"""

    try:
        result, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=400,
            temperature=0.2,
        )
        
        json_match = re.search(r'\{[\s\S]*\}', result)
        if json_match:
            return json.loads(json_match.group())
    except Exception:
        pass
    
    return {"context_type": "ongoing", "topics": [], "user_goal": "unknown"}


# =============================================================================
# ANSWER CONFIDENCE ASSESSMENT
# =============================================================================

async def assess_answer_quality(
    query: str,
    answer: str,
    sources: list,
) -> dict:
    """
    Assess the quality and reliability of an answer.
    """
    prompt = f"""Assess this answer's quality for an Enterprise AI system.

Query: "{query}"
Answer: "{answer[:1000]}"
Number of sources: {len(sources)}

Evaluate:
1. Completeness (0-1): Does it fully answer the question?
2. Confidence (0-1): How certain should we be about this answer?
3. Actionable (0-1): Can the user act on this information?
4. Needs clarification: Does user need more info? Why?

Return JSON:
{{"completeness": 0.0, "confidence": 0.0, "actionable": 0.0, "needs_clarification": false, "clarification_reason": ""}}"""

    try:
        result, _ = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=300,
            temperature=0.2,
        )
        
        json_match = re.search(r'\{[\s\S]*\}', result)
        if json_match:
            return json.loads(json_match.group())
    except Exception:
        pass
    
    return {
        "completeness": 0.7,
        "confidence": 0.7,
        "actionable": 0.7,
        "needs_clarification": False,
        "clarification_reason": "",
    }


__all__ = [
    "extract_entities",
    "understand_query",
    "rewrite_for_search",
    "generate_smart_suggestions",
    "enhance_response",
    "generate_insights",
    "semantic_match_score",
    "smart_summarize",
    "analyze_conversation_context",
    "assess_answer_quality",
]
