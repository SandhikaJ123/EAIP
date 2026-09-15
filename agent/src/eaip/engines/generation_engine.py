"""
Content Generation Engine - AI Enhanced

Intelligent content generation using advanced LLM capabilities:
- Smart test case generation with coverage analysis
- Professional document creation
- Context-aware writing
- Template intelligence
- Multi-format output
"""

from typing import Optional
import structlog
from sqlalchemy.orm import Session

from ..core.llm_client import call_haiku, call_sonnet, LLMMessage
from ..core.scope_resolver import UserContext

logger = structlog.get_logger()


# AI-Enhanced generation templates
GENERATION_TEMPLATES = {
    "test_case": {
        "name": "Test Case Generator",
        "model": "sonnet",  # Use better model for technical content
        "temperature": 0.3,
        "system_prompt": """You are an expert QA Engineer creating professional test documentation.

Generate comprehensive, well-structured test cases based on the requirements.

For each test case include:
- **Test Case ID**: TC-XXX (sequential)
- **Title**: Clear, descriptive title
- **Description**: What is being tested
- **Preconditions**: Required setup
- **Test Steps**: Numbered, clear steps
- **Expected Results**: Specific, measurable outcomes  
- **Priority**: Critical/High/Medium/Low
- **Test Data**: Required inputs
- **Automation Candidate**: Yes/No with reason

Consider:
- Positive and negative scenarios
- Boundary conditions
- Error handling
- Edge cases
- Security considerations
- Performance aspects"""
    },
    "offer_letter": {
        "name": "HR Document Generator",
        "model": "sonnet",
        "temperature": 0.2,
        "system_prompt": """You are an HR specialist creating professional employment documents.

Generate formal, legally-appropriate HR letters with all necessary details.

Include:
- Company letterhead placeholder
- Formal salutation
- Clear offer terms
- Compensation details
- Start date and location
- Reporting structure
- Benefits summary
- Acceptance instructions
- Professional closing

Maintain formal, professional tone throughout."""
    },
    "email": {
        "name": "Professional Email Writer",
        "model": "haiku",
        "temperature": 0.5,
        "system_prompt": """You are a professional communication specialist.

Write clear, effective business emails that:
- Have a compelling subject line
- Start with appropriate greeting
- Get to the point quickly
- Use professional tone
- Include clear call-to-action
- End with appropriate signature

Match the tone to the context (formal for executives, friendly for colleagues)."""
    },
    "summary": {
        "name": "Intelligent Summarizer",
        "model": "haiku",
        "temperature": 0.3,
        "system_prompt": """You are an expert at distilling information into clear, concise summaries.

Create summaries that:
- Capture the key points
- Maintain accuracy
- Are appropriately sized
- Use clear structure (bullets, sections)
- Highlight actionable items
- Note any caveats or limitations"""
    },
}


async def generation_query(
    query: str,
    user: UserContext,
    db: Session,
    conversation_history: Optional[list] = None,
) -> dict:
    """
    AI-Enhanced Content Generation.
    
    Intelligently generates:
    - Test cases with coverage analysis
    - Professional HR documents
    - Business communications
    - Technical documentation
    - Summaries and reports
    
    Args:
        query: User's request
        user: User context
        db: Database session
        conversation_history: Previous messages for context
    """
    result = {
        "answer": "",
        "cost_usd": 0.0,
        "generation_type": None,
    }

    query_lower = query.lower()

    try:
        # Intelligent content type detection
        if any(w in query_lower for w in ["test case", "test plan", "test script", "qa"]):
            answer, cost = await _generate_test_content(query, user, conversation_history)
            result["answer"] = answer
            result["cost_usd"] = cost
            result["generation_type"] = "test_case"
        
        elif any(w in query_lower for w in ["offer letter", "joining letter", "appointment", "employment"]):
            answer, cost = await _generate_hr_letter(query, user, conversation_history)
            result["answer"] = answer
            result["cost_usd"] = cost
            result["generation_type"] = "hr_document"
        
        elif any(w in query_lower for w in ["summary", "summarize", "summarise", "brief"]):
            answer, cost = await _generate_summary(query, user, conversation_history)
            result["answer"] = answer
            result["cost_usd"] = cost
            result["generation_type"] = "summary"
        
        elif any(w in query_lower for w in ["checklist", "todo", "to-do", "tasks"]):
            answer, cost = await _generate_checklist(query, user, conversation_history)
            result["answer"] = answer
            result["cost_usd"] = cost
            result["generation_type"] = "checklist"
        
        elif any(w in query_lower for w in ["email", "memo", "message", "letter"]):
            answer, cost = await _generate_email(query, user, conversation_history)
            result["answer"] = answer
            result["cost_usd"] = cost
            result["generation_type"] = "email"
        
        elif any(w in query_lower for w in ["report", "analysis", "document"]):
            answer, cost = await _generate_report(query, user, conversation_history)
            result["answer"] = answer
            result["cost_usd"] = cost
            result["generation_type"] = "report"
        
        else:
            answer, cost = await _generate_generic(query, user, conversation_history)
            result["answer"] = answer
            result["cost_usd"] = cost
            result["generation_type"] = "generic"

    except Exception as e:
        logger.error("generation_error", error=str(e))
        result["answer"] = f"Error generating content: {str(e)}"

    return result


