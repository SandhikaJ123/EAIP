"""
PII Detection Service

From AGENT.md §12 step 4:
- Presidio for offline PII detection (no cloud dependency)
- Detects Indian PII: Aadhaar, PAN, phone numbers, email
- Used before ingesting HR/Finance documents
- Redacts or flags PII based on configuration

Controlled by ENABLE_PII_DETECTION feature flag.
"""

import re
from typing import Optional

import structlog
from pydantic import BaseModel, Field

from core.config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class PIIConfig(BaseModel):
    """PII detection configuration."""
    
    enabled: bool = Field(default=False, description="Whether PII detection is enabled")
    redact: bool = Field(default=True, description="Redact PII (True) or just flag (False)")
    redaction_char: str = Field(default="█", description="Character used for redaction")
    min_score: float = Field(default=0.7, description="Minimum confidence score (0-1)")
    
    # Entity types to detect
    detect_aadhaar: bool = Field(default=True, description="Detect Aadhaar numbers")
    detect_pan: bool = Field(default=True, description="Detect PAN numbers")
    detect_phone: bool = Field(default=True, description="Detect phone numbers")
    detect_email: bool = Field(default=True, description="Detect email addresses")
    detect_names: bool = Field(default=False, description="Detect person names (noisy)")
    detect_bank_account: bool = Field(default=True, description="Detect bank account numbers")
    detect_credit_card: bool = Field(default=True, description="Detect credit card numbers")


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class PIIEntity(BaseModel):
    """A detected PII entity."""
    
    entity_type: str
    text: str
    start: int
    end: int
    score: float
    redacted_text: str


class PIIResult(BaseModel):
    """Result of PII detection."""
    
    original_text: str
    redacted_text: str
    entities: list[PIIEntity]
    has_pii: bool
    entity_counts: dict[str, int]


# ═══════════════════════════════════════════════════════════════════════════════
# INDIAN PII PATTERNS
# ═══════════════════════════════════════════════════════════════════════════════


# Aadhaar: 12 digits, often formatted as XXXX XXXX XXXX
AADHAAR_PATTERN = re.compile(
    r'\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b'
)

# PAN: 5 letters, 4 digits, 1 letter (e.g., ABCDE1234F)
PAN_PATTERN = re.compile(
    r'\b[A-Z]{5}\d{4}[A-Z]\b',
    re.IGNORECASE
)

# Indian phone: +91 or 0 prefix, 10 digits
PHONE_PATTERN = re.compile(
    r'(?:\+91[\s-]?|0)?[6-9]\d{9}\b'
)

# Email addresses
EMAIL_PATTERN = re.compile(
    r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
)

# Bank account numbers (8-18 digits)
BANK_ACCOUNT_PATTERN = re.compile(
    r'\b\d{8,18}\b'
)

# Credit card numbers (13-19 digits, may have spaces/dashes)
CREDIT_CARD_PATTERN = re.compile(
    r'\b(?:\d{4}[\s-]?){3,4}\d{1,4}\b'
)


# ═══════════════════════════════════════════════════════════════════════════════
# PII DETECTOR (REGEX-BASED FALLBACK)
# ═══════════════════════════════════════════════════════════════════════════════


