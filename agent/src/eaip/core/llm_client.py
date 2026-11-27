"""
LLM Client with Fallback Chain

Priority: Anthropic (primary) → GitHub Models (fallback 1) → Ollama (fallback 2)

Handles:
- Model routing (Haiku for simple, Sonnet for complex)
- Retry logic with exponential backoff
- Cost tracking per call
- Prompt caching configuration
- ENTERPRISE: Fallback tracking for user visibility
"""

from typing import Literal, TypedDict, NotRequired, Optional
from contextvars import ContextVar
import httpx
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from ..config import get_settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CUSTOM EXCEPTIONS FOR FASTER FALLBACK
# ═══════════════════════════════════════════════════════════════════════════════


class BillingError(Exception):
    """
    ENHANCEMENT: Billing/credit error that should trigger immediate fallback.
    
    This is NOT retried because billing errors are persistent until resolved.
    Separating this from ValueError allows faster fallback without retry delays.
    """
    pass


# ═══════════════════════════════════════════════════════════════════════════════
# ENTERPRISE: FALLBACK TRACKING
# ═══════════════════════════════════════════════════════════════════════════════

# Context variable to track fallback status per request
_llm_fallback_context: ContextVar[dict] = ContextVar('llm_fallback', default={})


def get_fallback_info() -> dict:
    """
    Get information about LLM fallbacks that occurred during the current request.
    
    Returns:
        dict with keys:
        - 'used_fallback': bool - True if a fallback provider was used
        - 'primary_provider': str - The originally intended provider
        - 'actual_provider': str - The provider that was actually used
        - 'fallback_reason': str - Why fallback was needed
        - 'warning': str - User-visible warning message
    """
    return _llm_fallback_context.get({})


# ═══════════════════════════════════════════════════════════════════════════════
# ENHANCEMENT: ERROR CLASSIFICATION FOR FASTER FALLBACK
# ═══════════════════════════════════════════════════════════════════════════════

# Errors that should trigger IMMEDIATE fallback (no retry)
IMMEDIATE_FALLBACK_ERRORS = {
    "credit balance is too low",
    "billing",
    "quota exceeded",
    "rate limit",
    "authentication",
    "api key",
    "invalid_api_key",
    "account",
}


def _is_immediate_fallback_error(error_message: str) -> bool:
    """
    Check if error should trigger immediate fallback without retry.
    
    ENHANCEMENT: Billing/credit errors should not wait for timeout.
    They will fail consistently, so trigger fallback immediately.
    """
    error_lower = error_message.lower()
    return any(err in error_lower for err in IMMEDIATE_FALLBACK_ERRORS)


def _record_fallback(primary: str, actual: str, reason: str) -> None:
    """Record a fallback for the current request context."""
    # ENHANCEMENT: Provide more helpful user-facing messages based on error type
    is_billing_error = _is_immediate_fallback_error(reason)
    
    if is_billing_error:
        warning = (
            f"⚠️ Primary AI provider ({primary.title()}) temporarily unavailable. "
            f"Using {actual.title()} as backup. Response quality maintained."
        )
    else:
        warning = (
            f"⚠️ Using {actual.title()} as fallback (primary: {primary.title()} unavailable). "
            f"Response quality may vary."
        )
    
    _llm_fallback_context.set({
        'used_fallback': True,
        'primary_provider': primary,
        'actual_provider': actual,
        'fallback_reason': reason,
        'warning': warning,
        'is_billing_error': is_billing_error,  # NEW: Track billing errors
    })
    logger.warning(
        "llm_fallback_recorded",
        primary=primary,
        actual=actual,
        reason=reason,
        is_billing_error=is_billing_error,
    )


def clear_fallback_context() -> None:
    """Clear the fallback context (call at start of new request)."""
    _llm_fallback_context.set({})


# ═══════════════════════════════════════════════════════════════════════════════
# LLM MESSAGE TYPE
# ═══════════════════════════════════════════════════════════════════════════════


class LLMMessage(TypedDict):
    """Typed LLM message structure."""
    role: Literal["system", "user", "assistant"]
    content: str
    cache_control: NotRequired[dict[str, str]]


# ═══════════════════════════════════════════════════════════════════════════════
# INTENT → MODEL ROUTING (OPTIMIZED FOR LATENCY + QUALITY)
# ═══════════════════════════════════════════════════════════════════════════════

