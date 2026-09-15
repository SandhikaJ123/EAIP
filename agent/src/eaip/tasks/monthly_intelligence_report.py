"""
Monthly Intelligence Report (FLAGSHIP)

From AGENT.md §16 feature 12:
- Runs 1st of every month at 07:00
- Multi-engine data pull
- Claude Sonnet narrative generation
- reportlab PDF with charts
- Auto-delivered to MGMT department

The flagship automated report showcasing EAIP's full capabilities.
"""

import io
from datetime import datetime, timedelta, timezone
from typing import Optional
from uuid import uuid4

import structlog
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import settings
from ..db.models import (
    AuditLog,
    Conversation,
    ConversationTurn,
    Document,
    Expense,
    Income,
    Invoice,
    MonthlySummary,
)
from tasks.celery_app import app

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class FinancialMetrics(BaseModel):
    """Financial metrics for the month."""
    
    period: str  # YYYY-MM
    total_revenue: float
    total_expenses: float
    net_profit: float
    revenue_change_pct: Optional[float]
    expense_change_pct: Optional[float]
    
    revenue_by_category: dict[str, float]
    expenses_by_category: dict[str, float]
    
    invoice_count: int
    paid_invoices: int
    pending_invoices: int
    overdue_invoices: int
    collection_rate: float


class OperationalMetrics(BaseModel):
    """Operational metrics for EAIP usage."""
    
    total_queries: int
    unique_users: int
    queries_by_department: dict[str, int]
    
    top_intents: list[dict]
    avg_confidence: float
    cache_hit_rate: float
    
    total_cost_usd: float
    avg_latency_ms: float
    
    documents_added: int
    documents_queried: int


class IntelligenceInsight(BaseModel):
    """AI-generated insight."""
    
    category: str  # financial, operational, risk, opportunity
    title: str
    description: str
    metrics: list[str]
    recommended_actions: list[str]


class MonthlyIntelligenceReport(BaseModel):
    """Complete monthly intelligence report."""
    
    report_id: str
    generated_at: datetime
    period: str  # YYYY-MM
    
    executive_summary: str
    financial: FinancialMetrics
    operational: OperationalMetrics
    insights: list[IntelligenceInsight]
    
    pdf_path: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════════
# DATA COLLECTION
# ═══════════════════════════════════════════════════════════════════════════════


def get_previous_period(period: str) -> str:
    """Get the previous month's period string."""
    year, month = map(int, period.split("-"))
    if month == 1:
        return f"{year-1}-12"
    return f"{year}-{month-1:02d}"


def collect_financial_metrics(
    db: Session,
    period: str,
) -> FinancialMetrics:
    """Collect financial metrics for the period."""
    prev_period = get_previous_period(period)
    
    # Get current period totals
    income_total = db.query(func.sum(Income.amount)).filter(
        Income.period == period
    ).scalar() or 0
    
    expense_total = db.query(func.sum(Expense.amount)).filter(
        Expense.period == period
    ).scalar() or 0
    
    # Get previous period for comparison
    prev_income = db.query(func.sum(Income.amount)).filter(
        Income.period == prev_period
    ).scalar() or 0
    
    prev_expense = db.query(func.sum(Expense.amount)).filter(
        Expense.period == prev_period
    ).scalar() or 0
    
    # Calculate changes
    revenue_change = ((income_total - prev_income) / prev_income * 100) if prev_income else None
    expense_change = ((expense_total - prev_expense) / prev_expense * 100) if prev_expense else None
    
    # Revenue by category
    revenue_by_cat = {}
    cat_query = db.query(
        Income.category,
        func.sum(Income.amount).label("total"),
    ).filter(
        Income.period == period
    ).group_by(Income.category).all()
    
    for cat, total in cat_query:
        revenue_by_cat[cat] = float(total)
    
    # Expenses by category
    expense_by_cat = {}
    exp_query = db.query(
        Expense.category,
        func.sum(Expense.amount).label("total"),
    ).filter(
        Expense.period == period
    ).group_by(Expense.category).all()
    
    for cat, total in exp_query:
        expense_by_cat[cat] = float(total)
    
    # Invoice metrics
    invoice_count = db.query(Invoice).filter(
        Invoice.period == period
    ).count()
    
    paid_count = db.query(Invoice).filter(
        Invoice.period == period,
        Invoice.status == "paid",
    ).count()
    
    pending_count = db.query(Invoice).filter(
        Invoice.period == period,
        Invoice.status == "pending",
    ).count()
    
    overdue_count = db.query(Invoice).filter(
        Invoice.period == period,
        Invoice.status == "overdue",
    ).count()
    
    collection_rate = (paid_count / invoice_count * 100) if invoice_count else 0
    
    return FinancialMetrics(
        period=period,
        total_revenue=float(income_total),
        total_expenses=float(expense_total),
        net_profit=float(income_total - expense_total),
        revenue_change_pct=revenue_change,
        expense_change_pct=expense_change,
        revenue_by_category=revenue_by_cat,
        expenses_by_category=expense_by_cat,
        invoice_count=invoice_count,
        paid_invoices=paid_count,
        pending_invoices=pending_count,
        overdue_invoices=overdue_count,
        collection_rate=collection_rate,
    )


