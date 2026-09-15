"""
Cross-Document Conflict Detector

From AGENT.md §9 step 6:
- Scan retrieved chunks for factual contradictions
- Flag both versions when conflict detected
- Surface conflicts to user with citations

Helps users identify when documents contain conflicting information.
"""

import re
from datetime import datetime
from typing import Optional

import structlog
from pydantic import BaseModel, Field

from ..config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class ConflictingClaim(BaseModel):
    """A pair of conflicting claims from different documents."""
    
    claim_a: str
    doc_a_id: str
    doc_a_title: str
    doc_a_section: Optional[str]
    chunk_a_id: str
    
    claim_b: str
    doc_b_id: str
    doc_b_title: str
    doc_b_section: Optional[str]
    chunk_b_id: str
    
    conflict_type: str  # numeric, date, status, policy, factual
    confidence: float
    explanation: str


class ConflictDetectionResult(BaseModel):
    """Result of conflict detection across chunks."""
    
    conflicts: list[ConflictingClaim]
    chunks_analyzed: int
    potential_conflicts: int
    confirmed_conflicts: int


# ═══════════════════════════════════════════════════════════════════════════════
# CONFLICT PATTERNS
# ═══════════════════════════════════════════════════════════════════════════════


# Numeric patterns: amounts, percentages, counts
NUMERIC_PATTERN = re.compile(
    r'(?:Rs\.?|₹|INR|USD|\$)?[\s]*[\d,]+(?:\.\d+)?(?:\s*(?:lakhs?|crores?|million|billion|%|percent))?',
    re.IGNORECASE
)

# Date patterns
DATE_PATTERN = re.compile(
    r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2}|'
    r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[\s,]+\d{1,2}(?:[\s,]+\d{4})?|'
    r'\d{1,2}(?:st|nd|rd|th)?[\s]+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*(?:[\s,]+\d{4})?',
    re.IGNORECASE
)

# Status keywords
STATUS_KEYWORDS = {
    "active", "inactive", "pending", "approved", "rejected", "completed",
    "in progress", "on hold", "cancelled", "terminated", "expired",
    "valid", "invalid", "enabled", "disabled",
}

# Policy keywords - often indicate rules
POLICY_KEYWORDS = {
    "must", "shall", "required", "mandatory", "prohibited", "allowed",
    "not allowed", "forbidden", "permitted", "cannot", "can only",
    "maximum", "minimum", "limit", "threshold",
}


# ═══════════════════════════════════════════════════════════════════════════════
# EXTRACTION FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def extract_numeric_claims(text: str) -> list[tuple[str, str]]:
    """
    Extract claims with numeric values.
    
    Returns list of (context, value) tuples.
    """
    claims = []
    
    for match in NUMERIC_PATTERN.finditer(text):
        value = match.group().strip()
        if not value or value in (".", ","):
            continue
        
        # Get surrounding context (sentence or clause)
        start = max(0, match.start() - 100)
        end = min(len(text), match.end() + 50)
        context = text[start:end].strip()
        
        # Clean up context
        context = re.sub(r'\s+', ' ', context)
        
        claims.append((context, value))
    
    return claims


def extract_date_claims(text: str) -> list[tuple[str, str]]:
    """
    Extract claims with date values.
    
    Returns list of (context, date) tuples.
    """
    claims = []
    
    for match in DATE_PATTERN.finditer(text):
        date_str = match.group().strip()
        
        # Get surrounding context
        start = max(0, match.start() - 100)
        end = min(len(text), match.end() + 50)
        context = text[start:end].strip()
        context = re.sub(r'\s+', ' ', context)
        
        claims.append((context, date_str))
    
    return claims