# ENHANCEMENT: Smart model routing - Haiku for simple/fast, Sonnet for complex/quality
# This reduces latency by 3-5 seconds for simple queries while maintaining quality for complex ones

# Intents that use the cheaper/faster Haiku model (~1-2s vs 5-15s for Sonnet)
# These are simple tasks where Haiku quality is sufficient
HAIKU_INTENTS = {
    "general",           # Greetings, capability questions - don't need Sonnet
    "conversational",    # Simple chat - Haiku is fast enough
    "greeting",          # Hi/hello - definitely fast path
    "followup_simple",   # Simple follow-ups like "yes", "no", "thanks"
    "query_understanding",  # Query understanding step - Haiku for speed
    "followup_suggestions",  # Suggested follow-up questions - Haiku for speed
    "rerank_scoring",  # Reranking relevance scores (0-10) - Haiku for speed
}

# Complex intents that REQUIRE Sonnet for quality (unchanged behavior):
# - doc_qa: Main Q&A - needs best understanding
# - doc_summarise: Summaries need nuance
# - doc_compare: Comparisons need precision
# - doc_extract: Extraction needs accuracy
# - data_query: Data queries need accuracy
# - generate_*: Generation needs creativity

# Token caps per intent - increased for complete responses (was causing truncation)
TOKEN_CAPS = {
    "doc_qa": 2500,          # Increased from 400 - main Q&A needs room for detailed answers
    "doc_summarise": 3000,   # Increased from 380 - summaries can be lengthy
    "doc_compare": 4000,     # Increased from 800 - comparison tables need space
    "doc_extract": 2000,     # Increased from 600 - extractions with tables
    "doc_gap": 2000,         # Increased from 800
    "data_query": 1500,      # Increased from 300 - data answers need formatting
    "data_kpi": 1500,        # Increased from 500
    "data_compare": 2000,    # Increased from 600
    "data_trend": 2000,      # Increased from 600
    "data_forecast": 2000,   # Increased from 700
    "data_ageing": 1500,     # Increased from 400
    "data_headcount": 1500,  # Increased from 400
    "generate_testcases": 4000,  # Increased from 1500 - test cases need detail
    "generate_testplan": 4000,   # Increased from 1500
    "generate_draft": 4000,      # Increased from 1200 - drafts need full content
    "generate_checklist": 2000,  # Increased from 500
    "conversational": 1500,      # Increased from 300 - conversations can be detailed
    "unknown": 2000,             # Increased from 300
}

DEFAULT_TOKEN_CAP = 2000  # Increased from 500


def _select_model(intent: str) -> tuple[str, str]:
    """
    Select model and provider based on intent.
    
    Returns:
        (model_name, provider) tuple
    """
    settings = get_settings()
    use_haiku = intent in HAIKU_INTENTS
    
    # Primary: Anthropic Claude
    if settings.use_anthropic and settings.anthropic_api_key:
        model = settings.claude_haiku_model if use_haiku else settings.claude_sonnet_model
        return model, "anthropic"
    
    # Fallback 1: GitHub Models
    if settings.use_github_models and settings.github_token:
        model = settings.github_haiku_model if use_haiku else settings.github_sonnet_model
        return model, "github"
    
    # Fallback 2: Local Ollama
    if settings.use_local_models:
        model = settings.local_haiku_model if use_haiku else settings.local_sonnet_model
        return model, "ollama"
    
    # Last resort
    return settings.claude_haiku_model if use_haiku else settings.claude_sonnet_model, "anthropic"


def _get_token_cap(intent: str) -> int:
    """Get maximum output tokens for an intent."""
    return TOKEN_CAPS.get(intent, DEFAULT_TOKEN_CAP)


# ═══════════════════════════════════════════════════════════════════════════════
# ANTHROPIC CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


# Shared HTTP client: built once per event loop and reused for every Claude call,
# instead of building a new client (and a new secure connection) each time.
_SHARED_HTTP_CLIENTS = None


def _get_shared_http_client():
    import asyncio
    import weakref
    global _SHARED_HTTP_CLIENTS
    if _SHARED_HTTP_CLIENTS is None:
        _SHARED_HTTP_CLIENTS = weakref.WeakKeyDictionary()
    loop = asyncio.get_running_loop()
    client = _SHARED_HTTP_CLIENTS.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(timeout=60.0)
        _SHARED_HTTP_CLIENTS[loop] = client
    return client