def collect_operational_metrics(
    db: Session,
    period: str,
) -> OperationalMetrics:
    """Collect EAIP operational metrics for the period."""
    year, month = map(int, period.split("-"))
    start_date = datetime(year, month, 1, tzinfo=timezone.utc)
    
    if month == 12:
        end_date = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end_date = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    
    # Query metrics
    total_queries = db.query(AuditLog).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).count()
    
    unique_users = db.query(
        func.count(func.distinct(AuditLog.user_id))
    ).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 0
    
    # Queries by department
    dept_counts = {}
    dept_query = db.query(
        AuditLog.department,
        func.count(AuditLog.audit_id).label("count"),
    ).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).group_by(AuditLog.department).all()
    
    for dept, count in dept_query:
        dept_counts[dept] = count
    
    # Top intents
    intent_query = db.query(
        AuditLog.intent_detected,
        func.count(AuditLog.audit_id).label("count"),
    ).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).group_by(
        AuditLog.intent_detected
    ).order_by(
        func.count(AuditLog.audit_id).desc()
    ).limit(5).all()
    
    top_intents = [{"intent": intent, "count": count} for intent, count in intent_query]
    
    # Average confidence
    avg_confidence = db.query(
        func.avg(AuditLog.confidence)
    ).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 0
    
    # Cache hit rate
    cache_hits = db.query(AuditLog).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
        AuditLog.cache_hit == True,
    ).count()
    
    cache_rate = (cache_hits / total_queries * 100) if total_queries else 0
    
    # Total cost
    total_cost = db.query(
        func.sum(AuditLog.response_cost)
    ).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 0
    
    # Average latency
    avg_latency = db.query(
        func.avg(AuditLog.latency_ms)
    ).filter(
        AuditLog.timestamp >= start_date,
        AuditLog.timestamp < end_date,
    ).scalar() or 0
    
    # Documents
    docs_added = db.query(Document).filter(
        Document.created_at >= start_date,
        Document.created_at < end_date,
    ).count()
    
    # Documents queried (distinct doc_ids in sources)
    docs_queried = db.query(
        func.count(func.distinct(ConversationTurn.sources))
    ).filter(
        ConversationTurn.created_at >= start_date,
        ConversationTurn.created_at < end_date,
        ConversationTurn.sources.isnot(None),
    ).scalar() or 0
    
    return OperationalMetrics(
        total_queries=total_queries,
        unique_users=unique_users,
        queries_by_department=dept_counts,
        top_intents=top_intents,
        avg_confidence=round(float(avg_confidence), 3),
        cache_hit_rate=round(cache_rate, 1),
        total_cost_usd=round(float(total_cost), 2),
        avg_latency_ms=round(float(avg_latency), 0),
        documents_added=docs_added,
        documents_queried=docs_queried,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# AI NARRATIVE GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_executive_summary(
    financial: FinancialMetrics,
    operational: OperationalMetrics,
) -> str:
    """
    Generate executive summary using Claude Sonnet.
    
    Produces a concise 3-paragraph summary of key findings.
    """
    from ..core.llm_client import call_llm
    
    prompt = f"""You are writing the executive summary for a monthly business intelligence report.
    
Financial Highlights for {financial.period}:
- Total Revenue: ${financial.total_revenue:,.2f} ({financial.revenue_change_pct:+.1f}% vs prior month)
- Total Expenses: ${financial.total_expenses:,.2f} ({financial.expense_change_pct:+.1f}% vs prior month)
- Net Profit: ${financial.net_profit:,.2f}
- Invoice Collection Rate: {financial.collection_rate:.1f}%
- Overdue Invoices: {financial.overdue_invoices}

Platform Usage:
- Total Queries: {operational.total_queries:,}
- Unique Users: {operational.unique_users}
- Average Confidence: {operational.avg_confidence:.1%}
- Cache Hit Rate: {operational.cache_hit_rate:.1f}%
- Platform Cost: ${operational.total_cost_usd:.2f}

Write a 3-paragraph executive summary (150-200 words total):
1. Financial performance highlights and trends
2. Platform adoption and efficiency metrics
3. Key recommendations for next month

Use professional business language. Be specific with numbers. Focus on actionable insights."""

    messages = [
        {"role": "system", "content": "You are a business analyst writing executive summaries for C-level leadership."},
        {"role": "user", "content": prompt},
    ]
    
    response, _ = await call_llm(messages, intent="generate_draft")
    return response


