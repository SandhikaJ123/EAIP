"""
EAIP Database Models

SQLAlchemy ORM models for the Enterprise AI Intelligence Platform.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def generate_uuid() -> str:
    """Generate UUID string for primary keys."""
    return str(uuid.uuid4())


# ═══════════════════════════════════════════════════════════════════════════════
# USERS — Authentication
# ═══════════════════════════════════════════════════════════════════════════════


class User(Base):
    """User accounts for authentication."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    department: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    role_title: Mapped[str] = mapped_column(String(100), nullable=False)
    role_level: Mapped[int] = mapped_column(
        Integer,
        CheckConstraint("role_level BETWEEN 1 AND 5"),
        nullable=False,
    )
    access_level: Mapped[str] = mapped_column(
        String(2),
        CheckConstraint("access_level IN ('L1', 'L2', 'L3', 'L4')"),
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_super_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_dept_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    settings: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, default=None)  # User preferences (theme, etc.)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    conversations: Mapped[list["Conversation"]] = relationship(
        "Conversation", back_populates="user", cascade="all, delete-orphan"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# DOCUMENTS — Document Management
# ═══════════════════════════════════════════════════════════════════════════════


class Document(Base):
    """Document metadata and access control."""

    __tablename__ = "documents"

    doc_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(500))
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    file_type: Mapped[str] = mapped_column(String(20), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False)
    department: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    access_level: Mapped[str] = mapped_column(
        String(2),
        CheckConstraint("access_level IN ('L1', 'L2', 'L3', 'L4')"),
        default="L1",
    )
    tags: Mapped[Optional[str]] = mapped_column(Text)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    vectors_indexed: Mapped[int] = mapped_column(Integer, default=0)  # Vectors in Qdrant
    cached_summary: Mapped[Optional[str]] = mapped_column(Text)  # AI-generated summary
    status: Mapped[str] = mapped_column(
        String(20),
        CheckConstraint("status IN ('pending', 'processing', 'indexed', 'failed')"),
        default="pending",
    )
    
    # SharePoint sync fields
    sharepoint_item_id: Mapped[Optional[str]] = mapped_column(String(100))  # MS Graph item ID
    sharepoint_path: Mapped[Optional[str]] = mapped_column(String(500))  # e.g., /MGMT/L4/doc.pdf
    sharepoint_web_url: Mapped[Optional[str]] = mapped_column(String(500))  # Web URL for viewing
    
    # Document Intelligence config (doc-specific prompts, formulas, etc.)
    extra_data: Mapped[Optional[dict]] = mapped_column(JSON)  # Stores doc_instructions, formula_heavy, etc.
    
    uploaded_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


# ═══════════════════════════════════════════════════════════════════════════════
# CONVERSATIONS — Chat History
# ═══════════════════════════════════════════════════════════════════════════════


class Conversation(Base):
    """Conversation sessions."""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(255), default="New Conversation")
    context_doc_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("documents.doc_id"), nullable=True)
    filter_context: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True, default=None)  # Per-conversation filter selection
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    user: Mapped["User"] = relationship("User", back_populates="conversations")
    turns: Mapped[list["ConversationTurn"]] = relationship(
        "ConversationTurn", back_populates="conversation", cascade="all, delete-orphan"
    )
    context_document: Mapped[Optional["Document"]] = relationship("Document", foreign_keys=[context_doc_id])