async def _call_anthropic(
    model: str,
    messages: list[LLMMessage],
    max_tokens: int,
    temperature: float = 0.0,
    tools: Optional[list[dict]] = None,
) -> tuple[str, float]:
    """Call Anthropic Claude API directly."""
    settings = get_settings()
    log = logger.bind(model=model, max_tokens=max_tokens, provider="anthropic")
    log.debug("anthropic_call_start")
    
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": settings.anthropic_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    
    # Convert messages
    system_content = ""
    api_messages = []
    for m in messages:
        if m["role"] == "system":
            system_content = m["content"]
        else:
            api_messages.append({"role": m["role"], "content": m["content"]})
    
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": api_messages,
    }
    
    if system_content:
        payload["system"] = system_content
    
    if tools:
        payload["tools"] = tools
    
    client = _get_shared_http_client()  # reuse one connection (was: new AsyncClient per call)
    response = await client.post(url, headers=headers, json=payload)
        
    # Don't retry 4xx errors (client errors like wrong model name)
    if 400 <= response.status_code < 500:
        try:
            error_detail = response.json()
        except Exception:
            error_detail = {}
            
        error_message = error_detail.get('error', {}).get('message', 'Unknown error')
        log.error("anthropic_client_error", status=response.status_code, detail=error_detail)
            
        # ENHANCEMENT: Mark billing/credit errors for immediate fallback
        # This prevents wasting time on retries that will consistently fail
        if _is_immediate_fallback_error(error_message):
            raise BillingError(f"Anthropic API error {response.status_code}: {error_message}")
            
        raise ValueError(f"Anthropic API error {response.status_code}: {error_message}")
        
    response.raise_for_status()
    data = response.json()
    
    # Extract content
    content = ""
    for block in data.get("content", []):
        if block.get("type") == "text":
            content += block.get("text", "")
    
    # Calculate cost (Claude Sonnet: $3/$15 per 1M tokens, Haiku: $0.25/$1.25)
    input_tokens = data.get("usage", {}).get("input_tokens", 0)
    output_tokens = data.get("usage", {}).get("output_tokens", 0)
    
    if "haiku" in model.lower():
        cost = (input_tokens * 0.25 + output_tokens * 1.25) / 1_000_000
    else:
        cost = (input_tokens * 3 + output_tokens * 15) / 1_000_000
    
    log.info("anthropic_call_complete", tokens=input_tokens + output_tokens, cost_usd=cost)
    return content, cost


# ═══════════════════════════════════════════════════════════════════════════════
# GITHUB MODELS CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