async def generate_insights(
    financial: FinancialMetrics,
    operational: OperationalMetrics,
) -> list[IntelligenceInsight]:
    """
    Generate AI-driven insights using Claude Sonnet.
    """
    from ..core.llm_client import call_llm
    import json
    
    prompt = f"""Analyze this business data and generate 3-5 actionable insights.

Financial Data:
- Revenue: ${financial.total_revenue:,.2f} (change: {financial.revenue_change_pct:+.1f}%)
- Expenses: ${financial.total_expenses:,.2f} (change: {financial.expense_change_pct:+.1f}%)
- Revenue breakdown: {json.dumps(financial.revenue_by_category)}
- Expense breakdown: {json.dumps(financial.expenses_by_category)}
- Collection rate: {financial.collection_rate:.1f}%
- Overdue invoices: {financial.overdue_invoices}

Operational Data:
- Total queries: {operational.total_queries}
- Top intents: {json.dumps(operational.top_intents)}
- Average confidence: {operational.avg_confidence:.1%}
- Cache hit rate: {operational.cache_hit_rate:.1f}%
- Platform cost: ${operational.total_cost_usd:.2f}

Return JSON array of insights with this structure:
[
  {{
    "category": "financial|operational|risk|opportunity",
    "title": "Short insight title",
    "description": "2-3 sentence explanation",
    "metrics": ["key metric 1", "key metric 2"],
    "recommended_actions": ["action 1", "action 2"]
  }}
]

Focus on: anomalies, trends, risks, and opportunities. Be specific and actionable."""

    messages = [
        {"role": "system", "content": "You are a business analyst. Return only valid JSON."},
        {"role": "user", "content": prompt},
    ]
    
    response, _ = await call_llm(messages, intent="generate_draft")
    
    # Parse JSON response
    try:
        # Extract JSON from response (may be wrapped in markdown)
        json_match = response
        if "```json" in response:
            json_match = response.split("```json")[1].split("```")[0]
        elif "```" in response:
            json_match = response.split("```")[1].split("```")[0]
        
        insights_data = json.loads(json_match)
        
        return [
            IntelligenceInsight(
                category=i.get("category", "operational"),
                title=i.get("title", ""),
                description=i.get("description", ""),
                metrics=i.get("metrics", []),
                recommended_actions=i.get("recommended_actions", []),
            )
            for i in insights_data
        ]
    except (json.JSONDecodeError, KeyError) as e:
        logger.warning("insight_generation_failed", error=str(e))
        return []


