"""
Document Freshness & Staleness Detection Module (Phase 20)

Provides admin dashboard functionality for document freshness monitoring:
- Track document age and freshness status
- Identify stale documents needing updates
- Generate freshness reports and statistics
- Threshold-based classification (FRESH, AGING, STALE, CRITICAL)
"""

import structlog
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional

from .freshness_score import (
    calculate_freshness_factor,
    calculate_age_days,
    format_age_string,
)

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# RE-EXPORTS for Phase 3 API compatibility
# ═══════════════════════════════════════════════════════════════════════════════

def calculate_freshness_score(updated_at: Optional[datetime | str]) -> float:
    """
    Calculate freshness score for a document (alias for calculate_freshness_factor).
    
    Args:
        updated_at: Document's last update timestamp
        
    Returns:
        Freshness score between 0.3 and 1.0
    """
    return calculate_freshness_factor(updated_at)


def apply_freshness_boost(results: list[dict], date_field: str = "updated_at") -> list[dict]:
    """
    Apply freshness boost to search results.
    
    Adjusts scores based on document age - newer docs get a boost.
    
    Args:
        results: List of search result dicts with 'score' and date_field
        date_field: Field name containing the document date
        
    Returns:
        Results with adjusted scores
    """
    for result in results:
        doc_date = result.get(date_field) or result.get("metadata", {}).get(date_field)
        
        if doc_date:
            freshness = calculate_freshness_factor(doc_date)
            original_score = result.get("score", 0.5)
            
            # Blend: 80% original score + 20% freshness
            result["score"] = original_score * 0.8 + freshness * 0.2
            result["freshness_factor"] = freshness
    
    return results


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

# Thresholds (days) for freshness classification
FRESHNESS_FRESH_THRESHOLD = 30      # < 30 days = FRESH
FRESHNESS_AGING_THRESHOLD = 90      # 30-90 days = AGING
FRESHNESS_STALE_THRESHOLD = 180     # 90-180 days = STALE
# > 180 days = CRITICAL


class FreshnessStatus(str, Enum):
    """Document freshness classification."""
    FRESH = "fresh"           # Recently updated, no action needed
    AGING = "aging"           # Getting old, consider reviewing
    STALE = "stale"           # Outdated, should be reviewed
    CRITICAL = "critical"     # Very old, urgent review needed
    UNKNOWN = "unknown"       # No date available


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class DocumentFreshness:
    """Freshness information for a single document."""
    doc_id: str
    title: str
    department: str
    file_type: str
    status: FreshnessStatus
    age_days: int
    age_display: str
    freshness_factor: float
    last_updated: Optional[datetime]
    created_at: Optional[datetime]
    days_until_stale: int = 0
    review_priority: int = 0  # 1-5, higher = more urgent


@dataclass
class FreshnessDashboard:
    """Admin dashboard summary statistics."""
    total_documents: int
    fresh_count: int
    aging_count: int
    stale_count: int
    critical_count: int
    unknown_count: int
    
    # Percentages
    fresh_percent: float = 0.0
    aging_percent: float = 0.0
    stale_percent: float = 0.0
    critical_percent: float = 0.0
    
    # Additional metrics
    average_age_days: float = 0.0
    oldest_document_days: int = 0
    newest_document_days: int = 0
    
    # Department breakdown
    by_department: dict = field(default_factory=dict)
    
    # Alert counts
    documents_needing_review: int = 0
    documents_critical: int = 0


@dataclass
class FreshnessAlert:
    """Alert for stale or critical documents."""
    doc_id: str
    title: str
    department: str
    status: FreshnessStatus
    age_days: int
    message: str
    severity: str  # "warning", "critical"


# ═══════════════════════════════════════════════════════════════════════════════
# CORE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def classify_freshness(age_days: int) -> FreshnessStatus:
    """
    Classify document freshness based on age.
    
    Args:
        age_days: Document age in days (-1 for unknown)
    
    Returns:
        FreshnessStatus classification
    """
    if age_days < 0:
        return FreshnessStatus.UNKNOWN
    elif age_days < FRESHNESS_FRESH_THRESHOLD:
        return FreshnessStatus.FRESH
    elif age_days < FRESHNESS_AGING_THRESHOLD:
        return FreshnessStatus.AGING
    elif age_days < FRESHNESS_STALE_THRESHOLD:
        return FreshnessStatus.STALE
    else:
        return FreshnessStatus.CRITICAL