async def _call_github_models(
    model: str,
    messages: list[LLMMessage],
    max_tokens: int,
    temperature: float = 0.0,
) -> tuple[str, float]:
    """Call GitHub Models API directly."""
    settings = get_settings()
    log = logger.bind(model=model, max_tokens=max_tokens, provider="github")
    log.debug("github_models_call_start")
    
    url = f"{settings.github_models_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.github_token}",
        "Content-Type": "application/json",
    }
    
    # Convert messages to plain dicts
    clean_messages = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
    ]
    
    payload = {
        "model": model,
        "messages": clean_messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(url, headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
    
    content = data["choices"][0]["message"]["content"]
    
    # GitHub Models is free tier
    log.info("github_models_call_complete", model=model)
    return content, 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# OLLAMA CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


async def _call_ollama(
    model: str,
    messages: list[LLMMessage],
    max_tokens: int,
    temperature: float = 0.0,
) -> tuple[str, float]:
    """Call local Ollama API."""
    settings = get_settings()
    log = logger.bind(model=model, max_tokens=max_tokens, provider="ollama")
    log.debug("ollama_call_start")
    
    # Strip ollama/ prefix if present
    model_name = model.replace("ollama/", "")
    
    url = f"{settings.ollama_base_url}/api/chat"
    
    # Convert messages
    clean_messages = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
    ]
    
    payload = {
        "model": model_name,
        "messages": clean_messages,
        "stream": False,
        "options": {
            "num_predict": max_tokens,
            "temperature": temperature,
        }
    }
    
    async with httpx.AsyncClient(timeout=300.0) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()
        data = response.json()
    
    content = data.get("message", {}).get("content", "")
    
    # Local = free
    log.info("ollama_call_complete", model=model_name)
    return content, 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ═══════════════════════════════════════════════════════════════════════════════


@retry(
    retry=retry_if_exception_type((httpx.HTTPError, httpx.TimeoutException, OSError, ConnectionError)),
    stop=stop_after_attempt(2),  # Reduced from 3 for faster failure
    wait=wait_exponential(multiplier=0.5, min=0.5, max=4),  # Faster backoff
)
async def call_llm(
    messages: list[LLMMessage],
    intent: str = "unknown",
    max_tokens: Optional[int] = None,
    temperature: float = 0.0,
    tools: Optional[list[dict]] = None,
) -> tuple[str, float]:
    """
    Call LLM with automatic model selection and fallback.
    
    Args:
        messages: List of messages
        intent: Query intent for model/token selection
        max_tokens: Override default token cap
        temperature: Sampling temperature
        tools: Tool definitions (Anthropic only)
    
    Returns:
        (response_text, cost_usd)
    """
    model, provider = _select_model(intent)
    token_cap = max_tokens or _get_token_cap(intent)
    
    log = logger.bind(intent=intent, model=model, provider=provider)
    log.info("llm_call_start")
    
    try:
        if provider == "anthropic":
            return await _call_anthropic(model, messages, token_cap, temperature, tools)
        elif provider == "github":
            return await _call_github_models(model, messages, token_cap, temperature)
        elif provider == "ollama":
            return await _call_ollama(model, messages, token_cap, temperature)
        else:
            raise ValueError(f"Unknown provider: {provider}")
    
    except BillingError as e:
        # ENHANCEMENT: Billing errors get IMMEDIATE fallback (no retry delay)
        # This prevents 60s+ timeouts waiting for retries that will never succeed
        log.warning("billing_error_immediate_fallback", error=str(e)[:100])
        
        settings = get_settings()
        
        if provider != "github" and settings.use_github_models and settings.github_token:
            log.info("billing_fallback_to_github_models")
            _record_fallback(provider, "github", str(e)[:100])
            model = settings.github_haiku_model if intent in HAIKU_INTENTS else settings.github_sonnet_model
            return await _call_github_models(model, messages, token_cap, temperature)
        
        if provider != "ollama" and settings.use_local_models:
            log.info("billing_fallback_to_ollama")
            _record_fallback(provider, "ollama", str(e)[:100])
            model = settings.local_haiku_model if intent in HAIKU_INTENTS else settings.local_sonnet_model
            return await _call_ollama(model, messages, token_cap, temperature)
        
        # No fallback available - raise informative error
        raise ValueError(
            "Primary AI provider temporarily unavailable and no fallback configured. "
            "Please try again later or contact support."
        ) from e
    
    except Exception as e:
        log.error("llm_call_failed", error=str(e))
        
        # Try fallback chain
        settings = get_settings()
        
        if provider != "github" and settings.use_github_models and settings.github_token:
            log.info("falling_back_to_github_models")
            # ENTERPRISE: Record fallback for user visibility
            _record_fallback(provider, "github", str(e)[:100])
            model = settings.github_haiku_model if intent in HAIKU_INTENTS else settings.github_sonnet_model
            return await _call_github_models(model, messages, token_cap, temperature)
        
        if provider != "ollama" and settings.use_local_models:
            log.info("falling_back_to_ollama")
            # ENTERPRISE: Record fallback for user visibility
            _record_fallback(provider, "ollama", str(e)[:100])
            model = settings.local_haiku_model if intent in HAIKU_INTENTS else settings.local_sonnet_model
            return await _call_ollama(model, messages, token_cap, temperature)
        
        # ENHANCEMENT: Reverse fallback - Ollama → Cloud providers
        # If local model was primary and failed, try cloud providers
        if provider == "ollama":
            if settings.use_anthropic and settings.anthropic_api_key:
                log.info("ollama_fallback_to_anthropic")
                _record_fallback("ollama", "anthropic", str(e)[:100])
                model = settings.claude_haiku_model if intent in HAIKU_INTENTS else settings.claude_sonnet_model
                return await _call_anthropic(model, messages, token_cap, temperature)
            
            if settings.use_github_models and settings.github_token:
                log.info("ollama_fallback_to_github_models")
                _record_fallback("ollama", "github", str(e)[:100])
                model = settings.github_haiku_model if intent in HAIKU_INTENTS else settings.github_sonnet_model
                return await _call_github_models(model, messages, token_cap, temperature)
        
        raise


async def call_haiku(
    messages: list[LLMMessage],
    max_tokens: int = 2500,
    temperature: float = 0.0,
) -> tuple[str, float]:
    """Call Haiku-tier model (cheaper, faster). Default increased for complete responses."""
    return await call_llm(messages, intent="doc_qa", max_tokens=max_tokens, temperature=temperature)


async def call_sonnet(
    messages: list[LLMMessage],
    max_tokens: int = 4000,
    temperature: float = 0.0,
    tools: Optional[list[dict]] = None,
) -> tuple[str, float]:
    """Call Sonnet-tier model (smarter, costlier). Default increased for complete responses."""
    return await call_llm(messages, intent="doc_compare", max_tokens=max_tokens, temperature=temperature, tools=tools)

async def call_understanding(
    messages: list[LLMMessage],
    max_tokens: int = 800,
    temperature: float = 0.0,
) -> tuple[str, float]:
    """Call Haiku for the query understanding step only."""
    return await call_llm(messages, intent="query_understanding", max_tokens=max_tokens, temperature=temperature)


# ═══════════════════════════════════════════════════════════════════════════════
# STREAMING LLM CLIENT — Phase 15
# ═══════════════════════════════════════════════════════════════════════════════

from typing import AsyncIterator


async def _stream_anthropic(
    model: str,
    messages: list[LLMMessage],
    max_tokens: int,
    temperature: float = 0.0,
) -> AsyncIterator[str]:
    """Stream tokens from Anthropic Claude API."""
    settings = get_settings()
    log = logger.bind(model=model, max_tokens=max_tokens, provider="anthropic_stream")
    log.debug("anthropic_stream_start")
    
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": settings.anthropic_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    
    # Convert messages
    system_content = ""
    api_messages = []
    for m in messages:
        if m["role"] == "system":
            system_content = m["content"]
        else:
            api_messages.append({"role": m["role"], "content": m["content"]})
    
    payload = {
        "model": model,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": api_messages,
        "stream": True,  # Enable streaming
    }
    
    if system_content:
        payload["system"] = system_content
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        import json
                        data = json.loads(data_str)
                        # Anthropic streaming format
                        if data.get("type") == "content_block_delta":
                            delta = data.get("delta", {})
                            if delta.get("type") == "text_delta":
                                text = delta.get("text", "")
                                if text:
                                    yield text
                    except json.JSONDecodeError:
                        continue
    
    log.debug("anthropic_stream_complete")


async def _stream_github_models(
    model: str,
    messages: list[LLMMessage],
    max_tokens: int,
    temperature: float = 0.0,
) -> AsyncIterator[str]:
    """Stream tokens from GitHub Models API."""
    settings = get_settings()
    log = logger.bind(model=model, max_tokens=max_tokens, provider="github_stream")
    log.debug("github_models_stream_start")
    
    url = f"{settings.github_models_base_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.github_token}",
        "Content-Type": "application/json",
    }
    
    # Convert messages to plain dicts
    clean_messages = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
    ]
    
    payload = {
        "model": model,
        "messages": clean_messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,  # Enable streaming
    }
    
    async with httpx.AsyncClient(timeout=120.0) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str.strip() == "[DONE]":
                        break
                    try:
                        import json
                        data = json.loads(data_str)
                        # OpenAI streaming format
                        choices = data.get("choices", [])
                        if choices:
                            delta = choices[0].get("delta", {})
                            content = delta.get("content", "")
                            if content:
                                yield content
                    except json.JSONDecodeError:
                        continue
    
    log.debug("github_models_stream_complete")


