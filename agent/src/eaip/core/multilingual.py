"""
EAIP Multi-Language Support — Phase 26.

Provides query and response translation capabilities:
- Auto-detect query language
- Translate queries to English for retrieval
- Translate responses back to user's language
- Support for common banking/HR terminology
- Caching to avoid repeated translations

Usage:
    from eaip.core.multilingual import (
        detect_language,
        translate_query,
        translate_response,
        process_multilingual_query,
    )
    
    # Detect and translate
    result = await process_multilingual_query(
        query="Comment créer un compte?",
        target_lang="fr",
    )
"""

import hashlib
import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# SUPPORTED LANGUAGES
# ═══════════════════════════════════════════════════════════════════════════════


class Language(str, Enum):
    """Supported languages."""
    ENGLISH = "en"
    ARABIC = "ar"
    HINDI = "hi"
    FRENCH = "fr"
    SPANISH = "es"
    GERMAN = "de"
    CHINESE = "zh"
    JAPANESE = "ja"
    KOREAN = "ko"
    PORTUGUESE = "pt"
    RUSSIAN = "ru"
    TURKISH = "tr"


# Language detection patterns
LANGUAGE_PATTERNS = {
    Language.ARABIC: re.compile(r'[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]+'),
    Language.HINDI: re.compile(r'[\u0900-\u097F]+'),
    Language.CHINESE: re.compile(r'[\u4E00-\u9FFF]+'),
    Language.JAPANESE: re.compile(r'[\u3040-\u309F\u30A0-\u30FF]+'),
    Language.KOREAN: re.compile(r'[\uAC00-\uD7AF\u1100-\u11FF]+'),
    Language.RUSSIAN: re.compile(r'[\u0400-\u04FF]+'),
}

# RTL languages
RTL_LANGUAGES = {Language.ARABIC}

# Language names
LANGUAGE_NAMES = {
    Language.ENGLISH: "English",
    Language.ARABIC: "العربية",
    Language.HINDI: "हिन्दी",
    Language.FRENCH: "Français",
    Language.SPANISH: "Español",
    Language.GERMAN: "Deutsch",
    Language.CHINESE: "中文",
    Language.JAPANESE: "日本語",
    Language.KOREAN: "한국어",
    Language.PORTUGUESE: "Português",
    Language.RUSSIAN: "Русский",
    Language.TURKISH: "Türkçe",
}


# ═══════════════════════════════════════════════════════════════════════════════
# DOMAIN-SPECIFIC TERMINOLOGY
# ═══════════════════════════════════════════════════════════════════════════════

# Banking terminology translations (preserve these when translating)
BANKING_TERMS_TRANSLATIONS = {
    "en": {
        "KYC": "KYC",
        "AML": "AML",
        "SWIFT": "SWIFT",
        "IBAN": "IBAN",
        "loan": "loan",
        "account": "account",
        "balance": "balance",
        "transaction": "transaction",
    },
    "ar": {
        "KYC": "اعرف عميلك",
        "loan": "قرض",
        "account": "حساب",
        "balance": "رصيد",
        "transaction": "معاملة",
    },
    "hi": {
        "loan": "ऋण",
        "account": "खाता",
        "balance": "शेष राशि",
        "transaction": "लेन-देन",
    },
    "fr": {
        "loan": "prêt",
        "account": "compte",
        "balance": "solde",
        "transaction": "transaction",
    },
}

# HR terminology
HR_TERMS_TRANSLATIONS = {
    "en": {
        "leave": "leave",
        "salary": "salary",
        "employee": "employee",
        "performance": "performance",
        "attendance": "attendance",
    },
    "ar": {
        "leave": "إجازة",
        "salary": "راتب",
        "employee": "موظف",
        "attendance": "حضور",
    },
    "hi": {
        "leave": "छुट्टी",
        "salary": "वेतन",
        "employee": "कर्मचारी",
    },
}


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class LanguageDetection:
    """Result of language detection."""
    detected_language: Language
    confidence: float  # 0-1
    is_rtl: bool
    script_detected: Optional[str]


@dataclass
class TranslationResult:
    """Result of translation."""
    original_text: str
    translated_text: str
    source_language: Language
    target_language: Language
    confidence: float
    used_cache: bool
    preserved_terms: list[str]


@dataclass
class MultilingualQueryResult:
    """Result of processing a multilingual query."""
    original_query: str
    detected_language: Language
    english_query: str  # For retrieval
    should_translate_response: bool
    translation_confidence: float


