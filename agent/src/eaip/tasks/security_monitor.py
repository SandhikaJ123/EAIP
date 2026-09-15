"""
Security Monitor Task

From AGENT.md §18 Tier 4 task 22:
- Hourly check for suspicious access patterns
- ≥10 access_denied events in 60 minutes → security_alerts
- Alert types: brute_force, unusual_hours, cross_dept_access

Runs via Celery Beat every hour.
"""

from datetime import datetime, timedelta, timezone
from typing import Optional

import structlog
from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from ..db.database import get_db_session
from ..db.models import AuditLog, SecurityAlert

logger = structlog.get_logger()

# ═══════════════════════════════════════════════════════════════════════════════
# DETECTION THRESHOLDS
# ═══════════════════════════════════════════════════════════════════════════════

# Number of access_denied events to trigger alert
ACCESS_DENIED_THRESHOLD = 10

# Time window for access_denied detection (minutes)
ACCESS_DENIED_WINDOW_MINUTES = 60

# Number of failed queries to trigger alert
FAILED_QUERY_THRESHOLD = 20

# Unusual hours (outside business hours)
BUSINESS_HOURS_START = 8  # 8 AM
BUSINESS_HOURS_END = 20   # 8 PM


# ═══════════════════════════════════════════════════════════════════════════════
# DETECTION FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════


def detect_brute_force_attempts(
    db: Session,
    window_minutes: int = ACCESS_DENIED_WINDOW_MINUTES,
) -> list[dict]:
    """
    Detect users with excessive access_denied events.
    
    Returns list of suspicious users with event counts.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    
    # Query for users with high access_denied counts
    results = db.query(
        AuditLog.user_id,
        AuditLog.department,
        func.count(AuditLog.audit_id).label("denied_count"),
    ).filter(
        AuditLog.timestamp >= cutoff,
        # Assuming we log access_denied as a special intent or confidence=0
        AuditLog.confidence == 0,
    ).group_by(
        AuditLog.user_id,
        AuditLog.department,
    ).having(
        func.count(AuditLog.audit_id) >= ACCESS_DENIED_THRESHOLD
    ).all()
    
    suspicious = []
    for row in results:
        suspicious.append({
            "user_id": row.user_id,
            "department": row.department,
            "denied_count": row.denied_count,
            "alert_type": "brute_force",
        })
    
    return suspicious


def detect_unusual_hours_activity(
    db: Session,
    window_minutes: int = 60,
) -> list[dict]:
    """
    Detect significant activity outside business hours.
    
    Flags users with >5 queries outside 8AM-8PM.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    current_hour = datetime.now(timezone.utc).hour
    
    # Only check if we're outside business hours
    if BUSINESS_HOURS_START <= current_hour < BUSINESS_HOURS_END:
        return []
    
    results = db.query(
        AuditLog.user_id,
        AuditLog.department,
        func.count(AuditLog.audit_id).label("query_count"),
    ).filter(
        AuditLog.timestamp >= cutoff,
    ).group_by(
        AuditLog.user_id,
        AuditLog.department,
    ).having(
        func.count(AuditLog.audit_id) > 5
    ).all()
    
    suspicious = []
    for row in results:
        suspicious.append({
            "user_id": row.user_id,
            "department": row.department,
            "query_count": row.query_count,
            "alert_type": "unusual_hours",
            "hour": current_hour,
        })
    
    return suspicious


def detect_cross_department_probing(
    db: Session,
    window_minutes: int = 60,
) -> list[dict]:
    """
    Detect users repeatedly trying to access other departments' data.
    
    Flags users with access denials for multiple departments.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=window_minutes)
    
    # Find users with denials across multiple departments
    subquery = db.query(
        AuditLog.user_id,
        func.count(func.distinct(AuditLog.department)).label("dept_count"),
    ).filter(
        AuditLog.timestamp >= cutoff,
        AuditLog.confidence == 0,  # Access denied
    ).group_by(
        AuditLog.user_id,
    ).having(
        func.count(func.distinct(AuditLog.department)) >= 3
    ).subquery()
    
    results = db.query(subquery).all()
    
    suspicious = []
    for row in results:
        suspicious.append({
            "user_id": row.user_id,
            "department_count": row.dept_count,
            "alert_type": "cross_dept_probing",
        })
    
    return suspicious


# ═══════════════════════════════════════════════════════════════════════════════
# ALERT CREATION
# ═══════════════════════════════════════════════════════════════════════════════


def create_security_alert(
    db: Session,
    user_id: str,
    alert_type: str,
    detail: dict,
) -> SecurityAlert:
    """
    Create a security alert record.
    
    Alerts are stored in security_alerts table for admin review.
    """
    import json
    
    alert = SecurityAlert(
        user_id=user_id,
        alert_type=alert_type,
        detail=json.dumps(detail),
        resolved=False,
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)
    
    logger.warning(
        "security_alert_created",
        alert_id=alert.id,
        user_id=user_id,
        alert_type=alert_type,
        detail=detail,
    )
    
    return alert


def check_duplicate_alert(
    db: Session,
    user_id: str,
    alert_type: str,
    hours_back: int = 24,
) -> bool:
    """
    Check if a similar alert already exists within timeframe.
    
    Prevents alert spam for ongoing issues.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours_back)
    
    existing = db.query(SecurityAlert).filter(
        SecurityAlert.user_id == user_id,
        SecurityAlert.alert_type == alert_type,
        SecurityAlert.timestamp >= cutoff,
    ).first()
    
    return existing is not None


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN MONITORING FUNCTION
# ═══════════════════════════════════════════════════════════════════════════════


