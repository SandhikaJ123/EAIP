"""
Data Analytics Engine - AI Enhanced

Handles data queries, metrics, charts, and forecasting with AI intelligence.
Features:
- Intelligent query understanding
- AI-powered insights generation  
- Smart forecasting
- Natural language SQL generation (NL2SQL)
- Anomaly detection
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional
import structlog
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db.models import Invoice, Income, Expense, Employee
from ..core.scope_resolver import UserContext
from ..core.llm_client import call_haiku, LLMMessage
from ..core.nl2sql import nl2sql_query, detect_anomalies

logger = structlog.get_logger()

# Configuration: Use NL2SQL for complex queries
USE_NL2SQL_FOR_COMPLEX = True


async def analytics_query(
    query: str,
    user: UserContext,
    db: Session,
    conversation_history: Optional[list] = None,
) -> dict:
    """
    AI-Enhanced Analytics Processing.
    
    Capabilities:
    - Intelligent query understanding
    - AI-powered financial insights
    - Smart metric analysis
    - Trend detection
    - Anomaly identification
    - Natural language forecasting
    
    Args:
        query: User's question
        user: User context for access control
        db: Database session
        conversation_history: Previous messages for context
    """
    result = {
        "answer": "",
        "chart_data": None,
        "cost_usd": 0.0,
        "insights": [],
    }

    query_lower = query.lower()

    try:
        # Fast-path: keyword dispatch for common query types
        # These run specific optimized queries without LLM SQL generation
        if any(w in query_lower for w in ["revenue", "income", "sales"]) and not _is_complex_query(query_lower):
            result.update(await _revenue_analysis(query, user, db))
        
        elif any(w in query_lower for w in ["expense", "cost", "spending"]) and not _is_complex_query(query_lower):
            result.update(await _expense_analysis(query, user, db))
        
        elif any(w in query_lower for w in ["profit", "margin", "p&l", "pnl"]):
            result.update(await _profit_analysis(query, user, db))
        
        elif any(w in query_lower for w in ["invoice", "billing", "payment"]) and not _is_complex_query(query_lower):
            result.update(await _invoice_analysis(query, user, db))
        
        elif any(w in query_lower for w in ["employee", "headcount", "staff", "team"]) and not _is_complex_query(query_lower):
            result.update(await _hr_analysis(query, user, db))
        
        elif any(w in query_lower for w in ["forecast", "predict", "next month"]):
            result.update(await _ai_forecast_analysis(query, user, db))
        
        elif USE_NL2SQL_FOR_COMPLEX:
            # Use NL2SQL for complex/custom queries
            nl2sql_result = await nl2sql_query(
                question=query,
                db=db,
                department=getattr(user, 'department', 'All'),
                access_level=getattr(user, 'access_level', 'L2'),
            )
            result.update(nl2sql_result)
            
            # Add SQL transparency note
            if nl2sql_result.get("sql"):
                result["answer"] += f"\n\n---\n*Query executed: `{nl2sql_result['sql'][:200]}...`*"
        
        else:
            # Fallback: Use AI to understand complex analytics queries
            result.update(await _ai_smart_analytics(query, user, db))
        
        # Generate AI insights if we have data
        if result.get("answer") and "No data" not in result["answer"] and "error" not in result["answer"].lower():
            insights = await _generate_ai_insights(result["answer"], query, user)
            if insights:
                result["insights"] = insights
                result["answer"] += f"\n\n### 🤖 AI Insights\n{chr(10).join(['- ' + i for i in insights])}"

    except Exception as e:
        logger.exception("analytics_error", error=str(e))
        result["answer"] = f"Error processing analytics query: {str(e)}"

    return result


def _is_complex_query(query_lower: str) -> bool:
    """
    Detect if a query is complex enough to warrant NL2SQL.
    
    Complex queries have specific filters, time ranges, or comparisons
    that simple keyword dispatch can't handle well.
    """
    complexity_indicators = [
        "compare", "versus", "vs", "between",
        "top", "bottom", "highest", "lowest", "best", "worst",
        "last 3", "last 6", "last 12", "year over year", "yoy",
        "by department", "by category", "by client", "breakdown",
        "where", "filter", "only", "exclude",
        "more than", "less than", "greater", "above", "below",
        "average", "median", "trend",
    ]
    return any(ind in query_lower for ind in complexity_indicators)


async def _generate_ai_insights(data_summary: str, query: str, user) -> list[str]:
    """Generate AI-powered insights from analytics data."""
    prompt = f"""Analyze this financial/analytics data and provide 2-3 brief, actionable insights.