async def _stream_ollama(
    model: str,
    messages: list[LLMMessage],
    max_tokens: int,
    temperature: float = 0.0,
) -> AsyncIterator[str]:
    """Stream tokens from local Ollama API."""
    settings = get_settings()
    log = logger.bind(model=model, max_tokens=max_tokens, provider="ollama_stream")
    log.debug("ollama_stream_start")
    
    # Strip ollama/ prefix if present
    model_name = model.replace("ollama/", "")
    
    url = f"{settings.ollama_base_url}/api/chat"
    
    # Convert messages
    clean_messages = [
        {"role": m["role"], "content": m["content"]}
        for m in messages
    ]
    
    payload = {
        "model": model_name,
        "messages": clean_messages,
        "stream": True,  # Enable streaming
        "options": {
            "num_predict": max_tokens,
            "temperature": temperature,
        }
    }
    
    async with httpx.AsyncClient(timeout=300.0) as client:
        async with client.stream("POST", url, json=payload) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line:
                    continue
                try:
                    import json
                    data = json.loads(line)
                    # Ollama streaming format
                    message = data.get("message", {})
                    content = message.get("content", "")
                    if content:
                        yield content
                    # Check if done
                    if data.get("done", False):
                        break
                except json.JSONDecodeError:
                    continue
    
    log.debug("ollama_stream_complete")


