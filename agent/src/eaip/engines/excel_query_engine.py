"""
Excel Query Engine
==================

Dedicated engine for processing queries against Excel files.
Activated exclusively when user selects an Excel file in the document filter.

Handles multiple query intents:
- AGGREGATE: Count, sum, average (from pre-computed metadata)
- FILTER: Show rows matching criteria (Qdrant payload filters)
- TREND: Time-based analysis (chart generation)
- COMPARISON: Category comparisons (grouped bar charts)
- LOOKUP: Specific record by ID
- DURATION: Time/SLA calculations
- GENERAL: Fallback RAG on Excel chunks

Enhancements (v2):
- Semantic column mapping for better search
- LLM-based intent fallback
- Dynamic aggregation by any column
"""

import re
import structlog
import pandas as pd
from enum import Enum
from typing import Optional
from pathlib import Path

from sqlalchemy.orm import Session
from qdrant_client.models import Filter, FieldCondition, MatchValue

from ..core.engine_router import ExcelContext
from ..api.routes.query import ExcelQueryResponsePayload
from ..core.llm_client import call_haiku, LLMMessage
from ..core.hallucination_detection import verify_response_grounding  # Enterprise: Grounding verification
from ..db.models import Document
from ..services.excel_context_builder import (
    get_sheet_dataframe, 
    get_all_sheets,
    map_question_to_columns,
    get_relevant_columns_for_search,
)

logger = structlog.get_logger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# INTENT CLASSIFICATION
# ═══════════════════════════════════════════════════════════════════════════════


class ExcelIntent(str, Enum):
    """Query intent types for Excel data."""
    AGGREGATE = "aggregate"     # how many, total, count, sum, average
    LOOKUP = "lookup"           # specific record by ID
    TREND = "trend"             # over time, by month, weekly pattern
    COMPARISON = "comparison"   # compare A vs B, by category
    FILTER = "filter"           # show me rows where X = Y
    DURATION = "duration"       # how long, resolution time, SLA
    GENERAL = "general"         # open-ended, fallback to RAG


# ═══════════════════════════════════════════════════════════════════════════════
# EXCEL QUERY ENGINE
# ═══════════════════════════════════════════════════════════════════════════════


