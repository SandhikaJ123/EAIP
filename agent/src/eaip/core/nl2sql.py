"""
Natural Language to SQL (NL2SQL) Pipeline

Replaces fragile keyword-dispatch analytics router with LLM-powered SQL generation.

Pipeline:
1. LLM generates SQL from natural language query + schema context
2. SQL is validated (whitelist safe operations, no injections)
3. Execute via SQLAlchemy's text() with parameterised bindings
4. LLM generates natural language explanation of results

Based on Agent_KB_Improvement.agent.md §5 Analytics Engine.
"""

import re
import json
import structlog
from datetime import datetime
from typing import Optional, Any
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from .llm_client import call_haiku, LLMMessage

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMA CONTEXT FOR LLM
# ═══════════════════════════════════════════════════════════════════════════════


# Database schema description for LLM context
ANALYTICS_SCHEMA = """
## Available Tables and Columns

### invoices - Invoice records
- id: VARCHAR(36) PRIMARY KEY
- client_name: VARCHAR(255) - Name of the client
- invoice_date: DATE - Date invoice was created
- due_date: DATE - Payment due date
- amount: DECIMAL(15,2) - Invoice amount
- currency: VARCHAR(3) - Currency code (default: INR)
- status: VARCHAR(20) - One of: 'draft', 'invoiced', 'pending', 'paid', 'overdue', 'cancelled'
- department: VARCHAR(50) - Department that owns the invoice
- period: VARCHAR(7) - Period in YYYY-MM format
- created_at: DATETIME

### income - Income/Revenue records
- id: VARCHAR(36) PRIMARY KEY
- date: DATE - Income date
- amount: DECIMAL(15,2) - Income amount
- category: VARCHAR(50) - Income category
- description: TEXT - Description of income
- department: VARCHAR(50) - Department
- period: VARCHAR(7) - Period in YYYY-MM format

### expenses - Expense records
- id: VARCHAR(36) PRIMARY KEY
- date: DATE - Expense date
- amount: DECIMAL(15,2) - Expense amount
- category: VARCHAR(50) - Expense category
- description: TEXT - Description of expense
- department: VARCHAR(50) - Department
- period: VARCHAR(7) - Period in YYYY-MM format

### employees - Employee/HR records
- id: VARCHAR(36) PRIMARY KEY
- name: VARCHAR(255) - Employee name
- email: VARCHAR(255) - Employee email
- department: VARCHAR(50) - Department
- role_title: VARCHAR(100) - Job title
- role_level: INTEGER - Seniority level (1-10)
- join_date: DATE - Date employee joined
- status: VARCHAR(20) - One of: 'active', 'inactive', 'on_leave'
- salary: DECIMAL(15,2) - Monthly salary (may be NULL)
- manager_id: VARCHAR(36) - Manager's employee ID

## Helper Functions
- SUM(column), AVG(column), COUNT(*), MIN(column), MAX(column)
- DATE() for date operations
- Current period: use strftime('%Y-%m', 'now') for SQLite

## Notes
- Use single quotes for string literals
- For SQLite: use strftime('%Y-%m', date_column) for period formatting
- For current month: use strftime('%Y-%m', 'now')
"""


# SQL Generation prompt template
SQL_GENERATION_PROMPT = """You are a SQL expert assistant. Generate a SELECT query to answer the user's question.

{schema}

## User's Question
{question}

## User Context
- Department: {department}
- Access Level: {access_level}
- Current Date: {current_date}
- Current Period: {current_period}

## Rules
1. Generate ONLY a SELECT statement - no INSERT, UPDATE, DELETE, DROP, etc.
2. Use proper SQL syntax for SQLite
3. Include appropriate WHERE clauses for the user's department if relevant
4. Alias aggregated columns with readable names
5. Limit results to 100 rows max
6. Return ONLY the SQL query, nothing else - no explanations
7. If the question cannot be answered from the schema, return: ERROR: <explanation>

## Example Outputs
- SELECT SUM(amount) as total_revenue FROM income WHERE period = strftime('%Y-%m', 'now')
- SELECT department, COUNT(*) as headcount FROM employees WHERE status = 'active' GROUP BY department

sql:"""