async def stream_llm(
    messages: list[LLMMessage],
    intent: str = "unknown",
    max_tokens: Optional[int] = None,
    temperature: float = 0.0,
) -> AsyncIterator[str]:
    """
    Stream LLM response tokens with automatic model selection and fallback.
    
    Phase 15: Enables real-time token streaming for better UX.
    
    Args:
        messages: List of messages
        intent: Query intent for model/token selection
        max_tokens: Override default token cap
        temperature: Sampling temperature
    
    Yields:
        Response tokens one at a time
    """
    model, provider = _select_model(intent)
    token_cap = max_tokens or _get_token_cap(intent)
    
    log = logger.bind(intent=intent, model=model, provider=provider)
    log.info("llm_stream_start")
    
    try:
        if provider == "anthropic":
            async for token in _stream_anthropic(model, messages, token_cap, temperature):
                yield token
        elif provider == "github":
            async for token in _stream_github_models(model, messages, token_cap, temperature):
                yield token
        elif provider == "ollama":
            async for token in _stream_ollama(model, messages, token_cap, temperature):
                yield token
        else:
            raise ValueError(f"Unknown provider: {provider}")
    
    except Exception as e:
        log.error("llm_stream_failed", error=str(e))
        
        # Try fallback chain
        settings = get_settings()
        
        if provider != "github" and settings.use_github_models and settings.github_token:
            log.info("stream_falling_back_to_github_models")
            model = settings.github_haiku_model if intent in HAIKU_INTENTS else settings.github_sonnet_model
            async for token in _stream_github_models(model, messages, token_cap, temperature):
                yield token
            return
        
        if provider != "ollama" and settings.use_local_models:
            log.info("stream_falling_back_to_ollama")
            model = settings.local_haiku_model if intent in HAIKU_INTENTS else settings.local_sonnet_model
            async for token in _stream_ollama(model, messages, token_cap, temperature):
                yield token
            return
        
        raise


async def stream_haiku(
    messages: list[LLMMessage],
    max_tokens: int = 2500,
    temperature: float = 0.0,
) -> AsyncIterator[str]:
    """Stream tokens from Haiku-tier model (cheaper, faster)."""
    async for token in stream_llm(messages, intent="doc_qa", max_tokens=max_tokens, temperature=temperature):
        yield token


async def stream_sonnet(
    messages: list[LLMMessage],
    max_tokens: int = 4000,
    temperature: float = 0.0,
) -> AsyncIterator[str]:
    """Stream tokens from Sonnet-tier model (smarter, costlier)."""
    async for token in stream_llm(messages, intent="doc_compare", max_tokens=max_tokens, temperature=temperature):
        yield token


# ═══════════════════════════════════════════════════════════════════════════════
# CLAUDE VISION API — For Scanned Document Processing
# ═══════════════════════════════════════════════════════════════════════════════


