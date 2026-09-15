"""
EAIP Scheduled Reports Task

Celery Beat task that runs every minute to check for scheduled reports.

From AGENT.md §18 Tier 2 task 15:
- Check scheduled_reports table for next_run <= now
- Run report pipeline for each due report
- Deliver as download notification
- Update next_run based on cron_expr

Run manually:
    celery -A tasks.celery_app call tasks.scheduled_reports.check_scheduled_reports
"""

from datetime import datetime

import structlog
from celery import shared_task
from croniter import croniter
from sqlalchemy.orm import Session

from ..db.database import SessionLocal
from ..db.models import ScheduledReport, User

logger = structlog.get_logger()


@shared_task(
    name="tasks.scheduled_reports.check_scheduled_reports",
    bind=True,
    max_retries=3,
    default_retry_delay=60,
    acks_late=True,
)
def check_scheduled_reports(self) -> dict:
    """
    Check for and execute due scheduled reports.
    
    Returns:
        dict with keys: checked, executed, errors
    """
    log = logger.bind(task_id=self.request.id)
    log.debug("scheduled_reports_check_started")
    
    db = SessionLocal()
    stats = {
        "checked": 0,
        "executed": 0,
        "errors": 0,
    }
    
    try:
        now = datetime.utcnow()
        
        # Find all active reports due for execution
        due_reports = (
            db.query(ScheduledReport)
            .filter(
                ScheduledReport.active == True,
                ScheduledReport.next_run <= now,
            )
            .all()
        )
        
        stats["checked"] = len(due_reports)
        
        for report in due_reports:
            try:
                _execute_scheduled_report(db, report)
                
                # Update next_run based on cron expression
                cron = croniter(report.cron_expr, now)
                report.next_run = cron.get_next(datetime)
                report.last_run = now
                
                stats["executed"] += 1
                log.info(
                    "scheduled_report_executed",
                    report_id=report.id,
                    user_id=report.user_id,
                    next_run=report.next_run.isoformat(),
                )
                
            except Exception as e:
                stats["errors"] += 1
                log.error(
                    "scheduled_report_failed",
                    report_id=report.id,
                    error=str(e),
                )
        
        db.commit()
        
        if stats["executed"] > 0:
            log.info("scheduled_reports_complete", **stats)
        
    except Exception as e:
        db.rollback()
        log.error("scheduled_reports_check_failed", error=str(e))
        raise self.retry(exc=e)
    finally:
        db.close()
    
    return stats


def _execute_scheduled_report(db: Session, report: ScheduledReport) -> None:
    """
    Execute a single scheduled report.
    
    This runs the report pipeline and stores the result.
    """
    log = logger.bind(report_id=report.id, template_id=report.template_id)
    
    # Get user for permissions
    user = db.query(User).filter(User.id == report.user_id).first()
    if not user:
        raise ValueError(f"User {report.user_id} not found for report {report.id}")
    
    # Map template IDs to report generators
    template_handlers = {
        "monthly_summary": _generate_monthly_summary,
        "department_metrics": _generate_department_metrics,
        "invoice_ageing": _generate_invoice_ageing,
        "income_expense": _generate_income_expense,
    }
    
    handler = template_handlers.get(report.template_id)
    if not handler:
        raise ValueError(f"Unknown template: {report.template_id}")
    
    # Generate report
    result = handler(db, user, report.parameters or {}, report.output_format)
    
    # Store notification for user
    _notify_user(db, user, report, result)
    
    log.info("report_generated", template=report.template_id, format=report.output_format)


def _generate_monthly_summary(
    db: Session,
    user,
    parameters: dict,
    output_format: str,
) -> dict:
    """Generate monthly financial summary report."""
    from ..db.models import MonthlySummary
    from datetime import datetime
    
    period = parameters.get("period", datetime.now().strftime("%Y-%m"))
    
    summary = (
        db.query(MonthlySummary)
        .filter(MonthlySummary.period == period)
        .first()
    )
    
    if not summary:
        return {"status": "no_data", "period": period}
    
    return {
        "status": "success",
        "period": period,
        "data": {
            "total_income": summary.total_income,
            "total_expense": summary.total_expense,
            "net_profit": summary.net_profit,
            "invoice_count": summary.invoice_count,
            "paid_count": summary.paid_count,
            "pending_count": summary.pending_count,
        },
        "format": output_format,
    }


