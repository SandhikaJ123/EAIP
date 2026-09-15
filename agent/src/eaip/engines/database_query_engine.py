"""
Database Query Engine (v2 - Comprehensive)

Dedicated engine for processing natural language queries against MSSQL databases.
Similar architecture to ExcelQueryEngine for consistent behavior.

Pipeline:
1. LLM-based Intent Classification (OVERVIEW, AGGREGATE, TREND, etc.)
2. Entity Extraction (columns, filters, aggregations)
3. Branch by Intent:
   - OVERVIEW/SCHEMA_INFO: Return metadata + LLM summary (no SQL)
   - SAMPLE: Execute simple SELECT TOP N (no NL2SQL)
   - QUERY intents: NL2SQL → Validation → Execution
4. LLM-based Response Formatting (natural language answer)
5. Structured payload for frontend rendering

Output types:
- OVERVIEW: Schema description, column list, purpose
- TABULAR: Default table output
- KPI: Summary metrics with cards
- TREND_CHART: Time-series with line/bar chart
- COMPARISON: Category comparisons
- INSIGHT: Anomaly detection callouts
"""

import time
import re
import json
import asyncio
import hashlib
import csv
import io
import statistics
from typing import Optional, Literal
from datetime import datetime, date
from decimal import Decimal
from uuid import UUID
from dataclasses import dataclass, field
from enum import Enum

import structlog
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db.db_source_models import DBViewSource, SQLAuditLog
from ..db.mssql_client import get_mssql_client, MSSQLQueryError
from ..services.allowlist_registry import AllowlistRegistry
from ..core.nl2sql_engine import NL2SQLEngine, UnsafeSQLError, SQLGenerationError
from ..core.llm_client import call_haiku, LLMMessage
from ..core.hallucination_detection import verify_response_grounding  # Enterprise: NL2SQL grounding verification

# New modules for L1.1, CC.1-3
from .semantic_mapper import get_glossary, get_semantic_mapper, BusinessGlossary
from .db_engine_utils import (
    ErrorCode, build_error_response, handle_exception,
    check_rate_limit, get_cache, get_timeout, sample_data, run_with_timeout,
)

logger = structlog.get_logger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# QUERY CACHE
# ═══════════════════════════════════════════════════════════════════════════════

_QUERY_CACHE: dict[str, tuple[float, "DatabaseQueryResponsePayload"]] = {}
_CACHE_TTL_SECONDS: int = 300  # 5 minutes


# ═══════════════════════════════════════════════════════════════════════════════
# DATA CLASSES & ENUMS
# ═══════════════════════════════════════════════════════════════════════════════


class DatabaseIntent(str, Enum):
    """Query intent types for database queries."""
    # Meta-queries (no SQL needed)
    OVERVIEW = "overview"       # brief, describe, what is this view
    SCHEMA_INFO = "schema_info" # columns, fields, structure, what data
    SAMPLE = "sample"           # preview, show sample, first rows
    MANAGEMENT_SUMMARY = "management_summary"  # summarize, financial overview, totals, top 10
    
    # Query intents (NL2SQL needed)
    AGGREGATE = "aggregate"     # how many, total, count, sum, average
    LOOKUP = "lookup"           # specific record by ID
    TREND = "trend"             # over time, by month, weekly pattern
    COMPARISON = "comparison"   # compare A vs B, by category
    FILTER = "filter"           # show me rows where X = Y
    INSIGHT = "insight"         # anomalies, outliers, flags
    GENERAL = "general"         # fallback for other SQL queries


class OutputType(str, Enum):
    """Response output types for frontend rendering."""
    OVERVIEW = "OVERVIEW"       # Schema description card
    MANAGEMENT_SUMMARY = "MANAGEMENT_SUMMARY"  # KPI cards + top-10 table + narrative
    TABULAR = "TABULAR"
    KPI = "KPI"
    TREND_CHART = "TREND_CHART"
    COMPARISON = "COMPARISON"
    INSIGHT = "INSIGHT"


@dataclass
class ViewInfo:
    """
    Information about a single database view.
    Replaces parallel arrays in DatabaseContext for type safety.
    """
    view_id: str
    view_name: str
    schema_name: str
    description: str
    display_name: str
    connection_id: str = ""
    column_metadata: list[dict] = field(default_factory=list)
    example_queries: list[dict] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    row_limit: int = 1000
    row_count: int = 0


@dataclass
class DatabaseContext:
    """
    Context passed to DatabaseQueryEngine when user selects DB source.
    Built before routing - contains view metadata for NL2SQL.
    """
    connection_id: str  # Default connection (first view's connection)
    views: list[ViewInfo] = field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════════════════
# INTENT CLASSIFICATION MODELS
# ═══════════════════════════════════════════════════════════════════════════════


class ExtractedEntity(BaseModel):
    """Entity extracted from user question."""
    entity_type: str  # "column", "value", "aggregation", "filter"
    text: str         # original text
    mapped_column: Optional[str] = None  # matched column name
    

class IntentClassification(BaseModel):
    """Result of LLM intent classification."""
    intent: DatabaseIntent
    confidence: float = Field(ge=0.0, le=1.0)
    entities: list[ExtractedEntity] = []
    reasoning: str = ""


class KPIItem(BaseModel):
    """A single KPI metric card."""
    label: str
    value: str
    delta: Optional[str] = None  # e.g., "+5.2%"
    trend: Optional[str] = None  # "up", "down", "stable"


class ChartConfig(BaseModel):
    """Chart.js configuration for frontend rendering."""
    type: Literal["bar", "line", "pie"] = "bar"
    labels: list[str] = []
    datasets: list[dict] = []


class ColumnInfo(BaseModel):
    """Column information for overview display."""
    name: str
    data_type: str
    description: Optional[str] = None
    is_key: bool = False
    sample_values: list[str] = []


class ViewOverview(BaseModel):
    """Overview information about a database view."""
    view_name: str
    display_name: str
    schema_name: str
    description: str
    columns: list[ColumnInfo] = []
    row_count: int = 0
    department: str = ""
    example_queries: list[str] = []


class DatabaseQueryResponsePayload(BaseModel):
    """Structured response from DatabaseQueryEngine."""
    output_type: OutputType = OutputType.TABULAR
    
    # Intent info
    intent: str = "general"
    confidence: float = 0.0
    
    # Natural language answer (LLM-generated)
    answer: str = ""
    
    # Legacy fields for compatibility
    summary_text: str = ""
    insights: list[str] = []
    recommendations: list[str] = []
    
    # KPI cards
    kpis: list[KPIItem] = []
    
    # Chart configuration (Chart.js compatible)
    chart_config: Optional[ChartConfig] = None
    
    # Table data
    table_columns: list[str] = []
    table_rows: list[dict] = []
    
    # Overview data (for OVERVIEW output type)
    view_overview: Optional[ViewOverview] = None
    
    # Metadata
    sql_used: str = ""
    sql_executed: str = ""  # Alias for frontend
    row_count: int = 0
    total_row_count: int = 0  # Total unsliced result count
    offset: int = 0           # Current page offset
    page_size: int = 100      # Page size used
    total_pages: int = 0      # Total pages available
    sort_column: Optional[str] = None
    sort_direction: Optional[str] = None  # "asc" or "desc"
    column_types: dict[str, str] = {}  # Column name -> data type
    source_view: str = ""
    source_schema: str = ""
    execution_time_ms: int = 0
    access_level: str = "L1"
    audit_id: Optional[str] = None
    
    # SQL transparency (L5.3)
    sql_explanation: Optional[str] = None  # Plain English explanation
    sql_warning: Optional[str] = None      # Performance warnings
    
    # Enterprise: Grounding verification (Anti-Hallucination)
    confidence_warning: Optional[str] = None  # User-visible warning when grounding is low
    grounding_confidence: float = 1.0         # Confidence score for NL2SQL answer grounding
    
    # Error handling
    error: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════════
# DATABASE QUERY ENGINE (v2 - Comprehensive)
# ═══════════════════════════════════════════════════════════════════════════════