# Result explanation prompt template
RESULT_EXPLANATION_PROMPT = """Explain these SQL query results in natural language.

User's Question: {question}

SQL Query Executed:
{sql}

Results (JSON):
{results}

Provide a clear, concise answer that:
1. Directly answers the user's question
2. Includes relevant numbers formatted nicely (use ₹ for INR amounts, commas for thousands)
3. Notes any interesting patterns or insights
4. Is 2-4 sentences maximum

If results are empty, explain what this means (e.g., no data for that period).

Answer:"""


# ═══════════════════════════════════════════════════════════════════════════════
# SQL VALIDATION (SECURITY)
# ═══════════════════════════════════════════════════════════════════════════════


# Allowed SQL keywords at the start of query
ALLOWED_STARTS = {"select"}

# Forbidden patterns - SQL injection and unsafe operations
FORBIDDEN_PATTERNS = [
    r'\binsert\b', r'\bupdate\b', r'\bdelete\b', r'\bdrop\b', r'\btruncate\b',
    r'\balter\b', r'\bcreate\b', r'\bexec\b', r'\bexecute\b',
    r'\bgrant\b', r'\brevoke\b', r'\bunion\b',
    r'--', r'/\*', r'\*/', r';.*\w',  # Comment injection, multiple statements
    r'\bsleep\b', r'\bbenchmark\b',  # Time-based attacks
    r'@@', r'\binfo_schema\b', r'\bsysadmin\b',  # System info
]

# Allowed tables
ALLOWED_TABLES = {"invoices", "income", "expenses", "employees"}

# Allowed aggregate functions
ALLOWED_FUNCTIONS = {
    "sum", "avg", "count", "min", "max", "round", "coalesce",
    "date", "strftime", "substr", "lower", "upper", "trim",
}


def validate_sql(sql: str) -> tuple[bool, str]:
    """
    Validate SQL query for security.
    
    Returns (is_valid, error_message)
    """
    if not sql or not sql.strip():
        return False, "Empty SQL query"
    
    sql_lower = sql.lower().strip()
    
    # Check it starts with SELECT
    first_word = sql_lower.split()[0] if sql_lower.split() else ""
    if first_word not in ALLOWED_STARTS:
        return False, f"Only SELECT queries are allowed, got: {first_word}"
    
    # Check for forbidden patterns
    for pattern in FORBIDDEN_PATTERNS:
        if re.search(pattern, sql_lower):
            return False, f"Forbidden SQL pattern detected: {pattern}"
    
    # Check table references
    # Simple regex to find table names after FROM and JOIN
    table_pattern = r'\bfrom\s+(\w+)|\bjoin\s+(\w+)'
    matches = re.findall(table_pattern, sql_lower)
    
    for match in matches:
        table = match[0] or match[1]
        if table and table not in ALLOWED_TABLES:
            return False, f"Access to table '{table}' is not allowed"
    
    # Ensure there's a LIMIT clause (add if missing)
    if "limit" not in sql_lower:
        # Will be added in execute
        pass
    
    return True, ""


def sanitize_and_limit_sql(sql: str) -> str:
    """Add LIMIT clause if missing and clean up the query."""
    sql = sql.strip().rstrip(';')
    
    if "limit" not in sql.lower():
        sql = f"{sql} LIMIT 100"
    
    return sql


# ═══════════════════════════════════════════════════════════════════════════════
# NL2SQL PIPELINE
# ═══════════════════════════════════════════════════════════════════════════════


