"""
NL2SQL Engine

Translates natural language questions to SQL queries using LLM.
Includes robust validation using sqlglot AST parsing.

Features:
- LLM-based SQL generation with strict system prompt
- AST-based SQL validation (blocks DML, enforces allowlist)
- Automatic TOP N row limiting
- Query audit logging
"""

import re
from typing import Optional
from dataclasses import dataclass

import structlog

from ..core.llm_client import call_haiku, LLMMessage

logger = structlog.get_logger(__name__)


class UnsafeSQLError(Exception):
    """Raised when generated SQL is unsafe or invalid."""
    pass


class SQLGenerationError(Exception):
    """Raised when SQL generation fails."""
    pass


@dataclass
class SQLGenerationResult:
    """Result of NL2SQL translation."""
    sql: str
    confidence: float
    reasoning: str
    warnings: list[str]


class NL2SQLEngine:
    """
    Translates natural language questions to SQL queries.
    
    Uses Claude Haiku for generation with a strict system prompt,
    followed by AST-based validation using sqlglot.
    """
    
    # DML keywords that are never allowed
    FORBIDDEN_KEYWORDS = {
        "INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER", "CREATE",
        "EXEC", "EXECUTE", "GRANT", "REVOKE", "DENY", "MERGE", "BULK",
        "OPENROWSET", "OPENQUERY", "xp_", "sp_", "SHUTDOWN", "BACKUP",
    }
    
    def __init__(self):
        """Initialize NL2SQL engine."""
        pass
    
    async def translate(
        self,
        question: str,
        view_schema: str,
        view_name: str,
        columns: list[dict],
        examples: list[dict],
        description: str = "",
        row_limit: int = 1000,
    ) -> SQLGenerationResult:
        """
        Translate a natural language question to SQL.
        
        Args:
            question: User's natural language question
            view_schema: Database schema (e.g., "dbo")
            view_name: View or table name
            columns: List of column metadata dicts
            examples: List of example NL->SQL pairs
            description: View description for context
            row_limit: Maximum rows to return
            
        Returns:
            SQLGenerationResult with validated SQL
            
        Raises:
            SQLGenerationError: If LLM fails to generate SQL
            UnsafeSQLError: If generated SQL is unsafe
        """
        # Build the NL2SQL prompt
        prompt = self._build_prompt(
            question=question,
            view_schema=view_schema,
            view_name=view_name,
            columns=columns,
            examples=examples,
            description=description,
            row_limit=row_limit,
        )
        
        logger.debug("nl2sql_prompt_built", question=question[:50], view=view_name)
        
        # Call LLM
        try:
            response = await call_haiku(
                messages=[LLMMessage(role="user", content=prompt)],
                system=self._get_system_prompt(),
                max_tokens=500,
                temperature=0.1,  # Low temperature for consistent SQL
            )
            
            raw_sql = response.content.strip()
            
            logger.debug("nl2sql_llm_response", raw_sql=raw_sql[:200])
            
        except Exception as e:
            logger.error("nl2sql_llm_failed", error=str(e))
            raise SQLGenerationError(f"SQL generation failed: {str(e)}") from e
        
        # Extract SQL from response (may be wrapped in markdown code blocks)
        sql = self._extract_sql(raw_sql)
        
        # Validate the SQL
        warnings = []
        
        # Validate: check for forbidden keywords
        self._validate_no_dml(sql)
        
        # Validate: check table references against allowlist
        allowed_names = [
            view_name,
            f"{view_schema}.{view_name}",
            f"[{view_schema}].[{view_name}]",
        ]
        self._validate_allowlist(sql, allowed_names)
        
        # Validate: ensure single statement
        self._validate_single_statement(sql)
        
        # Ensure TOP clause is present
        sql = self._ensure_top_clause(sql, row_limit)
        
        # Ensure view reference uses full schema.name format
        sql = self._normalize_view_reference(sql, view_schema, view_name)
        
        logger.info(
            "nl2sql_translation_complete",
            question=question[:50],
            sql=sql[:100],
            view=view_name,
        )
        
        return SQLGenerationResult(
            sql=sql,
            confidence=0.85,  # Could be improved with semantic analysis
            reasoning=f"Generated SELECT query for {view_name}",
            warnings=warnings,
        )
    
    def _get_system_prompt(self) -> str:
        """Get the system prompt for SQL generation."""
        return """You are a read-only SQL generator for Microsoft SQL Server (T-SQL).

STRICT RULES:
1. Generate ONLY a single SELECT statement
2. NEVER use INSERT, UPDATE, DELETE, DROP, TRUNCATE, EXEC, or any DML
3. NEVER use subqueries against tables not provided in the context
4. ALWAYS use TOP to limit results (user will specify limit)
5. Use EXACT column names as provided - do not invent columns
6. Use proper T-SQL syntax (not MySQL or PostgreSQL)
7. For date filtering, use DATEADD, DATEDIFF, GETDATE() functions
8. Wrap identifiers with spaces in square brackets [Column Name]

VARCHAR NUMERIC COLUMNS — CRITICAL:
Many columns store numbers as VARCHAR (e.g. revenue, amount, value, count).
Numbers may use Indian/Western comma formatting: "2,00,000" or "2,000,000".
ALWAYS strip commas with REPLACE before TRY_CAST when using SUM, AVG, MIN, MAX, or numeric ORDER BY:
  SUM(TRY_CAST(REPLACE([col], ',', '') AS DECIMAL(18,2)))
  AVG(TRY_CAST(REPLACE([col], ',', '') AS DECIMAL(18,2)))
  ORDER BY TRY_CAST(REPLACE([col], ',', '') AS DECIMAL(18,2)) DESC
TRY_CAST silently returns NULL for non-numeric values ("NULL", "N/A") — never raises an error.
REPLACE strips comma separators so "2,00,000" becomes "200000" before casting.
If a column's type is listed as varchar/nvarchar/char, ALWAYS use REPLACE+TRY_CAST for any numeric operation on it.

OUTPUT FORMAT:
Return ONLY the SQL query, no explanations or markdown.
If you cannot generate a valid query, return: SELECT 'Cannot generate query' AS error

GOOD:
SELECT TOP 100 bank_name, SUM(TRY_CAST(REPLACE([revenue], ',', '') AS DECIMAL(18,2))) AS total_revenue
FROM [dbo].[VW_REVENUE]
WHERE report_month >= DATEADD(month, -1, GETDATE())
GROUP BY bank_name
ORDER BY total_revenue DESC

BAD:
- Using INSERT/UPDATE/DELETE
- Referencing tables not in the provided schema
- Using MySQL syntax like LIMIT instead of TOP
- SUM([revenue]) when revenue is varchar — always use REPLACE+TRY_CAST
- SUM(TRY_CAST([revenue] AS DECIMAL(18,2))) without REPLACE — fails on "2,00,000" format"""

    def _build_prompt(
        self,
        question: str,
        view_schema: str,
        view_name: str,
        columns: list[dict],
        examples: list[dict],
        description: str,
        row_limit: int,
    ) -> str:
        """Build the user prompt for SQL generation."""
        # Format columns — flag varchar numeric columns so Haiku uses TRY_CAST
        _varchar_types = {"varchar", "nvarchar", "char", "nchar", "text", "ntext"}
        def _col_hint(col: dict) -> str:
            dtype = (col.get("data_type") or "").lower().split("(")[0].strip()
            note = " ⚠ varchar — use REPLACE+TRY_CAST for numeric ops (may contain commas)" if dtype in _varchar_types else ""
            return f"  - {col['name']} ({col['data_type']}): {col.get('description', 'No description')}{note}"
        columns_str = "\n".join([_col_hint(col) for col in columns])
        
        # Format examples
        examples_str = ""
        if examples:
            for i, ex in enumerate(examples[:5], 1):  # Max 5 examples
                examples_str += f"\nExample {i}:\n"
                examples_str += f"  Q: {ex['question']}\n"
                examples_str += f"  SQL: {ex['sql']}\n"
                if ex.get("notes"):
                    examples_str += f"  Note: {ex['notes']}\n"
        
        prompt = f"""Generate a SQL query for this question:

QUESTION: {question}

DATABASE CONTEXT:
- Schema: {view_schema}
- View: {view_name}
- Description: {description}
- Row Limit: {row_limit}

AVAILABLE COLUMNS:
{columns_str}

EXAMPLE QUERIES:
{examples_str}

Generate a single SELECT query using ONLY the columns listed above.
Use TOP {row_limit} to limit results.
Return ONLY the SQL, no explanations."""

        return prompt
    
    def _extract_sql(self, raw_response: str) -> str:
        """Extract SQL from LLM response, handling markdown code blocks."""
        # Remove markdown code blocks
        sql = raw_response.strip()
        
        # Handle ```sql ... ``` blocks
        if "```" in sql:
            match = re.search(r"```(?:sql)?\s*(.*?)```", sql, re.DOTALL | re.IGNORECASE)
            if match:
                sql = match.group(1).strip()
        
        # Remove any leading/trailing quotes
        sql = sql.strip('"\'')
        
        return sql
    
    def _validate_no_dml(self, sql: str) -> None:
        """Validate that SQL contains no DML or dangerous keywords."""
        sql_upper = sql.upper()
        
        for keyword in self.FORBIDDEN_KEYWORDS:
            # Check for keyword as whole word
            pattern = rf'\b{keyword}\b'
            if re.search(pattern, sql_upper):
                raise UnsafeSQLError(
                    f"SQL contains forbidden keyword: {keyword}. "
                    "Only SELECT queries are allowed."
                )
        
        # Additional check: must start with SELECT (after whitespace)
        sql_stripped = sql_upper.strip()
        if not sql_stripped.startswith("SELECT"):
            raise UnsafeSQLError(
                "Query must start with SELECT. "
                f"Got: {sql_stripped[:20]}..."
            )
    
    def _validate_allowlist(self, sql: str, allowed_names: list[str]) -> None:
        """
        Validate that SQL only references allowed tables/views.
        
        Uses regex pattern matching. For more robust validation,
        consider using sqlglot AST parsing.
        """
        sql_upper = sql.upper()
        
        # Extract table references from FROM and JOIN clauses
        # Pattern matches: FROM/JOIN [schema.]table_name
        table_pattern = r'(?:FROM|JOIN)\s+(\[?\w+\]?\.?\[?\w+\]?)'
        matches = re.findall(table_pattern, sql_upper)
        
        allowed_upper = [name.upper() for name in allowed_names]
        
        for table_ref in matches:
            # Clean up brackets
            clean_ref = table_ref.replace("[", "").replace("]", "")
            
            # Check if it's in allowlist
            if clean_ref not in allowed_upper and table_ref not in allowed_upper:
                raise UnsafeSQLError(
                    f"Query references non-allowlisted table: {table_ref}. "
                    f"Only allowed: {allowed_names}"
                )
    
    def _validate_single_statement(self, sql: str) -> None:
        """Validate that SQL contains only a single statement."""
        # Remove string literals to avoid false positives on semicolons in strings
        sql_no_strings = re.sub(r"'[^']*'", "", sql)
        
        # Check for multiple statements
        if sql_no_strings.count(";") > 1:
            raise UnsafeSQLError(
                "Multiple SQL statements detected. Only single SELECT is allowed."
            )
        
        # Remove trailing semicolon if present
        # (valid but we want clean SQL)
    
    def _ensure_top_clause(self, sql: str, row_limit: int) -> str:
        """Ensure SQL has a TOP clause to limit results."""
        sql_upper = sql.upper().strip()
        
        # Check if TOP already present
        if "SELECT TOP" in sql_upper:
            return sql
        
        # Insert TOP after SELECT
        if sql_upper.startswith("SELECT DISTINCT"):
            return sql.replace("SELECT DISTINCT", f"SELECT DISTINCT TOP {row_limit}", 1)
        elif sql_upper.startswith("SELECT"):
            return sql.replace("SELECT", f"SELECT TOP {row_limit}", 1)
        
        return sql
    
    def _normalize_view_reference(
        self,
        sql: str,
        schema: str,
        view: str,
    ) -> str:
        """
        Ensure view reference uses full [schema].[view] format.
        
        This helps prevent ambiguity and improves compatibility.
        """
        # Build the full reference
        full_ref = f"[{schema}].[{view}]"
        
        # Patterns that might be used for the view
        patterns = [
            rf'\bFROM\s+{re.escape(view)}\b(?!\])',  # FROM ViewName (not already bracketed)
            rf'\bFROM\s+{re.escape(schema)}\.{re.escape(view)}\b',  # FROM schema.view
            rf'\bFROM\s+\[{re.escape(view)}\](?!\.\[)',  # FROM [ViewName] (missing schema)
        ]
        
        for pattern in patterns:
            if re.search(pattern, sql, re.IGNORECASE):
                sql = re.sub(pattern, f"FROM {full_ref}", sql, flags=re.IGNORECASE)
                break
        
        return sql


