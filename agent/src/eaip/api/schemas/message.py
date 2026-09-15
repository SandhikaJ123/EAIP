"""
Message Schemas

Pydantic models and dataclasses for message-related types.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class IntentResult:
    """
    Result of intent classification.
    
    Returned by the classify() function with:
    - intent: The classified intent string (e.g., "doc_qa", "data_query")
    - confidence: Classification confidence 0.0-1.0
    - output_format: Detected output format ("chat", "excel", "chart", etc.)
    - reuse_last_chunks: Whether to reuse previous conversation chunks (follow-up)
    - needs_clarification: Whether user should be shown clarification options
    - clarification_options: List of suggested queries if clarification needed
    """
    intent: str
    confidence: float
    output_format: str = "chat"
    reuse_last_chunks: bool = False
    needs_clarification: bool = False
    clarification_options: list[str] = field(default_factory=list)
