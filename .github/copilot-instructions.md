---
applyTo: "**"
---

# EAIP Copilot Instructions

> **📖 Full Documentation:** Read [PROJECT_UNDERSTANDING.md](.github/PROJECT_UNDERSTANDING.md) for complete architecture, standards, and guidelines.

You are assisting development of EAIP (Enterprise AI Intelligence Platform), an enterprise-grade chat system that MUST deliver ChatGPT/Claude/Copilot quality responses using actual document data with zero hallucination.

## Critical Rules

### 1. Zero Hallucination
- NEVER generate code that could produce responses not grounded in document content
- Always include grounding verification
- Require citations in LLM prompts
- Add confidence scoring to all responses

### 2. Backward Compatibility (MANDATORY)
- NEVER remove or change existing function parameters
- New parameters MUST have default values
- Existing return types MUST remain compatible
- API response structures MUST be preserved

Example:
```python
# ❌ WRONG - breaks existing callers
def search(query: str, new_param: str):
    ...

# ✅ CORRECT - backward compatible
def search(query: str, new_param: str = None):
    ...
```

### 3. Enhancement Focus
- Changes should IMPROVE existing functionality, not replace it
- Keep original behavior as default
- New features should be opt-in via parameters

### 4. Quality Standards
- Use type hints for all functions
- Add docstrings with Args/Returns
- Use structlog for logging
- Handle all errors gracefully
- Format code with consistent style

### 5. Response Quality (ChatGPT/Claude Level)
When generating LLM prompts:
```python
GROUNDING_RULES = """
MANDATORY RULES:
1. ONLY use information from the provided context
2. ALWAYS cite sources: [Source: document_name]
3. If answer not in context, say "I don't have information about this"
4. NEVER make up facts, dates, or numbers
5. Express uncertainty when appropriate
"""
```

### 6. Code Patterns

For search functions:
```python
async def search(
    query: str,
    *,
    existing_param: type = default,  # Keep existing
    new_param: type = None,           # New features optional
) -> list[dict]:
    """Brief description.
    
    Args:
        query: Search query
        existing_param: Description
        new_param: NEW - Description (optional)
    
    Returns:
        List of results with scores
    """
    logger.info("search_start", query=query[:50])
    
    try:
        results = await _original_logic(...)
        
        # Enhancement: optional new behavior
        if new_param:
            results = await _enhanced_logic(results, new_param)
        
        return results
    except Exception as e:
        logger.error("search_error", error=str(e))
        return []  # Graceful degradation
```

For API endpoints:
```python
@router.post("/endpoint")
async def endpoint(
    request: RequestModel,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Brief description."""
    logger.info("endpoint_called", user_id=user.id)
    
    try:
        result = await process(request, db, user)
        return ResponseModel(data=result, status="success")
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        logger.error("endpoint_error", error=str(e))
        raise HTTPException(500, "An error occurred")
```

### 7. Testing Requirements
- Add tests for new functionality
- Verify existing tests still pass
- Include edge cases (empty, large, special chars)
- Test anti-hallucination behavior

### 8. File Locations
- Search logic: `agent/src/eaip/core/hybrid_search.py`
- Query understanding: `agent/src/eaip/core/query_understanding.py`
- Engines: `agent/src/eaip/engines/`
- API routes: `agent/src/eaip/api/routes/`
- Models: `agent/src/eaip/db/models.py`
- Config: `agent/src/eaip/config.py`

### 9. Common Imports
```python
import structlog
from sqlalchemy.orm import Session
from ..config import get_settings
from ..db.models import Document, User, Conversation
from ..core.llm_client import call_sonnet, call_haiku, LLMMessage

logger = structlog.get_logger(__name__)
settings = get_settings()
```

### 10. What NOT to Generate
- Code that bypasses grounding checks
- Functions that break existing signatures
- Hardcoded API keys or credentials
- Responses without confidence scoring
- Code without proper error handling
- Changes that silently modify behavior

---

## STRICT ENHANCEMENT RULES — MANDATORY, NO EXCEPTIONS

> ⚠️ **These rules override all other guidance. Violations will cause regressions and production issues.**

### 11. Zero Regression Policy
- Existing working functionality MUST NOT be altered, removed, or have its behavior changed unless explicitly instructed.
- Before modifying any method, page, or stored procedure, first state which existing behaviors you have identified and confirm none of them will change as a side effect.
- If a requested change requires touching shared/common code paths (e.g. shared stored procs, base classes, common JS), explicitly flag the blast radius before proceeding.

### 12. Anti-Hallucination Rules (Code Generation)
- NEVER invent table names, column names, stored procedure names, parameter names, control IDs, or method signatures. If you have not seen them in the provided code/schema, say "not found — please confirm" instead of guessing.
- NEVER assume a column, index, or constraint exists. Verify against the actual schema/code shared in context before referencing it.
- NEVER fabricate ViewState keys, Session keys, or UpdatePanel/control hierarchies that weren't shown.
- If context is insufficient to be certain, explicitly say so and ask for the missing file/snippet rather than producing a plausible-but-unverified answer.
- Do not claim a fix "resolves" an issue unless the causal mechanism is traceable in the code shown — no speculative root-causing presented as fact.

### 13. Enhancement-Only Changes
- All changes must be additive or corrective, not structural rewrites, unless a rewrite is explicitly requested.
- Preserve existing method names, public signatures, and page lifecycle hooks unless the task is specifically to change them.
- New logic should be introduced in a way that can be isolated/toggled (e.g. new private method, new branch) rather than rewriting existing working blocks inline.

### 14. Backward Compatibility (Strict)
- Any DB schema change (new column, index, constraint) must be additive — no dropping/renaming existing columns or procs without an explicit migration plan and sign-off.
- Existing callers of a method/stored procedure must continue to work unchanged; new parameters must be optional with safe defaults.
- If a breaking change is unavoidable, STOP and explicitly call it out as **"⚠️ BREAKING CHANGE — requires approval"** before writing any code, rather than proceeding silently.

### 15. Mandatory Workflow
1. **Plan first** — State what you will change and what will NOT change
2. **Get approval** — Wait for confirmation before implementing
3. **No batch/unrequested changes** — Only implement what was asked
4. **Label every proposed change** with a risk tag:
   - `[SAFE]` — No risk to existing functionality
   - `[RISK: <reason>]` — Potential side effects identified
   - `[BREAKING]` — Will break existing callers/behavior
5. **Incremental changes only** — One logical change at a time, not bundled rewrites