Data:
{data_summary[:2000]}

User Query: {query}
User Department: {getattr(user, 'department', 'General')}

Focus on:
- Trends or patterns
- Anomalies or areas of concern  
- Actionable recommendations
- Comparisons to typical benchmarks

Return ONLY a JSON array of insight strings:
["insight 1", "insight 2", "insight 3"]"""

    try:
        response, cost = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=300,
            temperature=0.5,
        )
        
        import re, json
        match = re.search(r'\[[\s\S]*\]', response)
        if match:
            insights = json.loads(match.group())
            return insights[:3] if isinstance(insights, list) else []
    except Exception as e:
        logger.warning("insight_generation_failed", error=str(e))
    
    return []


async def _ai_smart_analytics(query: str, user, db: Session) -> dict:
    """Use AI to understand and answer complex analytics queries."""
    
    # Get available data summary
    now = datetime.utcnow()
    current_period = now.strftime("%Y-%m")
    
    # Gather available metrics
    metrics = {
        "income": db.query(func.sum(Income.amount)).filter(Income.period == current_period).scalar() or 0,
        "expenses": db.query(func.sum(Expense.amount)).filter(Expense.period == current_period).scalar() or 0,
        "invoices": db.query(func.count(Invoice.id)).filter(Invoice.period == current_period).scalar() or 0,
        "employees": db.query(func.count(Employee.id)).filter(Employee.status == "active").scalar() or 0,
    }
    metrics["profit"] = metrics["income"] - metrics["expenses"]
    
    prompt = f"""You are an AI analytics assistant. Answer the user's question using this data.

Current Period: {current_period}
Available Metrics:
- Total Income: ₹{metrics['income']:,.2f}
- Total Expenses: ₹{metrics['expenses']:,.2f}
- Net Profit: ₹{metrics['profit']:,.2f}
- Active Invoices: {metrics['invoices']}
- Active Employees: {metrics['employees']}

User Department: {getattr(user, 'department', 'General')}

Question: {query}

Provide a helpful, data-driven response. If the exact data isn't available, explain what data would be needed.
Use markdown formatting and include relevant numbers."""

    try:
        response, cost = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=500,
            temperature=0.3,
        )
        return {"answer": response, "cost_usd": cost}
    except Exception:
        return {"answer": _general_analytics_help(user)}


async def _ai_forecast_analysis(query: str, user, db: Session) -> dict:
    """AI-powered forecasting."""
    now = datetime.utcnow()
    
    # Get last 3 months data for trend
    periods = [(now - timedelta(days=30*i)).strftime("%Y-%m") for i in range(3)]
    
    historical = {}
    for period in periods:
        income = db.query(func.sum(Income.amount)).filter(Income.period == period).scalar() or 0
        expense = db.query(func.sum(Expense.amount)).filter(Expense.period == period).scalar() or 0
        historical[period] = {"income": income, "expense": expense, "profit": income - expense}
    
    prompt = f"""Generate a financial forecast based on this historical data.

Historical Data:
{chr(10).join([f"- {p}: Income ₹{d['income']:,.0f}, Expenses ₹{d['expense']:,.0f}, Profit ₹{d['profit']:,.0f}" for p, d in historical.items()])}

User Query: {query}

Provide:
1. Next month forecast for income, expenses, profit
2. Trend analysis (growing, declining, stable)
3. Key factors affecting forecast
4. Confidence level