def extract_status_claims(text: str) -> list[tuple[str, str]]:
    """
    Extract claims about status.
    
    Returns list of (context, status) tuples.
    """
    claims = []
    text_lower = text.lower()
    
    for status in STATUS_KEYWORDS:
        pattern = re.compile(rf'\b{re.escape(status)}\b', re.IGNORECASE)
        
        for match in pattern.finditer(text_lower):
            # Get surrounding context
            start = max(0, match.start() - 100)
            end = min(len(text_lower), match.end() + 100)
            context = text[start:end].strip()
            context = re.sub(r'\s+', ' ', context)
            
            claims.append((context, status))
    
    return claims


def extract_policy_claims(text: str) -> list[tuple[str, str]]:
    """
    Extract policy statements.
    
    Returns list of (statement, keyword) tuples.
    """
    claims = []
    
    for keyword in POLICY_KEYWORDS:
        pattern = re.compile(rf'\b{re.escape(keyword)}\b', re.IGNORECASE)
        
        for match in pattern.finditer(text):
            # Get the sentence containing the keyword
            start = text.rfind('.', 0, match.start()) + 1
            end = text.find('.', match.end())
            if end == -1:
                end = len(text)
            
            sentence = text[start:end].strip()
            sentence = re.sub(r'\s+', ' ', sentence)
            
            if len(sentence) > 20:  # Ignore very short matches
                claims.append((sentence, keyword))
    
    return claims


# ═══════════════════════════════════════════════════════════════════════════════
# CONFLICT DETECTION
# ═══════════════════════════════════════════════════════════════════════════════


def normalize_numeric(value: str) -> Optional[float]:
    """Normalize numeric value for comparison."""
    try:
        # Remove currency symbols and commas (keep decimal points)
        cleaned = re.sub(r'[₹$,\s]', '', value)
        cleaned = re.sub(r'\bRs\.?\b', '', cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r'\bINR\b', '', cleaned, flags=re.IGNORECASE)
        
        # Handle lakhs/crores
        if 'lakh' in value.lower():
            multiplier = 100000
        elif 'crore' in value.lower():
            multiplier = 10000000
        elif 'million' in value.lower():
            multiplier = 1000000
        elif 'billion' in value.lower():
            multiplier = 1000000000
        else:
            multiplier = 1
        
        # Extract the number
        num_match = re.search(r'[\d.]+', cleaned)
        if num_match:
            return float(num_match.group()) * multiplier
        
        return None
    except ValueError:
        return None


def are_numerics_conflicting(
    value_a: str,
    value_b: str,
    context_a: str,
    context_b: str,
    threshold: float = 0.1,
) -> tuple[bool, str]:
    """
    Check if two numeric values conflict.
    
    Returns (is_conflict, explanation).
    """
    num_a = normalize_numeric(value_a)
    num_b = normalize_numeric(value_b)
    
    if num_a is None or num_b is None:
        return False, ""
    
    if num_a == 0 and num_b == 0:
        return False, ""
    
    # Calculate relative difference
    max_val = max(abs(num_a), abs(num_b))
    if max_val == 0:
        return False, ""
    
    diff = abs(num_a - num_b) / max_val
    
    if diff > threshold:
        return True, f"Values differ by {diff*100:.1f}%: {value_a} vs {value_b}"
    
    return False, ""


def are_dates_conflicting(
    date_a: str,
    date_b: str,
    context_a: str,
    context_b: str,
) -> tuple[bool, str]:
    """
    Check if two date references conflict.
    
    Simple heuristic: different dates for same event type.
    """
    # Normalize dates (simplified)
    def extract_year(date_str: str) -> Optional[int]:
        match = re.search(r'20\d{2}|19\d{2}', date_str)
        return int(match.group()) if match else None
    
    year_a = extract_year(date_a)
    year_b = extract_year(date_b)
    
    if year_a and year_b and year_a != year_b:
        # Check if contexts seem to refer to same thing
        # Look for common keywords
        words_a = set(context_a.lower().split())
        words_b = set(context_b.lower().split())
        common = words_a & words_b
        
        # If significant overlap, might be about same thing
        meaningful_common = {w for w in common if len(w) > 4}
        
        if len(meaningful_common) >= 3:
            return True, f"Different dates for similar context: {date_a} vs {date_b}"
    
    return False, ""