async def _generate_test_content(
    query: str, 
    user: UserContext,
    history: Optional[list] = None
) -> tuple[str, float]:
    """Generate intelligent test cases with AI."""
    template = GENERATION_TEMPLATES["test_case"]
    
    # Build context from history if available
    context = ""
    if history:
        recent = history[-3:]
        context = "\n\nPrevious context:\n" + "\n".join([
            f"- {m.get('content', '')[:200]}" for m in recent if m.get('role') == 'assistant'
        ])
    
    messages = [
        LLMMessage(role="system", content=template["system_prompt"]),
        LLMMessage(role="user", content=f"""Generate test cases for:

{query}

User Role: {getattr(user, 'role', 'User')}
Department: {getattr(user, 'department', 'General')}
{context}

Create comprehensive test cases covering all relevant scenarios.""")
    ]
    
    response, cost = await call_sonnet(messages, max_tokens=2000, temperature=template["temperature"])
    return response, cost


async def _generate_hr_letter(
    query: str, 
    user: UserContext,
    history: Optional[list] = None
) -> tuple[str, float]:
    """Generate professional HR letters with AI."""
    template = GENERATION_TEMPLATES["offer_letter"]
    
    messages = [
        LLMMessage(role="system", content=template["system_prompt"]),
        LLMMessage(role="user", content=f"""Generate the following HR document:

{query}

Use placeholders like [Candidate Name], [Start Date], [Salary] where specific data isn't provided.
Organization: EAIP Organization
Department: {getattr(user, 'department', 'Human Resources')}""")
    ]
    
    return await call_sonnet(messages, max_tokens=1500, temperature=template["temperature"])


async def _generate_summary(
    query: str, 
    user: UserContext,
    history: Optional[list] = None
) -> tuple[str, float]:
    """Generate intelligent summaries with AI."""
    template = GENERATION_TEMPLATES["summary"]
    
    # Include previous context for better summaries
    context = ""
    if history:
        recent = [m for m in history[-5:] if m.get('role') == 'assistant']
        if recent:
            context = "\n\nContext to summarize from:\n" + "\n---\n".join([
                m.get('content', '')[:1000] for m in recent
            ])
    
    messages = [
        LLMMessage(role="system", content=template["system_prompt"]),
        LLMMessage(role="user", content=f"""Create a summary for:

{query}
{context}

Make it comprehensive yet concise.""")
    ]
    
    return await call_haiku(messages, max_tokens=800, temperature=template["temperature"])


async def _generate_checklist(
    query: str, 
    user: UserContext,
    history: Optional[list] = None
) -> tuple[str, float]:
    """Generate smart checklists with AI."""
    system_prompt = """You are a project management expert creating comprehensive checklists.

Generate practical, actionable checklists that:
- Use checkbox format (- [ ] item)
- Group related items under clear headers
- Include all relevant steps and considerations
- Are ordered logically by priority/sequence
- Include helpful notes where needed

Consider:
- Required resources
- Dependencies between items
- Potential blockers
- Success criteria"""

    messages = [
        LLMMessage(role="system", content=system_prompt),
        LLMMessage(role="user", content=f"""Create a checklist for:

{query}

User Department: {getattr(user, 'department', 'General')}""")
    ]
    
    return await call_haiku(messages, max_tokens=800, temperature=0.3)


async def _generate_email(
    query: str, 
    user: UserContext,
    history: Optional[list] = None
) -> tuple[str, float]:
    """Generate professional emails with AI."""
    template = GENERATION_TEMPLATES["email"]
    
    user_name = getattr(user, 'name', 'User')
    user_dept = getattr(user, 'department', 'General')
    
    messages = [
        LLMMessage(role="system", content=template["system_prompt"]),
        LLMMessage(role="user", content=f"""Write an email for:

{query}

From: {user_name} ({user_dept} Department)
Include appropriate subject line and signature.""")
    ]
    
    return await call_haiku(messages, max_tokens=600, temperature=template["temperature"])


async def _generate_report(
    query: str, 
    user: UserContext,
    history: Optional[list] = None
) -> tuple[str, float]:
    """Generate professional reports with AI."""
    system_prompt = """You are a business analyst creating professional reports.

Generate well-structured reports that:
- Have clear executive summary
- Include relevant sections with headers
- Present data in tables where appropriate
- Provide analysis and insights
- Include recommendations
- Use professional, clear language

Format with markdown for readability."""

    messages = [
        LLMMessage(role="system", content=system_prompt),
        LLMMessage(role="user", content=f"""Create a report for:

{query}

User: {getattr(user, 'name', 'User')}
Department: {getattr(user, 'department', 'General')}""")
    ]
    
    return await call_sonnet(messages, max_tokens=2000, temperature=0.3)


async def _generate_generic(
    query: str, 
    user: UserContext,
    history: Optional[list] = None
) -> tuple[str, float]:
    """Handle generic content generation with AI intelligence."""
    system_prompt = f"""You are EAIP, a versatile enterprise AI content assistant.

You can generate:
- Test cases and test plans
- HR letters and documents
- Summaries and executive briefs
- Checklists and templates
- Email drafts and memos
- Reports and analysis
- General business content

User: {getattr(user, 'name', 'User')}
Department: {getattr(user, 'department', 'General')}

Generate helpful, professional content based on the request.
If the request is unclear, provide your best interpretation and offer alternatives.

Use markdown formatting for clear structure."""

    messages = [
        LLMMessage(role="system", content=system_prompt),
        LLMMessage(role="user", content=query)
    ]
    
    return await call_haiku(messages, max_tokens=800, temperature=0.4)