def calculate_review_priority(status: FreshnessStatus, age_days: int) -> int:
    """
    Calculate review priority (1-5) based on freshness status.
    
    Returns:
        Priority score: 1 = low, 5 = urgent
    """
    if status == FreshnessStatus.CRITICAL:
        return 5
    elif status == FreshnessStatus.STALE:
        return 4 if age_days > 150 else 3
    elif status == FreshnessStatus.AGING:
        return 2
    elif status == FreshnessStatus.UNKNOWN:
        return 3  # Unknown docs should be reviewed
    else:
        return 1


def get_document_freshness(
    doc_id: str,
    title: str,
    department: str,
    file_type: str,
    updated_at: Optional[datetime | str],
    created_at: Optional[datetime | str] = None,
) -> DocumentFreshness:
    """
    Calculate freshness information for a single document.
    
    Args:
        doc_id: Document ID
        title: Document title
        department: Department owning the document
        file_type: File extension/type
        updated_at: Last update timestamp
        created_at: Creation timestamp (optional)
    
    Returns:
        DocumentFreshness with all computed metrics
    """
    age_days = calculate_age_days(updated_at)
    status = classify_freshness(age_days)
    freshness_factor = calculate_freshness_factor(updated_at)
    priority = calculate_review_priority(status, age_days)
    
    # Calculate days until stale
    days_until_stale = max(0, FRESHNESS_STALE_THRESHOLD - age_days) if age_days >= 0 else 0
    
    # Parse timestamps
    parsed_updated = None
    parsed_created = None
    
    if updated_at:
        if isinstance(updated_at, str):
            try:
                parsed_updated = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
            except ValueError:
                pass
        else:
            parsed_updated = updated_at
    
    if created_at:
        if isinstance(created_at, str):
            try:
                parsed_created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
            except ValueError:
                pass
        else:
            parsed_created = created_at
    
    return DocumentFreshness(
        doc_id=doc_id,
        title=title,
        department=department,
        file_type=file_type,
        status=status,
        age_days=age_days,
        age_display=format_age_string(age_days),
        freshness_factor=freshness_factor,
        last_updated=parsed_updated,
        created_at=parsed_created,
        days_until_stale=days_until_stale,
        review_priority=priority,
    )


def get_freshness_for_documents(
    documents: list[dict],
) -> list[DocumentFreshness]:
    """
    Calculate freshness for a list of documents.
    
    Args:
        documents: List of document dicts with fields:
            - doc_id, title, department, file_type, updated_at, created_at
    
    Returns:
        List of DocumentFreshness objects
    """
    results = []
    
    for doc in documents:
        freshness = get_document_freshness(
            doc_id=doc.get("doc_id", doc.get("id", "")),
            title=doc.get("title", "Unknown"),
            department=doc.get("department", "Unknown"),
            file_type=doc.get("file_type", "unknown"),
            updated_at=doc.get("updated_at"),
            created_at=doc.get("created_at"),
        )
        results.append(freshness)
    
    # Sort by priority (highest first), then by age (oldest first)
    results.sort(key=lambda x: (-x.review_priority, -x.age_days))
    
    return results


def get_stale_documents(
    documents: list[dict],
    include_aging: bool = False,
) -> list[DocumentFreshness]:
    """
    Filter to documents that are stale or critical.
    
    Args:
        documents: List of document dicts
        include_aging: If True, also include AGING documents
    
    Returns:
        Filtered list of stale/critical documents
    """
    all_freshness = get_freshness_for_documents(documents)
    
    stale_statuses = {FreshnessStatus.STALE, FreshnessStatus.CRITICAL}
    if include_aging:
        stale_statuses.add(FreshnessStatus.AGING)
    
    return [f for f in all_freshness if f.status in stale_statuses]