class ExcelQueryEngine:
    """
    Dedicated engine for all queries against Excel files.
    Activated exclusively when user selects an Excel file in the document filter.
    Handles any Excel type: financial, defect tracker, HR, inventory, generic.
    """
    
    def __init__(self, db: Session):
        """Initialize with database session."""
        self.db = db
        # Project root for resolving relative paths
        self._project_root = Path(__file__).resolve().parent.parent.parent.parent.parent
    
    def _resolve_file_path(self, stored_path: str) -> str:
        """Resolve file path, converting relative paths to absolute."""
        file_path = Path(stored_path)
        if not file_path.is_absolute():
            file_path = self._project_root / file_path
        resolved = str(file_path)
        logger.info("excel_file_path_resolved", stored=stored_path, resolved=resolved, exists=file_path.exists())
        return resolved

    def _build_intelligence_block(self, doc_intelligence: Optional[dict]) -> str:
        """
        Build the Document Intelligence prompt block from admin-configured instructions.

        Add-on method — called only when doc_intelligence is not None.
        Returns empty string when no intelligence is configured, so the system
        prompt is completely unchanged for unconfigured documents.
        """
        if not doc_intelligence:
            return ""

        lines = ["\n=== Document Intelligence (configured by admin) ==="]

        # Business glossary
        glossary = doc_intelligence.get("glossary", [])
        if glossary:
            lines.append("Business terms:")
            for item in glossary:
                term = item.get("term", "")
                defn = item.get("definition", "")
                if term and defn:
                    lines.append(f"  - {term} = {defn}")

        # Calculation rules
        rules = doc_intelligence.get("calculation_rules", [])
        if rules:
            lines.append("Calculation rules (follow exactly):")
            for rule in rules:
                if rule:
                    lines.append(f"  - {rule}")

        # Column hints
        hints = doc_intelligence.get("column_hints", [])
        if hints:
            lines.append("Column meanings:")
            for h in hints:
                col = h.get("column", "")
                meaning = h.get("meaning", "")
                if col and meaning:
                    lines.append(f"  - '{col}' means: {meaning}")

        # Sample Q&A as few-shot examples
        sample_qa = doc_intelligence.get("sample_qa", [])
        if sample_qa:
            lines.append("Example query hints:")
            for qa in sample_qa[:3]:  # limit to 3 examples to control prompt size
                q = qa.get("question", "")
                hint = qa.get("hint", "")
                if q and hint:
                    lines.append(f"  - Q: \"{q}\" → {hint}")

        if len(lines) == 1:
            return ""  # Only header added, nothing useful — return empty

        lines.append("(End of Document Intelligence)")
        return "\n".join(lines) + "\n"
    
    async def query(
        self,
        question: str,
        excel_context: ExcelContext,
        sheet_filter: Optional[str] = None,
        user=None,
    ) -> ExcelQueryResponsePayload:
        """
        Process an Excel query and return structured response.
        
        Args:
            question: User's question
            excel_context: Metadata about selected Excel files
            sheet_filter: Optional specific sheet to query
            user: User context for access control
        
        Returns:
            ExcelQueryResponsePayload with structured data
        """
        if not excel_context or not excel_context.doc_ids:
            return ExcelQueryResponsePayload(
                output_type="GENERAL",
                insights=["No Excel files selected."],
                source_view="",
                row_count=0,
            )
        
        # Use first doc as primary if multiple selected
        doc_id = excel_context.doc_ids[0]
        doc_name = excel_context.doc_names[0]
        profiles = excel_context.column_profiles[0] if excel_context.column_profiles else {}
        aggregates = excel_context.aggregates[0] if excel_context.aggregates else {}
        sheet_names = excel_context.sheet_names[0] if excel_context.sheet_names else []
        
        # Get document file path
        doc = self.db.query(Document).filter(Document.doc_id == doc_id).first()
        if not doc:
            return ExcelQueryResponsePayload(
                output_type="GENERAL",
                insights=["Excel document not found."],
                source_view=doc_name,
                row_count=0,
            )

        # ── Document Intelligence (add-on) ────────────────────────────────────
        # Load any admin-configured intelligence for this document.
        # If not configured, doc_intelligence is None and nothing changes below.
        doc_intelligence = None
        try:
            extra = doc.extra_data or {}
            raw_intel = extra.get("doc_instructions")
            if raw_intel:
                doc_intelligence = raw_intel
                logger.info("doc_intelligence_loaded", doc_id=doc_id, keys=list(raw_intel.keys()))
        except Exception as intel_err:
            logger.warning("doc_intelligence_load_failed", error=str(intel_err))
        # ─────────────────────────────────────────────────────────────────────

        # Resolve file path (may be stored as relative path)
        file_path = self._resolve_file_path(doc.file_path)

        # Apply intelligence: override sheet routing if configured
        if doc_intelligence:
            skip_sheets = doc_intelligence.get("skip_sheets", [])
            sheet_names = [s for s in sheet_names if s not in skip_sheets]

        # Select active sheet (apply intelligence primary_sheet hint if no filter given)
        intelligence_primary = (doc_intelligence or {}).get("primary_sheet")
        active_sheet = sheet_filter or self._pick_best_sheet(
            question, sheet_names, aggregates
        )
        # Use intelligence sheet routing to override auto-picked sheet
        if doc_intelligence and not sheet_filter:
            routing = doc_intelligence.get("sheet_routing", [])
            question_lower = question.lower()
            for route in routing:
                topic = route.get("topic", "").lower()
                if topic and any(word in question_lower for word in topic.split()):
                    candidate = route.get("sheet", "")
                    if candidate in sheet_names:
                        active_sheet = candidate
                        logger.info("doc_intelligence_sheet_routed", sheet=active_sheet, topic=topic)
                        break
        
        sheet_profiles = profiles.get(active_sheet, {})
        sheet_aggregates = aggregates.get(active_sheet, {})
        
        # Detect intent
        intent = self._detect_intent(question, sheet_profiles)
        filters = self._extract_filters(question, sheet_profiles, sheet_aggregates)
        
        logger.info(
            "excel_engine_routing",
            intent=intent.value,
            filters=filters,
            sheet=active_sheet,
            doc=doc_name,
        )
        
        # Route to handler
        try:
            if intent == ExcelIntent.AGGREGATE:
                return await self._handle_aggregate(
                    question, sheet_aggregates, sheet_profiles, 
                    doc_name, active_sheet, file_path
                )
            
            elif intent == ExcelIntent.LOOKUP:
                return await self._handle_lookup(
                    question, doc_id, sheet_profiles, 
                    active_sheet, file_path
                )
            
            elif intent == ExcelIntent.TREND:
                return await self._handle_trend(
                    question, sheet_aggregates, sheet_profiles, 
                    filters, doc_name, active_sheet, file_path
                )
            
            elif intent == ExcelIntent.COMPARISON:
                return await self._handle_comparison(
                    question, sheet_aggregates, sheet_profiles, 
                    filters, doc_name, active_sheet, file_path
                )
            
            elif intent == ExcelIntent.FILTER:
                return await self._handle_filter(
                    question, doc_id, sheet_profiles, 
                    filters, active_sheet, file_path
                )
            
            elif intent == ExcelIntent.DURATION:
                return await self._handle_duration(
                    sheet_aggregates, sheet_profiles, 
                    doc_name, active_sheet
                )
            
            else:  # GENERAL — fallback to data-based response
                return await self._handle_general(
                    question, doc_id, sheet_profiles,
                    filters, active_sheet, file_path, doc_name,
                    doc_intelligence=doc_intelligence,
                )
                
        except Exception as e:
            logger.error("excel_engine_error", error=str(e), intent=intent.value)
            return ExcelQueryResponsePayload(
                output_type="GENERAL",
                insights=[f"Error processing Excel query: {str(e)}"],
                source_view=f"{doc_name} › {active_sheet}",
                row_count=0,
            )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # SHEET SELECTION
    # ═══════════════════════════════════════════════════════════════════════════
    
    def _pick_best_sheet(
        self, 
        question: str, 
        sheet_names: list[str], 
        aggregates: dict
    ) -> str:
        """
        Auto-pick the most relevant sheet based on question content.
        Prefers data sheets over pivot/summary sheets for data queries.
        Prefers pivot/summary sheets for 'overall', 'total', 'summary' queries.
        """
        if not sheet_names:
            return "Sheet1"
        
        q = question.lower()
        summary_kw = ['summary', 'overall', 'total', 'overview', 'how many total', 'grand total']
        is_summary_query = any(kw in q for kw in summary_kw)
        
        for name in sheet_names:
            name_lower = name.lower()
            is_pivot = 'pivot' in name_lower or 'summary' in name_lower
            
            if is_summary_query and is_pivot:
                return name
            if not is_summary_query and not is_pivot:
                return name
        
        return sheet_names[0]
    
    # ═══════════════════════════════════════════════════════════════════════════
    # INTENT DETECTION
    # ═══════════════════════════════════════════════════════════════════════════
    
    def _detect_intent(self, question: str, profiles: dict) -> ExcelIntent:
        """Detect query intent based on keywords and column profiles."""
        q = question.lower()
        
        # DEBUG: Log the question for tracing
        logger.info("detect_intent_input", question=q[:100])
        
        # LOOKUP — specific ID pattern in question (check FIRST, before other intents)
        # Patterns: RACC1277547, INC-12345, TASK_001, ABC123
        id_pattern = re.search(r'\b([A-Z]{2,10}[-_]?\d{3,})\b', question, re.IGNORECASE)
        if id_pattern:
            logger.info("detect_intent_result", intent="LOOKUP", id_found=id_pattern.group(1))
            return ExcelIntent.LOOKUP
        
        # DURATION
        if re.search(r'\b(how long|resolution time|duration|days to|sla|turnaround|time to resolve)\b', q):
            logger.info("detect_intent_result", intent="DURATION")
            return ExcelIntent.DURATION
        
        # TREND
        has_date = any(p.get('type') == 'date' for p in profiles.values())
        if has_date and re.search(r'\b(trend|over time|by month|weekly|monthly|by week|by year|pattern|each month)\b', q):
            logger.info("detect_intent_result", intent="TREND")
            return ExcelIntent.TREND
        
        # COMPARISON
        if re.search(r'\b(compare|vs|versus|breakdown|by [a-z]+|per [a-z]+|across|each)\b', q):
            logger.info("detect_intent_result", intent="COMPARISON")
            return ExcelIntent.COMPARISON
        
        # FILTER — list/show queries
        if re.search(r'\b(show|list|find|filter|which|all [a-z]+ (that|with|where)|open|closed|pending)\b', q):
            logger.info("detect_intent_result", intent="FILTER")
            return ExcelIntent.FILTER
        
        # AGGREGATE — count/sum queries
        if re.search(r'\b(how many|total|sum|count|average|avg|mean|max|min|highest|lowest|most|least)\b', q):
            logger.info("detect_intent_result", intent="AGGREGATE")
            return ExcelIntent.AGGREGATE
        
        logger.info("detect_intent_result", intent="GENERAL")
        return ExcelIntent.GENERAL
    
    async def _detect_intent_with_llm(
        self, 
        question: str, 
        columns: list[str],
        column_types: dict[str, str],
    ) -> ExcelIntent:
        """
        Use LLM to classify query intent when keyword matching fails.
        (Improvement #5: LLM-based intent fallback)
        
        This is called as a fallback when the keyword-based detection
        returns GENERAL but the question might have a more specific intent.
        """
        column_desc = ", ".join(f"{c} ({t})" for c, t in list(column_types.items())[:10])
        
        system_prompt = """You are an intent classifier for Excel data queries.
Classify the user's question into ONE of these intents:

- AGGREGATE: Questions about counts, sums, averages, totals, min/max
  Examples: "how many defects?", "total revenue?", "average time?"

- LOOKUP: Questions asking about a specific record by ID or key
  Examples: "what is ADCB-123?", "details for ticket 456"

- TREND: Questions about patterns over time
  Examples: "defects trend by month", "sales over time"

- COMPARISON: Questions comparing categories or groups
  Examples: "breakdown by product", "compare teams"

- FILTER: Questions asking to show/list records matching criteria
  Examples: "show all critical issues", "list open tickets"

- DURATION: Questions about time/SLA calculations
  Examples: "how long to resolve?", "average resolution time"

- GENERAL: Open-ended questions that need text search/analysis
  Examples: "what is the solution for X?", "explain the error"

Respond with ONLY the intent name (e.g., "AGGREGATE" or "GENERAL")."""

        user_content = f"""Available columns: {column_desc}

Question: {question}

Intent:"""

        messages = [
            LLMMessage(role="system", content=system_prompt),
            LLMMessage(role="user", content=user_content),
        ]
        
        try:
            response, _ = await call_haiku(messages, max_tokens=20)
            intent_str = response.strip().upper()
            
            # Map to enum
            intent_map = {
                "AGGREGATE": ExcelIntent.AGGREGATE,
                "LOOKUP": ExcelIntent.LOOKUP,
                "TREND": ExcelIntent.TREND,
                "COMPARISON": ExcelIntent.COMPARISON,
                "FILTER": ExcelIntent.FILTER,
                "DURATION": ExcelIntent.DURATION,
                "GENERAL": ExcelIntent.GENERAL,
            }
            
            intent = intent_map.get(intent_str, ExcelIntent.GENERAL)
            logger.info("llm_intent_detection", question=question[:50], detected=intent_str)
            return intent
            
        except Exception as e:
            logger.warning("llm_intent_detection_failed", error=str(e))
            return ExcelIntent.GENERAL
    
    # ═══════════════════════════════════════════════════════════════════════════
    # FILTER EXTRACTION
    # ═══════════════════════════════════════════════════════════════════════════
    
    def _extract_filters(
        self, 
        question: str, 
        profiles: dict, 
        aggregates: dict
    ) -> dict:
        """Extract filter conditions from question text."""
        filters = {}
        q_lower = question.lower()
        
        # Look for categorical column values mentioned in question
        for col, prof in profiles.items():
            if prof.get('type') == 'categorical':
                top_values = prof.get('top_values', {})
                for value in top_values.keys():
                    val_lower = str(value).lower()
                    # Use word boundary matching to avoid false positives like "PL" in "application"
                    if len(val_lower) <= 2:
                        # Short values require exact word match
                        if re.search(rf'\b{re.escape(val_lower)}\b', q_lower):
                            filters[col] = str(value)
                            break
                    else:
                        # Longer values can use substring match
                        if val_lower in q_lower:
                            filters[col] = str(value)
                            break
        
        # Common status keywords
        status_keywords = {
            'open': 'Open',
            'closed': 'Closed',
            'pending': 'Pending',
            'resolved': 'Resolved',
            'in progress': 'In Progress',
            'new': 'New',
        }
        
        for keyword, value in status_keywords.items():
            if keyword in q_lower:
                # Find status-like column
                for col in profiles:
                    if 'status' in col.lower() or 'state' in col.lower():
                        filters[col] = value
                        break
        
        return filters
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HANDLER: AGGREGATE
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_aggregate(
        self,
        question: str,
        agg: dict,
        profiles: dict,
        doc_name: str,
        sheet: str,
        file_path: str,
    ) -> ExcelQueryResponsePayload:
        """
        Answer aggregate queries directly from data.

        Handles three sub-types:
        1. Specific entity lookup  — "what is UBI revenue?" → filter to UBI rows, sum revenue col
        2. Column-level totals     — "total PO value" → sum that column globally
        3. Count / status breakdown — "how many open defects?" → value_counts on status col
        """
        q = question.lower()
        kpis: list[dict] = []
        insights: list[str] = []

        df = get_sheet_dataframe(file_path, sheet)
        if df is None or df.empty:
            return ExcelQueryResponsePayload(
                output_type="AGGREGATE",
                insights=["Could not load sheet data."],
                source_view=f"{doc_name} › {sheet}",
                row_count=0,
            )

        row_count = len(df)

        # ── 1. Detect entity filter — a known categorical value mentioned in question ──
        entity_col: str | None = None
        entity_val: str | None = None
        for col, prof in profiles.items():
            if prof.get("type") not in ("categorical", "identifier", "text"):
                continue
            top_vals = prof.get("top_values", {})
            for val in top_vals:
                if str(val).lower() in q:
                    entity_col = col
                    entity_val = str(val)
                    break
            if entity_val:
                break

        # Apply entity filter if found
        working_df = df.copy()
        null_col: str | None = None  # column targeted by a null/missing filter

        if entity_col and entity_val and entity_col in working_df.columns:
            working_df = working_df[
                working_df[entity_col].astype(str).str.lower() == entity_val.lower()
            ]
            insights.append(f"Filtered to {entity_col} = {entity_val} ({len(working_df)} rows)")

        # ── 1b. Detect NULL / empty-column conditions ────────────────────────────
        # Handles: "no resolution date", "missing X", "without X", "X is empty/null/blank"
        # Patterns capture the FULL phrase (e.g. "resolution date") so column matching
        # is precise — "resolution date" matches [Resolution Date] not [Resolution Remarks].
        if not entity_val:
            _null_triggers = [
                # "no X"  /  "have no X"  — capture everything until a preposition or end
                r'\bhave\s+no\s+([\w][\w\s]{1,40}?)(?=\s+(?:in|from|for|of|at|found|that|which)\b|\s*[,?]|$)',
                r'\bno\s+([\w][\w\s]{1,40}?)(?=\s+(?:in|from|for|of|at|found|that|which)\b|\s*[,?]|$)',
                r'\bmissing\s+([\w][\w\s]{1,40}?)(?=\s+(?:in|from|for|of|at|found|that|which)\b|\s*[,?]|$)',
                r'\bwithout\s+(?:a\s+)?([\w][\w\s]{1,40}?)(?=\s+(?:in|from|for|of|at|found|that|which)\b|\s*[,?]|$)',
                # "X is null / empty / blank"
                r'\b([\w][\w\s]{1,40}?)\s+(?:is\s+)?(?:null|empty|blank|missing|not\s+(?:set|filled|available|provided))\b',
            ]
            for _pat in _null_triggers:
                _m = re.search(_pat, q)
                if _m:
                    _candidate = _m.group(1).strip()
                    _cand_words = [w for w in _candidate.split() if len(w) > 2]
                    # Score each column by how many candidate words it contains
                    _best_col, _best_score = None, 0
                    for _col in df.columns:
                        _col_lower = str(_col).lower()
                        # Exact phrase match scores highest
                        if _candidate == _col_lower:
                            _best_col, _best_score = _col, 100
                            break
                        _score = sum(1 for w in _cand_words if w in _col_lower)
                        if _score > _best_score:
                            _best_col, _best_score = _col, _score
                    if _best_col and _best_score > 0:
                        null_col = _best_col
                if null_col:
                    break

            if null_col and null_col in working_df.columns:
                _null_mask = (
                    working_df[null_col].isna() |
                    working_df[null_col].astype(str).str.strip().isin(['', 'nan', 'NaT', 'None', 'NaN'])
                )
                working_df = working_df[_null_mask].copy()
                insights.append(f"Filtered to rows where '{null_col}' is empty/null ({len(working_df)} rows)")

        kpis.append({
            "label": (
                f"No {null_col}" if null_col
                else "Total Records" + (f" ({entity_val})" if entity_val else "")
            ),
            "value": f"{len(working_df):,}",
            "sub": sheet,
        })

        # ── 2. Numeric column sums/averages ──────────────────────────────────────
        numeric_cols = working_df.select_dtypes(include=["int64", "float64"]).columns
        agg_sql_parts: list[str] = []

        for col in numeric_cols[:6]:
            total = working_df[col].sum()
            avg_v = working_df[col].mean()
            col_lower = str(col).lower()

            # Show column if: entity-filtered (always relevant) OR question mentions the column
            relevant = entity_val is not None or any(
                kw in q for kw in [col_lower, "total", "sum", "revenue", "value", "amount"]
            )
            if relevant:
                kpis.append({
                    "label": f"Total {col}",
                    "value": f"{total:,.0f}",
                    "sub": f"avg: {avg_v:,.1f}",
                })
                agg_sql_parts.append(f"SUM([{col}])")

        # ── 2b. E3: Anomaly detection on numeric columns ──────────────────────────
        # Flags values that deviate > 2 std from the full-dataset column mean.
        # Only meaningful when an entity filter is applied (comparing subset vs whole).
        try:
            if entity_val and not null_col:
                for col in numeric_cols[:6]:
                    _col_mean = df[col].mean()
                    _col_std = df[col].std()
                    if _col_std > 0:
                        _entity_total = working_df[col].sum()
                        _z = abs(_entity_total - _col_mean) / _col_std
                        if _z > 2.0:
                            insights.append(
                                f"⚠️ Anomaly: {entity_val} {col} ({_entity_total:,.0f}) "
                                f"is {_z:.1f}σ from dataset mean ({_col_mean:,.0f})"
                            )
        except Exception:
            pass  # Never block a response for anomaly detection

        # ── 3. Categorical / status breakdown ────────────────────────────────────
        status_cols = [c for c in working_df.columns
                       if any(kw in str(c).lower() for kw in ("status", "state", "priority", "type"))]
        for col in status_cols[:2]:
            if working_df[col].dtype == "object":
                vc = working_df[col].value_counts().head(6)
                for val, cnt in vc.items():
                    kpis.append({
                        "label": f"{col}: {val}",
                        "value": f"{cnt:,}",
                        "sub": f"{cnt / max(len(working_df), 1) * 100:.1f}%",
                    })
                    insights.append(f"{val}: {cnt:,}")

        # ── Build summary sentence ────────────────────────────────────────────────
        if null_col:
            summary = f"Issues with no '{null_col}': {len(working_df):,} out of {row_count:,} total records in {sheet}."
        elif entity_val and numeric_cols.any():
            top_col = numeric_cols[0]
            top_total = working_df[top_col].sum()
            summary = (
                f"{entity_val} — {top_col}: {top_total:,.0f} "
                f"(from {len(working_df)} row(s) in {sheet})"
            )
        elif entity_val:
            summary = f"{entity_val}: {len(working_df):,} records in {sheet}."
        else:
            summary = f"Total records in {sheet}: {row_count:,}."
            if insights:
                summary += f" Breakdown: {'; '.join(insights[:3])}"

        # Build WHERE clause covering entity filter and/or null filter
        _where_parts = []
        if entity_val and entity_col:
            _where_parts.append(f"[{entity_col}]='{entity_val}'")
        if null_col:
            _where_parts.append(f"[{null_col}] IS NULL")
        _where_str = f" WHERE {' AND '.join(_where_parts)}" if _where_parts else ""

        if agg_sql_parts:
            _select = f"{entity_col}, {', '.join(agg_sql_parts)}" if entity_col else ', '.join(agg_sql_parts)
            sql = f"SELECT {_select} FROM [{sheet}]{_where_str}"
        else:
            sql = f"SELECT COUNT(*) FROM [{sheet}]{_where_str}"

        return ExcelQueryResponsePayload(
            output_type="AGGREGATE",
            kpis=kpis[:10],
            insights=[summary],
            source_view=f"{doc_name} › {sheet}",
            row_count=len(working_df),
            filters_applied={entity_col: entity_val} if entity_val else {},
            sql_equivalent=sql,
        )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HANDLER: FILTER
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_filter(
        self, 
        question: str, 
        doc_id: str, 
        profiles: dict, 
        filters: dict, 
        sheet: str,
        file_path: str,
    ) -> ExcelQueryResponsePayload:
        """
        Retrieve matching rows by filtering the Excel data directly.
        """
        df = get_sheet_dataframe(file_path, sheet)
        if df is None or df.empty:
            return ExcelQueryResponsePayload(
                output_type="FILTER",
                insights=["Could not load sheet data."],
                source_view=f"{doc_id} › {sheet}",
                row_count=0,
            )
        
        # Apply filters
        mask = pd.Series([True] * len(df))
        applied_filters = {}
        
        for col, val in filters.items():
            if col in df.columns:
                # Case-insensitive match for string columns
                if df[col].dtype == 'object':
                    mask &= df[col].str.lower() == str(val).lower()
                else:
                    mask &= df[col] == val
                applied_filters[col] = val
        
        filtered_df = df[mask]
        
        # Convert to table format (ensure JSON serializable)
        # Convert Timestamp/datetime columns to ISO strings
        export_df = filtered_df.head(50).copy()
        for col in export_df.columns:
            if pd.api.types.is_datetime64_any_dtype(export_df[col]):
                export_df[col] = export_df[col].dt.strftime('%Y-%m-%d').fillna('')
            elif export_df[col].dtype == 'object':
                # Handle Timestamp objects in object columns
                export_df[col] = export_df[col].apply(
                    lambda x: x.isoformat() if hasattr(x, 'isoformat') else (str(x) if pd.notna(x) else '')
                )
        table_rows = export_df.to_dict('records')
        table_columns = [str(col) for col in filtered_df.columns]  # Ensure all column names are strings
        
        # Generate insight
        insight = f"Found {len(filtered_df):,} records"
        if applied_filters:
            filter_str = ", ".join(f"{k}={v}" for k, v in applied_filters.items())
            insight += f" where {filter_str}"
        
        return ExcelQueryResponsePayload(
            output_type="FILTER",
            table_rows=table_rows,
            table_columns=table_columns,
            insights=[insight],
            source_view=f"{doc_id} › {sheet}",
            row_count=len(filtered_df),
            filters_applied=applied_filters,
            sql_equivalent=(
                "SELECT * FROM [" + sheet + "] WHERE "
                + (" AND ".join(f"{k}='{v}'" for k, v in applied_filters.items())
                   if applied_filters else "1=1")
            ),
        )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HANDLER: TREND
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_trend(
        self, 
        question: str, 
        agg: dict, 
        profiles: dict, 
        filters: dict, 
        doc_name: str, 
        sheet: str,
        file_path: str,
    ) -> ExcelQueryResponsePayload:
        """Build line chart from date-based data."""
        df = get_sheet_dataframe(file_path, sheet)
        if df is None or df.empty:
            return ExcelQueryResponsePayload(
                output_type="TREND",
                insights=["Could not load sheet data for trend analysis."],
                source_view=f"{doc_name} › {sheet}",
                row_count=0,
            )
        
        kpis = []
        chart_config = None
        
        # Find date columns
        date_cols = [c for c, p in profiles.items() if p.get('type') == 'date']
        if not date_cols:
            # Try to detect date columns from data
            for col in df.columns:
                try:
                    pd.to_datetime(df[col], errors='raise')
                    date_cols.append(col)
                except (ValueError, TypeError):
                    pass
        
        if date_cols:
            date_col = date_cols[0]
            try:
                df[date_col] = pd.to_datetime(df[date_col], errors='coerce')
                df_valid = df.dropna(subset=[date_col])
                
                # Group by month
                monthly = df_valid.groupby(df_valid[date_col].dt.to_period('M')).size()
                
                if len(monthly) > 0:
                    labels = [str(p) for p in monthly.index]
                    data = monthly.values.tolist()
                    
                    chart_config = {
                        "type": "line",
                        "labels": labels,
                        "datasets": [{
                            "label": f"Records by month ({date_col})",
                            "data": data,
                            "color": "#185FA5",
                        }]
                    }
                    
                    peak_idx = data.index(max(data))
                    kpis.append({
                        "label": "Peak month",
                        "value": labels[peak_idx],
                        "sub": f"{max(data)} records"
                    })
                    kpis.append({
                        "label": "Total (period)",
                        "value": f"{sum(data):,}"
                    })
                    
            except Exception as e:
                logger.warning("trend_analysis_failed", error=str(e))
        
        return ExcelQueryResponsePayload(
            output_type="TREND",
            kpis=kpis,
            chart_config=chart_config,
            insights=[f"Trend analysis for {doc_name}"] if chart_config else ["No date column found for trend analysis."],
            source_view=f"{doc_name} › {sheet}",
            row_count=len(df),
            filters_applied=filters,
        )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HANDLER: COMPARISON
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_comparison(
        self, 
        question: str, 
        agg: dict, 
        profiles: dict, 
        filters: dict, 
        doc_name: str, 
        sheet: str,
        file_path: str,
    ) -> ExcelQueryResponsePayload:
        """Build grouped bar chart comparing categories."""
        df = get_sheet_dataframe(file_path, sheet)
        if df is None or df.empty:
            return ExcelQueryResponsePayload(
                output_type="COMPARISON",
                insights=["Could not load sheet data for comparison."],
                source_view=f"{doc_name} › {sheet}",
                row_count=0,
            )
        
        q = question.lower()
        
        # Find the category column the user is asking about
        cat_cols = [c for c, p in profiles.items() if p.get('type') == 'categorical']
        target_cat = None
        
        for col in cat_cols:
            if col.lower().replace('_', ' ') in q:
                target_cat = col
                break
        
        if not target_cat and cat_cols:
            target_cat = cat_cols[0]
        
        chart_config = None
        kpis = []
        
        if target_cat and target_cat in df.columns:
            value_counts = df[target_cat].value_counts().head(15)
            
            chart_config = {
                "type": "bar",
                "labels": [str(v) for v in value_counts.index],
                "datasets": [{
                    "label": f"Count by {target_cat}",
                    "data": value_counts.values.tolist(),
                    "color": "#185FA5",
                }]
            }
            
            # Top category KPI
            if len(value_counts) > 0:
                top_cat = value_counts.index[0]
                top_count = value_counts.values[0]
                kpis.append({
                    "label": f"Most common {target_cat}",
                    "value": str(top_cat),
                    "sub": f"{top_count:,} records"
                })
        
        return ExcelQueryResponsePayload(
            output_type="COMPARISON",
            kpis=kpis,
            chart_config=chart_config,
            insights=[f"Comparison by {target_cat}" if target_cat else "No categorical column found."],
            source_view=f"{doc_name} › {sheet}",
            row_count=len(df),
            filters_applied=filters,
        )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HANDLER: LOOKUP
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_lookup(
        self, 
        question: str, 
        doc_id: str, 
        profiles: dict, 
        sheet: str,
        file_path: str,
    ) -> ExcelQueryResponsePayload:
        """Find specific record by ID."""
        logger.info("lookup_start", file_path=file_path, sheet=sheet)
        df = get_sheet_dataframe(file_path, sheet)
        if df is None or df.empty:
            logger.error("lookup_sheet_load_failed", file_path=file_path, sheet=sheet)
            return ExcelQueryResponsePayload(
                output_type="LOOKUP",
                insights=["Could not load sheet data."],
                source_view=f"{doc_id} › {sheet}",
                row_count=0,
            )
        
        logger.info("lookup_sheet_loaded", rows=len(df), columns=list(df.columns)[:5])
        
        # Extract ID pattern from question - matches RACC1277547, INC-12345, etc.
        id_pattern = re.search(r'\b([A-Z]{2,10}[-_]?\d{3,})\b', question, re.IGNORECASE)
        
        if not id_pattern:
            return ExcelQueryResponsePayload(
                output_type="LOOKUP",
                insights=["No ID pattern found in question."],
                source_view=f"{doc_id} › {sheet}",
                row_count=0,
            )
        
        search_id = id_pattern.group(1)
        
        # Search all columns that might contain the ID (convert to string first)
        found_rows = []
        for col in df.columns:
            # Try searching in any column by converting to string
            try:
                col_str = df[col].astype(str)
                matches = df[col_str.str.contains(search_id, case=False, na=False)]
                if not matches.empty:
                    # Convert to JSON-serializable format
                    export_df = matches.head(10).copy()
                    for c in export_df.columns:
                        if pd.api.types.is_datetime64_any_dtype(export_df[c]):
                            export_df[c] = export_df[c].dt.strftime('%Y-%m-%d').fillna('')
                        elif export_df[c].dtype == 'object':
                            export_df[c] = export_df[c].apply(
                                lambda x: x.isoformat() if hasattr(x, 'isoformat') else (str(x) if pd.notna(x) else '')
                            )
                    found_rows = export_df.to_dict('records')
                    break
            except Exception:
                # Skip columns that can't be converted/searched
                continue
        
        if found_rows:
            # Generate LLM answer based on the found record(s) and user's question
            # This addresses intents like "what's the solution" rather than just "find record"
            row_data = "\n".join([
                " | ".join([f"{k}: {v}" for k, v in row.items() if v])
                for row in found_rows[:3]  # Limit to top 3 rows for context
            ])
            
            system_prompt = f"""You are analyzing issue/ticket data from a maintenance tracking system.
A user found record(s) matching '{search_id}' and wants detailed information.

=== Instructions ===
- Answer the user's question based on the record data below
- Focus on solution, resolution, root cause, troubleshooting steps as relevant
- Be specific - cite exact values from the data (status, resolution remarks, etc.)
- Structure the answer clearly with sections if applicable
- If the data doesn't contain what they're asking, say so

=== CRITICAL: Response Format ===
Return RAW HTML directly. Do NOT:
- Wrap in markdown code blocks (no triple backticks)
- Escape HTML entities (use <h2> not &lt;h2&gt;)
- Add any text before or after the HTML

Use these HTML tags:
- <h3> for section titles (Root Cause, Resolution, Status, etc.)
- <p> for paragraphs
- <strong> for important values
- <ul><li> for bullet points
- <ol><li> for numbered steps"""

            user_content = f"""=== Record Data ===
{row_data}

=== Question ===
{question}

Provide a detailed, well-formatted answer using HTML based on the record data."""

            messages = [
                LLMMessage(role="system", content=system_prompt),
                LLMMessage(role="user", content=user_content),
            ]
            
            try:
                answer, _ = await call_haiku(messages, max_tokens=800)
                
                # Clean up LLM response - remove code block wrappers if present
                answer = answer.strip()
                if answer.startswith("```html"):
                    answer = answer[7:]
                elif answer.startswith("```"):
                    answer = answer[3:]
                if answer.endswith("```"):
                    answer = answer[:-3]
                answer = answer.strip()
                
                # Unescape HTML entities if LLM escaped them
                answer = answer.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
                
                # ═══════════════════════════════════════════════════════════════════════
                # ENTERPRISE: Grounding Verification for Lookup
                # ═══════════════════════════════════════════════════════════════════════
                confidence_warning = None
                grounding_confidence = 1.0
                try:
                    source_chunks = [{"text": row_data, "doc_name": doc_id}]
                    grounding_result = await verify_response_grounding(
                        response=answer,
                        sources=source_chunks,
                        use_llm=False,
                    )
                    grounding_confidence = grounding_result.confidence
                    if not grounding_result.is_grounded or grounding_confidence < 0.5:
                        logger.warning("lookup_grounding_low", confidence=grounding_confidence)
                        confidence_warning = (
                            f"⚠️ Low grounding confidence ({grounding_confidence:.0%}). "
                            f"Please verify this information against the source record."
                        )
                        answer = f'<div class="confidence-warning">{confidence_warning}</div>\n{answer}'
                except Exception as g_err:
                    logger.warning("lookup_grounding_failed", error=str(g_err))
                
            except Exception as e:
                logger.error("lookup_llm_failed", error=str(e))
                answer = f"Found {len(found_rows)} record(s) matching '{search_id}'"
                confidence_warning = None
                grounding_confidence = 1.0
            
            return ExcelQueryResponsePayload(
                output_type="LOOKUP",
                table_rows=found_rows[:10],
                table_columns=[str(col) for col in df.columns],  # Ensure all column names are strings
                insights=[answer],
                source_view=f"{doc_id} › {sheet}",
                row_count=len(found_rows),
                filters_applied={"id": search_id},
                confidence_warning=confidence_warning,
                grounding_confidence=grounding_confidence,
            )
        else:
            return ExcelQueryResponsePayload(
                output_type="LOOKUP",
                insights=[f"No records found matching '{search_id}'"],
                source_view=f"{doc_id} › {sheet}",
                row_count=0,
                filters_applied={"id": search_id},
            )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HANDLER: DURATION
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_duration(
        self, 
        agg: dict, 
        profiles: dict, 
        doc_name: str, 
        sheet: str
    ) -> ExcelQueryResponsePayload:
        """Calculate duration/SLA statistics."""
        kpis = []
        
        # Look for duration-related info in aggregates
        derived = agg.get('derived_duration', {})
        
        if derived:
            hrs = derived.get('avg_hours', 0)
            med = derived.get('median_hours', 0)
            sla = derived.get('sla_buckets', {})
            
            kpis = [
                {"label": "Avg resolution", "value": f"{hrs/24:.1f} days", "sub": f"{hrs:.1f} hours"},
                {"label": "Median resolution", "value": f"{med:.1f} hours"},
            ]
            
            if sla:
                kpis.append({"label": "< 24h resolved", "value": f"{sla.get('lt_24h', 0):,}"})
                kpis.append({"label": "> 7 days", "value": f"{sla.get('gt_7_days', 0):,}"})
        else:
            kpis.append({
                "label": "Duration data",
                "value": "Not available",
                "sub": "No date columns found for calculation"
            })
        
        return ExcelQueryResponsePayload(
            output_type="DURATION",
            kpis=kpis,
            insights=["Duration/SLA analysis based on date columns."],
            source_view=f"{doc_name} › {sheet}",
            row_count=0,
        )
    
    # ═══════════════════════════════════════════════════════════════════════════
    # HANDLER: GENERAL (FALLBACK)
    # ═══════════════════════════════════════════════════════════════════════════
    
    async def _handle_general(
        self,
        question: str,
        doc_id: str,
        profiles: dict,
        filters: dict,
        sheet: str,
        file_path: str,
        doc_name: str,
        doc_intelligence: Optional[dict] = None,
    ) -> ExcelQueryResponsePayload:
        """
        Fallback: Use LLM to answer questions about the Excel data.
        Provides data context and asks LLM to generate answer.
        """
        df = get_sheet_dataframe(file_path, sheet)
        if df is None or df.empty:
            return ExcelQueryResponsePayload(
                output_type="GENERAL",
                insights=["Could not load sheet data."],
                source_view=f"{doc_name} › {sheet}",
                row_count=0,
            )
        
        # Build column schema with semantic types
        col_schema = ", ".join(
            f"{c} [{profiles.get(c, {}).get('type', 'unknown')}]"
            for c in df.columns
        )

        # Build aggregates block (numeric totals + categorical top values)
        agg_lines: list[str] = []
        for col in df.columns:
            prof = profiles.get(col, {})
            t = prof.get("type", "")
            if t in ("numeric", "currency", "percentage"):
                s = prof.get("sum")
                mx = prof.get("max")
                if s is not None:
                    mx_label = prof.get("max_row_label", "")
                    agg_lines.append(
                        f"  {col}: sum={s:,.0f}, max={mx:,.0f}"
                        + (f" ({mx_label})" if mx_label else "")
                    )
            elif t in ("categorical", "identifier") and prof.get("top_values"):
                top_str = ", ".join(
                    f"{k}({v})" for k, v in list(prof["top_values"].items())[:5]
                )
                agg_lines.append(f"  {col}: {top_str}")

        aggregates_block = "\n".join(agg_lines[:15]) if agg_lines else "Not available"

        # ═══════════════════════════════════════════════════════════════════════
        # SEMANTIC COLUMN MAPPING (Improvement #2)
        # Prioritize columns most relevant to the question
        # ═══════════════════════════════════════════════════════════════════════
        relevant_columns = get_relevant_columns_for_search(question, filters, profiles)
        role_map = map_question_to_columns(question, filters, profiles)
        
        # Log semantic mapping for debugging
        logger.info("semantic_column_mapping_applied", 
                   relevant_cols=relevant_columns[:5], 
                   roles=list(role_map.keys()))

        # ═══════════════════════════════════════════════════════════════════════
        # SMART ROW SEARCH: Find relevant rows across FULL dataset
        # ═══════════════════════════════════════════════════════════════════════
        # Extract key search terms from question (remove stopwords)
        stopwords = {'what', 'is', 'the', 'for', 'a', 'an', 'to', 'of', 'in', 'how', 'why', 
                     'when', 'where', 'which', 'can', 'do', 'does', 'did', 'has', 'have', 
                     'be', 'been', 'being', 'are', 'was', 'were', 'will', 'would', 'could',
                     'should', 'may', 'might', 'must', 'shall', 'issue', 'problem', 'solution',
                     'find', 'show', 'get', 'tell', 'me', 'about', 'with', 'from', 'and', 'or'}
        
        # Extract meaningful words (3+ chars, not stopwords)
        words = re.findall(r'\b[a-zA-Z]{3,}\b', question.lower())
        search_terms = [w for w in words if w not in stopwords]
        
        # Also extract quoted phrases and specific patterns
        quoted = re.findall(r'"([^"]+)"', question)
        search_terms.extend(quoted)
        
        # Score-based search: prioritize rows matching MORE terms
        matching_rows = pd.DataFrame()
        if search_terms:
            # Use relevant columns from semantic mapping first, then all text columns
            text_cols = []
            for col in relevant_columns:
                if col in df.columns:
                    text_cols.append(col)
            
            # Add any remaining text columns
            for c in df.columns:
                if c not in text_cols:
                    if (df[c].dtype == 'object' 
                        or 'str' in str(df[c].dtype).lower()
                        or 'string' in str(df[c].dtype).lower()
                        or pd.api.types.is_string_dtype(df[c])):
                        text_cols.append(c)
            
            if not text_cols:
                # Fallback: use all columns
                text_cols = list(df.columns)
            
            # Create a combined text column for searching
            # Weight relevant columns higher by repeating them
            weighted_cols = []
            for col in text_cols[:5]:  # Top 5 relevant columns get 2x weight
                if col in df.columns:
                    weighted_cols.extend([col, col])  # Repeat for higher weight
            for col in text_cols[5:]:
                if col in df.columns:
                    weighted_cols.append(col)
            
            df['_search_text'] = df[[c for c in weighted_cols if c in df.columns]].fillna('').astype(str).agg(' '.join, axis=1).str.lower()
            
            # Score each row by number of terms matched
            df['_match_score'] = 0
            for term in search_terms[:8]:  # Limit to 8 terms
                df['_match_score'] += df['_search_text'].str.contains(term.lower(), case=False, na=False).astype(int)
            
            # Get rows with at least 2 terms matched, sorted by score
            min_score = min(2, len(search_terms))  # Require at least 2 terms or all terms if fewer
            matching_rows = df[df['_match_score'] >= min_score].sort_values('_match_score', ascending=False)
            
            # Clean up temp columns
            df.drop(columns=['_search_text', '_match_score'], inplace=True)
            if not matching_rows.empty:
                matching_rows = matching_rows.drop(columns=['_search_text', '_match_score'], errors='ignore')
        
        # Build sample: matching rows first (up to 25), then fill with head rows (up to 30 total)
        if not matching_rows.empty:
            sample_df = matching_rows.head(25)
            remaining = 30 - len(sample_df)
            if remaining > 0:
                head_rows = df.head(remaining)
                sample_df = pd.concat([sample_df, head_rows]).drop_duplicates().head(30)
            sample_text = sample_df.to_string(index=False)
            logger.info("general_search_found", terms=search_terms[:3], matches=len(matching_rows))
        else:
            # Fallback to first 30 rows
            sample_text = df.head(30).to_string(index=False)
            logger.info("general_search_no_match", terms=search_terms[:3])
        
        # Build column role hints for LLM
        role_hints = []
        for role, cols in role_map.items():
            if cols:
                role_hints.append(f"  - {role.upper()}: {', '.join(cols[:3])}")
        role_hints_block = "\n".join(role_hints) if role_hints else "  (auto-detected)"

        # ── Document Intelligence block (add-on) ─────────────────────────────
        # Build intelligence block from doc_instructions stored in extra_data.
        # Only injected when configured — zero impact when not configured.
        doc_intelligence_block = self._build_intelligence_block(doc_intelligence)
        # ─────────────────────────────────────────────────────────────────────

        system_prompt = f"""You are analyzing data from an Excel spreadsheet "{doc_name}" (sheet: {sheet}).

=== Column Schema ===
{col_schema}

=== Column Roles (auto-detected) ===
{role_hints_block}

=== Pre-computed Aggregates ===
{aggregates_block}
{doc_intelligence_block}
=== Instructions ===
- Answer ONLY based on the data provided below
- Be precise — cite exact values from the data
- If the answer is a number, state which column it came from
- If looking for solutions/resolutions, check ALL columns including "Resolution Remarks", "Solution", "Resolution Notes", etc.
- If the data doesn't contain the answer, say so clearly
- Never fabricate or estimate figures

=== Response Formatting (HTML) ===
Format your response as clean, semantic HTML:
- Use <h2> for the main title (e.g., <h2>Solution for "Issue Name"</h2>)
- Use <h3> for section headers (Root Cause, Resolution, Related Issues)
- Use <strong> or <b> for important terms and issue IDs
- Use <table class="issue-table"> with <thead> and <tbody> for comparing issues
- Use <ol> for numbered resolution steps, <ul> for bullet points
- Use <blockquote> for direct quotes from Resolution Remarks
- Use <span class="status-resolved">✅ Resolved</span> or <span class="status-open">❌ Open</span> for status
- Use <div class="info-box"> for important callouts
- Use <code> for technical values like incident numbers
- Include a summary section at the end with <div class="summary">

Example structure:
<h2>Solution Title</h2>
<div class="overview"><p>Brief overview...</p></div>
<h3>Root Cause</h3>
<blockquote>Quote from data...</blockquote>
<h3>Resolution Steps</h3>
<ol><li>Step 1</li><li>Step 2</li></ol>
<h3>Related Issues</h3>
<table class="issue-table">
  <thead><tr><th>Issue</th><th>Product</th><th>Status</th></tr></thead>
  <tbody><tr><td><strong>ADCB-XXX</strong></td><td>CC</td><td><span class="status-resolved">✅</span></td></tr></tbody>
</table>
<div class="summary"><strong>Summary:</strong> Key takeaway here.</div>"""

        sample_label = "Matching Rows" if not matching_rows.empty else "Data Sample (first 30 rows)"
        user_content = f"""=== {sample_label} ===
{sample_text}

=== Question ===
{question}

Provide a well-formatted, data-grounded answer using semantic HTML. Include Issue keys, tables, and structured sections. Do NOT include <html>, <head>, or <body> tags - just the content HTML."""

        messages = [
            LLMMessage(role="system", content=system_prompt),
            LLMMessage(role="user", content=user_content),
        ]
        
        try:
            answer, cost = await call_haiku(messages, max_tokens=1500)
        except Exception as e:
            logger.error("llm_call_failed", error=str(e))
            answer = f"Could not generate answer: {str(e)}"
        
        # ═══════════════════════════════════════════════════════════════════════
        # ENTERPRISE: Grounding Verification (Anti-Hallucination)
        # ═══════════════════════════════════════════════════════════════════════
        confidence_warning = None
        grounding_confidence = 1.0
        try:
            # Build source chunks from the matched data for grounding verification
            source_chunks = [
                {"text": sample_text[:2000], "doc_name": doc_name}
            ]
            if aggregates_block and aggregates_block != "Not available":
                source_chunks.append({"text": aggregates_block, "doc_name": f"{doc_name} (aggregates)"})
            
            grounding_result = await verify_response_grounding(
                response=answer,
                sources=source_chunks,
                use_llm=False,  # Use fast heuristic for Excel (data is structured)
            )
            
            grounding_confidence = grounding_result.confidence
            
            if not grounding_result.is_grounded or grounding_confidence < 0.5:
                logger.warning(
                    "excel_grounding_low",
                    confidence=grounding_confidence,
                    recommendation=grounding_result.recommendation,
                    hallucinated=grounding_result.hallucinated_facts[:2],
                )
                # Add confidence warning for user
                confidence_warning = (
                    f"⚠️ Low grounding confidence ({grounding_confidence:.0%}). "
                    f"This answer may contain information not directly from the Excel data. "
                    f"Please verify against the source."
                )
                # Prepend warning to answer
                answer = f'<div class="confidence-warning">{confidence_warning}</div>\n{answer}'
            else:
                logger.info(
                    "excel_grounding_verified",
                    confidence=grounding_confidence,
                    supported=grounding_result.supported_claims,
                )
        except Exception as grounding_err:
            logger.warning("excel_grounding_check_failed", error=str(grounding_err))
        
        # Prepare table rows for response (matching rows or sample)
        result_df = (matching_rows.head(10) if not matching_rows.empty else df.head(10)).copy()
        for c in result_df.columns:
            if pd.api.types.is_datetime64_any_dtype(result_df[c]):
                result_df[c] = result_df[c].dt.strftime('%Y-%m-%d').fillna('')
            elif result_df[c].dtype == 'object':
                result_df[c] = result_df[c].apply(
                    lambda x: x.isoformat() if hasattr(x, 'isoformat') else (str(x) if pd.notna(x) else '')
                )
        table_rows = result_df.to_dict('records')
        
        return ExcelQueryResponsePayload(
            output_type="GENERAL",
            kpis=[],
            table_rows=table_rows,
            table_columns=[str(col) for col in df.columns],  # Ensure all column names are strings
            insights=[answer],
            source_view=f"{doc_name} › {sheet}",
            row_count=len(matching_rows) if not matching_rows.empty else len(df),
            filters_applied={"search_terms": search_terms[:5]} if search_terms else filters,
            sql_equivalent=None,
            confidence_warning=confidence_warning,
            grounding_confidence=grounding_confidence,
        )