class RegexPIIDetector:
    """
    Regex-based PII detector.
    
    Fallback when Presidio is not available.
    """
    
    def __init__(self, config: Optional[PIIConfig] = None):
        self.config = config or PIIConfig()
    
    def detect(self, text: str) -> PIIResult:
        """Detect PII in text using regex patterns."""
        entities = []
        
        # Detect each entity type
        if self.config.detect_aadhaar:
            entities.extend(self._find_matches(text, AADHAAR_PATTERN, "AADHAAR"))
        
        if self.config.detect_pan:
            entities.extend(self._find_matches(text, PAN_PATTERN, "PAN"))
        
        if self.config.detect_phone:
            entities.extend(self._find_matches(text, PHONE_PATTERN, "PHONE"))
        
        if self.config.detect_email:
            entities.extend(self._find_matches(text, EMAIL_PATTERN, "EMAIL"))
        
        if self.config.detect_bank_account:
            # Filter to avoid false positives (need context)
            bank_matches = self._find_matches(text, BANK_ACCOUNT_PATTERN, "BANK_ACCOUNT")
            # Only keep if near banking keywords
            entities.extend(self._filter_bank_accounts(text, bank_matches))
        
        if self.config.detect_credit_card:
            cc_matches = self._find_matches(text, CREDIT_CARD_PATTERN, "CREDIT_CARD")
            # Validate with Luhn algorithm
            entities.extend(self._validate_credit_cards(cc_matches))
        
        # Sort by position
        entities.sort(key=lambda e: e.start)
        
        # Create redacted text
        redacted_text = self._redact(text, entities) if self.config.redact else text
        
        # Count entities by type
        entity_counts = {}
        for entity in entities:
            entity_counts[entity.entity_type] = entity_counts.get(entity.entity_type, 0) + 1
        
        return PIIResult(
            original_text=text,
            redacted_text=redacted_text,
            entities=entities,
            has_pii=len(entities) > 0,
            entity_counts=entity_counts,
        )
    
    def _find_matches(
        self,
        text: str,
        pattern: re.Pattern,
        entity_type: str,
    ) -> list[PIIEntity]:
        """Find all matches of a pattern."""
        entities = []
        
        for match in pattern.finditer(text):
            redacted = self.config.redaction_char * len(match.group())
            
            entities.append(PIIEntity(
                entity_type=entity_type,
                text=match.group(),
                start=match.start(),
                end=match.end(),
                score=0.9,  # High confidence for regex matches
                redacted_text=redacted,
            ))
        
        return entities
    
    def _filter_bank_accounts(
        self,
        text: str,
        candidates: list[PIIEntity],
    ) -> list[PIIEntity]:
        """Filter bank account candidates by context."""
        banking_keywords = [
            "account", "a/c", "bank", "ifsc", "branch",
            "savings", "current", "deposit",
        ]
        
        text_lower = text.lower()
        filtered = []
        
        for entity in candidates:
            # Check if banking keyword is within 50 chars
            start = max(0, entity.start - 50)
            end = min(len(text), entity.end + 50)
            context = text_lower[start:end]
            
            if any(kw in context for kw in banking_keywords):
                filtered.append(entity)
        
        return filtered
    
    def _validate_credit_cards(
        self,
        candidates: list[PIIEntity],
    ) -> list[PIIEntity]:
        """Validate credit card numbers with Luhn algorithm."""
        validated = []
        
        for entity in candidates:
            # Remove spaces/dashes
            digits = re.sub(r'[\s-]', '', entity.text)
            
            if len(digits) >= 13 and self._luhn_check(digits):
                validated.append(entity)
        
        return validated
    
    def _luhn_check(self, card_number: str) -> bool:
        """Luhn algorithm to validate credit card numbers."""
        try:
            digits = [int(d) for d in card_number]
            odd_digits = digits[-1::-2]
            even_digits = digits[-2::-2]
            
            checksum = sum(odd_digits)
            for d in even_digits:
                checksum += sum(divmod(d * 2, 10))
            
            return checksum % 10 == 0
        except ValueError:
            return False
    
    def _redact(self, text: str, entities: list[PIIEntity]) -> str:
        """Redact PII from text."""
        # Work backwards to preserve positions
        result = text
        for entity in reversed(entities):
            result = result[:entity.start] + entity.redacted_text + result[entity.end:]
        return result


# ═══════════════════════════════════════════════════════════════════════════════
# PRESIDIO PII DETECTOR
# ═══════════════════════════════════════════════════════════════════════════════


