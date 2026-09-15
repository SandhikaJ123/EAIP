"""
Langfuse LLM Observability

From AGENT.md §19 P7:
- Add Langfuse callback to LiteLLM calls
- Track all LLM calls with cost, latency, tokens
- Enable debugging and cost monitoring

Provides visibility into LLM usage across the platform.
"""

import os
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

import structlog
from pydantic import BaseModel, Field

from core.config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class LangfuseConfig(BaseModel):
    """Langfuse configuration."""
    
    enabled: bool = Field(default=False, description="Enable Langfuse tracking")
    public_key: Optional[str] = Field(default=None, description="Langfuse public key")
    secret_key: Optional[str] = Field(default=None, description="Langfuse secret key")
    host: str = Field(default="https://cloud.langfuse.com", description="Langfuse host URL")
    
    # Sampling
    sample_rate: float = Field(default=1.0, description="Sampling rate (0-1)")
    
    # Metadata
    environment: str = Field(default="development", description="Environment tag")
    release: Optional[str] = Field(default=None, description="Release version")


def get_langfuse_config() -> LangfuseConfig:
    """Get Langfuse config from environment."""
    return LangfuseConfig(
        enabled=os.getenv("LANGFUSE_ENABLED", "false").lower() == "true",
        public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
        secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
        host=os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"),
        sample_rate=float(os.getenv("LANGFUSE_SAMPLE_RATE", "1.0")),
        environment=settings.environment,
        release=os.getenv("LANGFUSE_RELEASE"),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# LANGFUSE CLIENT WRAPPER
# ═══════════════════════════════════════════════════════════════════════════════


class LangfuseTracker:
    """
    Wrapper for Langfuse client.
    
    Provides methods for tracking LLM calls, traces, and spans.
    Falls back gracefully if Langfuse is not available.
    """
    
    def __init__(self, config: Optional[LangfuseConfig] = None):
        self.config = config or get_langfuse_config()
        self._client = None
        self._initialized = False
    
    def _initialize(self) -> bool:
        """Lazy initialize Langfuse client."""
        if self._initialized:
            return self._client is not None
        
        self._initialized = True
        
        if not self.config.enabled:
            logger.info("langfuse_disabled")
            return False
        
        if not self.config.public_key or not self.config.secret_key:
            logger.warning("langfuse_keys_missing")
            return False
        
        try:
            from langfuse import Langfuse
            
            self._client = Langfuse(
                public_key=self.config.public_key,
                secret_key=self.config.secret_key,
                host=self.config.host,
            )
            
            logger.info("langfuse_initialized", host=self.config.host)
            return True
        
        except ImportError:
            logger.warning("langfuse_not_installed")
            return False
        except Exception as e:
            logger.error("langfuse_init_failed", error=str(e))
            return False
    
    @property
    def is_enabled(self) -> bool:
        """Check if Langfuse is enabled and initialized."""
        return self._initialize()
    
    def should_sample(self) -> bool:
        """Check if this request should be sampled."""
        import random
        return random.random() < self.config.sample_rate
    
    def create_trace(
        self,
        name: str,
        user_id: Optional[str] = None,
        session_id: Optional[str] = None,
        metadata: Optional[dict] = None,
        tags: Optional[list[str]] = None,
    ) -> Optional["LangfuseTrace"]:
        """
        Create a new trace for a user request.
        
        Returns LangfuseTrace wrapper or None if disabled.
        """
        if not self.is_enabled or not self.should_sample():
            return None
        
        try:
            trace = self._client.trace(
                name=name,
                user_id=user_id,
                session_id=session_id,
                metadata={
                    **(metadata or {}),
                    "environment": self.config.environment,
                    "release": self.config.release,
                },
                tags=tags,
            )
            
            return LangfuseTrace(trace)
        
        except Exception as e:
            logger.warning("langfuse_trace_failed", error=str(e))
            return None
    
    def flush(self) -> None:
        """Flush pending events to Langfuse."""
        if self._client:
            try:
                self._client.flush()
            except Exception as e:
                logger.warning("langfuse_flush_failed", error=str(e))


class LangfuseTrace:
    """
    Wrapper for a Langfuse trace.
    
    Provides convenient methods for adding spans and generations.
    """
    
    def __init__(self, trace):
        self._trace = trace
        self.trace_id = trace.id if hasattr(trace, 'id') else str(uuid4())
    
    def span(
        self,
        name: str,
        input: Optional[Any] = None,
        metadata: Optional[dict] = None,
    ) -> "LangfuseSpan":
        """Create a span within this trace."""
        try:
            span = self._trace.span(
                name=name,
                input=input,
                metadata=metadata,
            )
            return LangfuseSpan(span)
        except Exception as e:
            logger.warning("langfuse_span_failed", error=str(e))
            return LangfuseSpan(None)
    
    def generation(
        self,
        name: str,
        model: str,
        input: Any,
        output: Optional[str] = None,
        usage: Optional[dict] = None,
        metadata: Optional[dict] = None,
        level: str = "DEFAULT",
    ) -> "LangfuseGeneration":
        """
        Record an LLM generation.
        
        Args:
            name: Name of the generation (e.g., "intent_classification")
            model: Model name (e.g., "claude-sonnet-4-20250514")
            input: Input messages/prompt
            output: Generated output text
            usage: Token usage dict with input_tokens, output_tokens, total_tokens
            metadata: Additional metadata
            level: Log level (DEFAULT, DEBUG, WARNING, ERROR)
        """
        try:
            gen = self._trace.generation(
                name=name,
                model=model,
                input=input,
                output=output,
                usage=usage,
                metadata=metadata,
                level=level,
            )
            return LangfuseGeneration(gen)
        except Exception as e:
            logger.warning("langfuse_generation_failed", error=str(e))
            return LangfuseGeneration(None)
    
    def update(
        self,
        output: Optional[Any] = None,
        metadata: Optional[dict] = None,
        status: Optional[str] = None,
    ) -> None:
        """Update trace with final output."""
        try:
            if self._trace:
                self._trace.update(
                    output=output,
                    metadata=metadata,
                    status_message=status,
                )
        except Exception as e:
            logger.warning("langfuse_trace_update_failed", error=str(e))
    
    def score(
        self,
        name: str,
        value: float,
        comment: Optional[str] = None,
    ) -> None:
        """Add a score to the trace (e.g., user feedback)."""
        try:
            if self._trace:
                self._trace.score(
                    name=name,
                    value=value,
                    comment=comment,
                )
        except Exception as e:
            logger.warning("langfuse_score_failed", error=str(e))


class LangfuseSpan:
    """Wrapper for a Langfuse span."""
    
    def __init__(self, span):
        self._span = span
    
    def end(
        self,
        output: Optional[Any] = None,
        status: Optional[str] = None,
    ) -> None:
        """End the span."""
        try:
            if self._span:
                self._span.end(output=output, status_message=status)
        except Exception as e:
            logger.warning("langfuse_span_end_failed", error=str(e))
    
    def update(
        self,
        output: Optional[Any] = None,
        metadata: Optional[dict] = None,
    ) -> None:
        """Update the span."""
        try:
            if self._span:
                self._span.update(output=output, metadata=metadata)
        except Exception as e:
            logger.warning("langfuse_span_update_failed", error=str(e))


class LangfuseGeneration:
    """Wrapper for a Langfuse generation."""
    
    def __init__(self, generation):
        self._generation = generation
    
    def end(
        self,
        output: Optional[str] = None,
        usage: Optional[dict] = None,
        level: str = "DEFAULT",
    ) -> None:
        """End the generation with output."""
        try:
            if self._generation:
                self._generation.end(
                    output=output,
                    usage=usage,
                    level=level,
                )
        except Exception as e:
            logger.warning("langfuse_gen_end_failed", error=str(e))
    
    def update(
        self,
        output: Optional[str] = None,
        usage: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> None:
        """Update the generation."""
        try:
            if self._generation:
                self._generation.update(
                    output=output,
                    usage=usage,
                    metadata=metadata,
                )
        except Exception as e:
            logger.warning("langfuse_gen_update_failed", error=str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# LITELLM CALLBACK
# ═══════════════════════════════════════════════════════════════════════════════


def get_litellm_langfuse_callback():
    """
    Get LiteLLM callback for Langfuse integration.
    
    Returns callback handler or None if Langfuse is disabled.
    """
    config = get_langfuse_config()
    
    if not config.enabled:
        return None
    
    if not config.public_key or not config.secret_key:
        return None
    
    try:
        from langfuse.callback import CallbackHandler
        
        callback = CallbackHandler(
            public_key=config.public_key,
            secret_key=config.secret_key,
            host=config.host,
        )
        
        return callback
    
    except ImportError:
        logger.warning("langfuse_callback_not_available")
        return None
    except Exception as e:
        logger.error("langfuse_callback_init_failed", error=str(e))
        return None


def setup_litellm_langfuse():
    """
    Setup LiteLLM with Langfuse callbacks.
    
    Call this during application startup.
    """
    config = get_langfuse_config()
    
    if not config.enabled:
        logger.info("langfuse_disabled_in_litellm")
        return
    
    try:
        import litellm
        
        # Set environment variables for LiteLLM's built-in Langfuse support
        os.environ["LANGFUSE_PUBLIC_KEY"] = config.public_key or ""
        os.environ["LANGFUSE_SECRET_KEY"] = config.secret_key or ""
        os.environ["LANGFUSE_HOST"] = config.host
        
        # Enable Langfuse logging in LiteLLM
        litellm.success_callback = ["langfuse"]
        litellm.failure_callback = ["langfuse"]
        
        logger.info("litellm_langfuse_setup_complete")
    
    except ImportError:
        logger.warning("litellm_not_available")
    except Exception as e:
        logger.error("litellm_langfuse_setup_failed", error=str(e))


# ═══════════════════════════════════════════════════════════════════════════════
# GLOBAL TRACKER INSTANCE
# ═══════════════════════════════════════════════════════════════════════════════


_tracker: Optional[LangfuseTracker] = None


def get_tracker() -> LangfuseTracker:
    """Get or create global Langfuse tracker instance."""
    global _tracker
    if _tracker is None:
        _tracker = LangfuseTracker()
    return _tracker


# ═══════════════════════════════════════════════════════════════════════════════
# CONVENIENCE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def trace_llm_call(
    name: str,
    model: str,
    messages: list[dict],
    response: str,
    usage: dict,
    user_id: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> None:
    """
    Convenience function to trace a single LLM call.
    
    Used when not tracking a full request trace.
    """
    tracker = get_tracker()
    
    if not tracker.is_enabled:
        return
    
    trace = tracker.create_trace(
        name=name,
        user_id=user_id,
        metadata=metadata,
    )
    
    if trace:
        trace.generation(
            name=name,
            model=model,
            input=messages,
            output=response,
            usage=usage,
            metadata=metadata,
        )
        
        tracker.flush()


def record_feedback(
    trace_id: str,
    score: float,
    feedback_type: str = "user_feedback",
    comment: Optional[str] = None,
) -> None:
    """
    Record user feedback for a trace.
    
    Args:
        trace_id: The Langfuse trace ID
        score: Feedback score (typically -1, 0, or 1)
        feedback_type: Type of feedback
        comment: Optional comment
    """
    tracker = get_tracker()
    
    if not tracker.is_enabled:
        return
    
    try:
        if tracker._client:
            tracker._client.score(
                trace_id=trace_id,
                name=feedback_type,
                value=score,
                comment=comment,
            )
            tracker.flush()
    except Exception as e:
        logger.warning("langfuse_feedback_failed", error=str(e))