# ═══════════════════════════════════════════════════════════════════════════════
# PDF GENERATION
# ═══════════════════════════════════════════════════════════════════════════════


def generate_pdf_report(report: MonthlyIntelligenceReport) -> bytes:
    """
    Generate PDF report using reportlab.
    
    Returns PDF as bytes.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch, cm
    from reportlab.platypus import (
        SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
        PageBreak, Image
    )
    
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=inch,
        leftMargin=inch,
        topMargin=inch,
        bottomMargin=inch,
    )
    
    styles = getSampleStyleSheet()
    
    # Custom styles
    title_style = ParagraphStyle(
        'CustomTitle',
        parent=styles['Heading1'],
        fontSize=24,
        spaceAfter=30,
        textColor=colors.HexColor('#1a1a2e'),
    )
    
    heading_style = ParagraphStyle(
        'CustomHeading',
        parent=styles['Heading2'],
        fontSize=14,
        spaceBefore=20,
        spaceAfter=10,
        textColor=colors.HexColor('#16213e'),
    )
    
    body_style = ParagraphStyle(
        'CustomBody',
        parent=styles['Normal'],
        fontSize=10,
        spaceAfter=12,
        leading=14,
    )
    
    # Build document
    elements = []
    
    # Title
    elements.append(Paragraph(
        f"Monthly Intelligence Report",
        title_style,
    ))
    elements.append(Paragraph(
        f"Period: {report.period} | Generated: {report.generated_at.strftime('%Y-%m-%d %H:%M')}",
        body_style,
    ))
    elements.append(Spacer(1, 20))
    
    # Executive Summary
    elements.append(Paragraph("Executive Summary", heading_style))
    elements.append(Paragraph(report.executive_summary, body_style))
    elements.append(Spacer(1, 20))
    
    # Financial Highlights
    elements.append(Paragraph("Financial Highlights", heading_style))
    
    fin = report.financial
    fin_data = [
        ["Metric", "Value", "Change"],
        ["Total Revenue", f"${fin.total_revenue:,.2f}", f"{fin.revenue_change_pct:+.1f}%" if fin.revenue_change_pct else "N/A"],
        ["Total Expenses", f"${fin.total_expenses:,.2f}", f"{fin.expense_change_pct:+.1f}%" if fin.expense_change_pct else "N/A"],
        ["Net Profit", f"${fin.net_profit:,.2f}", ""],
        ["Invoice Count", str(fin.invoice_count), ""],
        ["Collection Rate", f"{fin.collection_rate:.1f}%", ""],
        ["Overdue Invoices", str(fin.overdue_invoices), ""],
    ]
    
    fin_table = Table(fin_data, colWidths=[2*inch, 1.5*inch, 1*inch])
    fin_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1a1a2e')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#f5f5f5')),
        ('GRID', (0, 0), (-1, -1), 1, colors.white),
        ('FONTSIZE', (0, 1), (-1, -1), 9),
        ('TOPPADDING', (0, 1), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 8),
    ]))
    elements.append(fin_table)
    elements.append(Spacer(1, 20))
    
    # Platform Usage
    elements.append(Paragraph("Platform Usage", heading_style))
    
    ops = report.operational
    ops_data = [
        ["Metric", "Value"],
        ["Total Queries", f"{ops.total_queries:,}"],
        ["Unique Users", str(ops.unique_users)],
        ["Average Confidence", f"{ops.avg_confidence:.1%}"],
        ["Cache Hit Rate", f"{ops.cache_hit_rate:.1f}%"],
        ["Platform Cost", f"${ops.total_cost_usd:.2f}"],
        ["Avg Response Time", f"{ops.avg_latency_ms:.0f}ms"],
        ["Documents Added", str(ops.documents_added)],
    ]
    
    ops_table = Table(ops_data, colWidths=[2*inch, 1.5*inch])
    ops_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#16213e')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, 0), 10),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('BACKGROUND', (0, 1), (-1, -1), colors.HexColor('#e8e8e8')),
        ('GRID', (0, 0), (-1, -1), 1, colors.white),
        ('FONTSIZE', (0, 1), (-1, -1), 9),
        ('TOPPADDING', (0, 1), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 8),
    ]))
    elements.append(ops_table)
    elements.append(Spacer(1, 20))
    
    # AI Insights
    if report.insights:
        elements.append(Paragraph("AI-Generated Insights", heading_style))
        
        for i, insight in enumerate(report.insights, 1):
            elements.append(Paragraph(
                f"<b>{i}. {insight.title}</b> ({insight.category.upper()})",
                body_style,
            ))
            elements.append(Paragraph(insight.description, body_style))
            
            if insight.recommended_actions:
                actions = "<br/>".join(f"• {a}" for a in insight.recommended_actions)
                elements.append(Paragraph(
                    f"<i>Recommended Actions:</i><br/>{actions}",
                    body_style,
                ))
            elements.append(Spacer(1, 10))
    
    # Build PDF
    doc.build(elements)
    
    return buffer.getvalue()


# ═══════════════════════════════════════════════════════════════════════════════
# CELERY TASK
# ═══════════════════════════════════════════════════════════════════════════════


@app.task(
    name="tasks.monthly_intelligence_report.generate",
    bind=True,
    max_retries=3,
    default_retry_delay=300,
)
def generate_monthly_report(self, period: Optional[str] = None) -> dict:
    """
    Generate monthly intelligence report.
    
    Scheduled for 1st of every month at 07:00.
    
    Args:
        period: Optional period override (default: previous month)
    """
    import asyncio
    from ..db.database import get_db_session
    
    log = logger.bind(task_id=self.request.id)
    log.info("monthly_report_generation_started")
    
    # Determine period (default: previous month)
    if not period:
        today = datetime.now(timezone.utc)
        if today.month == 1:
            period = f"{today.year - 1}-12"
        else:
            period = f"{today.year}-{today.month - 1:02d}"
    
    try:
        with get_db_session() as db:
            # Collect metrics
            financial = collect_financial_metrics(db, period)
            operational = collect_operational_metrics(db, period)
        
        # Generate AI content (run async)
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        
        try:
            executive_summary = loop.run_until_complete(
                generate_executive_summary(financial, operational)
            )
            insights = loop.run_until_complete(
                generate_insights(financial, operational)
            )
        finally:
            loop.close()
        
        # Build report
        report = MonthlyIntelligenceReport(
            report_id=str(uuid4()),
            generated_at=datetime.now(timezone.utc),
            period=period,
            executive_summary=executive_summary,
            financial=financial,
            operational=operational,
            insights=insights,
        )
        
        # Generate PDF
        pdf_bytes = generate_pdf_report(report)
        
        # Save PDF
        pdf_path = f"{settings.generated_dir}/monthly_reports/{report.report_id}.pdf"
        
        import os
        os.makedirs(os.path.dirname(pdf_path), exist_ok=True)
        
        with open(pdf_path, "wb") as f:
            f.write(pdf_bytes)
        
        report.pdf_path = pdf_path
        
        log.info(
            "monthly_report_generated",
            report_id=report.report_id,
            period=period,
            pdf_path=pdf_path,
        )
        
        # TODO: Deliver to MGMT users via webhook or email
        
        return {
            "status": "success",
            "report_id": report.report_id,
            "period": period,
            "pdf_path": pdf_path,
        }
    
    except Exception as exc:
        log.error("monthly_report_failed", error=str(exc))
        raise self.retry(exc=exc)