Use markdown formatting."""

    try:
        response, cost = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=600,
            temperature=0.4,
        )
        return {"answer": response, "cost_usd": cost}
    except Exception as e:
        return {"answer": f"Unable to generate forecast: {str(e)}"}


async def _revenue_analysis(query: str, user, db: Session) -> dict:
    """Analyze revenue/income data."""
    # Get current period
    now = datetime.utcnow()
    current_period = now.strftime("%Y-%m")
    last_period = (now.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")

    # Query income data
    dept_filter = user.department if not user.is_super_admin else None
    
    base_query = db.query(
        func.sum(Income.amount).label("total"),
        Income.category,
    )
    
    if dept_filter:
        base_query = base_query.filter(Income.department == dept_filter)
    
    # Current month
    current = base_query.filter(Income.period == current_period).group_by(Income.category).all()
    current_total = sum([r.total or 0 for r in current])
    
    # Last month
    last = base_query.filter(Income.period == last_period).group_by(Income.category).all()
    last_total = sum([r.total or 0 for r in last])
    
    # Calculate change
    change = ((current_total - last_total) / last_total * 100) if last_total else 0
    change_direction = "up" if change > 0 else "down" if change < 0 else "unchanged"
    
    # Build response
    breakdown = "\n".join([f"- {r.category}: ₹{r.total:,.2f}" for r in current if r.total])
    
    answer = f"""## Revenue Analysis

**Current Month ({current_period})**: ₹{current_total:,.2f}
**Last Month ({last_period})**: ₹{last_total:,.2f}
**Change**: {abs(change):.1f}% {change_direction}

### Breakdown by Category
{breakdown if breakdown else "No data available"}
"""

    # Chart data for visualization
    chart_data = {
        "type": "bar",
        "title": "Revenue by Category",
        "data": [
            {"category": r.category, "amount": float(r.total or 0)}
            for r in current
        ],
    }

    return {"answer": answer, "chart_data": chart_data}


async def _expense_analysis(query: str, user, db: Session) -> dict:
    """Analyze expense data."""
    now = datetime.utcnow()
    current_period = now.strftime("%Y-%m")
    
    dept_filter = user.department if not user.is_super_admin else None
    
    base_query = db.query(
        func.sum(Expense.amount).label("total"),
        Expense.category,
    )
    
    if dept_filter:
        base_query = base_query.filter(Expense.department == dept_filter)
    
    results = base_query.filter(Expense.period == current_period).group_by(Expense.category).all()
    total = sum([r.total or 0 for r in results])
    
    breakdown = "\n".join([f"- {r.category}: ₹{r.total:,.2f}" for r in results if r.total])
    
    answer = f"""## Expense Analysis

**Current Month ({current_period})**: ₹{total:,.2f}

### Breakdown by Category
{breakdown if breakdown else "No expense data available"}
"""

    chart_data = {
        "type": "pie",
        "title": "Expenses by Category",
        "data": [
            {"category": r.category, "amount": float(r.total or 0)}
            for r in results
        ],
    }

    return {"answer": answer, "chart_data": chart_data}


async def _profit_analysis(query: str, user, db: Session) -> dict:
    """Analyze profit/loss."""
    now = datetime.utcnow()
    current_period = now.strftime("%Y-%m")
    
    dept_filter = user.department if not user.is_super_admin else None
    
    # Income
    income_query = db.query(func.sum(Income.amount))
    if dept_filter:
        income_query = income_query.filter(Income.department == dept_filter)
    total_income = income_query.filter(Income.period == current_period).scalar() or 0
    
    # Expenses
    expense_query = db.query(func.sum(Expense.amount))
    if dept_filter:
        expense_query = expense_query.filter(Expense.department == dept_filter)
    total_expense = expense_query.filter(Expense.period == current_period).scalar() or 0
    
    net_profit = total_income - total_expense
    margin = (net_profit / total_income * 100) if total_income else 0
    
    status = "profit" if net_profit > 0 else "loss" if net_profit < 0 else "break-even"
    
    answer = f"""## Profit & Loss Analysis

**Period**: {current_period}