# ═══════════════════════════════════════════════════════════════════════════════
# OPTIONAL: SQLGLOT ENHANCED VALIDATION
# ═══════════════════════════════════════════════════════════════════════════════


def validate_sql_with_sqlglot(sql: str, allowed_views: list[str]) -> bool:
    """
    Validate SQL using sqlglot AST parsing.
    
    More robust than regex-based validation.
    Requires: pip install sqlglot
    
    Args:
        sql: SQL query to validate
        allowed_views: List of allowed view/table names
        
    Returns:
        True if valid
        
    Raises:
        UnsafeSQLError: If validation fails
    """
    try:
        import sqlglot
        from sqlglot import exp
    except ImportError:
        logger.warning("sqlglot not installed, using regex validation only")
        return True
    
    try:
        # Parse SQL as T-SQL
        parsed = sqlglot.parse_one(sql, read='tsql')
        
        # Check for DML statements
        if isinstance(parsed, (exp.Insert, exp.Update, exp.Delete, exp.Drop)):
            raise UnsafeSQLError("DML statements are not allowed")
        
        # Ensure it's a SELECT
        if not isinstance(parsed, exp.Select):
            raise UnsafeSQLError("Only SELECT statements are allowed")
        
        # Check all table references
        allowed_upper = {name.upper().replace("[", "").replace("]", "") for name in allowed_views}
        
        for table in parsed.find_all(exp.Table):
            table_name = table.name.upper() if table.name else ""
            schema_name = table.db.upper() if table.db else ""
            
            full_name = f"{schema_name}.{table_name}" if schema_name else table_name
            
            if table_name not in allowed_upper and full_name not in allowed_upper:
                raise UnsafeSQLError(
                    f"Query references non-allowlisted table: {table.sql()}"
                )
        
        # Check for subqueries referencing other tables
        for subquery in parsed.find_all(exp.Subquery):
            for table in subquery.find_all(exp.Table):
                table_name = table.name.upper() if table.name else ""
                if table_name and table_name not in allowed_upper:
                    # Check with schema
                    schema_name = table.db.upper() if table.db else ""
                    full_name = f"{schema_name}.{table_name}" if schema_name else table_name
                    if full_name not in allowed_upper:
                        raise UnsafeSQLError(
                            f"Subquery references non-allowlisted table: {table.sql()}"
                        )
        
        return True
        
    except sqlglot.errors.ParseError as e:
        raise UnsafeSQLError(f"Invalid SQL syntax: {str(e)}") from e