class ConversationTurn(Base):
    """Individual turns in a conversation."""

    __tablename__ = "conversation_turns"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    conversation_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("conversations.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(
        String(10),
        CheckConstraint("role IN ('user', 'assistant')"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[Optional[str]] = mapped_column(String(50))
    engine: Mapped[Optional[str]] = mapped_column(String(50))
    sources: Mapped[Optional[str]] = mapped_column(JSON)
    cost_usd: Mapped[float] = mapped_column(Numeric(10, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    confidence: Mapped[Optional[float]] = mapped_column(Numeric(5, 4), default=None)  # Phase 7: Confidence scoring
    feedback: Mapped[Optional[str]] = mapped_column(
        String(10),
        CheckConstraint("feedback IN ('up', 'down', NULL)"),
    )
    # FK to query_log for feedback analytics (Feedback Fix)
    query_log_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("query_log.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    conversation: Mapped["Conversation"] = relationship("Conversation", back_populates="turns")


# ═══════════════════════════════════════════════════════════════════════════════
# AUDIT LOG — System Tracking
# ═══════════════════════════════════════════════════════════════════════════════


class AuditLog(Base):
    """Audit trail for all API operations."""

    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String(36), index=True)
    department: Mapped[str] = mapped_column(String(50), index=True)
    channel: Mapped[str] = mapped_column(String(20), default="web")
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    query: Mapped[Optional[str]] = mapped_column(Text)
    intent: Mapped[Optional[str]] = mapped_column(String(50))
    engine: Mapped[Optional[str]] = mapped_column(String(50))
    response_preview: Mapped[Optional[str]] = mapped_column(String(500))
    cost_usd: Mapped[float] = mapped_column(Numeric(10, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    cache_hit: Mapped[Optional[str]] = mapped_column(String(10))
    error: Mapped[Optional[str]] = mapped_column(Text)
    extra_data: Mapped[Optional[str]] = mapped_column(JSON)  # Renamed from 'metadata' (reserved)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


# ═══════════════════════════════════════════════════════════════════════════════
# EMPLOYEES — HR Data
# ═══════════════════════════════════════════════════════════════════════════════


class Employee(Base):
    """Employee records for HR analytics."""

    __tablename__ = "employees"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    department: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    role_title: Mapped[str] = mapped_column(String(100), nullable=False)
    role_level: Mapped[int] = mapped_column(Integer, nullable=False)
    join_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20),
        CheckConstraint("status IN ('active', 'inactive', 'on_leave')"),
        default="active",
    )
    salary: Mapped[Optional[Decimal]] = mapped_column(Numeric(15, 2))
    manager_id: Mapped[Optional[str]] = mapped_column(String(36))


# ═══════════════════════════════════════════════════════════════════════════════
# FINANCIAL — Invoice, Income, Expense
# ═══════════════════════════════════════════════════════════════════════════════


class Invoice(Base):
    """Invoice records."""

    __tablename__ = "invoices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    client_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    invoice_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    due_date: Mapped[datetime] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(
        String(20),
        CheckConstraint("status IN ('draft', 'invoiced', 'pending', 'paid', 'overdue', 'cancelled')"),
        default="draft",
        index=True,
    )
    department: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Income(Base):
    """Income records."""

    __tablename__ = "income"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    date: Mapped[datetime] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    department: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)


class Expense(Base):
    """Expense records."""

    __tablename__ = "expenses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    date: Mapped[datetime] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(15, 2), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    department: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)


# ═══════════════════════════════════════════════════════════════════════════════
# SHAREPOINT — External Document Sources
# ═══════════════════════════════════════════════════════════════════════════════


class SharePointConfig(Base):
    """SharePoint connection configuration."""

    __tablename__ = "sharepoint_config"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)  # Friendly name
    tenant_id: Mapped[str] = mapped_column(String(100), nullable=False)  # Azure AD tenant
    client_id: Mapped[str] = mapped_column(String(100), nullable=False)  # App registration
    client_secret: Mapped[Optional[str]] = mapped_column(String(255))  # App secret (encrypted in prod)
    site_url: Mapped[str] = mapped_column(String(500), nullable=False)  # SharePoint site URL
    
    # OAuth tokens (encrypted in production)
    access_token: Mapped[Optional[str]] = mapped_column(Text)
    refresh_token: Mapped[Optional[str]] = mapped_column(Text)
    token_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    
    # Status
    is_connected: Mapped[bool] = mapped_column(Boolean, default=False)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    sync_status: Mapped[str] = mapped_column(
        String(20),
        CheckConstraint("sync_status IN ('idle', 'syncing', 'completed', 'failed')"),
        default="idle"
    )
    sync_error: Mapped[Optional[str]] = mapped_column(Text)
    
    # Audit
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    folders: Mapped[list["SharePointFolder"]] = relationship(
        "SharePointFolder", back_populates="config", cascade="all, delete-orphan"
    )


class SharePointFolder(Base):
    """SharePoint folders configured for syncing."""

    __tablename__ = "sharepoint_folders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    config_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sharepoint_config.id"), nullable=False, index=True
    )
    folder_path: Mapped[str] = mapped_column(String(1000), nullable=False)  # e.g., "/Shared Documents/Policies"
    folder_name: Mapped[str] = mapped_column(String(255), nullable=False)
    drive_id: Mapped[str] = mapped_column(String(100), nullable=False)  # MS Graph drive ID
    folder_id: Mapped[str] = mapped_column(String(100), nullable=False)  # MS Graph item ID
    
    # Sync settings
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sync_subfolders: Mapped[bool] = mapped_column(Boolean, default=True)
    last_sync_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    file_count: Mapped[int] = mapped_column(Integer, default=0)
    
    # Access control mapping
    department: Mapped[str] = mapped_column(String(50), nullable=False, default="GENERAL")
    access_level: Mapped[str] = mapped_column(
        String(2),
        CheckConstraint("access_level IN ('L1', 'L2', 'L3', 'L4')"),
        default="L2"
    )
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    config: Mapped["SharePointConfig"] = relationship("SharePointConfig", back_populates="folders")
    documents: Mapped[list["SharePointDocument"]] = relationship(
        "SharePointDocument", back_populates="folder", cascade="all, delete-orphan"
    )


