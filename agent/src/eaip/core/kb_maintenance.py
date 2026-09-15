"""
EAIP Automated KB Maintenance — Phase 28.

Automatically detects and addresses KB content issues:
- Identify outdated documents
- Detect broken references/links
- Find duplicate or conflicting content
- Suggest content updates based on gaps
- Generate maintenance reports
- Schedule automatic checks

Usage:
    from eaip.core.kb_maintenance import (
        run_maintenance_check,
        get_maintenance_issues,
        schedule_maintenance,
        generate_maintenance_report,
    )
    
    # Run check
    issues = await run_maintenance_check(db)
    
    # Generate report
    report = generate_maintenance_report(issues)
"""

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Optional

from sqlalchemy import func, desc, or_
from sqlalchemy.orm import Session

from ..db.models import Document, QueryLog, KBGap, ChunkQualityScore

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS & CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class IssueType(str, Enum):
    """Types of KB maintenance issues."""
    STALE_CONTENT = "stale_content"  # Not updated in a long time
    LOW_QUALITY = "low_quality"  # Poor feedback scores
    ORPHANED = "orphaned"  # No queries use it
    DUPLICATE = "duplicate"  # Similar content exists
    CONFLICTING = "conflicting"  # Contradicts other content
    BROKEN_REFERENCE = "broken_reference"  # Links to missing content
    GAP = "gap"  # Missing content identified by queries
    FORMAT_ISSUE = "format_issue"  # Parsing or format problems
    ACCESS_ISSUE = "access_issue"  # Wrong access level