class PresidioPIIDetector:
    """
    PII detector using Microsoft Presidio.
    
    Uses local NLP models for detection - no cloud dependency.
    """
    
    def __init__(self, config: Optional[PIIConfig] = None):
        self.config = config or PIIConfig()
        self._analyzer = None
        self._anonymizer = None
        self._initialized = False
    
    def _initialize(self) -> None:
        """Lazy initialization of Presidio components."""
        if self._initialized:
            return
        
        try:
            from presidio_analyzer import AnalyzerEngine, PatternRecognizer, Pattern
            from presidio_anonymizer import AnonymizerEngine
            
            # Create analyzer with custom Indian recognizers
            self._analyzer = AnalyzerEngine()
            
            # Add Aadhaar recognizer
            aadhaar_recognizer = PatternRecognizer(
                supported_entity="AADHAAR",
                patterns=[
                    Pattern(
                        name="aadhaar",
                        regex=r'\b[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}\b',
                        score=0.9,
                    ),
                ],
            )
            self._analyzer.registry.add_recognizer(aadhaar_recognizer)
            
            # Add PAN recognizer
            pan_recognizer = PatternRecognizer(
                supported_entity="PAN",
                patterns=[
                    Pattern(
                        name="pan",
                        regex=r'\b[A-Z]{5}\d{4}[A-Z]\b',
                        score=0.95,
                    ),
                ],
            )
            self._analyzer.registry.add_recognizer(pan_recognizer)
            
            # Add Indian phone recognizer
            phone_recognizer = PatternRecognizer(
                supported_entity="IN_PHONE",
                patterns=[
                    Pattern(
                        name="in_phone",
                        regex=r'(?:\+91[\s-]?|0)?[6-9]\d{9}\b',
                        score=0.85,
                    ),
                ],
            )
            self._analyzer.registry.add_recognizer(phone_recognizer)
            
            # Create anonymizer
            self._anonymizer = AnonymizerEngine()
            
            self._initialized = True
            logger.info("presidio_initialized")
        
        except ImportError as e:
            logger.warning("presidio_not_available", error=str(e))
            raise
    
    def detect(self, text: str) -> PIIResult:
        """Detect PII using Presidio."""
        self._initialize()
        
        from presidio_analyzer import RecognizerResult
        from presidio_anonymizer import OperatorConfig
        from presidio_anonymizer.entities import OperatorResult
        
        # Build entity list based on config
        entities_to_analyze = []
        
        if self.config.detect_aadhaar:
            entities_to_analyze.append("AADHAAR")
        if self.config.detect_pan:
            entities_to_analyze.append("PAN")
        if self.config.detect_phone:
            entities_to_analyze.extend(["IN_PHONE", "PHONE_NUMBER"])
        if self.config.detect_email:
            entities_to_analyze.append("EMAIL_ADDRESS")
        if self.config.detect_names:
            entities_to_analyze.append("PERSON")
        if self.config.detect_credit_card:
            entities_to_analyze.append("CREDIT_CARD")
        
        # Analyze
        results = self._analyzer.analyze(
            text=text,
            entities=entities_to_analyze,
            language="en",
        )
        
        # Filter by score
        results = [r for r in results if r.score >= self.config.min_score]
        
        # Convert to PIIEntity
        entities = []
        for r in results:
            original_text = text[r.start:r.end]
            redacted = self.config.redaction_char * len(original_text)
            
            entities.append(PIIEntity(
                entity_type=r.entity_type,
                text=original_text,
                start=r.start,
                end=r.end,
                score=r.score,
                redacted_text=redacted,
            ))
        
        # Sort by position
        entities.sort(key=lambda e: e.start)
        
        # Redact if configured
        if self.config.redact and entities:
            redacted_text = self._redact(text, entities)
        else:
            redacted_text = text
        
        # Count entities
        entity_counts = {}
        for entity in entities:
            entity_counts[entity.entity_type] = entity_counts.get(entity.entity_type, 0) + 1
        
        return PIIResult(
            original_text=text,
            redacted_text=redacted_text,
            entities=entities,
            has_pii=len(entities) > 0,
            entity_counts=entity_counts,
        )
    
    def _redact(self, text: str, entities: list[PIIEntity]) -> str:
        """Redact PII from text."""
        result = text
        for entity in reversed(entities):
            result = result[:entity.start] + entity.redacted_text + result[entity.end:]
        return result