class SharePointDocument(Base):
    """Documents synced from SharePoint."""

    __tablename__ = "sharepoint_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    folder_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("sharepoint_folders.id"), nullable=False, index=True
    )
    document_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("documents.doc_id"), index=True
    )  # Link to local document after sync
    
    # SharePoint metadata
    sp_item_id: Mapped[str] = mapped_column(String(100), nullable=False)  # MS Graph item ID
    sp_name: Mapped[str] = mapped_column(String(500), nullable=False)
    sp_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    sp_size: Mapped[int] = mapped_column(Integer, nullable=False)
    sp_modified_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    sp_etag: Mapped[str] = mapped_column(String(255))  # For change detection
    sp_download_url: Mapped[Optional[str]] = mapped_column(Text)
    
    # Sync status
    sync_status: Mapped[str] = mapped_column(
        String(20),
        CheckConstraint("sync_status IN ('pending', 'downloading', 'indexing', 'synced', 'failed', 'skipped')"),
        default="pending"
    )
    sync_error: Mapped[Optional[str]] = mapped_column(Text)
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    folder: Mapped["SharePointFolder"] = relationship("SharePointFolder", back_populates="documents")


# ═══════════════════════════════════════════════════════════════════════════════
# APP SETTINGS — Global Application Configuration
# ═══════════════════════════════════════════════════════════════════════════════