# ═══════════════════════════════════════════════════════════════════════════════
# SIMPLE TRANSLATION CACHE
# ═══════════════════════════════════════════════════════════════════════════════

# In-memory cache for translations (in production, use Redis)
_translation_cache: dict[str, TranslationResult] = {}
MAX_CACHE_SIZE = 1000


def _get_cache_key(text: str, source: Language, target: Language) -> str:
    """Generate cache key for translation."""
    normalized = text.lower().strip()
    return hashlib.md5(f"{normalized}:{source.value}:{target.value}".encode()).hexdigest()


def _cache_translation(key: str, result: TranslationResult) -> None:
    """Cache a translation result."""
    global _translation_cache
    if len(_translation_cache) >= MAX_CACHE_SIZE:
        # Simple LRU: remove oldest entries
        keys_to_remove = list(_translation_cache.keys())[:100]
        for k in keys_to_remove:
            del _translation_cache[k]
    _translation_cache[key] = result


def _get_cached_translation(key: str) -> Optional[TranslationResult]:
    """Get cached translation if available."""
    return _translation_cache.get(key)


# ═══════════════════════════════════════════════════════════════════════════════
# LANGUAGE DETECTION
# ═══════════════════════════════════════════════════════════════════════════════


def detect_language(text: str) -> LanguageDetection:
    """
    Detect the language of input text.
    
    Uses character set analysis for non-Latin scripts,
    and heuristics for Latin-based languages.
    
    Args:
        text: Input text
        
    Returns:
        LanguageDetection with detected language and confidence
    """
    if not text or not text.strip():
        return LanguageDetection(
            detected_language=Language.ENGLISH,
            confidence=0.0,
            is_rtl=False,
            script_detected=None,
        )
    
    text = text.strip()
    
    # Check for non-Latin scripts
    for lang, pattern in LANGUAGE_PATTERNS.items():
        matches = pattern.findall(text)
        if matches:
            # Calculate confidence based on character ratio
            matched_chars = sum(len(m) for m in matches)
            total_chars = len(text.replace(" ", ""))
            confidence = matched_chars / max(total_chars, 1)
            
            if confidence > 0.3:  # At least 30% of text in this script
                return LanguageDetection(
                    detected_language=lang,
                    confidence=min(confidence, 1.0),
                    is_rtl=lang in RTL_LANGUAGES,
                    script_detected=lang.value,
                )
    
    # Latin script - use word-based detection
    words = text.lower().split()
    
    # Common words for detection
    FRENCH_WORDS = {"le", "la", "les", "de", "du", "des", "un", "une", "est", "sont", "je", "vous", "nous", "comment", "pourquoi"}
    SPANISH_WORDS = {"el", "la", "los", "las", "de", "del", "un", "una", "es", "son", "yo", "tú", "nosotros", "como", "qué"}
    GERMAN_WORDS = {"der", "die", "das", "ein", "eine", "ist", "sind", "ich", "du", "wie", "was", "warum"}
    PORTUGUESE_WORDS = {"o", "a", "os", "as", "de", "do", "da", "um", "uma", "é", "são", "eu", "você", "como"}
    TURKISH_WORDS = {"bir", "bu", "ve", "için", "ile", "ne", "nasıl", "neden", "var", "yok"}
    
    word_set = set(words)
    
    detections = [
        (Language.FRENCH, len(word_set & FRENCH_WORDS)),
        (Language.SPANISH, len(word_set & SPANISH_WORDS)),
        (Language.GERMAN, len(word_set & GERMAN_WORDS)),
        (Language.PORTUGUESE, len(word_set & PORTUGUESE_WORDS)),
        (Language.TURKISH, len(word_set & TURKISH_WORDS)),
    ]
    
    best_match = max(detections, key=lambda x: x[1])
    
    if best_match[1] >= 2:  # At least 2 matching words
        confidence = min(best_match[1] / len(words), 0.9)
        return LanguageDetection(
            detected_language=best_match[0],
            confidence=confidence,
            is_rtl=False,
            script_detected="latin",
        )
    
    # Default to English
    return LanguageDetection(
        detected_language=Language.ENGLISH,
        confidence=0.8,
        is_rtl=False,
        script_detected="latin",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# TRANSLATION (SIMPLE DICTIONARY-BASED)
# ═══════════════════════════════════════════════════════════════════════════════

# Simple phrase translations for common queries
COMMON_TRANSLATIONS = {
    # French to English
    ("fr", "en"): {
        "comment": "how",
        "créer": "create",
        "demander": "request",
        "congé": "leave",
        "solde": "balance",
        "compte": "account",
        "mot de passe": "password",
        "réinitialiser": "reset",
        "employé": "employee",
        "département": "department",
    },
    # Arabic to English
    ("ar", "en"): {
        "كيف": "how",
        "إنشاء": "create",
        "طلب": "request",
        "إجازة": "leave",
        "رصيد": "balance",
        "حساب": "account",
        "كلمة المرور": "password",
        "إعادة تعيين": "reset",
        "موظف": "employee",
        "قسم": "department",
        "ما هو": "what is",
        "أين": "where",
    },
    # Spanish to English
    ("es", "en"): {
        "cómo": "how",
        "crear": "create",
        "solicitar": "request",
        "permiso": "leave",
        "saldo": "balance",
        "cuenta": "account",
        "contraseña": "password",
        "restablecer": "reset",
        "empleado": "employee",
        "departamento": "department",
    },
    # Hindi to English
    ("hi", "en"): {
        "कैसे": "how",
        "बनाना": "create",
        "अनुरोध": "request",
        "छुट्टी": "leave",
        "शेष": "balance",
        "खाता": "account",
        "पासवर्ड": "password",
        "कर्मचारी": "employee",
        "विभाग": "department",
    },
}


def translate_simple(
    text: str,
    source_lang: Language,
    target_lang: Language,
) -> TranslationResult:
    """
    Simple dictionary-based translation.
    
    For production, integrate with a proper translation API
    (Google Translate, Azure Translator, etc.)
    
    Args:
        text: Text to translate
        source_lang: Source language
        target_lang: Target language
        
    Returns:
        TranslationResult
    """
    # Check cache
    cache_key = _get_cache_key(text, source_lang, target_lang)
    cached = _get_cached_translation(cache_key)
    if cached:
        cached.used_cache = True
        return cached
    
    # Same language - no translation needed
    if source_lang == target_lang:
        return TranslationResult(
            original_text=text,
            translated_text=text,
            source_language=source_lang,
            target_language=target_lang,
            confidence=1.0,
            used_cache=False,
            preserved_terms=[],
        )
    
    # Get translation dictionary
    dict_key = (source_lang.value, target_lang.value)
    translations = COMMON_TRANSLATIONS.get(dict_key, {})
    
    if not translations:
        # No dictionary available - return original with low confidence
        return TranslationResult(
            original_text=text,
            translated_text=text,
            source_language=source_lang,
            target_language=target_lang,
            confidence=0.3,
            used_cache=False,
            preserved_terms=[],
        )
    
    # Simple word/phrase replacement
    translated = text.lower()
    preserved = []
    replacements_made = 0
    
    # Sort by phrase length (longer first) to handle multi-word phrases
    sorted_translations = sorted(translations.items(), key=lambda x: -len(x[0]))
    
    for source_word, target_word in sorted_translations:
        if source_word in translated:
            translated = translated.replace(source_word, target_word)
            replacements_made += 1
    
    # Preserve technical terms (acronyms)
    for term in ["KYC", "AML", "SWIFT", "IBAN", "API", "PDF", "IT", "HR"]:
        if term.lower() in text.lower():
            preserved.append(term)
    
    # Calculate confidence based on replacement ratio
    words = text.split()
    confidence = min(0.5 + (replacements_made / max(len(words), 1)) * 0.5, 0.9)
    
    result = TranslationResult(
        original_text=text,
        translated_text=translated,
        source_language=source_lang,
        target_language=target_lang,
        confidence=confidence,
        used_cache=False,
        preserved_terms=preserved,
    )
    
    # Cache result
    _cache_translation(cache_key, result)
    
    return result


async def translate_with_llm(
    text: str,
    source_lang: Language,
    target_lang: Language,
    context: Optional[str] = None,
) -> TranslationResult:
    """
    Translate using LLM for better quality.
    
    Args:
        text: Text to translate
        source_lang: Source language
        target_lang: Target language
        context: Optional domain context
        
    Returns:
        TranslationResult
    """
    # Check cache
    cache_key = _get_cache_key(text, source_lang, target_lang)
    cached = _get_cached_translation(cache_key)
    if cached:
        cached.used_cache = True
        return cached
    
    try:
        from .llm_client import call_haiku, LLMMessage
        
        prompt = f"""Translate the following text from {LANGUAGE_NAMES.get(source_lang, source_lang.value)} to {LANGUAGE_NAMES.get(target_lang, target_lang.value)}.

Context: This is a query to an enterprise knowledge base about banking and HR topics.

Text to translate:
{text}

Instructions:
- Preserve technical terms and acronyms (KYC, AML, etc.)
- Keep the same meaning and intent
- Return ONLY the translated text, nothing else

Translation:"""

        messages = [LLMMessage(role="user", content=prompt)]
        response, _ = await call_haiku(messages, max_tokens=500, temperature=0.1)
        
        translated = response.strip()
        
        result = TranslationResult(
            original_text=text,
            translated_text=translated,
            source_language=source_lang,
            target_language=target_lang,
            confidence=0.9,
            used_cache=False,
            preserved_terms=[],
        )
        
        _cache_translation(cache_key, result)
        
        return result
        
    except Exception as e:
        logger.warning(f"LLM translation failed: {e}, falling back to simple translation")
        return translate_simple(text, source_lang, target_lang)


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def process_multilingual_query(
    query: str,
    force_language: Optional[Language] = None,
) -> MultilingualQueryResult:
    """
    Process a query that may be in a non-English language.
    
    Args:
        query: User query
        force_language: Force detection to specific language
        
    Returns:
        MultilingualQueryResult with translated query for retrieval
    """
    # Detect language
    if force_language:
        detection = LanguageDetection(
            detected_language=force_language,
            confidence=1.0,
            is_rtl=force_language in RTL_LANGUAGES,
            script_detected=None,
        )
    else:
        detection = detect_language(query)
    
    # If already English, no translation needed
    if detection.detected_language == Language.ENGLISH:
        return MultilingualQueryResult(
            original_query=query,
            detected_language=Language.ENGLISH,
            english_query=query,
            should_translate_response=False,
            translation_confidence=1.0,
        )
    
    # Translate to English for retrieval
    translation = translate_simple(query, detection.detected_language, Language.ENGLISH)
    
    return MultilingualQueryResult(
        original_query=query,
        detected_language=detection.detected_language,
        english_query=translation.translated_text,
        should_translate_response=True,
        translation_confidence=translation.confidence,
    )


async def translate_response(
    response: str,
    target_lang: Language,
    use_llm: bool = True,
) -> TranslationResult:
    """
    Translate a response to the target language.
    
    Args:
        response: Response text in English
        target_lang: Target language
        use_llm: Whether to use LLM for translation
        
    Returns:
        TranslationResult
    """
    if target_lang == Language.ENGLISH:
        return TranslationResult(
            original_text=response,
            translated_text=response,
            source_language=Language.ENGLISH,
            target_language=Language.ENGLISH,
            confidence=1.0,
            used_cache=False,
            preserved_terms=[],
        )
    
    if use_llm:
        return await translate_with_llm(response, Language.ENGLISH, target_lang)
    else:
        return translate_simple(response, Language.ENGLISH, target_lang)


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def get_supported_languages() -> list[dict]:
    """Get list of supported languages for UI."""
    return [
        {
            "code": lang.value,
            "name": LANGUAGE_NAMES.get(lang, lang.value),
            "is_rtl": lang in RTL_LANGUAGES,
        }
        for lang in Language
    ]


def is_rtl_language(lang: Language) -> bool:
    """Check if language is right-to-left."""
    return lang in RTL_LANGUAGES


def get_language_name(lang: Language) -> str:
    """Get display name for language."""
    return LANGUAGE_NAMES.get(lang, lang.value)


def format_for_rtl(text: str, lang: Language) -> str:
    """Format text for RTL display if needed."""
    if lang in RTL_LANGUAGES:
        # Add RTL markers
        return f"\u200F{text}\u200F"
    return text


def detect_and_format_response(
    response: str,
    original_query: str,
) -> dict:
    """
    Detect query language and format response appropriately.
    
    Returns dict with response and formatting hints.
    """
    detection = detect_language(original_query)
    
    return {
        "response": response,
        "detected_language": detection.detected_language.value,
        "language_name": LANGUAGE_NAMES.get(detection.detected_language, "Unknown"),
        "is_rtl": detection.is_rtl,
        "detection_confidence": detection.confidence,
    }