class DatabaseQueryEngine:
    """
    Comprehensive engine for MSSQL database queries.
    
    Pipeline:
    1. LLM Intent Classification (not just keyword matching)
    2. Entity Extraction (columns, values, aggregations)
    3. Branch by Intent:
       - OVERVIEW/SCHEMA_INFO → Metadata + LLM summary
       - SAMPLE → Simple SELECT TOP N
       - QUERY intents → NL2SQL → Execute → Format
    4. LLM Response Formatting (natural language answer)
    """
    
    # Quick keyword patterns for fast pre-classification

    # Management summary — checked BEFORE overview so "summarize" → full data analysis
    MANAGEMENT_SUMMARY_PATTERNS = [
        r"\bsummar(y|ize|ise)\b",
        r"\bfinancial (overview|summary|report)\b",
        r"\bexecutive (summary|overview|report)\b",
        r"\btop \d+\b",
        r"\bbankwise\b",
        r"\bkpi\b",
        r"\binsight(s)?\b",
        r"\bgive.*maximum\b",
        r"\bmaximum information\b",
        r"\bcomprehensive\b",
        r"\bfull (report|analysis|summary)\b",
        r"\beverything\b",
        r"\btotal revenue\b", r"\btotal.*amount\b", r"\boverall.*revenue\b",
    ]

    OVERVIEW_PATTERNS = [
        r"\bbrief\b", r"\boverview\b", r"\bdescribe\b", r"\bwhat is\b",
        r"\bexplain\b", r"\babout this\b",
        r"\bwhat does this (view|table|data)\b", r"\btell me about\b",
    ]
    
    SCHEMA_PATTERNS = [
        r"\bcolumns?\b", r"\bfields?\b", r"\bstructure\b", r"\bschema\b",
        r"\bwhat data\b", r"\bwhat information\b", r"\battributes?\b",
    ]
    
    SAMPLE_PATTERNS = [
        r"\bsample\b", r"\bpreview\b", r"\bfirst (\d+|few)\b", r"\bshow.*rows?\b",
        r"\bexample data\b", r"\bsome records?\b",
    ]
    
    AGGREGATE_PATTERNS = [
        r"\bhow many\b", r"\btotal\b", r"\bcount\b", r"\bsum\b",
        r"\baverage\b", r"\bavg\b", r"\bmax(imum)?\b", r"\bmin(imum)?\b",
        r"\boverall\b",
    ]
    
    TREND_PATTERNS = [
        r"\btrend\b", r"\bover time\b", r"\bby (month|week|year|day)\b",
        r"\bmonthly\b", r"\bweekly\b", r"\byearly\b", r"\bdaily\b",
        r"\btime series\b", r"\bhistory\b", r"\bpattern\b",
        r"\blast \d+ (months?|weeks?|days?|years?)\b",
    ]
    
    COMPARISON_PATTERNS = [
        r"\bcompare\b", r"\bvs\b", r"\bversus\b", r"\bdifference\b",
        r"\bbetween\b", r"\btop \d+\b", r"\bbottom \d+\b",
        r"\branking\b", r"\brank\b", r"\bhighest\b", r"\blowest\b",
    ]
    
    FILTER_PATTERNS = [
        r"\bshow\b.*\bwhere\b", r"\blist\b.*\bwith\b", r"\bfilter\b",
        r"\bonly\b", r"\bexclude\b", r"\bgreater than\b", r"\bless than\b",
    ]
    
    INSIGHT_PATTERNS = [
        r"\banomaly\b", r"\banomalies\b", r"\boutlier\b", r"\bissue\b",
        r"\bproblem\b", r"\bflag\b", r"\balert\b", r"\bunusual\b",
    ]
    
    LOOKUP_PATTERNS = [
        r"\bfind\b", r"\bget\b", r"\bfetch\b", r"\blook up\b",
        r"\brecord for\b", r"\bdetails (for|of|about)\b",
        r"\bwhere id\b", r"\bby id\b", r"\bspecific\b",
    ]
    
    def __init__(self, db: Session):
        """Initialize DatabaseQueryEngine."""
        self.db = db
        self.nl2sql = NL2SQLEngine()
        self.registry = AllowlistRegistry(db)
    
    async def query(
        self,
        question: str,
        db_context: DatabaseContext,
        user: Optional[object] = None,
        user_id: Optional[str] = None,
        user_department: Optional[str] = None,
        user_access_level: str = "L1",
        offset: int = 0,
        page_size: int = 100,
    ) -> DatabaseQueryResponsePayload:
        """
        Process a database query with comprehensive intent handling.
        
        Args:
            question: User's natural language question
            db_context: Database context with view metadata
            user: User object (for extracting user_id/department)
            user_id: User ID for audit logging
            user_department: User's department for access control
            user_access_level: User's access level (L1-L4)
            offset: Pagination offset (0-based)
            page_size: Number of rows per page (default 100)
            
        Returns:
            DatabaseQueryResponsePayload with formatted results
        """
        start_time = time.time()
        
        # Extract user info
        if user:
            user_id = user_id or getattr(user, 'user_id', None)
            user_department = user_department or getattr(user, 'department', None)
            user_access_level = getattr(user, 'access_level', user_access_level)
        
        # Validate context
        if not db_context or not db_context.views:
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                answer="No database views are selected. Please select a database view to query.",
                summary_text="No database views selected.",
                error="No database views selected. Please select a view to query.",
            )
        
        # ═══════════════════════════════════════════════════════════════════════
        # STEP 1: INTENT CLASSIFICATION (fast pattern matching + LLM fallback)
        # ═══════════════════════════════════════════════════════════════════════
        intent_result = await self._classify_intent(question, db_context)
        intent = intent_result.intent
        confidence = intent_result.confidence
        
        logger.info(
            "database_intent_classified",
            intent=intent.value,
            confidence=confidence,
            question=question[:50],
        )
        
        # ═══════════════════════════════════════════════════════════════════════
        # STEP 2: SELECT BEST VIEW
        # ═══════════════════════════════════════════════════════════════════════
        view_idx = self._select_best_view(question, db_context)
        
        # Get ViewInfo for selected view
        view_info = db_context.views[view_idx]
        view_id = view_info.view_id
        view_name = view_info.view_name
        view_schema = view_info.schema_name
        display_name = view_info.display_name or view_info.view_name
        description = view_info.description or ""
        columns = view_info.column_metadata or []
        examples = view_info.example_queries or []
        row_limit = view_info.row_limit or 1000
        row_count = view_info.row_count or 0
        
        # Get view record
        view = self.registry.get_view(view_id)
        if not view:
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                answer=f"The view '{view_name}' could not be found.",
                error=f"View not found in allowlist.",
            )
        
        # Check access
        if not self._check_access(view, user_department, user_access_level):
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                answer=f"You don't have permission to access '{display_name}'.",
                error=f"Access denied to {display_name}.",
            )
        
        # ═══════════════════════════════════════════════════════════════════════
        # STEP 3: BRANCH BY INTENT
        # ═══════════════════════════════════════════════════════════════════════
        
        # MANAGEMENT SUMMARY: Execute real aggregations, return KPIs + top-10 + narrative
        if intent == DatabaseIntent.MANAGEMENT_SUMMARY:
            return await self._handle_management_summary(
                question=question,
                view=view,
                db_context=db_context,
                columns=columns,
                user_id=user_id,
                start_time=start_time,
            )

        # META-QUERIES: No SQL needed
        if intent in [DatabaseIntent.OVERVIEW, DatabaseIntent.SCHEMA_INFO]:
            return await self._handle_overview(
                question=question,
                view=view,
                columns=columns,
                examples=examples,
                row_count=row_count,
                intent=intent,
                start_time=start_time,
            )
        
        if intent == DatabaseIntent.SAMPLE:
            return await self._handle_sample(
                question=question,
                view=view,
                db_context=db_context,
                user_id=user_id,
                start_time=start_time,
            )
        
        # QUERY INTENTS: Need NL2SQL
        return await self._handle_query(
            question=question,
            intent=intent,
            confidence=confidence,
            view=view,
            db_context=db_context,
            columns=columns,
            examples=examples,
            row_limit=row_limit,
            user_id=user_id,
            start_time=start_time,
            offset=offset,
            page_size=page_size,
        )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INTENT CLASSIFICATION
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _classify_intent(
        self,
        question: str,
        db_context: DatabaseContext,
    ) -> IntentClassification:
        """
        Classify intent using fast pattern matching with LLM fallback.
        """
        question_lower = question.lower().strip()
        
        # Fast pattern matching first
        def count_matches(patterns: list[str]) -> int:
            return sum(1 for p in patterns if re.search(p, question_lower))
        
        # MANAGEMENT_SUMMARY: checked first — any match wins immediately
        mgmt_score = count_matches(self.MANAGEMENT_SUMMARY_PATTERNS)
        if mgmt_score >= 1:
            return IntentClassification(
                intent=DatabaseIntent.MANAGEMENT_SUMMARY,
                confidence=min(0.97, 0.80 + mgmt_score * 0.05),
                reasoning=f"Management summary pattern match (score={mgmt_score})",
            )

        pattern_scores = {
            DatabaseIntent.OVERVIEW: count_matches(self.OVERVIEW_PATTERNS),
            DatabaseIntent.SCHEMA_INFO: count_matches(self.SCHEMA_PATTERNS),
            DatabaseIntent.SAMPLE: count_matches(self.SAMPLE_PATTERNS),
            DatabaseIntent.AGGREGATE: count_matches(self.AGGREGATE_PATTERNS),
            DatabaseIntent.TREND: count_matches(self.TREND_PATTERNS),
            DatabaseIntent.COMPARISON: count_matches(self.COMPARISON_PATTERNS),
            DatabaseIntent.FILTER: count_matches(self.FILTER_PATTERNS),
            DatabaseIntent.INSIGHT: count_matches(self.INSIGHT_PATTERNS),
            DatabaseIntent.LOOKUP: count_matches(self.LOOKUP_PATTERNS),
        }
        
        # Find best match
        best_intent = max(pattern_scores, key=pattern_scores.get)
        best_score = pattern_scores[best_intent]
        
        # Strong pattern match (score >= 2): return directly
        if best_score >= 2:
            return IntentClassification(
                intent=best_intent,
                confidence=min(0.95, 0.7 + best_score * 0.1),
                reasoning=f"Pattern match: {best_intent.value} (score={best_score})",
            )
        
        # Weak pattern match (score == 1): try LLM, fall back to weak match
        elif best_score == 1:
            llm_result = await self._llm_classify_intent(question, db_context)
            if llm_result:
                return llm_result
            # LLM failed, use weak pattern match
            return IntentClassification(
                intent=best_intent,
                confidence=0.6,
                reasoning=f"Weak pattern match: {best_intent.value}",
            )
        
        # No pattern match (score == 0): try LLM, fall back to GENERAL
        else:
            llm_result = await self._llm_classify_intent(question, db_context)
            if llm_result:
                return llm_result
            return IntentClassification(
                intent=DatabaseIntent.GENERAL,
                confidence=0.5,
                reasoning="No clear intent detected, using GENERAL",
            )
    
    async def _llm_classify_intent(
        self,
        question: str,
        db_context: DatabaseContext,
    ) -> Optional[IntentClassification]:
        """Use LLM for intent classification when patterns are unclear."""
        try:
            # Build context about available views
            view_summaries = []
            for view in db_context.views[:3]:  # Max 3 views
                desc = view.description or ""
                view_summaries.append(f"- {view.view_name}: {desc[:100]}")
            
            view_context = "\n".join(view_summaries) if view_summaries else "No view information available"
            
            prompt = f"""Classify the user's database query intent.

Available database views:
{view_context}

User question: "{question}"

Classify into ONE of these intents:
- OVERVIEW: User wants to understand what the view contains (e.g., "brief this", "what is this", "describe")
- SCHEMA_INFO: User wants to know the columns/fields (e.g., "what columns", "fields", "structure")
- SAMPLE: User wants to see example data (e.g., "show sample", "preview", "first 10 rows")
- AGGREGATE: User wants counts, totals, averages (e.g., "how many", "total", "average")
- TREND: User wants time-based analysis (e.g., "by month", "over time", "trend")
- COMPARISON: User wants to compare categories (e.g., "top 5", "compare", "ranking")
- FILTER: User wants filtered data (e.g., "show where", "only", "filter by")
- INSIGHT: User wants anomalies/issues (e.g., "anomalies", "problems", "unusual")
- LOOKUP: User wants a specific record by identifier (e.g., "find record for", "get details of", "look up by ID")
- GENERAL: Other data queries

Respond in JSON format:
{{"intent": "INTENT_NAME", "confidence": 0.0-1.0, "reasoning": "brief explanation"}}"""

            raw_response, _cost = await call_haiku(
                messages=[LLMMessage(role="user", content=prompt)],
                system="You are a database query intent classifier. Respond only with valid JSON.",
                max_tokens=150,
                temperature=0.1,
            )
            
            # Parse response
            content = raw_response.strip()
            # Extract JSON from potential markdown code blocks
            if "```" in content:
                content = re.search(r'\{[^}]+\}', content, re.DOTALL)
                content = content.group(0) if content else "{}"
            
            result = json.loads(content)
            intent_str = result.get("intent", "GENERAL").upper()
            
            # Map to enum
            intent_map = {
                "OVERVIEW": DatabaseIntent.OVERVIEW,
                "SCHEMA_INFO": DatabaseIntent.SCHEMA_INFO,
                "SAMPLE": DatabaseIntent.SAMPLE,
                "AGGREGATE": DatabaseIntent.AGGREGATE,
                "TREND": DatabaseIntent.TREND,
                "COMPARISON": DatabaseIntent.COMPARISON,
                "FILTER": DatabaseIntent.FILTER,
                "INSIGHT": DatabaseIntent.INSIGHT,
                "LOOKUP": DatabaseIntent.LOOKUP,
                "GENERAL": DatabaseIntent.GENERAL,
            }
            
            intent = intent_map.get(intent_str, DatabaseIntent.GENERAL)
            confidence = float(result.get("confidence", 0.7))
            reasoning = result.get("reasoning", "LLM classification")
            
            logger.info("llm_intent_classified", intent=intent.value, confidence=confidence)
            
            return IntentClassification(
                intent=intent,
                confidence=confidence,
                reasoning=f"LLM: {reasoning}",
            )
            
        except Exception as e:
            logger.warning("llm_intent_classification_failed", error=str(e))
            return None
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INTENT HANDLERS
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_overview(
        self,
        question: str,
        view: DBViewSource,
        columns: list[dict],
        examples: list[dict],
        row_count: int,
        intent: DatabaseIntent,
        start_time: float,
    ) -> DatabaseQueryResponsePayload:
        """
        Handle OVERVIEW and SCHEMA_INFO intents.
        Returns view metadata with LLM-generated natural language summary.
        No SQL execution needed.
        """
        execution_time_ms = int((time.time() - start_time) * 1000)
        
        # Build column info
        column_infos = []
        for col in columns:
            col_name = col.get("name", col.get("column_name", "unknown"))
            col_type = col.get("data_type", col.get("type", "unknown"))
            col_desc = col.get("description", col.get("semantic_description", ""))
            
            column_infos.append(ColumnInfo(
                name=col_name,
                data_type=col_type,
                description=col_desc,
                is_key=col.get("is_key", False) or col.get("is_primary_key", False),
            ))
        
        # Build example queries list
        example_query_texts = []
        for ex in examples[:5]:  # Max 5 examples
            if isinstance(ex, dict):
                q = ex.get("question", ex.get("nl", ""))
                if q:
                    example_query_texts.append(q)
            elif isinstance(ex, str):
                example_query_texts.append(ex)
        
        # Build view overview
        view_overview = ViewOverview(
            view_name=view.view_name,
            display_name=view.display_name,
            schema_name=view.schema_name,
            description=view.description or f"Database view: {view.display_name}",
            columns=column_infos,
            row_count=row_count or 0,
            department=view.allowed_departments[0] if view.allowed_departments else "GENERAL",
            example_queries=example_query_texts,
        )
        
        # Generate natural language summary using LLM
        answer = await self._generate_overview_answer(question, view_overview, intent)
        
        return DatabaseQueryResponsePayload(
            output_type=OutputType.OVERVIEW,
            intent=intent.value,
            confidence=0.95,
            answer=answer,
            summary_text=f"Overview of {view.display_name}",
            view_overview=view_overview,
            source_view=view.display_name,
            source_schema=view.schema_name,
            execution_time_ms=execution_time_ms,
            access_level=view.access_level,
        )
    
    async def _generate_overview_answer(
        self,
        question: str,
        overview: ViewOverview,
        intent: DatabaseIntent,
    ) -> str:
        """Generate natural language answer for overview/schema queries."""
        try:
            # Build column summary
            col_summary = []
            for col in overview.columns[:15]:  # Max 15 columns in summary
                desc_part = f" - {col.description}" if col.description else ""
                key_part = " (key)" if col.is_key else ""
                col_summary.append(f"  • **{col.name}** ({col.data_type}){key_part}{desc_part}")
            
            columns_text = "\n".join(col_summary) if col_summary else "  No column information available."
            
            # Build examples
            examples_text = ""
            if overview.example_queries:
                examples_text = "\n**Example questions you can ask:**\n" + "\n".join(
                    f"  - {q}" for q in overview.example_queries[:3]
                )
            
            # Build the prompt
            prompt = f"""Generate a helpful, concise overview response for a database view.

View Name: {overview.display_name}
Schema: {overview.schema_name}
Description: {overview.description}
Row Count: {overview.row_count:,}

Columns:
{columns_text}

User Question: "{question}"

Write a friendly, informative response that:
1. Explains what data this view contains
2. Highlights key columns and their purpose
3. Mentions the approximate data size
4. Suggests what kinds of questions the user can ask

Keep it concise (3-5 paragraphs). Use markdown formatting."""

            answer, _cost = await call_haiku(
                messages=[LLMMessage(role="user", content=prompt)],
                system="You are a helpful database assistant explaining view contents to users.",
                max_tokens=500,
                temperature=0.3,
            )
            
            answer = answer.strip()
            
            # Append examples if available
            if examples_text:
                answer += f"\n\n{examples_text}"
            
            return answer
            
        except Exception as e:
            logger.warning("overview_answer_generation_failed", error=str(e))
            # Fallback to simple template
            cols = ", ".join(c.name for c in overview.columns[:10])
            return (
                f"**{overview.display_name}** is a database view in the `{overview.schema_name}` schema.\n\n"
                f"{overview.description}\n\n"
                f"**Columns:** {cols}\n\n"
                f"**Records:** {overview.row_count:,} rows available for querying."
            )
    
    async def _handle_sample(
        self,
        question: str,
        view: DBViewSource,
        db_context: DatabaseContext,
        user_id: Optional[str],
        start_time: float,
    ) -> DatabaseQueryResponsePayload:
        """
        Handle SAMPLE intent.
        Executes simple SELECT TOP N without NL2SQL.
        """
        # Parse sample size from question
        sample_size = 10  # Default
        match = re.search(r'\b(\d+)\b', question)
        if match:
            parsed = int(match.group(1))
            if 1 <= parsed <= 100:
                sample_size = parsed
        
        # Simple SQL - no NL2SQL needed
        sql = f"SELECT TOP {sample_size} * FROM [{view.schema_name}].[{view.view_name}]"
        
        try:
            # Use view's connection_id for multi-connection support
            client = get_mssql_client(view.connection_id, self.db)
            rows = client.execute_query(sql, row_limit=sample_size)
            
            execution_time_ms = int((time.time() - start_time) * 1000)
            
            columns = list(rows[0].keys()) if rows else []
            
            # Generate friendly answer
            answer = (
                f"Here's a sample of **{len(rows)} records** from **{view.display_name}**.\n\n"
                f"The view contains columns: {', '.join(f'`{c}`' for c in columns[:10])}"
                + (f" and {len(columns) - 10} more." if len(columns) > 10 else ".")
            )
            
            # Log audit (non-blocking)
            await self._log_audit(
                user_id=user_id,
                view=view,
                question=question,
                sql=sql,
                row_count=len(rows),
                output_type=OutputType.TABULAR.value,
                duration_ms=execution_time_ms,
                success=True,
            )
            
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                intent=DatabaseIntent.SAMPLE.value,
                confidence=0.95,
                answer=answer,
                summary_text=f"Sample of {len(rows)} records from {view.display_name}",
                table_columns=columns,
                table_rows=self._serialize_rows(rows),
                sql_used=sql,
                sql_executed=sql,
                row_count=len(rows),
                source_view=view.display_name,
                source_schema=view.schema_name,
                execution_time_ms=execution_time_ms,
                access_level=view.access_level,
            )
            
        except MSSQLQueryError as e:
            execution_time_ms = int((time.time() - start_time) * 1000)
            logger.error("sample_query_failed", error=str(e))
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                answer=f"Failed to retrieve sample data: {str(e)}",
                error=str(e),
                source_view=view.display_name,
                execution_time_ms=execution_time_ms,
            )
    
    async def _handle_query(
        self,
        question: str,
        intent: DatabaseIntent,
        confidence: float,
        view: DBViewSource,
        db_context: DatabaseContext,
        columns: list[dict],
        examples: list[dict],
        row_limit: int,
        user_id: Optional[str],
        start_time: float,
        offset: int = 0,
        page_size: int = 100,
    ) -> DatabaseQueryResponsePayload:
        """
        Handle query intents that require NL2SQL.
        AGGREGATE, TREND, COMPARISON, FILTER, INSIGHT, LOOKUP, GENERAL
        
        Supports pagination via offset/page_size parameters.
        """
        sql_result = None  # Initialize before try block for exception handler
        
        # Check cache for cacheable intents
        cache_key = None
        if intent in self.CACHEABLE_INTENTS:
            cache_key = self._cache_key(view.id, question)
            cached = self._get_cached(cache_key)
            if cached:
                logger.info("cache_hit", view=view.view_name, question=question[:30])
                return cached
        
        try:
            # Generate SQL via NL2SQL
            sql_result = await self.nl2sql.translate(
                question=question,
                view_schema=view.schema_name,
                view_name=view.view_name,
                columns=columns,
                examples=examples,
                description=view.description or "",
                row_limit=row_limit,
            )
            
            sql = sql_result.sql
            
            # Execute query - use view's connection_id for multi-connection support
            client = get_mssql_client(view.connection_id, self.db)
            rows = client.execute_query(sql, row_limit=row_limit)
            
            # Store total count before pagination
            total_row_count = len(rows)
            
            # Apply pagination (slice rows)
            paged_rows = rows[offset: offset + page_size]
            
            execution_time_ms = int((time.time() - start_time) * 1000)
            
            # Classify output type based on full results (not paged)
            output_type = self._classify_output(intent, question, rows)
            
            # Format response with LLM (using paged rows)
            response = await self._format_query_response(
                output_type=output_type,
                intent=intent,
                confidence=confidence,
                question=question,
                rows=paged_rows,
                sql=sql,
                view=view,
                execution_time_ms=execution_time_ms,
            )
            
            # Add pagination metadata
            response.total_row_count = total_row_count
            response.offset = offset
            response.page_size = page_size
            response.total_pages = (total_row_count + page_size - 1) // page_size if page_size > 0 else 1
            response.column_types = self._detect_column_types(rows)
            
            # Add SQL explanation (L5.3)
            sql_explanation, sql_warning = await self._explain_sql(sql, question)
            response.sql_explanation = sql_explanation
            response.sql_warning = sql_warning
            
            # Log to audit (non-blocking) - log total, not paged
            audit_id = await self._log_audit(
                user_id=user_id,
                view=view,
                question=question,
                sql=sql,
                row_count=total_row_count,
                output_type=output_type.value,
                duration_ms=execution_time_ms,
                success=True,
            )
            
            response.audit_id = audit_id
            
            # Cache successful response for cacheable intents
            if cache_key:
                self._set_cached(cache_key, response)
            
            return response
            
        except UnsafeSQLError as e:
            logger.warning("unsafe_sql_generated", error=str(e), question=question[:50])
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                intent=intent.value,
                answer=f"I couldn't generate a safe query for your request. Please try rephrasing your question.",
                summary_text="Unable to generate safe query.",
                error=str(e),
                source_view=view.display_name,
                source_schema=view.schema_name,
            )
            
        except SQLGenerationError as e:
            logger.error("sql_generation_failed", error=str(e))
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                intent=intent.value,
                answer=f"I had trouble understanding your question. Could you please rephrase it?",
                summary_text="Query generation failed.",
                error=f"Query generation failed: {str(e)}",
                source_view=view.display_name,
                source_schema=view.schema_name,
            )
            
        except MSSQLQueryError as e:
            execution_time_ms = int((time.time() - start_time) * 1000)
            logger.error("mssql_query_failed", error=str(e))
            
            # Log failed query (non-blocking)
            await self._log_audit(
                user_id=user_id,
                view=view,
                question=question,
                sql=sql_result.sql if sql_result is not None else "",
                row_count=0,
                output_type=OutputType.TABULAR.value,
                duration_ms=execution_time_ms,
                success=False,
                error_message=str(e),
            )
            
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                intent=intent.value,
                answer=f"The query couldn't be executed. Database error: {str(e)}",
                summary_text="Query execution failed.",
                error=f"Database error: {str(e)}",
                source_view=view.display_name,
                source_schema=view.schema_name,
                execution_time_ms=execution_time_ms,
            )
            
        except Exception as e:
            logger.error("database_engine_error", error=str(e))
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                intent=intent.value,
                answer=f"An unexpected error occurred. Please try again.",
                summary_text="An unexpected error occurred.",
                error=str(e),
            )
    
    async def _format_query_response(
        self,
        output_type: OutputType,
        intent: DatabaseIntent,
        confidence: float,
        question: str,
        rows: list[dict],
        sql: str,
        view: DBViewSource,
        execution_time_ms: int,
    ) -> DatabaseQueryResponsePayload:
        """Format query results with LLM-generated natural language answer."""
        if not rows:
            return DatabaseQueryResponsePayload(
                output_type=OutputType.TABULAR,
                intent=intent.value,
                confidence=confidence,
                answer="No data found matching your query.",
                summary_text="No data found.",
                sql_used=sql,
                sql_executed=sql,
                row_count=0,
                source_view=view.display_name,
                source_schema=view.schema_name,
                execution_time_ms=execution_time_ms,
                access_level=view.access_level,
            )
        
        columns = list(rows[0].keys())
        
        # Build base response
        response = DatabaseQueryResponsePayload(
            output_type=output_type,
            intent=intent.value,
            confidence=confidence,
            sql_used=sql,
            sql_executed=sql,
            row_count=len(rows),
            source_view=view.display_name,
            source_schema=view.schema_name,
            execution_time_ms=execution_time_ms,
            access_level=view.access_level,
            table_columns=columns,
            table_rows=self._serialize_rows(rows),  # Already paged by caller
        )
        
        # Generate natural language answer
        answer = await self._generate_query_answer(question, rows, output_type, view)
        
        # ═══════════════════════════════════════════════════════════════════════
        # ENTERPRISE: NL2SQL Grounding Verification (Anti-Hallucination)
        # Verify that the generated answer is grounded in the actual SQL results
        # ═══════════════════════════════════════════════════════════════════════
        confidence_warning = None
        grounding_confidence = 1.0
        try:
            # Build source representation from actual SQL results
            data_summary = json.dumps(rows[:10], default=str, indent=2)[:2000]
            source_chunks = [
                {"text": f"SQL Query: {sql}\n\nResults ({len(rows)} rows):\n{data_summary}", "doc_name": view.display_name}
            ]
            
            grounding_result = await verify_response_grounding(
                response=answer,
                sources=source_chunks,
                use_llm=False,  # Use fast heuristic for database responses
            )
            
            grounding_confidence = grounding_result.confidence
            
            if not grounding_result.is_grounded or grounding_confidence < 0.5:
                logger.warning(
                    "database_grounding_low",
                    view=view.display_name,
                    confidence=grounding_confidence,
                    recommendation=grounding_result.recommendation,
                    hallucinated=grounding_result.hallucinated_facts[:2],
                )
                confidence_warning = (
                    f"⚠️ Low grounding confidence ({grounding_confidence:.0%}). "
                    f"This answer may contain information not directly from the query results. "
                    f"Please verify against the SQL output below."
                )
                # Prepend warning to answer
                answer = f"**{confidence_warning}**\n\n{answer}"
            else:
                logger.info(
                    "database_grounding_verified",
                    view=view.display_name,
                    confidence=grounding_confidence,
                    supported=grounding_result.supported_claims,
                )
        except Exception as grounding_err:
            logger.warning("database_grounding_check_failed", error=str(grounding_err))
        
        response.answer = answer
        response.summary_text = answer[:200] if len(answer) > 200 else answer
        response.confidence_warning = confidence_warning if confidence_warning else None
        response.grounding_confidence = grounding_confidence
        
        # Add type-specific formatting
        if output_type == OutputType.KPI:
            response = self._format_kpi(response, rows)
        elif output_type == OutputType.TREND_CHART:
            response = self._format_trend_chart(response, rows, columns)
        elif output_type == OutputType.COMPARISON:
            response = self._format_comparison(response, rows, columns)
        elif output_type == OutputType.INSIGHT:
            response = self._format_insight(response, rows, question)
        
        return response
    
    async def _generate_query_answer(
        self,
        question: str,
        rows: list[dict],
        output_type: OutputType,
        view: DBViewSource,
    ) -> str:
        """Generate natural language answer for query results using LLM."""
        try:
            # Prepare data summary
            row_count = len(rows)
            columns = list(rows[0].keys()) if rows else []
            
            # For TREND queries, use CSV format with more data
            if output_type == OutputType.TREND_CHART:
                data_repr = self._rows_to_csv(rows, max_rows=50)
                data_label = "Data (CSV format, up to 50 rows)"
                analysis_note = "Describe the trend direction, identify any peaks and troughs, and note the overall pattern."
            else:
                # Default: JSON with 20 rows, all columns
                sample_data = []
                for row in rows[:20]:
                    row_summary = {k: str(v)[:100] for k, v in row.items()}
                    sample_data.append(row_summary)
                data_repr = json.dumps(sample_data, indent=2, default=str)
                data_label = "Sample Data (first 20 rows)"
                analysis_note = "Highlight key findings from the data."
            
            # Build prompt
            prompt = f"""Generate a concise, natural language answer for a database query.

User Question: "{question}"
Data Source: {view.display_name}
Results: {row_count} rows returned
Columns: {', '.join(columns[:15])}

{data_label}:
{data_repr}

Write a helpful answer that:
1. Directly answers the user's question
2. {analysis_note}
3. Uses specific numbers from the results
4. Is conversational but professional

Keep it concise (2-4 sentences for simple queries, more for complex analysis).
Use markdown for formatting numbers and key terms."""

            raw_ans, _cost = await call_haiku(
                messages=[LLMMessage(role="user", content=prompt)],
                system="You are a helpful data analyst explaining query results. Be concise and accurate.",
                max_tokens=400,
                temperature=0.3,
            )
            
            return raw_ans.strip()
            
        except Exception as e:
            logger.warning("query_answer_generation_failed", error=str(e))
            # Fallback to simple template
            return f"Found **{len(rows):,}** records from **{view.display_name}**."
    
    @staticmethod
    def _rows_to_csv(rows: list[dict], max_rows: int = 50) -> str:
        """Convert rows to CSV string for compact LLM context."""
        buf = io.StringIO()
        if not rows:
            return ""
        writer = csv.DictWriter(buf, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows[:max_rows])
        return buf.getvalue()

    async def _handle_management_summary(
        self,
        question: str,
        view: "DBViewSource",
        db_context: DatabaseContext,
        columns: list[dict],
        user_id: Optional[str],
        start_time: float,
    ) -> DatabaseQueryResponsePayload:
        """
        Rich management dashboard summary — fully parallelised.

        All 5 SQL queries run concurrently via thread pool (SQLAlchemy pool-safe).
        Both Haiku calls run concurrently via asyncio.gather.
        Sections produced:
          1. Overall KPIs with MoM % change
          2. Week-on-week trend with totals row
          3. Cost-category breakdown (curr month hrs/rev + total hrs/rev)
          4. Delivery split with % of total revenue
          5. Top-10 external entities with medal emojis and effort column
          6. Haiku executive summary + recommended admin description
        """
        import functools

        view_name   = view.view_name
        schema_name = view.schema_name
        full_ref    = f"[{schema_name}].[{view_name}]"

        col_groups  = self._detect_column_groups(columns)
        fin_cols    = col_groups["financial"]
        eff_cols    = col_groups["effort"]
        dim_cols    = col_groups["dimension"]

        col_names_lower = {c["name"].lower(): c["name"] for c in columns}

        def col(fragment: str):
            # Exact match first, then substring — avoids ambiguous prefix hits
            if fragment in col_names_lower:
                return col_names_lower[fragment]
            for k, v in col_names_lower.items():
                if fragment in k:
                    return v
            return None

        def fmt_num(v, decimals: int = 2) -> str:
            try:
                f = float(v)
                return f"{f:,.{decimals}f}" if decimals else f"{int(f):,}"
            except (TypeError, ValueError):
                return str(v) if v not in (None, "NULL") else "—"

        def mom_change(cur, prev) -> str:
            try:
                c, p = float(cur or 0), float(prev or 0)
                if p == 0:
                    return ""
                pct = (c - p) / p * 100
                arrow = "▲" if pct >= 0 else "▼"
                return f"MoM: {arrow} {abs(pct):.1f}%"
            except (TypeError, ValueError):
                return ""

        # ── Column detection ────────────────────────────────────────────────
        week_pairs: list[tuple[str, str]] = []
        for i in range(1, 6):
            w_eff = col(f"week{i}")
            w_rev = col(f"w{i}_revenue") or col(f"week{i}_revenue")
            if w_eff and w_rev:
                week_pairs.append((w_eff, w_rev))

        rev_col      = col("total_revenue") or col("revenue") or (fin_cols[0]["name"] if fin_cols else None)
        cur_rev_col  = (col("current_month_revenue") or col("currentmonthrevenue")
                        or col("cur_month_rev") or col("cm_revenue"))
        prev_rev_col = (col("till_last_month_revenue") or col("tilllastmonthrevenue")
                        or col("prev_revenue") or col("last_month_revenue"))
        tot_punch    = (col("total_punched") or col("totalpunched")
                        or col("total_effort") or col("total_hours")
                        or (eff_cols[0]["name"] if eff_cols else None))
        cur_punch    = (col("current_month_punched") or col("currentmonthpunched")
                        or col("cur_month_effort") or col("current_month_effort")
                        or col("current_month_hours") or col("cm_hours") or col("cm_effort"))
        po_val_col   = col("po_value") or col("povalue") or col("po_val")
        dim_col_name = dim_cols[0]["name"] if dim_cols else None
        cat_col      = col("cost_category") or col("costcategory") or col("category")
        delivery_col = col("delivery")

        # ── Build all SQL strings upfront ───────────────────────────────────
        # Q1: KPIs
        agg_parts = ["COUNT(*) AS total_records"]
        if po_val_col:
            agg_parts.append(self._make_sum_expr(po_val_col, "total_po_value", columns))
        if rev_col:
            agg_parts.append(self._make_sum_expr(rev_col, "total_revenue", columns))
        if cur_rev_col:
            agg_parts.append(self._make_sum_expr(cur_rev_col, "cur_month_revenue", columns))
        if prev_rev_col:
            agg_parts.append(self._make_sum_expr(prev_rev_col, "prev_revenue", columns))
        if tot_punch:
            agg_parts.append(self._make_sum_expr(tot_punch, "total_punched", columns))
        if cur_punch:
            agg_parts.append(self._make_sum_expr(cur_punch, "cur_punched", columns))
        kpi_sql = f"SELECT {', '.join(agg_parts)} FROM {full_ref}"

        # Q2: Week-wise
        wk_sql = None
        if week_pairs:
            agg_wk = [
                f"{self._make_sum_expr(we, f'[{we}]', columns)}, "
                f"{self._make_sum_expr(wr, f'[{wr}]', columns)}"
                for we, wr in week_pairs
            ]
            wk_sql = f"SELECT {', '.join(agg_wk)} FROM {full_ref}"

        # Q3: Category breakdown
        cat_sql        = None
        cat_agg_spec: list[tuple[str, str, str, bool]] = []
        if cat_col and (rev_col or eff_cols):
            if cur_punch:
                cat_agg_spec.append((
                    self._make_sum_expr(cur_punch, "cur_month_hrs", columns),
                    "cur_month_hrs", "Curr Month Hrs", False,
                ))
            if cur_rev_col:
                cat_agg_spec.append((
                    self._make_sum_expr(cur_rev_col, "cur_month_rev", columns),
                    "cur_month_rev", "Curr Month Revenue", True,
                ))
            if tot_punch:
                cat_agg_spec.append((
                    self._make_sum_expr(tot_punch, "total_hrs", columns),
                    "total_hrs", "Total Hrs", False,
                ))
            if rev_col:
                cat_agg_spec.append((
                    self._make_sum_expr(rev_col, "total_rev", columns),
                    "total_rev", "Total Revenue", True,
                ))
            elif eff_cols:
                cat_agg_spec.append((
                    self._make_sum_expr(eff_cols[0]["name"], "total_effort", columns),
                    "total_effort", "Total Effort", False,
                ))
            if cat_agg_spec:
                sql_aggs    = [s[0] for s in cat_agg_spec]
                alias_info  = [(s[1], s[2], s[3]) for s in cat_agg_spec]
                order_alias = next((a[0] for a in alias_info if a[0] == "total_rev"), alias_info[0][0])
                cat_sql = (
                    f"SELECT TOP 10 [{cat_col}], {', '.join(sql_aggs)} "
                    f"FROM {full_ref} GROUP BY [{cat_col}] ORDER BY {order_alias} DESC"
                )

        # Q4: Delivery
        del_sql = None
        if delivery_col and rev_col:
            del_sql = (
                f"SELECT TOP 5 [{delivery_col}], "
                f"{self._make_sum_expr(rev_col, 'revenue', columns)}, "
                f"COUNT(*) AS records "
                f"FROM {full_ref} GROUP BY [{delivery_col}] ORDER BY revenue DESC"
            )

        # Q5: Top-10 — order by revenue DESC, then effort DESC as fallback
        top_sql          = None
        include_effort   = False
        if dim_col_name and rev_col:
            include_effort = bool(tot_punch)
            top_agg_parts  = [self._make_sum_expr(rev_col, "revenue", columns)]
            if include_effort:
                top_agg_parts.append(self._make_sum_expr(tot_punch, "total_effort", columns))
            order_clause = "revenue DESC" + (", total_effort DESC" if include_effort else "")
            top_sql = (
                f"SELECT TOP 10 [{dim_col_name}], {', '.join(top_agg_parts)} "
                f"FROM {full_ref} GROUP BY [{dim_col_name}] ORDER BY {order_clause}"
            )
        elif dim_col_name and tot_punch:
            # No revenue column — rank by effort only
            include_effort = True
            top_sql = (
                f"SELECT TOP 10 [{dim_col_name}], "
                f"{self._make_sum_expr(tot_punch, 'total_effort', columns)} "
                f"FROM {full_ref} GROUP BY [{dim_col_name}] ORDER BY total_effort DESC"
            )

        # ── Run all SQL queries concurrently in thread pool ──────────────────
        # SQLAlchemy QueuePool is thread-safe; each execute_query checks out
        # its own connection from the pool.
        errors:        list[str] = []
        kpi_rows:      list[dict] = []
        wk_rows:       list[dict] = []
        cat_rows:      list[dict] = []
        del_rows:      list[dict] = []
        top_rows_raw:  list[dict] = []

        try:
            client = get_mssql_client(view.connection_id, self.db)
            loop   = asyncio.get_running_loop()

            def _run(sql: str, limit: int) -> list[dict]:
                return client.execute_query(sql, row_limit=limit)

            # Build task list — only include queries that have SQL
            query_plan: list[tuple[str, str, int]] = [("kpi", kpi_sql, 1)]
            if wk_sql:
                query_plan.append(("wk", wk_sql, 1))
            if cat_sql:
                query_plan.append(("cat", cat_sql, 10))
            if del_sql:
                query_plan.append(("del", del_sql, 5))
            if top_sql:
                query_plan.append(("top", top_sql, 10))

            tasks = [
                loop.run_in_executor(None, functools.partial(_run, sql, limit))
                for _, sql, limit in query_plan
            ]
            raw_results = await asyncio.gather(*tasks, return_exceptions=True)

            result_map: dict[str, list[dict]] = {}
            for (key, _, _), res in zip(query_plan, raw_results):
                if isinstance(res, Exception):
                    errors.append(f"{key}: {res}")
                    result_map[key] = []
                else:
                    result_map[key] = res

            kpi_rows     = result_map.get("kpi", [])
            wk_rows      = result_map.get("wk", [])
            cat_rows     = result_map.get("cat", [])
            del_rows     = result_map.get("del", [])
            top_rows_raw = result_map.get("top", [])

        except Exception as exc:
            errors.append(f"Database error: {exc}")

        # ── Process results ──────────────────────────────────────────────────
        kpi_items: list[KPIItem] = []
        total_records: int       = 0

        sec_kpi:      list[str] = []
        sec_weekwise: list[str] = []
        sec_category: list[str] = []
        sec_delivery: list[str] = []
        sec_top10:    list[str] = []

        top10_rows:    list[dict] = []
        top10_columns: list[str]  = []

        # Process Q1 — KPIs
        if kpi_rows:
            r = kpi_rows[0]
            total_records = int(r.get("total_records", 0) or 0)
            sec_kpi.append("| Metric | Value | Change |")
            sec_kpi.append("|--------|-------|--------|")
            kpi_items.append(KPIItem(label="Total Records", value=fmt_num(total_records, 0)))
            sec_kpi.append(f"| Total Records | **{fmt_num(total_records, 0)}** | — |")
            if r.get("total_po_value") is not None:
                v = r["total_po_value"]
                kpi_items.append(KPIItem(label="Total PO Value", value=f"₹{fmt_num(v)}"))
                sec_kpi.append(f"| Total PO Value | **₹{fmt_num(v)}** | — |")
            if r.get("total_revenue") is not None:
                v = r["total_revenue"]
                kpi_items.append(KPIItem(label="Total Revenue", value=f"₹{fmt_num(v)}"))
                sec_kpi.append(f"| Total Revenue | **₹{fmt_num(v)}** | — |")
            if r.get("cur_month_revenue") is not None:
                v = r["cur_month_revenue"]
                change = mom_change(v, r.get("prev_revenue"))
                kpi_items.append(KPIItem(label="Current Month Revenue", value=f"₹{fmt_num(v)}", delta=change or None))
                sec_kpi.append(f"| Current Month Revenue | **₹{fmt_num(v)}** | {change or '—'} |")
            if r.get("prev_revenue") is not None:
                v = r["prev_revenue"]
                kpi_items.append(KPIItem(label="Till Last Month Revenue", value=f"₹{fmt_num(v)}"))
                sec_kpi.append(f"| Till Last Month Revenue | **₹{fmt_num(v)}** | — |")
            if r.get("total_punched") is not None:
                v = r["total_punched"]
                kpi_items.append(KPIItem(label="Total Punched Effort", value=fmt_num(v)))
                sec_kpi.append(f"| Total Punched Effort | **{fmt_num(v)}** | — |")
            if r.get("cur_punched") is not None:
                v = r["cur_punched"]
                change = mom_change(v, r.get("total_punched"))
                kpi_items.append(KPIItem(label="Current Month Punched", value=fmt_num(v), delta=change or None))
                sec_kpi.append(f"| Current Month Punched | **{fmt_num(v)}** | {change or '—'} |")

        # Process Q2 — Week-wise
        if wk_rows and week_pairs:
            r = wk_rows[0]
            sec_weekwise.append("| Week | Effort (hrs) | Revenue |")
            sec_weekwise.append("|------|-------------|---------|")
            total_wk_eff, total_wk_rev = 0.0, 0.0
            for w_eff_col, w_rev_col in week_pairs:
                eff_v = r.get(w_eff_col)
                rev_v = r.get(w_rev_col)
                try:
                    total_wk_eff += float(eff_v or 0)
                    total_wk_rev += float(rev_v or 0)
                except (TypeError, ValueError):
                    pass
                sec_weekwise.append(
                    f"| {w_eff_col.upper().replace('_', ' ')} | {fmt_num(eff_v)} | ₹{fmt_num(rev_v)} |"
                )
            sec_weekwise.append(
                f"| **TOTAL** | **{fmt_num(total_wk_eff)}** | **₹{fmt_num(total_wk_rev)}** |"
            )

        # Process Q3 — Category
        if cat_rows and cat_agg_spec:
            alias_info = [(s[1], s[2], s[3]) for s in cat_agg_spec]
            col_headers = [cat_col] + [a[1] for a in alias_info]
            sec_category.append("| " + " | ".join(col_headers) + " |")
            sec_category.append("|" + "|".join("---" for _ in col_headers) + "|")
            for row in cat_rows:
                vals = [str(row.get(cat_col) or "—")]
                for alias, header, is_rev in alias_info:
                    v = row.get(alias)
                    vals.append(f"₹{fmt_num(v)}" if is_rev else fmt_num(v, 0))
                sec_category.append("| " + " | ".join(vals) + " |")

        # Process Q4 — Delivery
        if del_rows and delivery_col:
            total_del_rev  = sum(float(row.get("revenue") or 0) for row in del_rows)
            total_del_recs = sum(int(row.get("records") or 0) for row in del_rows)
            revenue_available = total_del_rev > 0
            pct_header = "% Revenue" if revenue_available else "% Records"
            sec_delivery.append(f"| Delivery | Revenue | {pct_header} | Records |")
            sec_delivery.append("|----------|---------|------------|---------|")
            for row in del_rows:
                rev_v = row.get("revenue")
                cnt   = int(row.get("records") or 0)
                if revenue_available:
                    pct_str = f"{float(rev_v or 0) / total_del_rev * 100:.0f}%"
                elif total_del_recs > 0:
                    pct_str = f"{cnt / total_del_recs * 100:.0f}%"
                else:
                    pct_str = "—"
                sec_delivery.append(
                    f"| {row.get(delivery_col, '—')} | ₹{fmt_num(rev_v)} | {pct_str} | {fmt_num(cnt, 0)} |"
                )

        # Process Q5 — Top-10
        if top_rows_raw and dim_col_name:
            top10_columns = (
                [dim_col_name, "revenue", "total_effort"]
                if include_effort else [dim_col_name, "revenue"]
            )
            top10_rows = self._serialize_rows(top_rows_raw)
            medals = ["🥇", "🥈", "🥉"]
            if include_effort:
                sec_top10.append(f"| # | {dim_col_name} | Revenue | Total Effort |")
                sec_top10.append("|---|" + "-" * (len(dim_col_name) + 2) + "|---------|--------------|")
                for i, row in enumerate(top_rows_raw):
                    rank = medals[i] if i < 3 else f"{i + 1}."
                    sec_top10.append(
                        f"| {rank} | {row.get(dim_col_name, '—')} "
                        f"| ₹{fmt_num(row.get('revenue'))} "
                        f"| {fmt_num(row.get('total_effort'))} |"
                    )
            else:
                sec_top10.append(f"| # | {dim_col_name} | Revenue |")
                sec_top10.append("|---|" + "-" * (len(dim_col_name) + 2) + "|---------|")
                for i, row in enumerate(top_rows_raw):
                    rank = medals[i] if i < 3 else f"{i + 1}."
                    sec_top10.append(
                        f"| {rank} | {row.get(dim_col_name, '—')} "
                        f"| ₹{fmt_num(row.get('revenue'))} |"
                    )

        execution_time_ms = int((time.time() - start_time) * 1000)

        # ── Build Haiku prompts ──────────────────────────────────────────────
        narrative_ctx_lines = []
        for kpi in kpi_items[:8]:
            line = f"- {kpi.label}: {kpi.value}"
            if kpi.delta:
                line += f" ({kpi.delta})"
            narrative_ctx_lines.append(line)
        if top10_rows:
            top3 = ", ".join(str(r.get(top10_columns[0], "")) for r in top10_rows[:3])
            narrative_ctx_lines.append("")
            narrative_ctx_lines.append(f"Top 3 performers: {top3}")
        narrative_ctx = "\n".join(narrative_ctx_lines)

        exec_prompt = (
            f"Write a 2-3 sentence executive summary for this management dashboard.\n\n"
            f"View: {view.display_name}\n"
            f"{narrative_ctx}\n\n"
            f"Be sharp, factual. Highlight biggest revenue with MoM trend and top performer. "
            f"Bold key numbers. No bullet points."
        )
        col_sample   = ", ".join(c["name"] for c in columns[:20])
        admin_prompt = (
            f"Write a 2-3 sentence admin description for the database view '{view.display_name}'.\n"
            f"Columns: {col_sample}\n"
            f"Total records: {total_records:,}\n\n"
            f"Describe business purpose and key metrics. Professional tone, no bullet points."
        )

        # ── Run both Haiku calls concurrently ───────────────────────────────
        async def _exec_summary():
            try:
                text_out, _ = await call_haiku(
                    messages=[LLMMessage(role="user", content=exec_prompt)],
                    system="You write crisp executive-level data summaries. One paragraph, no bullets.",
                    max_tokens=150,
                    temperature=0.4,
                )
                return text_out.strip()
            except Exception:
                return f"Management summary for **{view.display_name}** — {total_records:,} records analysed."

        async def _admin_desc():
            try:
                text_out, _ = await call_haiku(
                    messages=[LLMMessage(role="user", content=admin_prompt)],
                    system="You write concise database view descriptions for enterprise admin portals.",
                    max_tokens=120,
                    temperature=0.3,
                )
                return text_out.strip()
            except Exception:
                return ""

        narrative, admin_desc = await asyncio.gather(_exec_summary(), _admin_desc())

        # ── Assemble full markdown dashboard ──────────────────────────────
        display_name = view.display_name or view_name
        parts = [f"## 📊 {display_name} — Current Month Dashboard\n", narrative, ""]

        if sec_kpi:
            parts += ["---", "### 💰 Key Performance Indicators", ""] + sec_kpi + [""]
        if sec_weekwise:
            parts += ["---", "### 📅 Week-on-Week Trend", ""] + sec_weekwise + [""]
        if sec_category:
            parts += ["---", "### 🏷 Cost Category Breakdown", ""] + sec_category + [""]
        if sec_delivery:
            parts += ["---", "### 🚚 Delivery Split", ""] + sec_delivery + [""]
        if sec_top10:
            parts += ["---", f"### 🏆 Top {dim_col_name or 'Entries'}", ""] + sec_top10 + [""]
        if admin_desc:
            parts += ["---", "### 📝 Recommended Admin Description", "", f"> {admin_desc}", ""]
        # Data-quality warning when all revenue columns return 0
        kpi_r = kpi_rows[0] if kpi_rows else {}
        rev_zero = (
            rev_col is not None and
            float(kpi_r.get("total_revenue") or 0) == 0 and
            float(kpi_r.get("cur_month_revenue") or 0) == 0
        )
        if rev_zero:
            parts.append(
                "\n> ℹ️ **Revenue columns returned 0.** Possible causes: "
                "(1) revenue data not yet populated for this period, "
                "(2) column values stored as formatted strings (e.g. `\"2,00,000\"`) — "
                "update the view's column metadata type to `varchar` so TRY_CAST applies, "
                "(3) the view filters to a date range with no billed amounts."
            )

        if errors:
            parts.append(f"\n> ⚠ Partial data — some queries failed: {'; '.join(errors[:3])}")

        parts.append(f"\n*{total_records:,} records · executed in {execution_time_ms} ms · {display_name}*")

        full_answer = "\n".join(parts)

        logger.info(
            "management_summary_complete",
            view=view_name,
            kpi_count=len(kpi_items),
            top10_count=len(top10_rows),
            errors=errors,
            execution_time_ms=execution_time_ms,
        )

        return DatabaseQueryResponsePayload(
            output_type=OutputType.MANAGEMENT_SUMMARY,
            intent=DatabaseIntent.MANAGEMENT_SUMMARY.value,
            confidence=0.92,
            answer=full_answer,
            summary_text=f"Management summary of {display_name}",
            kpis=kpi_items,
            table_rows=top10_rows,
            table_columns=top10_columns,
            row_count=total_records,
            source_view=display_name,
            source_schema=schema_name,
            execution_time_ms=execution_time_ms,
            access_level=view.access_level,
        )


    @staticmethod
    def _serialize_rows(rows: list[dict]) -> list[dict]:
        """Convert SQL result rows to JSON-serializable dicts."""
        import decimal, datetime as dt
        def _val(v):
            if isinstance(v, decimal.Decimal):
                return float(v)
            if isinstance(v, (dt.datetime, dt.date)):
                return v.isoformat()
            if isinstance(v, bytes):
                return v.decode("utf-8", errors="replace")
            return v
        return [{k: _val(v) for k, v in row.items()} for row in rows]

    def _select_best_view(self, question: str, context: DatabaseContext) -> int:
        """
        Select the best matching view for the question.
        
        Simple keyword matching - could be enhanced with embeddings.
        """
        if len(context.views) == 1:
            return 0
        
        question_lower = question.lower()
        scores = []
        
        for view in context.views:
            score = 0
            
            # Match view name
            if view.view_name.lower() in question_lower:
                score += 10
            
            # Match display name
            if view.display_name and view.display_name.lower() in question_lower:
                score += 8
            
            # Match description words
            if view.description:
                desc = view.description.lower()
                words = set(question_lower.split())
                desc_words = set(desc.split())
                score += len(words & desc_words)
            
            # Match keywords
            if view.keywords:
                for kw in view.keywords:
                    if kw.lower() in question_lower:
                        score += 3
            
            scores.append(score)
        
        return scores.index(max(scores))
    

    # ── Numeric / varchar type sets used by _make_sum_expr ───────────────────
    _NUMERIC_TYPES = frozenset({
        "int", "bigint", "smallint", "tinyint",
        "float", "real", "decimal", "numeric",
        "money", "smallmoney",
    })
    _VARCHAR_TYPES = frozenset({
        "varchar", "nvarchar", "char", "nchar", "text", "ntext",
    })

    @classmethod
    def _make_sum_expr(
        cls,
        col_name: str,
        alias: str,
        columns_meta: list[dict],
    ) -> str:
        """
        Build a type-aware SUM SQL expression.

        Decision matrix (based on column data_type in EAIP metadata):
          • Numeric types (int, decimal, money…)
              → ISNULL(SUM([col]), 0) AS alias
          • Varchar/text types or unknown
              → ISNULL(SUM(TRY_CAST(REPLACE([col], ',', '') AS DECIMAL(18,2))), 0) AS alias
              The REPLACE strips Indian/Western comma formatting ("2,00,000", "2,000,000").
              TRY_CAST returns NULL for non-numeric strings ("NULL", "N/A") — those are
              excluded from the SUM.  ISNULL ensures the aggregate is 0, not NULL.

        This means the engine handles all data format variations without DB changes.
        """
        dtype = ""
        col_lower = col_name.lower()
        for c in columns_meta:
            if (c.get("name") or "").lower() == col_lower:
                dtype = (c.get("data_type") or "").lower().split("(")[0].strip()
                break

        if dtype in cls._NUMERIC_TYPES:
            return f"ISNULL(SUM([{col_name}]), 0) AS {alias}"
        else:
            # varchar, unknown, or any type not in _NUMERIC_TYPES
            stripped = f"REPLACE([{col_name}], ',', '')"
            return f"ISNULL(SUM(TRY_CAST({stripped} AS DECIMAL(18,2))), 0) AS {alias}"

    # ── Financial column name fragments used for auto-detection ──────────────
    _FINANCIAL_FRAGMENTS = (
        "revenue", "revenu", "amount", "value", "povalue", "cost", "salary",
        "income", "profit", "loss", "budget", "expense", "fee", "charge",
        "payment", "billing", "invoice", "total", "sum", "earned", "paid",
    )
    _EFFORT_FRAGMENTS = ("effort", "punch", "hour", "days", "duration", "count")
    _DIMENSION_FRAGMENTS = (
        "code", "name", "client", "bank", "customer", "vendor", "partner",
        "department", "region", "product", "category", "type", "status",
    )

    @classmethod
    def _detect_column_groups(cls, columns: list[dict]) -> dict:
        """
        Auto-detect column groups by name patterns.
        Returns {"financial": [...], "effort": [...], "dimension": [...]}.
        """
        financial, effort, dimension, other = [], [], [], []
        for col in columns:
            name_lower = col.get("name", "").lower()
            dtype = col.get("data_type", "").lower()
            is_numeric = any(t in dtype for t in ("int", "float", "decimal", "numeric", "money", "real"))

            if any(f in name_lower for f in cls._FINANCIAL_FRAGMENTS) and is_numeric:
                financial.append(col)
            elif any(f in name_lower for f in cls._EFFORT_FRAGMENTS) and is_numeric:
                effort.append(col)
            elif any(f in name_lower for f in cls._DIMENSION_FRAGMENTS):
                dimension.append(col)
            elif is_numeric:
                other.append(col)

        return {"financial": financial, "effort": effort, "dimension": dimension, "other": other}

    def _check_access(
        self,
        view: DBViewSource,
        department: Optional[str],
        access_level: str,
    ) -> bool:
        """Check if user has access to the view."""
        # Check department
        if department and view.allowed_departments:
            if department not in view.allowed_departments:
                return False
        
        # Check access level
        # Default view_level to 1 (open) so misconfigured views don't block everyone.
        # Default user_level to 4 (admin) so unrecognised user roles get full access.
        level_order = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}
        user_level = level_order.get(access_level, 4)
        view_level = level_order.get(view.access_level, 1)

        return user_level >= view_level
    
    def _classify_output(
        self,
        intent: DatabaseIntent,
        question: str,
        rows: list[dict],
    ) -> OutputType:
        """Classify output type based on intent and result shape."""
        if not rows:
            return OutputType.TABULAR
        
        row_count = len(rows)
        col_count = len(rows[0]) if rows else 0
        columns = list(rows[0].keys()) if rows else []
        columns_lower = [c.lower() for c in columns]
        
        # Single aggregate value → KPI (only for aggregate/general intents)
        # FILTER and LOOKUP with one row should remain TABULAR
        kpi_intents = {DatabaseIntent.AGGREGATE, DatabaseIntent.GENERAL}
        if row_count == 1 and col_count <= 3 and intent in kpi_intents:
            return OutputType.KPI
        
        # Time columns detected → TREND_CHART
        time_keywords = ["date", "month", "year", "week", "day", "time", "period"]
        has_time_col = any(
            any(tk in col for tk in time_keywords)
            for col in columns_lower
        )
        if has_time_col and intent in [DatabaseIntent.TREND, DatabaseIntent.AGGREGATE]:
            return OutputType.TREND_CHART
        
        # Top N / comparison → COMPARISON
        if intent == DatabaseIntent.COMPARISON or "top" in question.lower():
            return OutputType.COMPARISON
        
        # Anomaly/insight questions → INSIGHT
        if intent == DatabaseIntent.INSIGHT:
            return OutputType.INSIGHT
        
        return OutputType.TABULAR
    
    def _format_kpi(
        self,
        response: DatabaseQueryResponsePayload,
        rows: list[dict],
    ) -> DatabaseQueryResponsePayload:
        """Format as KPI metrics."""
        if not rows:
            return response
        
        row = rows[0]
        kpis = []
        
        for col, value in row.items():
            # Format value
            if isinstance(value, (int, float)):
                if value >= 1_000_000:
                    formatted = f"{value/1_000_000:.1f}M"
                elif value >= 1_000:
                    formatted = f"{value/1_000:.1f}K"
                else:
                    formatted = f"{value:,.2f}" if isinstance(value, float) else f"{value:,}"
            else:
                formatted = str(value) if value else "N/A"
            
            kpis.append(KPIItem(
                label=col.replace("_", " ").title(),
                value=formatted,
            ))
        
        response.kpis = kpis
        response.summary_text = f"Found {len(kpis)} metric(s) from {response.source_view}."
        
        return response
    
    def _format_trend_chart(
        self,
        response: DatabaseQueryResponsePayload,
        rows: list[dict],
        columns: list[str],
    ) -> DatabaseQueryResponsePayload:
        """Format as trend chart with time series."""
        if not rows:
            return response
        
        # Find time column
        time_keywords = ["date", "month", "year", "week", "day", "time", "period"]
        time_col = None
        for col in columns:
            if any(tk in col.lower() for tk in time_keywords):
                time_col = col
                break
        
        if not time_col:
            time_col = columns[0]  # Fallback to first column
        
        # Find numeric columns for data
        numeric_cols = [
            col for col in columns
            if col != time_col and isinstance(rows[0].get(col), (int, float))
        ]
        
        if not numeric_cols:
            numeric_cols = [col for col in columns if col != time_col][:1]
        
        # Build chart config
        labels = [str(row.get(time_col, "")) for row in rows]
        datasets = []
        
        colors = ["#3b82f6", "#22c55e", "#f59e0b", "#ef4444", "#8b5cf6"]
        
        for i, col in enumerate(numeric_cols[:5]):  # Max 5 datasets
            data = [row.get(col, 0) for row in rows]
            datasets.append({
                "label": col.replace("_", " ").title(),
                "data": data,
                "borderColor": colors[i % len(colors)],
                "backgroundColor": colors[i % len(colors)] + "40",  # 25% opacity
            })
        
        response.chart_config = ChartConfig(
            type="line",
            labels=labels,
            datasets=datasets,
        )
        
        response.summary_text = (
            f"Showing {len(rows)} data points over time from {response.source_view}."
        )
        
        return response
    
    def _format_comparison(
        self,
        response: DatabaseQueryResponsePayload,
        rows: list[dict],
        columns: list[str],
    ) -> DatabaseQueryResponsePayload:
        """Format as comparison bar chart."""
        if not rows:
            return response
        
        # First column as labels, rest as values
        label_col = columns[0]
        value_cols = [
            col for col in columns[1:]
            if isinstance(rows[0].get(col), (int, float))
        ]
        
        if not value_cols:
            value_cols = columns[1:2] if len(columns) > 1 else columns[:1]
        
        labels = [str(row.get(label_col, "")) for row in rows[:20]]  # Max 20 categories
        datasets = []
        
        colors = ["#3b82f6", "#22c55e", "#f59e0b", "#ef4444", "#8b5cf6"]
        
        for i, col in enumerate(value_cols[:3]):  # Max 3 datasets
            data = [row.get(col, 0) for row in rows[:20]]
            datasets.append({
                "label": col.replace("_", " ").title(),
                "data": data,
                "backgroundColor": colors[i % len(colors)],
            })
        
        response.chart_config = ChartConfig(
            type="bar",
            labels=labels,
            datasets=datasets,
        )
        
        response.summary_text = (
            f"Comparing {len(rows)} items by {', '.join(value_cols)} "
            f"from {response.source_view}."
        )
        
        return response
    
    def _format_insight(
        self,
        response: DatabaseQueryResponsePayload,
        rows: list[dict],
        question: str,
    ) -> DatabaseQueryResponsePayload:
        """Format with insight callouts using IQR-based outlier detection."""
        response.summary_text = f"Found {len(rows)} records that may require attention."
        
        # Generate insights based on data patterns 
        insights = []
        
        if rows:
            # Look for numeric columns to analyze
            first_row = rows[0]
            for col, val in first_row.items():
                if isinstance(val, (int, float)):
                    col_insights = self._detect_outliers(col, [r.get(col) for r in rows])
                    insights.extend(col_insights)
        
        if not insights:
            insights.append("No significant anomalies detected in the data.")
        
        response.insights = insights[:5]  # Max 5 insights
        
        return response
    
    def _detect_outliers(self, col: str, values: list) -> list[str]:
        """Detect outliers using IQR method."""
        findings = []
        numeric = [v for v in values if isinstance(v, (int, float))]
        if len(numeric) < 4:
            return findings
        
        try:
            mean = statistics.mean(numeric)
            stdev = statistics.stdev(numeric) if len(numeric) > 1 else 0
            sorted_vals = sorted(numeric)
            q1 = sorted_vals[len(sorted_vals) // 4]
            q3 = sorted_vals[(3 * len(sorted_vals)) // 4]
            iqr = q3 - q1
            lower_fence = q1 - 1.5 * iqr
            upper_fence = q3 + 1.5 * iqr
            
            outliers_high = [v for v in numeric if v > upper_fence]
            outliers_low = [v for v in numeric if v < lower_fence]
            
            if outliers_high:
                findings.append(
                    f"⚠️ `{col}`: {len(outliers_high)} high outlier(s) detected "
                    f"(above {upper_fence:,.1f}; mean={mean:,.1f}, σ={stdev:,.1f})"
                )
            if outliers_low:
                findings.append(
                    f"⚠️ `{col}`: {len(outliers_low)} low outlier(s) detected "
                    f"(below {lower_fence:,.1f}; mean={mean:,.1f}, σ={stdev:,.1f})"
                )
        except (statistics.StatisticsError, ZeroDivisionError):
            pass  # Skip columns with insufficient data
        
        return findings
    

    
    @staticmethod
    def _detect_column_types(rows: list[dict]) -> dict[str, str]:
        """Detect column data types from sample rows."""
        if not rows:
            return {}
        
        type_map = {}
        first_row = rows[0]
        
        for col, val in first_row.items():
            if val is None:
                # Check other rows for non-null value
                for row in rows[1:10]:
                    if row.get(col) is not None:
                        val = row[col]
                        break
            
            if val is None:
                type_map[col] = "unknown"
            elif isinstance(val, bool):
                type_map[col] = "boolean"
            elif isinstance(val, int):
                type_map[col] = "integer"
            elif isinstance(val, float):
                type_map[col] = "number"
            elif isinstance(val, (datetime, date)):
                type_map[col] = "datetime"
            elif isinstance(val, Decimal):
                type_map[col] = "decimal"
            else:
                type_map[col] = "string"
        
        return type_map
    
    # ═══════════════════════════════════════════════════════════════════════════
    # SQL EXPLAINER (L5.3)
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _explain_sql(
        self,
        sql: str,
        question: str,
    ) -> tuple[str, Optional[str]]:
        """
        Generate a plain-English explanation of the SQL and any performance warnings.
        
        Args:
            sql: The SQL query to explain
            question: Original user question for context
            
        Returns:
            Tuple of (explanation, warning_or_None)
        """
        # Check cache first
        cache = get_cache("sql_explain")
        cached = cache.get(sql=sql)
        if cached:
            return cached["explanation"], cached.get("warning")
        
        # Quick scan for obvious warnings (no LLM needed)
        warning = self._detect_sql_warnings(sql)
        
        try:
            prompt = f"""Explain this SQL query in plain English for a non-technical user.

Original question: "{question}"

SQL:
{sql}

Write a 1-2 sentence plain English explanation of what the query does.
Focus on: what data is being retrieved, any filters applied, and how results are organized.
Be concise and user-friendly."""

            explanation, _cost = await call_haiku(
                messages=[LLMMessage(role="user", content=prompt)],
                system="You explain SQL queries in plain English. Be brief and accurate. Do not include technical SQL terms.",
                max_tokens=150,
                temperature=0.1,
            )
            
            explanation = explanation.strip()
            
            # Cache the result
            cache.set(
                {"explanation": explanation, "warning": warning},
                ttl=1800,  # 30 minutes
                sql=sql,
            )
            
            return explanation, warning
            
        except Exception as e:
            logger.warning("sql_explanation_failed", error=str(e))
            return "This query retrieves data from the database.", warning
    
    @staticmethod
    def _detect_sql_warnings(sql: str) -> Optional[str]:
        """
        Detect potential performance issues in SQL.
        Returns warning message or None.
        """
        sql_upper = sql.upper()
        warnings = []
        
        # SELECT * without WHERE
        if "SELECT *" in sql_upper and "WHERE" not in sql_upper:
            warnings.append("returns all columns and rows")
        elif "SELECT *" in sql_upper:
            warnings.append("returns all columns")
        
        # No WHERE clause on large table scans
        if "WHERE" not in sql_upper and "TOP" not in sql_upper and "LIMIT" not in sql_upper:
            warnings.append("no filter applied")
        
        # Multiple JOINs
        join_count = sql_upper.count(" JOIN ")
        if join_count >= 3:
            warnings.append(f"joins {join_count} tables")
        
        # Subqueries
        if sql_upper.count("SELECT") > 1:
            warnings.append("contains subqueries")
        
        # DISTINCT on many columns
        if "DISTINCT" in sql_upper:
            warnings.append("removes duplicates (may be slow)")
        
        # ORDER BY without TOP/LIMIT
        if "ORDER BY" in sql_upper and "TOP" not in sql_upper and "LIMIT" not in sql_upper:
            warnings.append("sorts full result set")
        
        if warnings:
            return f"⚠️ This query {', '.join(warnings)} — may be slower on large datasets."
        
        return None
    
    # ═══════════════════════════════════════════════════════════════════════════
    # CACHING
    # ═══════════════════════════════════════════════════════════════════════════
    
    # Intents that are safe to cache (stable data)
    CACHEABLE_INTENTS = {
        DatabaseIntent.AGGREGATE, DatabaseIntent.TREND,
        DatabaseIntent.COMPARISON, DatabaseIntent.FILTER,
        DatabaseIntent.LOOKUP, DatabaseIntent.GENERAL,
    }
    
    def _cache_key(self, view_id: str, question: str) -> str:
        """Generate cache key for query."""
        raw = f"{view_id}::{question.strip().lower()}"
        return hashlib.md5(raw.encode()).hexdigest()
    
    def _get_cached(self, key: str) -> Optional[DatabaseQueryResponsePayload]:
        """Get cached response if valid."""
        entry = _QUERY_CACHE.get(key)
        if entry and (time.time() - entry[0]) < _CACHE_TTL_SECONDS:
            return entry[1]
        _QUERY_CACHE.pop(key, None)
        return None
    
    def _set_cached(self, key: str, payload: DatabaseQueryResponsePayload):
        """Cache response."""
        _QUERY_CACHE[key] = (time.time(), payload)
    
    def _log_audit_sync(
        self,
        user_id: str,
        view: DBViewSource,
        question: str,
        sql: str,
        row_count: int,
        output_type: str,
        duration_ms: int,
        success: bool,
        error_message: Optional[str] = None,
    ) -> Optional[str]:
        """Synchronous audit logging helper - called from executor."""
        try:
            audit_log = SQLAuditLog(
                user_id=user_id,
                view_id=view.id,
                connection_id=view.connection_id,
                question=question,
                generated_sql=sql,
                row_count=row_count,
                output_type=output_type,
                duration_ms=duration_ms,
                success=success,
                error_message=error_message,
            )
            self.db.add(audit_log)
            self.db.commit()
            return audit_log.id
        except Exception as e:
            logger.error("audit_log_failed", error=str(e))
            return None

    async def _log_audit(
        self,
        user_id: Optional[str],
        view: DBViewSource,
        question: str,
        sql: str,
        row_count: int,
        output_type: str,
        duration_ms: int,
        success: bool,
        error_message: Optional[str] = None,
    ) -> Optional[str]:
        """
        Log query to audit table asynchronously. Returns audit log ID.
        Runs DB operations in executor to avoid blocking event loop.
        """
        if not user_id:
            return None

        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            lambda: self._log_audit_sync(
                user_id, view, question, sql, row_count,
                output_type, duration_ms, success, error_message
            )
        )


# ═══════════════════════════════════════════════════════════════════════════════
# HELPER FUNCTION TO BUILD DATABASE CONTEXT
# ═══════════════════════════════════════════════════════════════════════════════


def build_database_context(
    db_view_ids: Optional[list[str]] = None,
    department: Optional[str] = None,
    user: Optional[object] = None,
    db: Session = None,
) -> Optional[DatabaseContext]:
    """
    Build DatabaseContext from view IDs.

    Args:
        db_view_ids: List of DBViewSource IDs
        department: User's department (for filtering)
        user: User object (optional, for access control)
        db: SQLAlchemy session

    Returns:
        DatabaseContext or None if no valid views
    """
    if not db_view_ids or not db:
        return None

    registry = AllowlistRegistry(db)

    context = DatabaseContext(
        connection_id="",
        views=[],
    )

    for view_id in db_view_ids:
        view = registry.get_view(view_id)
        if view and view.is_active:
            view_info = ViewInfo(
                view_id=view.id,
                view_name=view.view_name,
                schema_name=view.schema_name,
                description=view.description or "",
                display_name=view.display_name or view.view_name,
                connection_id=view.connection_id,
                column_metadata=view.columns or [],
                example_queries=view.example_queries or [],
                keywords=view.keywords or [],
                row_limit=view.row_limit or 1000,
                row_count=0,
            )
            context.views.append(view_info)

            if not context.connection_id:
                context.connection_id = view.connection_id

    if not context.views:
        return None

    return context