# ═══════════════════════════════════════════════════════════════════════════════
# PII SERVICE (FACADE)
# ═══════════════════════════════════════════════════════════════════════════════


class PIIService:
    """
    PII detection service.
    
    Automatically uses Presidio if available, otherwise falls back to regex.
    Controlled by ENABLE_PII_DETECTION feature flag.
    """
    
    def __init__(self, config: Optional[PIIConfig] = None):
        self.config = config or PIIConfig(enabled=settings.enable_pii_detection)
        self._detector = None
    
    @property
    def detector(self):
        """Lazy load detector."""
        if self._detector is None:
            try:
                # Try Presidio detector first
                detector = PresidioPIIDetector(self.config)
                # Force initialization to check if Presidio is available
                detector._initialize()
                self._detector = detector
                logger.info("using_presidio_detector")
            except (ImportError, ModuleNotFoundError):
                self._detector = RegexPIIDetector(self.config)
                logger.info("using_regex_detector")
        return self._detector
    
    def is_enabled(self) -> bool:
        """Check if PII detection is enabled."""
        return self.config.enabled
    
    def detect(self, text: str) -> PIIResult:
        """
        Detect PII in text.
        
        Returns PIIResult with entities and optionally redacted text.
        """
        if not self.config.enabled:
            return PIIResult(
                original_text=text,
                redacted_text=text,
                entities=[],
                has_pii=False,
                entity_counts={},
            )
        
        return self.detector.detect(text)
    
    def redact(self, text: str) -> str:
        """
        Convenience method to just redact PII.
        
        Returns redacted text.
        """
        result = self.detect(text)
        return result.redacted_text
    
    def has_pii(self, text: str) -> bool:
        """
        Quick check if text contains PII.
        
        Returns True if any PII detected.
        """
        result = self.detect(text)
        return result.has_pii
    
    def scan_document(
        self,
        chunks: list[str],
        doc_id: str,
    ) -> dict:
        """
        Scan document chunks for PII.
        
        Returns summary of PII found across all chunks.
        """
        log = logger.bind(doc_id=doc_id)
        
        all_entities = []
        chunks_with_pii = 0
        redacted_chunks = []
        
        for i, chunk in enumerate(chunks):
            result = self.detect(chunk)
            
            if result.has_pii:
                chunks_with_pii += 1
                for entity in result.entities:
                    all_entities.append({
                        "chunk_index": i,
                        **entity.model_dump(),
                    })
            
            redacted_chunks.append(result.redacted_text)
        
        # Aggregate counts
        total_counts = {}
        for entity in all_entities:
            entity_type = entity["entity_type"]
            total_counts[entity_type] = total_counts.get(entity_type, 0) + 1
        
        summary = {
            "doc_id": doc_id,
            "total_chunks": len(chunks),
            "chunks_with_pii": chunks_with_pii,
            "total_entities": len(all_entities),
            "entity_counts": total_counts,
            "redacted_chunks": redacted_chunks if self.config.redact else None,
        }
        
        if all_entities:
            log.warning(
                "pii_detected",
                chunks_with_pii=chunks_with_pii,
                total_entities=len(all_entities),
                entity_types=list(total_counts.keys()),
            )
        
        return summary


# ═══════════════════════════════════════════════════════════════════════════════
# INGESTION INTEGRATION
# ═══════════════════════════════════════════════════════════════════════════════


def process_document_with_pii_detection(
    chunks: list[str],
    doc_id: str,
    config: Optional[PIIConfig] = None,
) -> tuple[list[str], dict]:
    """
    Process document chunks with PII detection.
    
    Returns (processed_chunks, pii_summary).
    
    If PII detection is enabled and redaction is on, returns redacted chunks.
    Otherwise returns original chunks.
    """
    service = PIIService(config)
    
    if not service.is_enabled():
        return chunks, {"pii_enabled": False}
    
    summary = service.scan_document(chunks, doc_id)
    
    if service.config.redact and summary.get("redacted_chunks"):
        return summary["redacted_chunks"], summary
    
    return chunks, summary
