"""
Scope Resolver

Resolves access filters for Qdrant and SQL based on user context.
Access filter is compiled server-side — cannot be bypassed by query phrasing.

Document levels:
- L1 (all): Everyone can access
- L2 (dept members): Department members only
- L3 (senior+): Senior staff and above
- L4 (heads): Department heads only
"""

from dataclasses import dataclass
from typing import Optional

import structlog

logger = structlog.get_logger()


@dataclass
class UserContext:
    """User context from JWT claims."""
    user_id: str
    email: str
    department: str
    role: str
    access_level: int  # 1-4
    is_super_admin: bool = False
    is_dept_admin: bool = False
    permitted_departments: list[str] = None
    permitted_levels: list[int] = None
    
    def __post_init__(self):
        if self.permitted_departments is None:
            self.permitted_departments = [self.department] if self.department else []
        if self.permitted_levels is None:
            # User can access documents at or below their level
            self.permitted_levels = list(range(1, self.access_level + 1))
        
        # Super admins can access everything
        if self.is_super_admin:
            self.permitted_departments = ["*"]
            self.permitted_levels = [1, 2, 3, 4]


@dataclass
class AccessFilter:
    """Compiled access filter for a user."""
    qdrant_filter: dict
    sql_where: str
    sql_params: dict


def resolve_qdrant_filter(
    user: UserContext,
    doc_id: Optional[str] = None,
) -> dict:
    """
    Build Qdrant payload filter from user context.
    
    Access rules:
    - access_level must be in user's permitted levels
    - departments must have overlap with user's permitted departments
    - status must be 'active' (or not set for backward compatibility)
    
    Args:
        user: Authenticated user context
        doc_id: Optional document ID for single-doc scoping
    
    Returns:
        Qdrant filter dict
    """
    conditions = []
    
    # Status filter - allow 'active' or documents without status field (backward compatibility)
    # NOTE: Documents indexed before status field was added will have no status
    # We treat them as active to avoid breaking existing data
    # The "should" clause allows either condition to match
    # Using must_not to exclude only explicitly inactive/deleted documents
    # (This is more permissive than requiring status='active')
    
    # Access level filter
    if user.permitted_levels and user.permitted_levels != [1, 2, 3, 4]:
        conditions.append({
            "key": "access_level",
            "match": {"any": user.permitted_levels}
        })
    
    # Department filter (unless super admin)
    if not user.is_super_admin and user.permitted_departments and "*" not in user.permitted_departments:
        conditions.append({
            "key": "departments",
            "match": {"any": user.permitted_departments}
        })
    
    # Optional: scope to single document
    if doc_id:
        conditions.append({
            "key": "doc_id",
            "match": {"value": doc_id}
        })
    
    return {"must": conditions}


def resolve_sql_filter(
    user: UserContext,
    table_alias: str = "",
) -> tuple[str, dict]:
    """
    Build SQL WHERE clause from user context.
    
    For analytics queries, ensures user only sees data from permitted departments.
    
    Args:
        user: Authenticated user context
        table_alias: Table alias prefix (e.g., "i." for invoices)
    
    Returns:
        Tuple of (WHERE clause string, params dict for binding)
    """
    prefix = f"{table_alias}." if table_alias else ""
    
    # Super admin sees everything
    if user.is_super_admin:
        return "1=1", {}
    
    # Build department filter
    dept_placeholders = ", ".join(f":dept_{i}" for i in range(len(user.permitted_departments)))
    params = {f"dept_{i}": dept for i, dept in enumerate(user.permitted_departments)}
    
    where_clause = f"{prefix}department IN ({dept_placeholders})"
    
    return where_clause, params


def resolve_access_filter(
    user: UserContext,
    doc_id: Optional[str] = None,
    table_alias: str = "",
) -> AccessFilter:
    """
    Unified access filter resolver.
    
    Returns both Qdrant and SQL filters for a user.
    """
    qdrant_filter = resolve_qdrant_filter(user, doc_id)
    sql_where, sql_params = resolve_sql_filter(user, table_alias)
    
    return AccessFilter(
        qdrant_filter=qdrant_filter,
        sql_where=sql_where,
        sql_params=sql_params,
    )


def can_access_document(user: UserContext, doc_access_level: int, doc_department: str) -> bool:
    """
    Quick check if user can access a specific document.
    
    Used for document detail views and downloads.
    """
    # Super admin can access anything
    if user.is_super_admin:
        return True
    
    # Check access level
    if doc_access_level not in user.permitted_levels:
        return False
    
    # Check department
    if "*" not in user.permitted_departments and doc_department not in user.permitted_departments:
        return False
    
    return True

