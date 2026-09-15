"""
EAIP Security Module

Contains:
- Prompt injection detection
- PII detection (optional)
"""

from .injection_detector import (
    detect_injection,
    scan_chunk,
    scan_chunks,
    scan_text,
    build_safe_system_prompt,
    FLAG_PREFIX,
    SYSTEM_PROMPT_COUNTER,
)

__all__ = [
    "detect_injection",
    "scan_chunk",
    "scan_chunks",
    "scan_text",
    "build_safe_system_prompt",
    "FLAG_PREFIX",
    "SYSTEM_PROMPT_COUNTER",
]
