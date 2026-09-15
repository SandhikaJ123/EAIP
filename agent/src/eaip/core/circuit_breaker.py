"""
Circuit Breaker Module

Implements circuit breaker pattern for fault tolerance:
- CLOSED: Normal operation, requests pass through
- OPEN: After failure_threshold failures, reject all requests
- HALF_OPEN: After recovery_timeout, allow one test request

Default: Open after 3 failures, half-open after 30 seconds.
"""

import asyncio
from datetime import datetime
from enum import Enum
from typing import Any, Callable, TypeVar, Optional
from functools import wraps

import structlog

logger = structlog.get_logger()

T = TypeVar("T")


class CircuitState(Enum):
    """Circuit breaker states."""
    CLOSED = "closed"       # Normal operation
    OPEN = "open"           # Failing, reject all calls
    HALF_OPEN = "half_open" # Testing if service recovered


class CircuitBreaker:
    """
    Circuit breaker implementation.
    
    Usage:
        breaker = CircuitBreaker("anthropic", failure_threshold=3, recovery_timeout=30)
        
        @breaker.protect
        async def call_claude():
            ...
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout: int = 30,
        success_threshold: int = 1,
    ):
        """
        Initialize circuit breaker.
        
        Args:
            name: Service name for logging
            failure_threshold: Failures before opening circuit
            recovery_timeout: Seconds before half-open
            success_threshold: Successes in half-open to close
        """
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.success_threshold = success_threshold

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time: Optional[datetime] = None
        self._lock = asyncio.Lock()

    @property
    def state(self) -> CircuitState:
        """Get current circuit state."""
        return self._state

    @property
    def is_closed(self) -> bool:
        """Check if circuit is closed (normal operation)."""
        return self._state == CircuitState.CLOSED

    @property
    def is_open(self) -> bool:
        """Check if circuit is open (rejecting calls)."""
        return self._state == CircuitState.OPEN

    async def _check_state(self) -> bool:
        """
        Check and potentially transition circuit state.
        
        Returns True if request should proceed, False if rejected.
        """
        async with self._lock:
            now = datetime.utcnow()

            if self._state == CircuitState.CLOSED:
                return True

            if self._state == CircuitState.OPEN:
                # Check if recovery timeout has passed
                if self._last_failure_time and \
                   (now - self._last_failure_time).total_seconds() >= self.recovery_timeout:
                    logger.info(
                        "circuit_half_open",
                        service=self.name,
                        after_seconds=self.recovery_timeout,
                    )
                    self._state = CircuitState.HALF_OPEN
                    self._success_count = 0
                    return True
                return False

            if self._state == CircuitState.HALF_OPEN:
                return True

            return True

    async def _record_success(self) -> None:
        """Record successful call."""
        async with self._lock:
            self._failure_count = 0

            if self._state == CircuitState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self.success_threshold:
                    logger.info(
                        "circuit_closed",
                        service=self.name,
                        reason="recovery_successful",
                    )
                    self._state = CircuitState.CLOSED

    async def _record_failure(self, error: Exception) -> None:
        """Record failed call and potentially open circuit."""
        async with self._lock:
            self._failure_count += 1
            self._last_failure_time = datetime.utcnow()

            if self._state == CircuitState.HALF_OPEN:
                logger.warning(
                    "circuit_reopened",
                    service=self.name,
                    error=str(error),
                )
                self._state = CircuitState.OPEN
                self._failure_count = self.failure_threshold

            elif self._failure_count >= self.failure_threshold:
                logger.warning(
                    "circuit_opened",
                    service=self.name,
                    failures=self._failure_count,
                    error=str(error),
                )
                self._state = CircuitState.OPEN

    def protect(self, func: Callable[..., T]) -> Callable[..., T]:
        """
        Decorator to protect a function with circuit breaker.
        
        Usage:
            @breaker.protect
            async def call_api():
                ...
        """
        @wraps(func)
        async def wrapper(*args: Any, **kwargs: Any) -> T:
            if not await self._check_state():
                raise CircuitOpenError(
                    f"Circuit breaker '{self.name}' is open. "
                    f"Service unavailable."
                )
            
            try:
                result = await func(*args, **kwargs)
                await self._record_success()
                return result
            except Exception as e:
                await self._record_failure(e)
                raise
        
        return wrapper

    async def call(self, func: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """
        Call a function through the circuit breaker.
        
        Alternative to decorator for one-off calls.
        """
        if not await self._check_state():
            raise CircuitOpenError(
                f"Circuit breaker '{self.name}' is open. "
                f"Service unavailable."
            )
        
        try:
            result = await func(*args, **kwargs)
            await self._record_success()
            return result
        except Exception as e:
            await self._record_failure(e)
            raise

    def reset(self) -> None:
        """Manually reset circuit breaker to closed state."""
        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = None
        logger.info("circuit_reset", service=self.name)


class CircuitOpenError(Exception):
    """Raised when circuit is open and call is rejected."""
    pass


# ═══════════════════════════════════════════════════════════════════════════════
# GLOBAL BREAKERS
# ═══════════════════════════════════════════════════════════════════════════════

# Per-service circuit breakers
_breakers: dict[str, CircuitBreaker] = {}


def get_breaker(
    name: str,
    failure_threshold: int = 3,
    recovery_timeout: int = 30,
) -> CircuitBreaker:
    """
    Get or create a circuit breaker for a service.
    
    Args:
        name: Service name
        failure_threshold: Failures before opening
        recovery_timeout: Seconds before half-open
    
    Returns:
        CircuitBreaker instance
    """
    if name not in _breakers:
        _breakers[name] = CircuitBreaker(
            name=name,
            failure_threshold=failure_threshold,
            recovery_timeout=recovery_timeout,
        )
    return _breakers[name]

