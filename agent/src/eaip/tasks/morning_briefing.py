"""
EAIP Morning Briefing Task

Generates personalized AI briefings for each user at 09:00 daily.

Briefing includes:
- Recent document updates relevant to user's department
- Key financial metrics (if user has access)
- Pending action items
- Trending queries in their department

Run manually:
    celery -A tasks.celery_app call tasks.morning_briefing.generate_briefings

Feature flag: ENABLE_MORNING_BRIEFING must be True
"""

from datetime import datetime, timedelta
from typing import Any

import structlog
from celery import shared_task
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..core.llm_client import call_llm
from ..db.database import SessionLocal
from ..db.models import (
    AuditLog,
    Conversation,
    ConversationTurn,
    Document,
    Invoice,
    MonthlySummary,
    User,
)

logger = structlog.get_logger()


@shared_task(
    name="tasks.morning_briefing.generate_briefings",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
    acks_late=True,
)
def generate_briefings(self) -> dict:
    """
    Generate morning briefings for all active users.
    
    Returns:
        dict with keys: generated, skipped, errors
    """
    log = logger.bind(task_id=self.request.id)
    
    # Check feature flag
    if not settings.ENABLE_MORNING_BRIEFING:
        log.info("morning_briefing_disabled")
        return {"status": "disabled", "generated": 0, "skipped": 0, "errors": 0}
    
    log.info("morning_briefing_started")
    
    db = SessionLocal()
    generated = 0
    skipped = 0
    errors = 0
    
    try:
        # Get all active users
        users = db.query(User).filter(User.is_active == True).all()
        log.info("found_users", count=len(users))
        
        for user in users:
            try:
                briefing = _generate_user_briefing(db, user)
                if briefing:
                    _store_briefing(db, user, briefing)
                    generated += 1
                else:
                    skipped += 1
            except Exception as e:
                log.error("user_briefing_failed", user_id=user.id, error=str(e))
                errors += 1
        
        db.commit()
        log.info(
            "morning_briefing_completed",
            generated=generated,
            skipped=skipped,
            errors=errors,
        )
        
    except Exception as e:
        db.rollback()
        log.error("morning_briefing_failed", error=str(e))
        raise self.retry(exc=e)
    finally:
        db.close()
    
    return {"status": "completed", "generated": generated, "skipped": skipped, "errors": errors}


def _generate_user_briefing(db: Session, user: User) -> dict | None:
    """
    Generate briefing content for a single user.
    
    Args:
        db: Database session
        user: User to generate briefing for
    
    Returns:
        Briefing dict or None if nothing to report
    """
    log = logger.bind(user_id=user.id, department=user.department)
    
    yesterday = datetime.now() - timedelta(days=1)
    current_period = datetime.now().strftime("%Y-%m")
    
    briefing_data = {
        "user_name": user.name,
        "department": user.department,
        "date": datetime.now().strftime("%A, %B %d, %Y"),
        "sections": [],
    }
    
    # 1. Recent document updates
    recent_docs = _get_recent_documents(db, user, yesterday)
    if recent_docs:
        briefing_data["sections"].append({
            "title": "📄 New Documents",
            "items": recent_docs,
        })
    
    # 2. Financial metrics (for users with access)
    if user.role_level >= 3 and user.department in ("FIN", "MGMT"):
        metrics = _get_financial_metrics(db, user, current_period)
        if metrics:
            briefing_data["sections"].append({
                "title": "📊 Financial Snapshot",
                "items": metrics,
            })
    
    # 3. Recent activity in user's department
    activity = _get_department_activity(db, user, yesterday)
    if activity:
        briefing_data["sections"].append({
            "title": "🔍 Department Activity",
            "items": activity,
        })
    
    # 4. Pending invoices (for FIN department)
    if user.department == "FIN" and user.role_level >= 3:
        pending = _get_pending_invoices(db)
        if pending:
            briefing_data["sections"].append({
                "title": "⏰ Pending Invoices",
                "items": pending,
            })
    
    # Skip if no sections to report
    if not briefing_data["sections"]:
        log.info("no_briefing_content")
        return None
    
    # Generate summary using Haiku (cheap and fast)
    summary = _generate_summary(briefing_data)
    briefing_data["summary"] = summary
    
    return briefing_data


def _get_recent_documents(db: Session, user: User, since: datetime) -> list[str]:
    """Get documents updated since yesterday that user can access."""
    docs = (
        db.query(Document)
        .filter(
            Document.updated_at >= since,
            Document.status == "active",
            Document.access_level <= _get_max_level(user),
        )
        .order_by(Document.updated_at.desc())
        .limit(5)
        .all()
    )
    
    return [f"**{doc.title}** - {doc.description or 'No description'}" for doc in docs]