class AppSettings(Base):
    """Global application settings (branding, theme defaults, etc.)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[Optional[str]] = mapped_column(String(500))
    updated_by: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


# ═══════════════════════════════════════════════════════════════════════════════
# USER MEMORY — Long-term Preferences & Context
# ═══════════════════════════════════════════════════════════════════════════════


class UserMemory(Base):
    """
    Long-term user memory store.
    
    Stores extracted preferences, facts, and context from conversations
    to personalize future interactions.
    """

    __tablename__ = "user_memory"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    topic: Mapped[str] = mapped_column(String(100), nullable=False, index=True)  # e.g., "document_preference", "department_focus"
    fact: Mapped[str] = mapped_column(Text, nullable=False)  # The extracted fact/preference
    confidence: Mapped[float] = mapped_column(Numeric(3, 2), default=0.8)  # 0.0-1.0 confidence score
    source_conversation_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("conversations.id"))
    mention_count: Mapped[int] = mapped_column(Integer, default=1)  # How many times referenced
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Unique constraint on user_id + topic + fact (deduplication)
    __table_args__ = (
        UniqueConstraint("user_id", "topic", "fact", name="uq_user_memory_fact"),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY ANALYTICS — Phase 13: Query Tracking & Gap Detection
# ═══════════════════════════════════════════════════════════════════════════════


class QueryLog(Base):
    """
    Log of all queries for analytics and gap detection.
    
    Phase 13: Tracks every query to identify:
    - Common query patterns
    - Low-confidence responses (potential gaps)
    - User satisfaction trends
    - Document coverage analysis
    """

    __tablename__ = "query_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    conversation_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("conversations.id"))
    
    # Query details
    query_text: Mapped[str] = mapped_column(Text, nullable=False)
    query_hash: Mapped[str] = mapped_column(String(64), index=True)  # For deduplication/grouping
    intent: Mapped[Optional[str]] = mapped_column(String(50), index=True)  # doc_qa, comparison, etc.
    department: Mapped[Optional[str]] = mapped_column(String(50), index=True)
    
    # Response metrics
    retrieval_confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))  # 0.000-1.000
    grounding_confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))
    response_type: Mapped[str] = mapped_column(String(30), default="normal", index=True)  # normal, i_dont_know, low_confidence, error
    
    # Performance metrics
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer)  # Total response time
    retrieval_latency_ms: Mapped[Optional[int]] = mapped_column(Integer)
    llm_latency_ms: Mapped[Optional[int]] = mapped_column(Integer)
    
    # Source tracking
    docs_used: Mapped[Optional[str]] = mapped_column(Text)  # JSON list of doc_ids
    chunks_retrieved: Mapped[int] = mapped_column(Integer, default=0)
    
    # Agent tracking (Phase 12)
    used_agentic: Mapped[bool] = mapped_column(Boolean, default=False)
    agentic_steps: Mapped[int] = mapped_column(Integer, default=0)
    tools_used: Mapped[Optional[str]] = mapped_column(String(200))  # Comma-separated tool names
    
    # Cost tracking
    cost_usd: Mapped[Optional[float]] = mapped_column(Numeric(8, 6))
    
    # Classification for gap detection
    is_gap: Mapped[bool] = mapped_column(Boolean, default=False, index=True)  # Flagged as KB gap
    gap_topic: Mapped[Optional[str]] = mapped_column(String(200))  # Extracted topic for gap
    
    # Rewriter tracking (Phase 14)
    was_rewritten: Mapped[bool] = mapped_column(Boolean, default=False)
    rewritten_query: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class QueryFeedback(Base):
    """
    User feedback on query responses (thumbs up/down).
    
    Phase 13: Enables active learning loop to improve KB and responses.
    """

    __tablename__ = "query_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    query_log_id: Mapped[str] = mapped_column(String(36), ForeignKey("query_log.id"), nullable=False, index=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"))
    
    # Feedback
    rating: Mapped[int] = mapped_column(
        Integer,
        CheckConstraint("rating IN (-1, 0, 1)"),  # -1=negative, 0=neutral, 1=positive
        nullable=False,
    )
    feedback_text: Mapped[Optional[str]] = mapped_column(Text)  # Optional detailed feedback
    feedback_type: Mapped[Optional[str]] = mapped_column(String(50))  # wrong_answer, missing_info, outdated, etc.
    
    # Resolution tracking
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    resolution_notes: Mapped[Optional[str]] = mapped_column(Text)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"))
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


class KBGap(Base):
    """
    Identified knowledge base gaps.
    
    Phase 13: Aggregates queries that indicate missing KB content.
    """

    __tablename__ = "kb_gaps"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    
    # Gap identification
    topic: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    description: Mapped[Optional[str]] = mapped_column(Text)
    sample_queries: Mapped[Optional[str]] = mapped_column(Text)  # JSON list of sample queries
    
    # Metrics
    query_count: Mapped[int] = mapped_column(Integer, default=1)  # How many queries hit this gap
    unique_users: Mapped[int] = mapped_column(Integer, default=1)
    avg_confidence: Mapped[Optional[float]] = mapped_column(Numeric(4, 3))
    
    # Status
    status: Mapped[str] = mapped_column(
        String(20),
        CheckConstraint("status IN ('new', 'investigating', 'content_planned', 'resolved', 'wont_fix')"),
        default="new",
        index=True,
    )
    priority: Mapped[str] = mapped_column(
        String(10),
        CheckConstraint("priority IN ('low', 'medium', 'high', 'critical')"),
        default="medium",
    )
    
    # Assignment
    assigned_to: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"))
    resolution_doc_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("documents.doc_id"))
    
    # Timestamps
    first_seen: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    
    __table_args__ = (
        UniqueConstraint("topic", name="uq_kb_gap_topic"),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# CHUNK FEEDBACK — Phase 24: Chunk-Level Learning
# ═══════════════════════════════════════════════════════════════════════════════


class ChunkFeedback(Base):
    """
    Feedback on individual chunks from retrieved results.
    
    Phase 24: Enables learning at the chunk level:
    - Track which chunks are helpful vs unhelpful
    - Boost/penalize chunk scores based on feedback
    - Identify low-quality chunks for review
    - Improve retrieval over time
    """

    __tablename__ = "chunk_feedback"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    
    # Chunk identification (from Qdrant)
    chunk_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True)  # Qdrant point ID
    doc_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.doc_id"), nullable=False, index=True)
    chunk_text_hash: Mapped[str] = mapped_column(String(64), index=True)  # For dedup if chunk is re-indexed
    
    # Context of feedback
    query_log_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("query_log.id"))
    user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id"), index=True)
    query_text: Mapped[Optional[str]] = mapped_column(Text)  # Query that retrieved this chunk
    
    # Feedback data
    rating: Mapped[int] = mapped_column(
        Integer,
        CheckConstraint("rating IN (-1, 1)"),  # -1=unhelpful, 1=helpful
        nullable=False,
    )
    feedback_reason: Mapped[Optional[str]] = mapped_column(
        String(50),
    )  # 'relevant', 'irrelevant', 'outdated', 'wrong', 'partial', 'duplicate'
    feedback_text: Mapped[Optional[str]] = mapped_column(Text)  # Optional detailed feedback
    
    # Ranking info at time of feedback
    original_rank: Mapped[Optional[int]] = mapped_column(Integer)  # Position in results
    original_score: Mapped[Optional[float]] = mapped_column(Numeric(5, 4))  # Qdrant score
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    
    __table_args__ = (
        # Prevent duplicate feedback from same user on same chunk+query
        UniqueConstraint("chunk_id", "user_id", "query_log_id", name="uq_chunk_feedback"),
    )


class ChunkQualityScore(Base):
    """
    Aggregated quality scores for chunks based on feedback.
    
    Phase 24: Pre-computed quality scores for fast retrieval boosting.
    Updated periodically from ChunkFeedback aggregation.
    """

    __tablename__ = "chunk_quality_scores"

    chunk_id: Mapped[str] = mapped_column(String(100), primary_key=True)  # Qdrant point ID
    doc_id: Mapped[str] = mapped_column(String(36), ForeignKey("documents.doc_id"), nullable=False, index=True)
    
    # Quality metrics
    helpfulness_score: Mapped[float] = mapped_column(Numeric(5, 4), default=0.5)  # 0-1 score
    positive_count: Mapped[int] = mapped_column(Integer, default=0)
    negative_count: Mapped[int] = mapped_column(Integer, default=0)
    total_impressions: Mapped[int] = mapped_column(Integer, default=0)  # Times shown in results
    
    # Rolling window stats (last 30 days)
    recent_positive: Mapped[int] = mapped_column(Integer, default=0)
    recent_negative: Mapped[int] = mapped_column(Integer, default=0)
    
    # Status flags
    is_flagged: Mapped[bool] = mapped_column(Boolean, default=False)  # Flagged for review
    flag_reason: Mapped[Optional[str]] = mapped_column(String(100))
    
    # Timestamps
    last_feedback_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


# ═══════════════════════════════════════════════════════════════════════════════
# MICROSOFT 365 + DEMI AGENT
# ═══════════════════════════════════════════════════════════════════════════════


class M365Connection(Base):
    """
    A user's delegated Microsoft 365 (Graph) connection.

    Tokens are Fernet-encrypted (see services/m365/token_store.py) and act
    as the user - Demi can only do what this user could do in Teams/Outlook.
    """

    __tablename__ = "m365_connections"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), primary_key=True)
    ms_user_id: Mapped[Optional[str]] = mapped_column(String(64))
    ms_email: Mapped[Optional[str]] = mapped_column(String(255))
    ms_display_name: Mapped[Optional[str]] = mapped_column(String(255))
    scopes: Mapped[Optional[str]] = mapped_column(Text)
    access_token_enc: Mapped[Optional[str]] = mapped_column(Text)
    refresh_token_enc: Mapped[Optional[str]] = mapped_column(Text)
    token_expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class DemiSession(Base):
    """
    One Demi agent conversation.

    `messages` is the exact Claude Messages API history (content blocks kept
    as returned, append-only). `display` is the simplified transcript shown
    in the UI. `pending_action` holds a send that is waiting for the user to
    click Send/Cancel.
    """

    __tablename__ = "demi_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    title: Mapped[Optional[str]] = mapped_column(String(255))
    messages: Mapped[list] = mapped_column(JSON, default=list)
    display: Mapped[list] = mapped_column(JSON, default=list)
    pending_action: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )
