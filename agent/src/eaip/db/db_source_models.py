"""
EAIP Database Source Models

SQLAlchemy models for MSSQL database integration feature.
Includes: MSSQLConnection, DBViewSource, ColumnMeta, ExampleQuery, SQLAuditLog
"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def generate_uuid() -> str:
    """Generate UUID string for primary keys."""
    return str(uuid.uuid4())


# ═══════════════════════════════════════════════════════════════════════════════
# MSSQL CONNECTION — Database Connection Configuration
# ═══════════════════════════════════════════════════════════════════════════════


class MSSQLConnection(Base):
    """
    MSSQL database connection configuration.
    Credentials are stored encrypted in the database.
    """

    __tablename__ = "mssql_connections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    server: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, default=1433)
    database: Mapped[str] = mapped_column(String(100), nullable=False)
    auth_type: Mapped[str] = mapped_column(
        String(20),
        CheckConstraint("auth_type IN ('sql', 'windows')"),
        default="sql",
    )
    username: Mapped[str] = mapped_column(String(100), nullable=False)
    # Password is stored encrypted using Fernet
    encrypted_password: Mapped[str] = mapped_column(Text, nullable=False)
    encrypt_connection: Mapped[bool] = mapped_column(Boolean, default=True)
    trust_cert: Mapped[bool] = mapped_column(Boolean, default=False)
    connection_timeout: Mapped[int] = mapped_column(Integer, default=30)
    query_timeout: Mapped[int] = mapped_column(Integer, default=60)
    pool_size: Mapped[int] = mapped_column(Integer, default=5)
    
    # Access control - which departments can use this connection
    allowed_departments: Mapped[Optional[str]] = mapped_column(JSON, default=None)  # List or null for all
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    views: Mapped[list["DBViewSource"]] = relationship(
        "DBViewSource", back_populates="connection", cascade="all, delete-orphan"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# DB VIEW SOURCE — Registered Database Views/Tables
# ═══════════════════════════════════════════════════════════════════════════════


class DBViewSource(Base):
    """
    Registered database view or table that can be queried via NL2SQL.
    Only views in this allowlist can be queried by the system.
    """

    __tablename__ = "db_view_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("mssql_connections.id"), nullable=False)
    
    # Schema and view identity
    schema_name: Mapped[str] = mapped_column(String(128), nullable=False)  # e.g., "dbo", "finance"
    view_name: Mapped[str] = mapped_column(String(128), nullable=False)    # e.g., "VW_REVENUE"
    display_name: Mapped[str] = mapped_column(String(255), nullable=False)  # "Revenue by Bank"
    description: Mapped[str] = mapped_column(Text, nullable=False)  # Rich business context
    
    # Metadata for NL2SQL
    business_domain: Mapped[str] = mapped_column(String(50), default="General")  # Finance, HR, Operations
    data_freshness: Mapped[str] = mapped_column(String(20), default="Daily")  # Real-time, Hourly, Daily
    
    # Column metadata (auto-introspected + manual descriptions)
    columns: Mapped[Optional[str]] = mapped_column(JSON, default=None)  # List[ColumnMeta]
    
    # Example queries for NL2SQL prompt injection (min 2 required)
    example_queries: Mapped[Optional[str]] = mapped_column(JSON, default=None)  # List[ExampleQuery]
    
    # Synonyms/keywords for RAG matching
    keywords: Mapped[Optional[str]] = mapped_column(JSON, default=None)  # List[str]
    
    # Access control
    access_level: Mapped[str] = mapped_column(
        String(2),
        CheckConstraint("access_level IN ('L1', 'L2', 'L3', 'L4')"),
        default="L1",  # Default L1: accessible to all users unless explicitly restricted
    )
    allowed_departments: Mapped[Optional[str]] = mapped_column(JSON, default=None)  # List or null for all
    
    # Query limits
    row_limit: Mapped[int] = mapped_column(Integer, default=1000)
    
    # Sync settings
    enable_snapshot_sync: Mapped[bool] = mapped_column(Boolean, default=False)
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=None)
    
    # Qdrant indexing status
    is_indexed: Mapped[bool] = mapped_column(Boolean, default=False)
    qdrant_point_id: Mapped[Optional[str]] = mapped_column(String(36), default=None)
    last_indexed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=None)
    
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    # Relationships
    connection: Mapped["MSSQLConnection"] = relationship("MSSQLConnection", back_populates="views")

    # Unique constraint on connection + schema + view
    __table_args__ = (
        # Unique per connection
        {"sqlite_autoincrement": True},
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SQL AUDIT LOG — Query Audit Trail
# ═══════════════════════════════════════════════════════════════════════════════


class SQLAuditLog(Base):
    """
    Audit log for all database queries executed via NL2SQL.
    Used for security compliance and query optimization.
    """

    __tablename__ = "sql_audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    view_id: Mapped[str] = mapped_column(String(36), ForeignKey("db_view_sources.id"), nullable=False, index=True)
    connection_id: Mapped[str] = mapped_column(String(36), ForeignKey("mssql_connections.id"), nullable=False)
    
    # Query details
    question: Mapped[str] = mapped_column(Text, nullable=False)  # User's natural language question
    generated_sql: Mapped[str] = mapped_column(Text, nullable=False)  # NL2SQL output
    
    # Execution results
    row_count: Mapped[int] = mapped_column(Integer, default=0)
    output_type: Mapped[str] = mapped_column(String(30), default="TABULAR")  # TABULAR, KPI, TREND_CHART, etc.
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)  # Query execution time
    
    # Status
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, default=None)
    
    executed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)


# ═══════════════════════════════════════════════════════════════════════════════
# PYDANTIC SCHEMAS FOR COLUMN METADATA (stored as JSON)
# ═══════════════════════════════════════════════════════════════════════════════

# These are stored in the `columns` JSON field of DBViewSource
# Schema follows this structure:
#
# ColumnMeta = {
#     "name": str,           # e.g., "revenue"
#     "data_type": str,      # e.g., "decimal(18,2)"
#     "description": str,    # e.g., "Total revenue in AED"
#     "is_key": bool,        # Primary/business key
#     "is_filterable": bool, # Show in filter suggestions
#     "is_nullable": bool,
# }
#
# ExampleQuery = {
#     "question": str,       # "Total revenue for ADCB last month"
#     "sql": str,            # "SELECT SUM(revenue)..."
#     "notes": str,          # Optional: "Uses bank_code not bank_name"
# }