| Metric | Amount |
|--------|--------|
| Total Income | ₹{total_income:,.2f} |
| Total Expenses | ₹{total_expense:,.2f} |
| **Net {'Profit' if net_profit >= 0 else 'Loss'}** | **₹{abs(net_profit):,.2f}** |
| Profit Margin | {margin:.1f}% |

**Status**: {status.capitalize()}
"""

    return {"answer": answer}


async def _invoice_analysis(query: str, user, db: Session) -> dict:
    """Analyze invoice data."""
    now = datetime.utcnow()
    current_period = now.strftime("%Y-%m")
    
    dept_filter = user.department if not user.is_super_admin else None
    
    base_query = db.query(Invoice)
    if dept_filter:
        base_query = base_query.filter(Invoice.department == dept_filter)
    
    # Status counts
    status_counts = db.query(
        Invoice.status,
        func.count(Invoice.id).label("count"),
        func.sum(Invoice.amount).label("total"),
    )
    if dept_filter:
        status_counts = status_counts.filter(Invoice.department == dept_filter)
    
    results = status_counts.filter(Invoice.period == current_period).group_by(Invoice.status).all()
    
    total_count = sum([r.count for r in results])
    total_amount = sum([r.total or 0 for r in results])
    
    status_table = "\n".join([
        f"| {r.status.capitalize()} | {r.count} | ₹{r.total or 0:,.2f} |"
        for r in results
    ])
    
    answer = f"""## Invoice Analysis

**Period**: {current_period}
**Total Invoices**: {total_count}
**Total Value**: ₹{total_amount:,.2f}

### By Status
| Status | Count | Amount |
|--------|-------|--------|
{status_table if status_table else "| No data | - | - |"}
"""

    return {"answer": answer}


async def _hr_analysis(query: str, user, db: Session) -> dict:
    """Analyze HR/employee data."""
    dept_filter = user.department if not user.is_super_admin else None
    
    base_query = db.query(Employee)
    if dept_filter:
        base_query = base_query.filter(Employee.department == dept_filter)
    
    # Active employees
    active = base_query.filter(Employee.status == "active").count()
    
    # By department
    dept_counts = db.query(
        Employee.department,
        func.count(Employee.id).label("count"),
    ).filter(Employee.status == "active")
    
    if dept_filter:
        dept_counts = dept_counts.filter(Employee.department == dept_filter)
    
    results = dept_counts.group_by(Employee.department).all()
    
    dept_table = "\n".join([f"| {r.department} | {r.count} |" for r in results])
    
    answer = f"""## HR Analysis

**Total Active Employees**: {active}

### By Department
| Department | Count |
|------------|-------|
{dept_table if dept_table else "| No data | - |"}
"""

    return {"answer": answer}


async def _forecast_analysis(query: str, user, db: Session) -> dict:
    """Generate forecasts using historical data."""
    # Simplified forecast - in production would use Prophet or similar
    now = datetime.utcnow()
    next_period = (now.replace(day=1) + timedelta(days=32)).strftime("%Y-%m")
    
    answer = f"""## Forecast Analysis

**Forecast Period**: {next_period}

Based on historical trends:
- **Projected Revenue**: ₹X,XX,XXX (±10%)
- **Projected Expenses**: ₹X,XX,XXX (±15%)
- **Expected Profit**: ₹X,XX,XXX

*Note: This is a placeholder. Actual forecasting requires integration with Prophet or similar time-series forecasting library.*
"""

    return {"answer": answer}


def _general_analytics_help(user: UserContext) -> str:
    """Return help text for analytics queries."""
    dept_info = f" (Department: {user.department})" if user.department else ""
    return f"""## Analytics Engine

Hello!{dept_info} I can help you analyze:

### Financial Metrics
- "What's our revenue this month?"
- "Show me expense breakdown"
- "Calculate profit margin"
- "List overdue invoices"

### HR Metrics
- "How many employees do we have?"
- "Show headcount by department"

### Forecasting
- "Forecast next month's revenue"
- "Predict Q2 expenses"

### Visualizations
- "Show revenue trend chart"
- "Create expense pie chart"

What would you like to analyze?"""