def are_statuses_conflicting(
    status_a: str,
    status_b: str,
    context_a: str,
    context_b: str,
) -> tuple[bool, str]:
    """
    Check if two status claims conflict.
    """
    # Define opposite statuses
    opposites = {
        ("active", "inactive"),
        ("active", "terminated"),
        ("active", "expired"),
        ("approved", "rejected"),
        ("approved", "pending"),
        ("valid", "invalid"),
        ("enabled", "disabled"),
        ("allowed", "prohibited"),
        ("allowed", "forbidden"),
        ("permitted", "forbidden"),
    }
    
    status_pair = (status_a.lower(), status_b.lower())
    reverse_pair = (status_b.lower(), status_a.lower())
    
    if status_pair in opposites or reverse_pair in opposites:
        # Check context similarity
        words_a = set(context_a.lower().split())
        words_b = set(context_b.lower().split())
        common = words_a & words_b
        meaningful_common = {w for w in common if len(w) > 4}
        
        if len(meaningful_common) >= 2:
            return True, f"Conflicting status: '{status_a}' vs '{status_b}'"
    
    return False, ""


# ═══════════════════════════════════════════════════════════════════════════════
# CONFLICT DETECTOR SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class ConflictDetector:
    """
    Service for detecting factual conflicts across documents.
    
    Analyzes retrieved chunks for contradictory information.
    """
    
    def __init__(self):
        self.min_confidence = 0.6
    
    def detect_conflicts(
        self,
        chunks: list[dict],
    ) -> ConflictDetectionResult:
        """
        Detect conflicts across retrieved chunks.
        
        Args:
            chunks: List of chunk dicts with keys:
                - chunk_id, doc_id, doc_title, section, text
        
        Returns:
            ConflictDetectionResult with detected conflicts
        """
        conflicts = []
        potential = 0
        
        # Compare each pair of chunks from different documents
        for i, chunk_a in enumerate(chunks):
            for j, chunk_b in enumerate(chunks[i+1:], i+1):
                # Skip chunks from same document
                if chunk_a.get("doc_id") == chunk_b.get("doc_id"):
                    continue
                
                # Check for conflicts
                chunk_conflicts = self._compare_chunks(chunk_a, chunk_b)
                potential += 1
                
                conflicts.extend(chunk_conflicts)
        
        return ConflictDetectionResult(
            conflicts=conflicts,
            chunks_analyzed=len(chunks),
            potential_conflicts=potential,
            confirmed_conflicts=len(conflicts),
        )
    
    def _compare_chunks(
        self,
        chunk_a: dict,
        chunk_b: dict,
    ) -> list[ConflictingClaim]:
        """Compare two chunks for conflicts."""
        conflicts = []
        
        text_a = chunk_a.get("text", "")
        text_b = chunk_b.get("text", "")
        
        # Check numeric conflicts
        numerics_a = extract_numeric_claims(text_a)
        numerics_b = extract_numeric_claims(text_b)
        
        for context_a, value_a in numerics_a:
            for context_b, value_b in numerics_b:
                is_conflict, explanation = are_numerics_conflicting(
                    value_a, value_b, context_a, context_b
                )
                if is_conflict:
                    conflicts.append(ConflictingClaim(
                        claim_a=context_a,
                        doc_a_id=chunk_a.get("doc_id", ""),
                        doc_a_title=chunk_a.get("doc_title", ""),
                        doc_a_section=chunk_a.get("section"),
                        chunk_a_id=chunk_a.get("chunk_id", ""),
                        claim_b=context_b,
                        doc_b_id=chunk_b.get("doc_id", ""),
                        doc_b_title=chunk_b.get("doc_title", ""),
                        doc_b_section=chunk_b.get("section"),
                        chunk_b_id=chunk_b.get("chunk_id", ""),
                        conflict_type="numeric",
                        confidence=0.8,
                        explanation=explanation,
                    ))
        
        # Check status conflicts
        statuses_a = extract_status_claims(text_a)
        statuses_b = extract_status_claims(text_b)
        
        for context_a, status_a in statuses_a:
            for context_b, status_b in statuses_b:
                is_conflict, explanation = are_statuses_conflicting(
                    status_a, status_b, context_a, context_b
                )
                if is_conflict:
                    conflicts.append(ConflictingClaim(
                        claim_a=context_a,
                        doc_a_id=chunk_a.get("doc_id", ""),
                        doc_a_title=chunk_a.get("doc_title", ""),
                        doc_a_section=chunk_a.get("section"),
                        chunk_a_id=chunk_a.get("chunk_id", ""),
                        claim_b=context_b,
                        doc_b_id=chunk_b.get("doc_id", ""),
                        doc_b_title=chunk_b.get("doc_title", ""),
                        doc_b_section=chunk_b.get("section"),
                        chunk_b_id=chunk_b.get("chunk_id", ""),
                        conflict_type="status",
                        confidence=0.75,
                        explanation=explanation,
                    ))
        
        # Check date conflicts
        dates_a = extract_date_claims(text_a)
        dates_b = extract_date_claims(text_b)
        
        for context_a, date_a in dates_a:
            for context_b, date_b in dates_b:
                is_conflict, explanation = are_dates_conflicting(
                    date_a, date_b, context_a, context_b
                )
                if is_conflict:
                    conflicts.append(ConflictingClaim(
                        claim_a=context_a,
                        doc_a_id=chunk_a.get("doc_id", ""),
                        doc_a_title=chunk_a.get("doc_title", ""),
                        doc_a_section=chunk_a.get("section"),
                        chunk_a_id=chunk_a.get("chunk_id", ""),
                        claim_b=context_b,
                        doc_b_id=chunk_b.get("doc_id", ""),
                        doc_b_title=chunk_b.get("doc_title", ""),
                        doc_b_section=chunk_b.get("section"),
                        chunk_b_id=chunk_b.get("chunk_id", ""),
                        conflict_type="date",
                        confidence=0.7,
                        explanation=explanation,
                    ))
        
        return conflicts
    
    def format_conflicts_for_user(
        self,
        result: ConflictDetectionResult,
    ) -> str:
        """
        Format conflicts for display to user.
        
        Returns markdown-formatted conflict report.
        """
        if not result.conflicts:
            return ""
        
        lines = [
            "\n⚠️ **Potential Document Conflicts Detected**\n",
            "The following information appears to conflict across documents:\n",
        ]
        
        for i, conflict in enumerate(result.conflicts, 1):
            lines.append(f"\n**Conflict {i}** ({conflict.conflict_type}):\n")
            lines.append(f"- **{conflict.doc_a_title}**: \"{conflict.claim_a[:100]}...\"\n")
            lines.append(f"- **{conflict.doc_b_title}**: \"{conflict.claim_b[:100]}...\"\n")
            lines.append(f"- _Explanation: {conflict.explanation}_\n")
        
        lines.append("\n_Please verify which source is authoritative._\n")
        
        return "".join(lines)


# ═══════════════════════════════════════════════════════════════════════════════
# INTEGRATION WITH QUERY PIPELINE
# ═══════════════════════════════════════════════════════════════════════════════


def check_for_conflicts(
    chunks: list[dict],
) -> tuple[list[ConflictingClaim], str]:
    """
    Check retrieved chunks for conflicts.
    
    Called in query pipeline after retrieval.
    
    Returns (conflicts_list, user_message).
    """
    detector = ConflictDetector()
    result = detector.detect_conflicts(chunks)
    
    if result.confirmed_conflicts > 0:
        logger.warning(
            "conflicts_detected",
            count=result.confirmed_conflicts,
            types=[c.conflict_type for c in result.conflicts],
        )
        
        message = detector.format_conflicts_for_user(result)
        return result.conflicts, message
    
    return [], ""