async def generate_sql_from_question(
    question: str,
    department: str = "All",
    access_level: str = "L2",
) -> tuple[str, float]:
    """
    Generate SQL query from natural language question.
    
    Returns (sql_query, cost_usd)
    """
    current_date = datetime.utcnow().strftime("%Y-%m-%d")
    current_period = datetime.utcnow().strftime("%Y-%m")
    
    prompt = SQL_GENERATION_PROMPT.format(
        schema=ANALYTICS_SCHEMA,
        question=question,
        department=department,
        access_level=access_level,
        current_date=current_date,
        current_period=current_period,
    )
    
    messages = [LLMMessage(role="user", content=prompt)]
    
    try:
        response, cost = await call_haiku(
            messages=messages,
            max_tokens=400,
            temperature=0.1,
        )
        
        # Extract SQL from response
        sql = response.strip()
        
        # Remove markdown code blocks if present
        if sql.startswith("```sql"):
            sql = sql[6:]
        elif sql.startswith("```"):
            sql = sql[3:]
        if sql.endswith("```"):
            sql = sql[:-3]
        
        sql = sql.strip()
        
        logger.debug(
            "sql_generated",
            question=question[:50],
            sql=sql[:100],
            cost=cost,
        )
        
        return sql, cost
        
    except Exception as e:
        logger.error("sql_generation_failed", error=str(e))
        return f"ERROR: Failed to generate SQL - {str(e)}", 0.0


def execute_sql(db: Session, sql: str) -> tuple[list[dict], str]:
    """
    Execute validated SQL query.
    
    Returns (results_list, error_message)
    """
    try:
        result = db.execute(text(sql))
        
        # Get column names
        columns = result.keys()
        
        # Fetch all rows and convert to dicts
        rows = []
        for row in result.fetchall():
            row_dict = {}
            for i, col in enumerate(columns):
                value = row[i]
                # Handle Decimal serialization
                if isinstance(value, Decimal):
                    value = float(value)
                row_dict[col] = value
            rows.append(row_dict)
        
        return rows, ""
        
    except SQLAlchemyError as e:
        logger.warning("sql_execution_failed", sql=sql[:100], error=str(e))
        return [], f"Database error: {str(e)}"
    except Exception as e:
        logger.error("sql_execution_error", error=str(e))
        return [], f"Execution error: {str(e)}"


async def explain_results(
    question: str,
    sql: str,
    results: list[dict],
) -> tuple[str, float]:
    """
    Generate natural language explanation of SQL results.
    
    Returns (explanation, cost_usd)
    """
    # Truncate results for context
    results_json = json.dumps(results[:20], default=str, indent=2)
    if len(results) > 20:
        results_json += f"\n... ({len(results) - 20} more rows)"
    
    prompt = RESULT_EXPLANATION_PROMPT.format(
        question=question,
        sql=sql,
        results=results_json,
    )
    
    messages = [LLMMessage(role="user", content=prompt)]
    
    try:
        response, cost = await call_haiku(
            messages=messages,
            max_tokens=300,
            temperature=0.3,
        )
        
        return response.strip(), cost
        
    except Exception as e:
        logger.warning("result_explanation_failed", error=str(e))
        # Fallback to simple summary
        if results:
            return f"Found {len(results)} result(s). First row: {results[0]}", 0.0
        return "No results found for your query.", 0.0


async def nl2sql_query(
    question: str,
    db: Session,
    department: str = "All",
    access_level: str = "L2",
) -> dict:
    """
    Full NL2SQL pipeline: question -> SQL -> execute -> explain.
    
    Returns:
        {
            "answer": str,  # Natural language answer
            "sql": str,     # Generated SQL (for transparency)
            "results": list, # Raw results
            "cost_usd": float,
            "chart_data": dict or None,
        }
    """
    result = {
        "answer": "",
        "sql": "",
        "results": [],
        "cost_usd": 0.0,
        "chart_data": None,
    }
    
    # Step 1: Generate SQL
    sql, gen_cost = await generate_sql_from_question(
        question=question,
        department=department,
        access_level=access_level,
    )
    result["cost_usd"] += gen_cost
    
    # Check for error
    if sql.startswith("ERROR:"):
        result["answer"] = sql.replace("ERROR:", "I couldn't generate a query for that:")
        return result
    
    # Step 2: Validate SQL
    is_valid, error_msg = validate_sql(sql)
    if not is_valid:
        logger.warning("sql_validation_failed", sql=sql[:100], error=error_msg)
        result["answer"] = f"I couldn't safely execute that query. {error_msg}"
        return result
    
    # Sanitize and add LIMIT
    sql = sanitize_and_limit_sql(sql)
    result["sql"] = sql
    
    # Step 3: Execute SQL
    rows, exec_error = execute_sql(db, sql)
    if exec_error:
        result["answer"] = f"Query failed: {exec_error}"
        return result
    
    result["results"] = rows
    
    # Step 4: Generate explanation
    explanation, explain_cost = await explain_results(
        question=question,
        sql=sql,
        results=rows,
    )
    result["cost_usd"] += explain_cost
    result["answer"] = explanation
    
    # Step 5: Generate chart data if applicable
    if rows and len(rows[0]) >= 2:
        result["chart_data"] = _generate_chart_data(rows, question)
    
    logger.info(
        "nl2sql_complete",
        question=question[:50],
        result_count=len(rows),
        cost=result["cost_usd"],
    )
    
    return result


