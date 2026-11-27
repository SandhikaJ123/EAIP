"""
EAIP Configuration Settings

Loads all environment variables using pydantic-settings.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.
    All values have sensible defaults for local development.
    """

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).parent.parent.parent.parent / ".env"),  # Project root .env
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ─── ENVIRONMENT ──────────────────────────────────────────────────────────
    environment: Literal["local", "staging", "production"] = "local"

    # ─── LLM CONFIGURATION ─────────────────────────────────────────────────────
    use_anthropic: bool = True
    use_github_models: bool = True
    use_local_models: bool = False
    use_local_embeddings: bool = False
    use_github_embeddings: bool = True
    use_vision_for_scanned_docs: bool = True  # Use Claude Vision API for scanned PDFs (PO, Invoice)

    # ─── LOCAL MODEL CONFIGURATION ────────────────────────────────────────────
    ollama_base_url: str = "http://192.168.0.119:11434"  # Remote Ollama for chat
    ollama_embed_base_url: str = "http://192.168.0.119:11434"  # Remote Ollama for embeddings
    local_sonnet_model: str = "ollama/gemma4:latest"
    local_haiku_model: str = "ollama/gemma4:latest"
    local_embed_model: str = "ollama/mxbai-embed-large:335m"
    
    # ─── HYBRID QUERY UNDERSTANDING ───────────────────────────────────────────
    # Uses local model first, falls back to cloud for complex queries or errors
    use_hybrid_understanding: bool = True  # Enable local-first query understanding
    local_understanding_model: str = "qwen3:8b"  # Model for query understanding (qwen3 or gemma4)
    hybrid_confidence_threshold: float = 0.75  # Below this, retry with cloud model
    hybrid_timeout: float = 30.0  # Timeout for local model (seconds) - increased from 5s for slow models

    # ─── AI MODELS ────────────────────────────────────────────────────────────
    anthropic_api_key: str = Field(default="", description="Anthropic API key")
    cohere_api_key: str = Field(default="", description="Cohere API key")
    openai_api_key: str = Field(default="", description="OpenAI API key")

    # --- MICROSOFT 365 (Teams/Outlook via Graph) + DEMI AGENT -----------------
    # Uses the same Entra app as SSO (sso_tenant_id / sso_client_id / secret).
    # Fernet key for encrypting per-user Microsoft 365 tokens at rest. If empty,
    # a key is derived from jwt_secret_key - set an explicit one in production.
    m365_token_encryption_key: str = Field(default="", description="Fernet key for M365 token encryption")
    demi_model: str = Field(default="claude-opus-5-5", description="Claude model used by the Demi agent")
    demi_effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    demi_max_steps: int = 8  # max model calls per user turn

    # GitHub Models
    github_token: str = Field(default="", description="GitHub PAT with models scope")
    github_models_base_url: str = "https://models.inference.ai.azure.com"
    github_sonnet_model: str = "gpt-4o"
    github_haiku_model: str = "gpt-4o-mini"
    github_embed_model: str = "text-embedding-3-small"

    # Model strings
    claude_sonnet_model: str = "claude-sonnet-4-6"
    claude_haiku_model: str = "claude-haiku-4-5-20251001"
    cohere_embed_model: str = "embed-multilingual-v3.0"
    cohere_rerank_model: str = "rerank-v3.5"

    # ─── DATABASE ─────────────────────────────────────────────────────────────
    database_url: str = "sqlite:///./data/eaip.db"
    database_echo: bool = False

    # ─── QDRANT ───────────────────────────────────────────────────────────────
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""
    qdrant_collection_name: str = "eaip_documents"

    # ─── REDIS ────────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    redis_cache_ttl_exact: int = 900
    redis_cache_ttl_analytics: int = 3600
    redis_embed_cache_ttl: int = 3600
    redis_similarity_threshold_exact: float = 0.94
    redis_similarity_threshold_partial: float = 0.85

    # ─── AUTH ─────────────────────────────────────────────────────────────────
    # --- MICROSOFT SSO LOGIN (optional; password login works without these) --
    sso_tenant_id: str = Field(default="", description="Entra tenant ID for SSO")
    sso_client_id: str = Field(default="", description="Entra app client ID for SSO")
    sso_client_secret: str = Field(default="", description="Entra client secret for SSO")
    jwt_secret_key: str = Field(default="eaip-dev-secret-key-change-in-production", description="JWT signing key")
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 480
    jwt_refresh_token_expire_days: int = 30

    # ─── STORAGE ──────────────────────────────────────────────────────────────
    storage_backend: Literal["local", "s3"] = "local"
    upload_dir: Path = Path("./data/uploads")
    generated_dir: Path = Path("./data/generated")
    backup_dir: Path = Path("./data/backups")
    file_ttl_hours: int = 1

    # ─── CONVERSATION ─────────────────────────────────────────────────────────
    conversation_history_days: int = 30
    max_conversation_turns: int = 100
    max_message_length: int = 4000

    # ─── RETRIEVAL ────────────────────────────────────────────────────────────
    retrieval_top_k: int = 10
    rerank_top_k: int = 5
    chunk_size: int = 512
    chunk_overlap: int = 50
    low_confidence_threshold: float = 0.35
    faithfulness_threshold: float = 0.40

    # ─── HYBRID SEARCH CONFIGURATION ──────────────────────────────────────────
    # Enable/disable hybrid search (BM25 + vector)
    hybrid_search_enabled: bool = True
    # Weight for vector similarity (0-1, remaining goes to BM25)
    hybrid_vector_weight: float = 0.65
    hybrid_bm25_weight: float = 0.35
    # BM25 parameters (Okapi BM25 tuning)
    bm25_k1: float = 1.5  # Term saturation (1.2-2.0 typical)
    bm25_b: float = 0.75  # Length normalization (0.5-0.8 typical)
    # RRF (Reciprocal Rank Fusion) k parameter
    rrf_k: int = 60  # Higher = more even fusion

    # ─── EMBEDDING PROVIDER CONFIGURATION ────────────────────────────────────
    # Options: "ollama", "cohere", "openai", "voyage"
    embedding_provider: Literal["ollama", "cohere", "openai", "voyage"] = "ollama"
    # Voyage AI for superior accuracy (voyage-3, voyage-code-2)
    voyage_api_key: str = Field(default="", description="Voyage AI API key")
    voyage_embed_model: str = "voyage-3"
    # OpenAI embeddings (text-embedding-3-small, text-embedding-3-large)
    openai_embed_model: str = "text-embedding-3-small"
    # Embedding dimension (affects storage and performance)
    embedding_dimension: int = 1024  # mxbai-embed-large default

    # ─── GROUNDING CHECK CONFIGURATION ────────────────────────────────────────
    grounding_check_enabled: bool = True
    grounding_confidence_threshold: float = 0.65

    @property
    def is_local(self) -> bool:
        return self.environment == "local"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


settings = get_settings()