def build_freshness_dashboard(
    documents: list[dict],
) -> FreshnessDashboard:
    """
    Build admin dashboard summary from documents.
    
    Args:
        documents: List of document dicts
    
    Returns:
        FreshnessDashboard with statistics
    """
    all_freshness = get_freshness_for_documents(documents)
    total = len(all_freshness)
    
    if total == 0:
        return FreshnessDashboard(
            total_documents=0,
            fresh_count=0,
            aging_count=0,
            stale_count=0,
            critical_count=0,
            unknown_count=0,
        )
    
    # Count by status
    status_counts = {status: 0 for status in FreshnessStatus}
    for f in all_freshness:
        status_counts[f.status] += 1
    
    # Calculate percentages
    pct = lambda c: round(c / total * 100, 1) if total > 0 else 0.0
    
    # Calculate age statistics (exclude unknown)
    known_ages = [f.age_days for f in all_freshness if f.age_days >= 0]
    avg_age = sum(known_ages) / len(known_ages) if known_ages else 0.0
    oldest = max(known_ages) if known_ages else 0
    newest = min(known_ages) if known_ages else 0
    
    # Department breakdown
    by_dept: dict[str, dict] = {}
    for f in all_freshness:
        dept = f.department
        if dept not in by_dept:
            by_dept[dept] = {
                "total": 0,
                "fresh": 0,
                "aging": 0,
                "stale": 0,
                "critical": 0,
            }
        by_dept[dept]["total"] += 1
        by_dept[dept][f.status.value] = by_dept[dept].get(f.status.value, 0) + 1
    
    # Alert counts
    needing_review = status_counts[FreshnessStatus.STALE] + status_counts[FreshnessStatus.CRITICAL]
    
    dashboard = FreshnessDashboard(
        total_documents=total,
        fresh_count=status_counts[FreshnessStatus.FRESH],
        aging_count=status_counts[FreshnessStatus.AGING],
        stale_count=status_counts[FreshnessStatus.STALE],
        critical_count=status_counts[FreshnessStatus.CRITICAL],
        unknown_count=status_counts[FreshnessStatus.UNKNOWN],
        fresh_percent=pct(status_counts[FreshnessStatus.FRESH]),
        aging_percent=pct(status_counts[FreshnessStatus.AGING]),
        stale_percent=pct(status_counts[FreshnessStatus.STALE]),
        critical_percent=pct(status_counts[FreshnessStatus.CRITICAL]),
        average_age_days=round(avg_age, 1),
        oldest_document_days=oldest,
        newest_document_days=newest,
        by_department=by_dept,
        documents_needing_review=needing_review,
        documents_critical=status_counts[FreshnessStatus.CRITICAL],
    )
    
    logger.info(
        "freshness_dashboard_built",
        total=total,
        fresh=status_counts[FreshnessStatus.FRESH],
        stale=status_counts[FreshnessStatus.STALE],
        critical=status_counts[FreshnessStatus.CRITICAL],
    )
    
    return dashboard


def generate_freshness_alerts(
    documents: list[dict],
    include_aging: bool = False,
) -> list[FreshnessAlert]:
    """
    Generate alerts for documents needing attention.
    
    Args:
        documents: List of document dicts
        include_aging: If True, also alert for AGING documents
    
    Returns:
        List of FreshnessAlert objects
    """
    stale_docs = get_stale_documents(documents, include_aging=include_aging)
    alerts = []
    
    for doc in stale_docs:
        if doc.status == FreshnessStatus.CRITICAL:
            severity = "critical"
            message = f"Document '{doc.title}' is critically outdated ({doc.age_display}). Urgent review required."
        elif doc.status == FreshnessStatus.STALE:
            severity = "warning"
            message = f"Document '{doc.title}' is stale ({doc.age_display}). Please review and update."
        else:  # AGING
            severity = "info"
            message = f"Document '{doc.title}' is aging ({doc.age_display}). Consider reviewing soon."
        
        alerts.append(FreshnessAlert(
            doc_id=doc.doc_id,
            title=doc.title,
            department=doc.department,
            status=doc.status,
            age_days=doc.age_days,
            message=message,
            severity=severity,
        ))
    
    return alerts


# ═══════════════════════════════════════════════════════════════════════════════
# RESPONSE ENHANCEMENT
# ═══════════════════════════════════════════════════════════════════════════════