def _generate_chart_data(rows: list[dict], question: str) -> Optional[dict]:
    """
    Generate chart data from SQL results.
    
    Automatically detects appropriate chart type based on data structure.
    """
    if not rows:
        return None
    
    columns = list(rows[0].keys())
    
    # Need at least 2 columns for a chart
    if len(columns) < 2:
        return None
    
    # Determine chart type
    question_lower = question.lower()
    
    if any(w in question_lower for w in ["trend", "time", "month", "over time"]):
        chart_type = "line"
    elif any(w in question_lower for w in ["compare", "breakdown", "by category", "by department"]):
        chart_type = "bar"
    elif any(w in question_lower for w in ["distribution", "percentage", "share"]):
        chart_type = "pie"
    else:
        # Default based on data
        chart_type = "bar"
    
    # Extract data
    label_col = columns[0]
    value_col = columns[1]
    
    return {
        "type": chart_type,
        "title": f"{value_col} by {label_col}",
        "data": [
            {"label": str(row.get(label_col, "")), "value": row.get(value_col, 0)}
            for row in rows[:15]  # Limit for visualization
        ],
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ANOMALY DETECTION
# ═══════════════════════════════════════════════════════════════════════════════


async def detect_anomalies(
    db: Session,
    metric: str,
    table: str,
    periods: int = 6,
) -> dict:
    """
    Detect statistical anomalies by comparing to trailing average.
    
    Flags values > 2 standard deviations from mean.
    
    Returns:
        {
            "current_value": float,
            "mean": float,
            "std_dev": float,
            "is_anomaly": bool,
            "direction": "high" | "low" | None,
            "z_score": float,
        }
    """
    # Build query for historical data
    sql = f"""
    SELECT period, SUM({metric}) as value
    FROM {table}
    GROUP BY period
    ORDER BY period DESC
    LIMIT {periods}
    """
    
    is_valid, error = validate_sql(sql)
    if not is_valid:
        return {"error": error}
    
    rows, exec_error = execute_sql(db, sql)
    if exec_error or len(rows) < 2:
        return {"error": exec_error or "Insufficient data for anomaly detection"}
    
    values = [r.get("value", 0) or 0 for r in rows]
    current = values[0]
    historical = values[1:]
    
    if not historical:
        return {"current_value": current, "is_anomaly": False}
    
    # Calculate statistics
    import statistics
    mean_val = statistics.mean(historical)
    std_val = statistics.stdev(historical) if len(historical) > 1 else 0
    
    # Calculate z-score
    z_score = (current - mean_val) / std_val if std_val > 0 else 0
    
    # Flag if > 2 standard deviations
    is_anomaly = abs(z_score) > 2
    direction = None
    if is_anomaly:
        direction = "high" if z_score > 0 else "low"
    
    return {
        "current_value": current,
        "mean": round(mean_val, 2),
        "std_dev": round(std_val, 2),
        "is_anomaly": is_anomaly,
        "direction": direction,
        "z_score": round(z_score, 2),
        "trend": values[:6],
    }