def _get_financial_metrics(db: Session, user: User, period: str) -> list[str]:
    """Get financial metrics for current period."""
    summary = (
        db.query(MonthlySummary)
        .filter(
            MonthlySummary.period == period,
            MonthlySummary.department.in_(_get_permitted_depts(user)),
        )
        .first()
    )
    
    if not summary:
        return []
    
    metrics = []
    if summary.total_income:
        metrics.append(f"Revenue: AED {summary.total_income:,.0f}")
    if summary.total_expense:
        metrics.append(f"Expenses: AED {summary.total_expense:,.0f}")
    if summary.net_profit:
        sign = "+" if summary.net_profit > 0 else ""
        metrics.append(f"Net: {sign}AED {summary.net_profit:,.0f}")
    if summary.pending_count:
        metrics.append(f"Pending invoices: {summary.pending_count}")
    
    return metrics


def _get_department_activity(db: Session, user: User, since: datetime) -> list[str]:
    """Get recent query activity in user's department."""
    # Count queries by intent
    activity = (
        db.query(
            AuditLog.intent_detected,
            func.count(AuditLog.audit_id).label("count"),
        )
        .filter(
            AuditLog.timestamp >= since,
            AuditLog.department == user.department,
        )
        .group_by(AuditLog.intent_detected)
        .order_by(func.count(AuditLog.audit_id).desc())
        .limit(3)
        .all()
    )
    
    if not activity:
        return []
    
    items = []
    for intent, count in activity:
        intent_label = intent.replace("_", " ").title() if intent else "General"
        items.append(f"{count} {intent_label} queries")
    
    return items


def _get_pending_invoices(db: Session) -> list[str]:
    """Get pending and overdue invoice summary."""
    pending = db.query(Invoice).filter(Invoice.status == "pending").count()
    overdue = db.query(Invoice).filter(Invoice.status == "overdue").count()
    
    if pending == 0 and overdue == 0:
        return []
    
    items = []
    if overdue > 0:
        items.append(f"⚠️ {overdue} overdue invoice(s) require attention")
    if pending > 0:
        items.append(f"{pending} invoice(s) pending payment")
    
    return items


def _generate_summary(briefing_data: dict) -> str:
    """Generate a brief AI summary of the briefing."""
    import asyncio
    
    # Build context
    context_parts = []
    for section in briefing_data["sections"]:
        context_parts.append(f"{section['title']}:")
        for item in section["items"][:3]:  # Limit items
            context_parts.append(f"  - {item}")
    
    context = "\n".join(context_parts)
    
    prompt = f"""Generate a 2-3 sentence morning briefing summary for {briefing_data['user_name']} 
in the {briefing_data['department']} department.

Today's highlights:
{context}

Write a concise, professional summary. Focus on actionable items."""

    try:
        # Run async LLM call in sync context
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            summary, _ = loop.run_until_complete(call_llm(
                messages=[{"role": "user", "content": prompt}],
                intent="doc_summarise",  # Uses Haiku
            ))
        finally:
            loop.close()
        return summary.strip()
    except Exception as e:
        logger.error("summary_generation_failed", error=str(e))
        return "Good morning! Check the sections below for today's highlights."


def _store_briefing(db: Session, user: User, briefing: dict) -> None:
    """Store briefing as a system conversation."""
    # Create a system conversation for the briefing
    conv = Conversation(
        user_id=user.id,
        title=f"Morning Briefing - {briefing['date']}",
        department=user.department,
        state="completed",
        source_channel="system",
    )
    db.add(conv)
    db.flush()
    
    # Format briefing as message
    content_parts = [f"# 🌅 Good morning, {briefing['user_name']}!"]
    content_parts.append(f"\n*{briefing['date']}*\n")
    
    if briefing.get("summary"):
        content_parts.append(f"**Summary:** {briefing['summary']}\n")
    
    for section in briefing["sections"]:
        content_parts.append(f"\n## {section['title']}")
        for item in section["items"]:
            content_parts.append(f"- {item}")
    
    turn = ConversationTurn(
        conversation_id=conv.id,
        role="assistant",
        content="\n".join(content_parts),
        intent="morning_briefing",
        engine_used="briefing",
        output_format="chat",
    )
    db.add(turn)


def _get_max_level(user: User) -> str:
    """Get max access level for user."""
    level_map = {5: "L4", 4: "L3", 3: "L3", 2: "L2", 1: "L1"}
    return level_map.get(user.role_level, "L1")


def _get_permitted_depts(user: User) -> list[str]:
    """Get departments user can access."""
    # From AGENT.md §10 cross-department permissions
    cross_dept = {
        "MGMT": ["MGMT", "HR", "FIN", "BA", "DEV", "SUP"],
        "HR": ["HR", "MGMT", "FIN"],
        "FIN": ["FIN", "HR", "MGMT"],
        "BA": ["BA", "DEV", "SUP"],
        "DEV": ["DEV", "BA", "SUP"],
        "SUP": ["SUP", "DEV", "BA"],
    }
    return cross_dept.get(user.department, [user.department])