def _generate_department_metrics(
    db: Session,
    user,
    parameters: dict,
    output_format: str,
) -> dict:
    """Generate department metrics report."""
    department = parameters.get("department", user.department)
    
    # Placeholder - would query actual metrics
    return {
        "status": "success",
        "department": department,
        "data": {},
        "format": output_format,
    }


def _generate_invoice_ageing(
    db: Session,
    user,
    parameters: dict,
    output_format: str,
) -> dict:
    """Generate invoice ageing report."""
    from ..db.models import Invoice
    from sqlalchemy import func
    
    # Count by status
    status_counts = (
        db.query(Invoice.status, func.count(Invoice.id))
        .group_by(Invoice.status)
        .all()
    )
    
    return {
        "status": "success",
        "data": {status: count for status, count in status_counts},
        "format": output_format,
    }


def _generate_income_expense(
    db: Session,
    user,
    parameters: dict,
    output_format: str,
) -> dict:
    """Generate income vs expense report."""
    from ..db.models import Income, Expense
    from sqlalchemy import func
    
    period = parameters.get("period", datetime.now().strftime("%Y-%m"))
    
    total_income = (
        db.query(func.sum(Income.amount))
        .filter(Income.period == period)
        .scalar()
    ) or 0
    
    total_expense = (
        db.query(func.sum(Expense.amount))
        .filter(Expense.period == period)
        .scalar()
    ) or 0
    
    return {
        "status": "success",
        "period": period,
        "data": {
            "income": float(total_income),
            "expense": float(total_expense),
            "net": float(total_income - total_expense),
        },
        "format": output_format,
    }


def _notify_user(db: Session, user, report: ScheduledReport, result: dict) -> None:
    """
    Create notification for user about generated report.
    
    In production, this would create a notification record and potentially
    send an email or Teams message.
    """
    from ..db.models import Conversation, ConversationTurn
    
    # Create a system conversation with the report
    conv = Conversation(
        user_id=user.id,
        title=f"Scheduled Report: {report.template_id}",
        department=user.department,
        state="completed",
        source_channel="system",
    )
    db.add(conv)
    db.flush()
    
    # Add report content as message
    content = f"""📊 **Scheduled Report Generated**

**Template:** {report.template_id}
**Format:** {report.output_format}
**Generated:** {datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")}

Your scheduled report has been generated. {"View the data below:" if result.get("data") else "No data available for this period."}
"""
    
    if result.get("data"):
        import json
        content += f"\n```json\n{json.dumps(result['data'], indent=2)}\n```"
    
    turn = ConversationTurn(
        conversation_id=conv.id,
        role="assistant",
        content=content,
        intent="scheduled_report",
        engine_used="system",
        output_format=report.output_format,
    )
    db.add(turn)


def schedule_report(
    db: Session,
    user_id: str,
    template_id: str,
    cron_expr: str,
    output_format: str = "chat",
    parameters: dict = None,
) -> ScheduledReport:
    """
    Create a new scheduled report.
    
    Args:
        user_id: User to schedule for
        template_id: Report template ID
        cron_expr: Cron expression (e.g., "0 9 * * 1" for Monday 9am)
        output_format: Output format (chat, excel, pdf)
        parameters: Optional parameters for the report
    
    Returns:
        Created ScheduledReport
    """
    # Calculate first next_run
    now = datetime.utcnow()
    cron = croniter(cron_expr, now)
    next_run = cron.get_next(datetime)
    
    report = ScheduledReport(
        user_id=user_id,
        template_id=template_id,
        cron_expr=cron_expr,
        output_format=output_format,
        parameters=parameters,
        next_run=next_run,
        active=True,
    )
    
    db.add(report)
    db.commit()
    
    return report