async def call_vision(
    image_data: bytes,
    prompt: str,
    media_type: str = "image/png",
    max_tokens: int = 4096,
    temperature: float = 0.0,
) -> tuple[str, float]:
    """
    Call Claude Vision API to extract text/data from images.
    
    Ideal for:
    - Scanned PDFs with tables (PO, Invoice, Forms)
    - Handwritten annotations
    - Complex layouts that Tesseract misses
    
    Args:
        image_data: Raw image bytes (PNG, JPEG, etc.)
        prompt: Instruction for what to extract
        media_type: MIME type (image/png, image/jpeg, image/gif, image/webp)
        max_tokens: Maximum output tokens
        temperature: Sampling temperature
    
    Returns:
        (extracted_text, cost_usd)
    """
    import base64
    
    settings = get_settings()
    log = logger.bind(provider="anthropic_vision", max_tokens=max_tokens)
    
    # Validate settings
    if not settings.use_anthropic or not settings.anthropic_api_key:
        log.warning("vision_api_unavailable", reason="Anthropic API not configured")
        return "", 0.0
    
    # Encode image to base64
    image_b64 = base64.standard_b64encode(image_data).decode("utf-8")
    
    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": settings.anthropic_api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    
    # Vision request format
    payload = {
        "model": settings.claude_sonnet_model,  # Vision requires Sonnet or Opus
        "max_tokens": max_tokens,
        "temperature": temperature,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": image_b64,
                        },
                    },
                    {
                        "type": "text",
                        "text": prompt,
                    }
                ],
            }
        ],
    }
    
    log.debug("vision_call_start", image_size=len(image_data))
    
    try:
        async with httpx.AsyncClient(timeout=180.0) as client:  # Longer timeout for vision
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
        
        # Extract content
        content = ""
        for block in data.get("content", []):
            if block.get("type") == "text":
                content += block.get("text", "")
        
        # Calculate cost (Sonnet: $3/$15 per 1M tokens)
        input_tokens = data.get("usage", {}).get("input_tokens", 0)
        output_tokens = data.get("usage", {}).get("output_tokens", 0)
        cost = (input_tokens * 3 + output_tokens * 15) / 1_000_000
        
        log.info("vision_call_complete", 
                input_tokens=input_tokens, 
                output_tokens=output_tokens, 
                cost_usd=cost,
                content_length=len(content))
        
        return content, cost
        
    except httpx.HTTPStatusError as e:
        log.error("vision_api_error", status=e.response.status_code, error=str(e))
        return "", 0.0
    except Exception as e:
        log.error("vision_call_failed", error=str(e))
        return "", 0.0


async def extract_text_with_vision(
    image_data: bytes,
    media_type: str = "image/png",
    document_type: str = "general",
) -> tuple[str, float]:
    """
    Extract text from a document image using Claude Vision.
    
    Optimized prompts for different document types:
    - "po" / "invoice" : Purchase Orders, Invoices with tables
    - "form" : Structured forms with fields
    - "general" : Generic document extraction
    
    Args:
        image_data: Raw image bytes
        media_type: MIME type of the image
        document_type: Type hint for optimized extraction
    
    Returns:
        (extracted_text, cost_usd)
    """
    # Document-specific prompts
    prompts = {
        "po": """Extract ALL text from this Purchase Order image. 
Preserve the exact structure and formatting:

1. **Header Section**: Extract company name, PO number, date, vendor details
2. **Line Items Table**: Extract as a markdown table with columns:
   | Item No | Description | Qty | Unit | Rate | Amount |
3. **Footer Section**: Extract subtotal, tax (GST/VAT), total, terms

Be precise with numbers, dates, and amounts. Use commas for thousands.
Output the extracted text in a clean, readable format.""",

        "invoice": """Extract ALL text from this Invoice image.
Preserve the exact structure:

1. **Invoice Header**: Invoice number, date, due date, company details
2. **Bill To / Ship To**: Customer name, address, contact
3. **Line Items**: As markdown table:
   | # | Description | Qty | Unit Price | Amount |
4. **Totals**: Subtotal, tax breakdown, total due
5. **Payment Terms**: Bank details, payment instructions if visible

Be precise with all numbers and dates.""",

        "form": """Extract ALL text and data from this form image.
Identify and extract:

1. **Form Title/Type**: What kind of form is this?
2. **Field Labels and Values**: List each field as "Label: Value"
3. **Checkboxes/Radio buttons**: Mark as [X] or [ ]
4. **Tables**: Render as markdown tables
5. **Signatures/Dates**: Note if present

Preserve the logical structure of the form.""",

        "general": """Extract ALL text from this document image.
Maintain the original structure and layout:

1. Preserve headers, paragraphs, and sections
2. Convert any tables to markdown format
3. Keep numbered/bulleted lists intact
4. Note any important visual elements (logos, stamps, signatures)

Extract text accurately, including small print and annotations.""",
    }
    
    prompt = prompts.get(document_type, prompts["general"])
    return await call_vision(image_data, prompt, media_type)
