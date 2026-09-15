"""
Semantic Mapper Module (L1.1)

Provides semantic mapping capabilities for database queries:
1. BusinessGlossary - Maps natural language terms to column names
2. SemanticColumnMapper - Ranks columns by semantic similarity

This module enhances NL2SQL accuracy by bridging the gap between
business terminology and actual database column names.
"""

import json
import structlog
from math import sqrt
from pathlib import Path
from typing import Optional, Callable, Any
from dataclasses import dataclass, field

logger = structlog.get_logger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# BUSINESS GLOSSARY
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class GlossaryEntry:
    """A single glossary entry with term metadata."""
    term: str
    columns: list[str]
    description: str = ""
    synonyms: list[str] = field(default_factory=list)
    department: Optional[str] = None


class BusinessGlossary:
    """
    Maps natural language business terms to actual database column names.
    Loaded from a JSON config file or database table at startup.
    
    Example glossary.json:
    {
        "revenue": {
            "columns": ["total_amount", "sale_value", "invoice_total"],
            "description": "Total monetary value of sales",
            "synonyms": ["sales", "income", "earnings"]
        },
        "customer": {
            "columns": ["customer_id", "cust_id", "client_id"],
            "synonyms": ["client", "buyer", "account"]
        }
    }
    """
    
    def __init__(self, glossary: dict[str, dict | list[str]] = None):
        """
        Initialize with glossary mapping.
        
        Args:
            glossary: Dict mapping terms to column lists or entry dicts
                     Can be simple: {"revenue": ["total_amount", "sale_value"]}
                     Or detailed: {"revenue": {"columns": [...], "synonyms": [...]}}
        """
        self.entries: dict[str, GlossaryEntry] = {}
        self._synonym_index: dict[str, str] = {}  # synonym -> main term
        
        if glossary:
            self._load_glossary(glossary)
    
    def _load_glossary(self, glossary: dict):
        """Parse and load glossary entries."""
        for term, value in glossary.items():
            term_lower = term.lower().strip()
            
            if isinstance(value, list):
                # Simple format: {"term": ["col1", "col2"]}
                entry = GlossaryEntry(term=term_lower, columns=value)
            elif isinstance(value, dict):
                # Detailed format
                entry = GlossaryEntry(
                    term=term_lower,
                    columns=value.get("columns", []),
                    description=value.get("description", ""),
                    synonyms=value.get("synonyms", []),
                    department=value.get("department"),
                )
            else:
                continue
            
            self.entries[term_lower] = entry
            
            # Build synonym index
            for syn in entry.synonyms:
                self._synonym_index[syn.lower()] = term_lower
    
    def resolve(self, term: str) -> list[str]:
        """
        Return candidate column names for a business term.
        
        Args:
            term: Natural language term to resolve
            
        Returns:
            List of matching column names (empty if no match)
        """
        term_lower = term.lower().strip()
        
        # Direct match
        if term_lower in self.entries:
            return self.entries[term_lower].columns
        
        # Synonym match
        if term_lower in self._synonym_index:
            main_term = self._synonym_index[term_lower]
            return self.entries[main_term].columns
        
        # Partial match (term contains or is contained by glossary term)
        for key, entry in self.entries.items():
            if key in term_lower or term_lower in key:
                return entry.columns
        
        # Check synonyms for partial match
        for syn, main_term in self._synonym_index.items():
            if syn in term_lower or term_lower in syn:
                return self.entries[main_term].columns
        
        return []
    
    def resolve_all(self, text: str) -> dict[str, list[str]]:
        """
        Find all matching terms in a text and return their column mappings.
        
        Args:
            text: Text to scan for business terms
            
        Returns:
            Dict mapping found terms to their column lists
        """
        text_lower = text.lower()
        matches = {}
        
        # Check all terms and synonyms
        all_terms = list(self.entries.keys()) + list(self._synonym_index.keys())
        
        for term in all_terms:
            if term in text_lower:
                cols = self.resolve(term)
                if cols:
                    matches[term] = cols
        
        return matches
    
    def get_entry(self, term: str) -> Optional[GlossaryEntry]:
        """Get full glossary entry for a term."""
        term_lower = term.lower().strip()
        
        if term_lower in self.entries:
            return self.entries[term_lower]
        
        if term_lower in self._synonym_index:
            main_term = self._synonym_index[term_lower]
            return self.entries[main_term]
        
        return None
    
    def add_entry(
        self,
        term: str,
        columns: list[str],
        description: str = "",
        synonyms: list[str] = None,
    ):
        """Add or update a glossary entry."""
        term_lower = term.lower().strip()
        entry = GlossaryEntry(
            term=term_lower,
            columns=columns,
            description=description,
            synonyms=synonyms or [],
        )
        self.entries[term_lower] = entry
        
        for syn in entry.synonyms:
            self._synonym_index[syn.lower()] = term_lower
    
    @classmethod
    def from_json(cls, path: str) -> "BusinessGlossary":
        """Load glossary from JSON file."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            logger.info("glossary_loaded", path=path, entries=len(data))
            return cls(data)
        except FileNotFoundError:
            logger.warning("glossary_file_not_found", path=path)
            return cls({})
        except json.JSONDecodeError as e:
            logger.error("glossary_parse_error", path=path, error=str(e))
            return cls({})
    
    @classmethod
    def from_json_safe(cls, path: str) -> "BusinessGlossary":
        """Load glossary from JSON file with error handling (never raises)."""
        try:
            return cls.from_json(path)
        except Exception as e:
            logger.error("glossary_load_failed", path=path, error=str(e))
            return cls({})


# ═══════════════════════════════════════════════════════════════════════════════
# SEMANTIC COLUMN MAPPER
# ═══════════════════════════════════════════════════════════════════════════════


class SemanticColumnMapper:
    """
    Ranks columns by semantic similarity to a natural language question
    using sentence embeddings.
    
    Supports async embedding functions for integration with OpenAI, 
    local models, or other embedding providers.
    """
    
    def __init__(self, embed_fn: Callable[[str], Any] = None):
        """
        Initialize with an embedding function.
        
        Args:
            embed_fn: Async callable (text: str) -> list[float]
                     If None, falls back to keyword matching
        """
        self.embed_fn = embed_fn
        self._cache: dict[str, list[float]] = {}
    
    async def embed(self, text: str) -> list[float]:
        """
        Get embedding for text with caching.
        
        Args:
            text: Text to embed
            
        Returns:
            Embedding vector as list of floats
        """
        if not self.embed_fn:
            # Fallback: simple hash-based pseudo-embedding
            return self._pseudo_embed(text)
        
        text_key = text.strip().lower()
        if text_key not in self._cache:
            try:
                self._cache[text_key] = await self.embed_fn(text)
            except Exception as e:
                logger.warning("embedding_failed", text=text[:50], error=str(e))
                return self._pseudo_embed(text)
        
        return self._cache[text_key]
    
    @staticmethod
    def _pseudo_embed(text: str, dim: int = 64) -> list[float]:
        """
        Generate pseudo-embedding using character n-grams.
        Used as fallback when no real embedding function is available.
        """
        import hashlib
        
        text_lower = text.lower()
        # Create character trigrams
        trigrams = [text_lower[i:i+3] for i in range(len(text_lower) - 2)]
        
        # Hash each trigram and combine
        vector = [0.0] * dim
        for trigram in trigrams:
            h = int(hashlib.md5(trigram.encode()).hexdigest(), 16)
            for i in range(dim):
                vector[i] += ((h >> (i % 128)) & 1) - 0.5
        
        # Normalize
        norm = sqrt(sum(x**2 for x in vector))
        if norm > 0:
            vector = [x / norm for x in vector]
        
        return vector
    
    @staticmethod
    def _cosine_similarity(a: list[float], b: list[float]) -> float:
        """Calculate cosine similarity between two vectors."""
        if not a or not b or len(a) != len(b):
            return 0.0
        
        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sqrt(sum(x**2 for x in a))
        norm_b = sqrt(sum(x**2 for x in b))
        
        if norm_a == 0 or norm_b == 0:
            return 0.0
        
        return dot / (norm_a * norm_b)
    
    async def rank_columns(
        self,
        question: str,
        columns: list[dict],
        top_k: int = 10,
    ) -> list[dict]:
        """
        Return columns sorted by semantic similarity to the question.
        
        Args:
            question: User's natural language question
            columns: List of column dicts with 'name', 'data_type', 'description'
            top_k: Maximum number of columns to return
            
        Returns:
            Top-k columns sorted by similarity (highest first)
        """
        if not columns:
            return []
        
        try:
            q_vec = await self.embed(question)
            
            scored = []
            for col in columns:
                col_name = col.get("name", col.get("column_name", ""))
                col_desc = col.get("description", col.get("semantic_description", ""))
                col_text = f"{col_name} {col_desc}"
                
                col_vec = await self.embed(col_text)
                score = self._cosine_similarity(q_vec, col_vec)
                scored.append((score, col))
            
            # Sort by score descending
            scored.sort(key=lambda x: x[0], reverse=True)
            
            return [col for _, col in scored[:top_k]]
            
        except Exception as e:
            logger.error("rank_columns_failed", error=str(e))
            # Fallback to keyword matching
            return self._rank_by_keywords(question, columns, top_k)
    
    async def rank_columns_safe(
        self,
        question: str,
        columns: list[dict],
        top_k: int = 10,
    ) -> list[dict]:
        """
        Rank columns with fallback to string matching on failure.
        Always returns results, never raises.
        """
        try:
            return await self.rank_columns(question, columns, top_k)
        except Exception as e:
            logger.warning("embedding_fallback", error=str(e))
            return self._rank_by_keywords(question, columns, top_k)
    
    @staticmethod
    def _rank_by_keywords(
        question: str,
        columns: list[dict],
        top_k: int = 10,
    ) -> list[dict]:
        """
        Fallback ranking using simple keyword matching.
        """
        q_lower = question.lower()
        q_words = set(q_lower.split())
        
        scored = []
        for col in columns:
            col_name = col.get("name", col.get("column_name", "")).lower()
            col_desc = col.get("description", "").lower()
            col_text = f"{col_name} {col_desc}"
            
            # Count matching words
            score = sum(1 for word in q_words if word in col_text)
            
            # Bonus for exact name match
            if col_name in q_lower:
                score += 3
            
            scored.append((score, col))
        
        scored.sort(key=lambda x: x[0], reverse=True)
        return [col for _, col in scored[:top_k]]
    
    def clear_cache(self):
        """Clear the embedding cache."""
        self._cache.clear()


# ═══════════════════════════════════════════════════════════════════════════════
# SINGLETON INSTANCES
# ═══════════════════════════════════════════════════════════════════════════════


# Default glossary path (relative to project root)
_DEFAULT_GLOSSARY_PATH = Path(__file__).parent.parent / "config" / "glossary.json"

# Singleton instances (lazy loaded)
_glossary_instance: Optional[BusinessGlossary] = None
_mapper_instance: Optional[SemanticColumnMapper] = None


def get_glossary(path: str = None) -> BusinessGlossary:
    """
    Get or create the singleton BusinessGlossary instance.
    
    Args:
        path: Optional custom path to glossary JSON
        
    Returns:
        BusinessGlossary instance
    """
    global _glossary_instance
    
    if _glossary_instance is None:
        glossary_path = path or str(_DEFAULT_GLOSSARY_PATH)
        _glossary_instance = BusinessGlossary.from_json_safe(glossary_path)
    
    return _glossary_instance


def get_semantic_mapper(embed_fn: Callable = None) -> SemanticColumnMapper:
    """
    Get or create the singleton SemanticColumnMapper instance.
    
    Args:
        embed_fn: Optional embedding function
        
    Returns:
        SemanticColumnMapper instance
    """
    global _mapper_instance
    
    if _mapper_instance is None:
        _mapper_instance = SemanticColumnMapper(embed_fn)
    
    return _mapper_instance


def reload_glossary(path: str = None):
    """Reload the glossary from disk (useful after config changes)."""
    global _glossary_instance
    glossary_path = path or str(_DEFAULT_GLOSSARY_PATH)
    _glossary_instance = BusinessGlossary.from_json_safe(glossary_path)
    logger.info("glossary_reloaded", path=glossary_path)