def run_security_monitor() -> dict:
    """
    Run all security detection checks.
    
    Called hourly by Celery Beat.
    
    Returns summary of alerts created.
    """
    log = logger.bind(task="security_monitor")
    log.info("security_monitor_started")
    
    alerts_created = {
        "brute_force": 0,
        "unusual_hours": 0,
        "cross_dept_probing": 0,
    }
    
    with get_db_session() as db:
        # Check for brute force attempts
        brute_force = detect_brute_force_attempts(db)
        for item in brute_force:
            if not check_duplicate_alert(db, item["user_id"], "brute_force"):
                create_security_alert(
                    db,
                    item["user_id"],
                    "brute_force",
                    {
                        "denied_count": item["denied_count"],
                        "department": item["department"],
                        "window_minutes": ACCESS_DENIED_WINDOW_MINUTES,
                    },
                )
                alerts_created["brute_force"] += 1
        
        # Check for unusual hours activity
        unusual_hours = detect_unusual_hours_activity(db)
        for item in unusual_hours:
            if not check_duplicate_alert(db, item["user_id"], "unusual_hours"):
                create_security_alert(
                    db,
                    item["user_id"],
                    "unusual_hours",
                    {
                        "query_count": item["query_count"],
                        "hour": item["hour"],
                        "department": item["department"],
                    },
                )
                alerts_created["unusual_hours"] += 1
        
        # Check for cross-department probing
        cross_dept = detect_cross_department_probing(db)
        for item in cross_dept:
            if not check_duplicate_alert(db, item["user_id"], "cross_dept_probing"):
                create_security_alert(
                    db,
                    item["user_id"],
                    "cross_dept_probing",
                    {
                        "department_count": item["department_count"],
                    },
                )
                alerts_created["cross_dept_probing"] += 1
    
    total = sum(alerts_created.values())
    log.info(
        "security_monitor_complete",
        total_alerts=total,
        breakdown=alerts_created,
    )
    
    return {
        "status": "complete",
        "alerts_created": alerts_created,
        "total": total,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ALERT MANAGEMENT
# ═══════════════════════════════════════════════════════════════════════════════


def get_unresolved_alerts(
    db: Session,
    limit: int = 50,
) -> list[SecurityAlert]:
    """Get all unresolved security alerts."""
    return db.query(SecurityAlert).filter(
        SecurityAlert.resolved == False,
    ).order_by(
        SecurityAlert.timestamp.desc()
    ).limit(limit).all()


def resolve_alert(
    db: Session,
    alert_id: str,
    resolved_by: str,
) -> Optional[SecurityAlert]:
    """Mark a security alert as resolved."""
    alert = db.query(SecurityAlert).filter(
        SecurityAlert.id == alert_id,
    ).first()
    
    if alert:
        alert.resolved = True
        db.commit()
        
        logger.info(
            "security_alert_resolved",
            alert_id=alert_id,
            resolved_by=resolved_by,
        )
    
    return alert


def get_alert_summary(
    db: Session,
    days_back: int = 7,
) -> dict:
    """Get summary of security alerts for dashboard."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days_back)
    
    alerts = db.query(SecurityAlert).filter(
        SecurityAlert.timestamp >= cutoff,
    ).all()
    
    by_type = {}
    for alert in alerts:
        alert_type = alert.alert_type
        if alert_type not in by_type:
            by_type[alert_type] = {"total": 0, "unresolved": 0}
        by_type[alert_type]["total"] += 1
        if not alert.resolved:
            by_type[alert_type]["unresolved"] += 1
    
    return {
        "period_days": days_back,
        "total_alerts": len(alerts),
        "unresolved": sum(1 for a in alerts if not a.resolved),
        "by_type": by_type,
    }