class IssueSeverity(str, Enum):
    """Severity levels for issues."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class IssueStatus(str, Enum):
    """Status of maintenance issues."""
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    WONT_FIX = "wont_fix"
    DEFERRED = "deferred"


# Thresholds
STALE_THRESHOLD_DAYS = 180  # 6 months without update
VERY_STALE_THRESHOLD_DAYS = 365  # 1 year
ORPHANED_THRESHOLD_DAYS = 90  # 3 months without queries
LOW_QUALITY_THRESHOLD = 0.3  # Helpfulness score
MIN_FEEDBACK_FOR_QUALITY = 5  # Minimum feedback to assess quality
DUPLICATE_SIMILARITY_THRESHOLD = 0.85  # Title similarity


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES
# ═══════════════════════════════════════════════════════════════════════════════


@dataclass
class MaintenanceIssue:
    """A single maintenance issue."""
    id: str
    issue_type: IssueType
    severity: IssueSeverity
    status: IssueStatus
    
    # What's affected
    doc_id: Optional[str] = None
    doc_title: Optional[str] = None
    chunk_ids: list[str] = field(default_factory=list)
    
    # Issue details
    description: str = ""
    details: dict = field(default_factory=dict)
    suggested_action: str = ""
    
    # Impact metrics
    affected_queries: int = 0
    affected_users: int = 0
    quality_impact: float = 0.0
    
    # Timestamps
    detected_at: datetime = field(default_factory=datetime.utcnow)
    last_checked: datetime = field(default_factory=datetime.utcnow)
    resolved_at: Optional[datetime] = None
    
    # Resolution
    resolution_notes: Optional[str] = None
    resolved_by: Optional[str] = None


@dataclass
class MaintenanceReport:
    """Summary report of KB maintenance status."""
    generated_at: datetime
    total_documents: int
    total_issues: int
    
    # Issues by type
    issues_by_type: dict[str, int]
    issues_by_severity: dict[str, int]
    
    # Document health
    healthy_docs: int
    stale_docs: int
    low_quality_docs: int
    orphaned_docs: int
    
    # Trends
    new_issues_last_week: int
    resolved_last_week: int
    
    # Top issues
    critical_issues: list[MaintenanceIssue]
    
    # Recommendations
    recommendations: list[str]
    
    # Overall health score (0-100)
    health_score: float


@dataclass
class MaintenanceSchedule:
    """Schedule for automated maintenance checks."""
    last_run: Optional[datetime] = None
    next_run: Optional[datetime] = None
    frequency_hours: int = 24
    is_enabled: bool = True
    checks_to_run: list[str] = field(default_factory=lambda: ["all"])


# ═══════════════════════════════════════════════════════════════════════════════
# IN-MEMORY STORAGE (Replace with DB in production)
# ═══════════════════════════════════════════════════════════════════════════════

_issues: dict[str, MaintenanceIssue] = {}
_schedule = MaintenanceSchedule()


# ═══════════════════════════════════════════════════════════════════════════════
# DETECTION FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def detect_stale_content(db: Session) -> list[MaintenanceIssue]:
    """
    Detect documents that haven't been updated in a long time.
    """
    issues = []
    now = datetime.utcnow()
    stale_cutoff = now - timedelta(days=STALE_THRESHOLD_DAYS)
    very_stale_cutoff = now - timedelta(days=VERY_STALE_THRESHOLD_DAYS)
    
    # Find stale documents
    stale_docs = db.query(Document).filter(
        Document.updated_at < stale_cutoff,
        Document.status == "indexed",
    ).all()
    
    for doc in stale_docs:
        days_old = (now - doc.updated_at).days
        
        # Determine severity
        if doc.updated_at < very_stale_cutoff:
            severity = IssueSeverity.HIGH
        else:
            severity = IssueSeverity.MEDIUM
        
        issue = MaintenanceIssue(
            id=f"stale_{doc.doc_id[:8]}",
            issue_type=IssueType.STALE_CONTENT,
            severity=severity,
            status=IssueStatus.OPEN,
            doc_id=doc.doc_id,
            doc_title=doc.title,
            description=f"Document not updated in {days_old} days",
            details={
                "last_updated": doc.updated_at.isoformat(),
                "days_since_update": days_old,
                "department": doc.department,
            },
            suggested_action="Review and update content or confirm it's still accurate",
        )
        issues.append(issue)
    
    return issues


def detect_low_quality_content(db: Session) -> list[MaintenanceIssue]:
    """
    Detect chunks/documents with consistently poor feedback.
    """
    issues = []
    
    # Find chunks with low scores
    low_quality = db.query(ChunkQualityScore).filter(
        ChunkQualityScore.helpfulness_score < LOW_QUALITY_THRESHOLD,
        ChunkQualityScore.positive_count + ChunkQualityScore.negative_count >= MIN_FEEDBACK_FOR_QUALITY,
    ).all()
    
    # Group by document
    doc_issues = {}
    for chunk in low_quality:
        if chunk.doc_id not in doc_issues:
            doc_issues[chunk.doc_id] = {
                "chunks": [],
                "total_negative": 0,
                "avg_score": 0,
            }
        doc_issues[chunk.doc_id]["chunks"].append(chunk.chunk_id)
        doc_issues[chunk.doc_id]["total_negative"] += chunk.negative_count
        doc_issues[chunk.doc_id]["avg_score"] += float(chunk.helpfulness_score)
    
    for doc_id, data in doc_issues.items():
        # Get document
        doc = db.query(Document).filter(Document.doc_id == doc_id).first()
        if not doc:
            continue
        
        avg_score = data["avg_score"] / len(data["chunks"])
        
        # Determine severity
        if avg_score < 0.2:
            severity = IssueSeverity.HIGH
        elif avg_score < LOW_QUALITY_THRESHOLD:
            severity = IssueSeverity.MEDIUM
        else:
            severity = IssueSeverity.LOW
        
        issue = MaintenanceIssue(
            id=f"quality_{doc_id[:8]}",
            issue_type=IssueType.LOW_QUALITY,
            severity=severity,
            status=IssueStatus.OPEN,
            doc_id=doc_id,
            doc_title=doc.title,
            chunk_ids=data["chunks"],
            description=f"{len(data['chunks'])} chunks with poor user feedback",
            details={
                "chunk_count": len(data["chunks"]),
                "total_negative_feedback": data["total_negative"],
                "average_helpfulness": round(avg_score, 3),
            },
            suggested_action="Review flagged chunks and improve content quality",
            quality_impact=1.0 - avg_score,
        )
        issues.append(issue)
    
    return issues


def detect_orphaned_content(db: Session) -> list[MaintenanceIssue]:
    """
    Detect documents that aren't being used in queries.
    """
    issues = []
    now = datetime.utcnow()
    orphan_cutoff = now - timedelta(days=ORPHANED_THRESHOLD_DAYS)
    
    # Get documents created more than threshold ago
    old_docs = db.query(Document).filter(
        Document.created_at < orphan_cutoff,
        Document.status == "indexed",
    ).all()
    
    for doc in old_docs:
        # Check if it's been used in any queries
        query_count = db.query(QueryLog).filter(
            QueryLog.docs_used.contains(doc.doc_id),
            QueryLog.created_at >= orphan_cutoff,
        ).count()
        
        if query_count == 0:
            days_since_created = (now - doc.created_at).days
            
            issue = MaintenanceIssue(
                id=f"orphan_{doc.doc_id[:8]}",
                issue_type=IssueType.ORPHANED,
                severity=IssueSeverity.LOW,
                status=IssueStatus.OPEN,
                doc_id=doc.doc_id,
                doc_title=doc.title,
                description=f"Document not used in queries for {ORPHANED_THRESHOLD_DAYS}+ days",
                details={
                    "days_since_created": days_since_created,
                    "queries_using_doc": 0,
                    "department": doc.department,
                },
                suggested_action="Consider if document is still relevant or needs promotion",
            )
            issues.append(issue)
    
    return issues


def detect_content_gaps(db: Session) -> list[MaintenanceIssue]:
    """
    Convert KB gaps into maintenance issues.
    """
    issues = []
    
    # Get unresolved KB gaps
    gaps = db.query(KBGap).filter(
        KBGap.status.in_(["new", "investigating"]),
    ).order_by(desc(KBGap.query_count)).limit(20).all()
    
    for gap in gaps:
        # Determine severity based on frequency
        if gap.query_count >= 50:
            severity = IssueSeverity.CRITICAL
        elif gap.query_count >= 20:
            severity = IssueSeverity.HIGH
        elif gap.query_count >= 10:
            severity = IssueSeverity.MEDIUM
        else:
            severity = IssueSeverity.LOW
        
        issue = MaintenanceIssue(
            id=f"gap_{gap.id[:8]}",
            issue_type=IssueType.GAP,
            severity=severity,
            status=IssueStatus.OPEN,
            description=f"Missing KB content: {gap.topic[:100]}",
            details={
                "topic": gap.topic,
                "query_count": gap.query_count,
                "unique_users": gap.unique_users,
                "sample_queries": gap.sample_queries,
                "avg_confidence": float(gap.avg_confidence) if gap.avg_confidence else None,
            },
            suggested_action="Create new content to address this knowledge gap",
            affected_queries=gap.query_count,
            affected_users=gap.unique_users,
        )
        issues.append(issue)
    
    return issues


def detect_duplicate_content(db: Session) -> list[MaintenanceIssue]:
    """
    Detect potentially duplicate documents based on title similarity.
    """
    issues = []
    
    # Get all documents
    docs = db.query(Document).filter(
        Document.status == "indexed"
    ).all()
    
    # Simple title-based duplicate detection
    seen_titles = {}
    for doc in docs:
        normalized_title = _normalize_title(doc.title)
        
        for existing_title, existing_doc in seen_titles.items():
            similarity = _calculate_title_similarity(normalized_title, existing_title)
            
            if similarity >= DUPLICATE_SIMILARITY_THRESHOLD:
                issue = MaintenanceIssue(
                    id=f"dup_{doc.doc_id[:8]}_{existing_doc.doc_id[:8]}",
                    issue_type=IssueType.DUPLICATE,
                    severity=IssueSeverity.MEDIUM,
                    status=IssueStatus.OPEN,
                    doc_id=doc.doc_id,
                    doc_title=doc.title,
                    description=f"Possible duplicate of '{existing_doc.title}'",
                    details={
                        "similar_doc_id": existing_doc.doc_id,
                        "similar_doc_title": existing_doc.title,
                        "similarity_score": round(similarity, 3),
                    },
                    suggested_action="Review and merge or deduplicate content",
                )
                issues.append(issue)
                break
        
        seen_titles[normalized_title] = doc
    
    return issues


def _normalize_title(title: str) -> str:
    """Normalize title for comparison."""
    # Lowercase, remove special chars, collapse whitespace
    normalized = title.lower()
    normalized = re.sub(r'[^\w\s]', '', normalized)
    normalized = ' '.join(normalized.split())
    return normalized


def _calculate_title_similarity(title1: str, title2: str) -> float:
    """Calculate similarity between two titles (simple Jaccard)."""
    words1 = set(title1.split())
    words2 = set(title2.split())
    
    if not words1 or not words2:
        return 0.0
    
    intersection = len(words1 & words2)
    union = len(words1 | words2)
    
    return intersection / union if union > 0 else 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def run_maintenance_check(
    db: Session,
    checks: Optional[list[str]] = None,
) -> list[MaintenanceIssue]:
    """
    Run maintenance checks and return detected issues.
    
    Args:
        db: Database session
        checks: List of check types to run, or None for all
                Options: "stale", "quality", "orphaned", "gaps", "duplicates"
        
    Returns:
        List of detected maintenance issues
    """
    all_issues = []
    
    run_all = not checks or "all" in checks
    
    if run_all or "stale" in checks:
        logger.info("Running stale content check...")
        all_issues.extend(detect_stale_content(db))
    
    if run_all or "quality" in checks:
        logger.info("Running quality check...")
        all_issues.extend(detect_low_quality_content(db))
    
    if run_all or "orphaned" in checks:
        logger.info("Running orphaned content check...")
        all_issues.extend(detect_orphaned_content(db))
    
    if run_all or "gaps" in checks:
        logger.info("Running content gaps check...")
        all_issues.extend(detect_content_gaps(db))
    
    if run_all or "duplicates" in checks:
        logger.info("Running duplicate detection...")
        all_issues.extend(detect_duplicate_content(db))
    
    # Store issues
    for issue in all_issues:
        _issues[issue.id] = issue
    
    # Update schedule
    _schedule.last_run = datetime.utcnow()
    _schedule.next_run = datetime.utcnow() + timedelta(hours=_schedule.frequency_hours)
    
    logger.info(f"Maintenance check complete: {len(all_issues)} issues found")
    return all_issues


def get_maintenance_issues(
    issue_type: Optional[IssueType] = None,
    severity: Optional[IssueSeverity] = None,
    status: Optional[IssueStatus] = None,
    limit: int = 50,
) -> list[MaintenanceIssue]:
    """
    Get maintenance issues with optional filtering.
    """
    issues = list(_issues.values())
    
    if issue_type:
        issues = [i for i in issues if i.issue_type == issue_type]
    
    if severity:
        issues = [i for i in issues if i.severity == severity]
    
    if status:
        issues = [i for i in issues if i.status == status]
    
    # Sort by severity and detected date
    severity_order = {
        IssueSeverity.CRITICAL: 0,
        IssueSeverity.HIGH: 1,
        IssueSeverity.MEDIUM: 2,
        IssueSeverity.LOW: 3,
    }
    
    issues.sort(key=lambda x: (severity_order.get(x.severity, 4), x.detected_at))
    
    return issues[:limit]


def resolve_issue(
    issue_id: str,
    resolution_notes: str,
    resolved_by: Optional[str] = None,
) -> bool:
    """Mark an issue as resolved."""
    issue = _issues.get(issue_id)
    if not issue:
        return False
    
    issue.status = IssueStatus.RESOLVED
    issue.resolved_at = datetime.utcnow()
    issue.resolution_notes = resolution_notes
    issue.resolved_by = resolved_by
    
    return True


def defer_issue(
    issue_id: str,
    reason: str,
) -> bool:
    """Defer an issue for later review."""
    issue = _issues.get(issue_id)
    if not issue:
        return False
    
    issue.status = IssueStatus.DEFERRED
    issue.resolution_notes = f"Deferred: {reason}"
    
    return True


# ═══════════════════════════════════════════════════════════════════════════════
# REPORTING
# ═══════════════════════════════════════════════════════════════════════════════


def generate_maintenance_report(
    db: Session,
    issues: Optional[list[MaintenanceIssue]] = None,
) -> MaintenanceReport:
    """
    Generate a comprehensive maintenance report.
    
    Args:
        db: Database session
        issues: Pre-computed issues or None to fetch from storage
        
    Returns:
        MaintenanceReport with summary and recommendations
    """
    if issues is None:
        issues = list(_issues.values())
    
    # Get document counts
    total_documents = db.query(Document).filter(
        Document.status == "indexed"
    ).count()
    
    # Count issues by type and severity
    issues_by_type = {}
    issues_by_severity = {}
    
    for issue in issues:
        issues_by_type[issue.issue_type.value] = issues_by_type.get(issue.issue_type.value, 0) + 1
        issues_by_severity[issue.severity.value] = issues_by_severity.get(issue.severity.value, 0) + 1
    
    # Document health counts
    stale_docs = len([i for i in issues if i.issue_type == IssueType.STALE_CONTENT])
    low_quality_docs = len([i for i in issues if i.issue_type == IssueType.LOW_QUALITY])
    orphaned_docs = len([i for i in issues if i.issue_type == IssueType.ORPHANED])
    healthy_docs = total_documents - stale_docs - low_quality_docs - orphaned_docs
    
    # Weekly trends
    week_ago = datetime.utcnow() - timedelta(days=7)
    new_issues_last_week = len([i for i in issues if i.detected_at >= week_ago])
    resolved_last_week = len([i for i in issues if i.resolved_at and i.resolved_at >= week_ago])
    
    # Critical issues
    critical_issues = [i for i in issues if i.severity == IssueSeverity.CRITICAL][:10]
    
    # Generate recommendations
    recommendations = []
    
    if issues_by_severity.get("critical", 0) > 0:
        recommendations.append(f"⚠️ Address {issues_by_severity['critical']} critical issues immediately")
    
    if stale_docs > total_documents * 0.3:
        recommendations.append(f"📅 {stale_docs} documents are stale - schedule content review")
    
    if issues_by_type.get("gap", 0) > 5:
        recommendations.append(f"📝 {issues_by_type['gap']} content gaps detected - consider creating new content")
    
    if low_quality_docs > 10:
        recommendations.append(f"👎 {low_quality_docs} documents have quality issues - review and improve")
    
    if orphaned_docs > 20:
        recommendations.append(f"🗄️ {orphaned_docs} documents unused - consider archival")
    
    if not recommendations:
        recommendations.append("✅ KB is in good health - continue monitoring")
    
    # Calculate health score (0-100)
    health_score = 100.0
    
    # Deduct for issues
    health_score -= issues_by_severity.get("critical", 0) * 10
    health_score -= issues_by_severity.get("high", 0) * 5
    health_score -= issues_by_severity.get("medium", 0) * 2
    health_score -= issues_by_severity.get("low", 0) * 0.5
    
    # Deduct for unhealthy doc ratio
    if total_documents > 0:
        unhealthy_ratio = (total_documents - healthy_docs) / total_documents
        health_score -= unhealthy_ratio * 20
    
    health_score = max(0, min(100, health_score))
    
    return MaintenanceReport(
        generated_at=datetime.utcnow(),
        total_documents=total_documents,
        total_issues=len(issues),
        issues_by_type=issues_by_type,
        issues_by_severity=issues_by_severity,
        healthy_docs=max(0, healthy_docs),
        stale_docs=stale_docs,
        low_quality_docs=low_quality_docs,
        orphaned_docs=orphaned_docs,
        new_issues_last_week=new_issues_last_week,
        resolved_last_week=resolved_last_week,
        critical_issues=critical_issues,
        recommendations=recommendations,
        health_score=health_score,
    )


def format_report_for_display(report: MaintenanceReport) -> str:
    """Format maintenance report for display."""
    lines = [
        f"# 🔧 KB Maintenance Report",
        f"Generated: {report.generated_at.strftime('%Y-%m-%d %H:%M')}",
        "",
        f"## Health Score: {report.health_score:.0f}/100",
        "",
        f"## Document Summary",
        f"- Total documents: {report.total_documents}",
        f"- Healthy: {report.healthy_docs}",
        f"- Stale: {report.stale_docs}",
        f"- Low quality: {report.low_quality_docs}",
        f"- Orphaned: {report.orphaned_docs}",
        "",
        f"## Issues ({report.total_issues} total)",
    ]
    
    # By severity
    if report.issues_by_severity:
        lines.append("**By Severity:**")
        for sev, count in sorted(report.issues_by_severity.items()):
            lines.append(f"- {sev}: {count}")
    
    # By type
    if report.issues_by_type:
        lines.append("")
        lines.append("**By Type:**")
        for typ, count in sorted(report.issues_by_type.items()):
            lines.append(f"- {typ}: {count}")
    
    # Weekly activity
    lines.extend([
        "",
        f"## Weekly Activity",
        f"- New issues: {report.new_issues_last_week}",
        f"- Resolved: {report.resolved_last_week}",
    ])
    
    # Critical issues
    if report.critical_issues:
        lines.extend([
            "",
            f"## ⚠️ Critical Issues",
        ])
        for issue in report.critical_issues[:5]:
            lines.append(f"- **{issue.doc_title or issue.description[:50]}**: {issue.suggested_action}")
    
    # Recommendations
    lines.extend([
        "",
        f"## Recommendations",
    ])
    for rec in report.recommendations:
        lines.append(f"- {rec}")
    
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEDULING
# ═══════════════════════════════════════════════════════════════════════════════


def get_maintenance_schedule() -> MaintenanceSchedule:
    """Get current maintenance schedule."""
    return _schedule


def update_maintenance_schedule(
    frequency_hours: Optional[int] = None,
    is_enabled: Optional[bool] = None,
    checks_to_run: Optional[list[str]] = None,
) -> MaintenanceSchedule:
    """Update maintenance schedule settings."""
    if frequency_hours is not None:
        _schedule.frequency_hours = frequency_hours
    
    if is_enabled is not None:
        _schedule.is_enabled = is_enabled
    
    if checks_to_run is not None:
        _schedule.checks_to_run = checks_to_run
    
    # Update next run
    if _schedule.last_run:
        _schedule.next_run = _schedule.last_run + timedelta(hours=_schedule.frequency_hours)
    
    return _schedule


def should_run_maintenance() -> bool:
    """Check if scheduled maintenance should run."""
    if not _schedule.is_enabled:
        return False
    
    if _schedule.next_run is None:
        return True
    
    return datetime.utcnow() >= _schedule.next_run


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def get_issue_count_by_doc(doc_id: str) -> int:
    """Get count of open issues for a document."""
    return len([
        i for i in _issues.values()
        if i.doc_id == doc_id and i.status == IssueStatus.OPEN
    ])


def get_doc_health_status(doc_id: str) -> dict:
    """Get health status for a specific document."""
    doc_issues = [i for i in _issues.values() if i.doc_id == doc_id]
    
    open_issues = [i for i in doc_issues if i.status == IssueStatus.OPEN]
    
    return {
        "doc_id": doc_id,
        "total_issues": len(doc_issues),
        "open_issues": len(open_issues),
        "has_critical": any(i.severity == IssueSeverity.CRITICAL for i in open_issues),
        "issue_types": list(set(i.issue_type.value for i in open_issues)),
        "status": "healthy" if not open_issues else "needs_attention",
    }


def clear_resolved_issues(older_than_days: int = 30) -> int:
    """Clear old resolved issues from storage."""
    cutoff = datetime.utcnow() - timedelta(days=older_than_days)
    
    to_remove = [
        id for id, issue in _issues.items()
        if issue.status == IssueStatus.RESOLVED
        and issue.resolved_at
        and issue.resolved_at < cutoff
    ]
    
    for id in to_remove:
        del _issues[id]
    
    return len(to_remove)