def get_staleness_warning_for_response(
    source_documents: list[dict],
    threshold_days: int = FRESHNESS_STALE_THRESHOLD,
) -> Optional[str]:
    """
    Generate a user-facing warning if sources are stale.
    
    Used to append warnings to query responses.
    
    Args:
        source_documents: Documents used to answer the query
        threshold_days: Days threshold for warning
    
    Returns:
        Warning message or None
    """
    stale_docs = []
    
    for doc in source_documents:
        age_days = calculate_age_days(doc.get("updated_at"))
        if age_days >= threshold_days:
            stale_docs.append({
                "title": doc.get("title", doc.get("doc_name", "Unknown")),
                "age": format_age_string(age_days),
                "days": age_days,
            })
    
    if not stale_docs:
        return None
    
    # Sort by age (oldest first)
    stale_docs.sort(key=lambda x: -x["days"])
    
    if len(stale_docs) == 1:
        doc = stale_docs[0]
        return (
            f"\n\n---\n⚠️ **Note:** The source document **{doc['title']}** "
            f"was last updated {doc['age']}. This information may be outdated."
        )
    else:
        doc_list = ", ".join([f"**{d['title']}** ({d['age']})" for d in stale_docs[:3]])
        suffix = f" and {len(stale_docs) - 3} more" if len(stale_docs) > 3 else ""
        return (
            f"\n\n---\n⚠️ **Note:** Some source documents may be outdated: "
            f"{doc_list}{suffix}. Please verify this information is current."
        )


def format_freshness_for_display(freshness: DocumentFreshness) -> dict:
    """
    Format DocumentFreshness for API response.
    
    Returns:
        Dict suitable for JSON serialization
    """
    return {
        "doc_id": freshness.doc_id,
        "title": freshness.title,
        "department": freshness.department,
        "file_type": freshness.file_type,
        "status": freshness.status.value,
        "age_days": freshness.age_days,
        "age_display": freshness.age_display,
        "freshness_factor": round(freshness.freshness_factor, 3),
        "last_updated": freshness.last_updated.isoformat() if freshness.last_updated else None,
        "created_at": freshness.created_at.isoformat() if freshness.created_at else None,
        "days_until_stale": freshness.days_until_stale,
        "review_priority": freshness.review_priority,
        "status_color": _get_status_color(freshness.status),
        "status_label": _get_status_label(freshness.status),
    }


def format_dashboard_for_display(dashboard: FreshnessDashboard) -> dict:
    """
    Format FreshnessDashboard for API response.
    
    Returns:
        Dict suitable for JSON serialization
    """
    return {
        "summary": {
            "total_documents": dashboard.total_documents,
            "fresh": dashboard.fresh_count,
            "aging": dashboard.aging_count,
            "stale": dashboard.stale_count,
            "critical": dashboard.critical_count,
            "unknown": dashboard.unknown_count,
        },
        "percentages": {
            "fresh": dashboard.fresh_percent,
            "aging": dashboard.aging_percent,
            "stale": dashboard.stale_percent,
            "critical": dashboard.critical_percent,
        },
        "statistics": {
            "average_age_days": dashboard.average_age_days,
            "oldest_document_days": dashboard.oldest_document_days,
            "newest_document_days": dashboard.newest_document_days,
        },
        "alerts": {
            "documents_needing_review": dashboard.documents_needing_review,
            "documents_critical": dashboard.documents_critical,
        },
        "by_department": dashboard.by_department,
        "thresholds": {
            "fresh_days": FRESHNESS_FRESH_THRESHOLD,
            "aging_days": FRESHNESS_AGING_THRESHOLD,
            "stale_days": FRESHNESS_STALE_THRESHOLD,
        },
    }


def _get_status_color(status: FreshnessStatus) -> str:
    """Get UI color for status."""
    return {
        FreshnessStatus.FRESH: "green",
        FreshnessStatus.AGING: "yellow",
        FreshnessStatus.STALE: "orange",
        FreshnessStatus.CRITICAL: "red",
        FreshnessStatus.UNKNOWN: "gray",
    }.get(status, "gray")


def _get_status_label(status: FreshnessStatus) -> str:
    """Get human-readable label for status."""
    return {
        FreshnessStatus.FRESH: "Fresh",
        FreshnessStatus.AGING: "Aging",
        FreshnessStatus.STALE: "Needs Review",
        FreshnessStatus.CRITICAL: "Urgent Review",
        FreshnessStatus.UNKNOWN: "Unknown",
    }.get(status, "Unknown")
