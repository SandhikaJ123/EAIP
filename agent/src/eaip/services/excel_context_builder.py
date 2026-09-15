"""
Excel Context Builder Service
=============================

Builds ExcelContext for the Excel Query Engine by extracting metadata
from selected Excel documents (sheet names, column profiles, aggregates).

This service is called when the user selects Excel files and before
routing to determine if the Excel engine should be used.

Enhancements (v2):
- Dynamic column role detection (ID, Problem, Solution, Status, etc.)
- Multi-format date parsing
- Schema caching for performance
- Semantic column hints for LLM routing
"""

import structlog
import pandas as pd
import re
import hashlib
from pathlib import Path
from typing import Optional
from functools import lru_cache
from datetime import datetime

from sqlalchemy.orm import Session

from ..db.models import Document
from ..core.engine_router import ExcelContext

logger = structlog.get_logger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMA CACHE (Improvement #6)
# ═══════════════════════════════════════════════════════════════════════════════

_schema_cache: dict[str, dict] = {}  # file_path + mtime -> metadata
_cache_max_age_seconds = 300  # 5 minutes


def _get_cache_key(file_path: str) -> str:
    """Generate cache key from file path and modification time."""
    try:
        mtime = Path(file_path).stat().st_mtime
        return hashlib.md5(f"{file_path}:{mtime}".encode()).hexdigest()
    except Exception:
        return ""


def _get_cached_metadata(file_path: str) -> Optional[dict]:
    """Get cached metadata if available and fresh."""
    key = _get_cache_key(file_path)
    if key and key in _schema_cache:
        cached = _schema_cache[key]
        if datetime.now().timestamp() - cached.get("_cached_at", 0) < _cache_max_age_seconds:
            logger.debug("schema_cache_hit", file_path=file_path)
            return cached
    return None


def _set_cached_metadata(file_path: str, metadata: dict) -> None:
    """Cache metadata for file."""
    key = _get_cache_key(file_path)
    if key:
        metadata["_cached_at"] = datetime.now().timestamp()
        _schema_cache[key] = metadata
        logger.debug("schema_cache_set", file_path=file_path)


# ═══════════════════════════════════════════════════════════════════════════════
# SEMANTIC COLUMN ROLE DETECTION (Improvement #1)
# ═══════════════════════════════════════════════════════════════════════════════

# Role patterns for automatic detection
COLUMN_ROLE_PATTERNS = {
    "id": [
        r"^id$", r"_id$", r"^key$", r"issue.?key", r"ticket", r"defect.?id",
        r"ref", r"reference", r"code$", r"number$", r"^no$", r"^num$",
        r"sr.?no", r"serial", r"incident", r"case.?id", r"order.?id"
    ],
    "problem": [
        r"issue", r"problem", r"error", r"bug", r"defect", r"fault",
        r"summary", r"title", r"subject", r"description", r"^desc$",
        r"symptom", r"complaint", r"concern", r"topic"
    ],
    "solution": [
        r"solution", r"resolution", r"fix", r"answer", r"remedy",
        r"workaround", r"root.?cause", r"action.?taken", r"remarks",
        r"comment", r"notes", r"feedback", r"response", r"result"
    ],
    "status": [
        r"status", r"state", r"stage", r"phase", r"progress",
        r"condition", r"disposition", r"outcome", r"open.?close"
    ],
    "priority": [
        r"priority", r"severity", r"urgency", r"importance", r"level",
        r"critical", r"impact", r"risk", r"tier"
    ],
    "category": [
        r"category", r"type", r"class", r"group", r"department",
        r"team", r"module", r"component", r"product", r"area", r"domain"
    ],
    "assignee": [
        r"assign", r"owner", r"responsible", r"handler", r"agent",
        r"developer", r"analyst", r"engineer", r"user", r"created.?by"
    ],
    "date_created": [
        r"created", r"open.?date", r"raised", r"reported", r"logged",
        r"submitted", r"start.?date", r"inception"
    ],
    "date_resolved": [
        r"resolved", r"closed", r"completed", r"fixed", r"end.?date",
        r"finish", r"resolution.?date", r"closure"
    ],
    "customer": [
        r"customer", r"client", r"user", r"requester", r"contact",
        r"account", r"company", r"organization"
    ]
}


def _detect_column_role(col_name: str, col_type: str, profile: dict) -> str:
    """
    Detect semantic role of a column beyond just data type.
    
    Returns one of: id, problem, solution, status, priority, category,
    assignee, date_created, date_resolved, customer, metric, unknown
    """
    col_lower = col_name.lower().strip()
    
    # Check patterns for each role
    for role, patterns in COLUMN_ROLE_PATTERNS.items():
        for pattern in patterns:
            if re.search(pattern, col_lower, re.IGNORECASE):
                # Validate with data type
                if role == "id" and col_type not in ("identifier", "text", "numeric"):
                    continue
                if role in ("problem", "solution") and col_type not in ("text",):
                    continue
                if role in ("status", "priority", "category") and col_type not in ("categorical", "text"):
                    continue
                if role.startswith("date_") and col_type != "date":
                    continue
                return role
    
    # Fallback: infer from data characteristics
    if col_type == "identifier":
        return "id"
    if col_type == "categorical" and profile.get("unique_count", 0) < 10:
        return "category"
    if col_type == "date":
        return "date_created"  # Default date role
    if col_type in ("numeric", "currency", "percentage"):
        return "metric"
    if col_type == "text" and profile.get("unique_count", 0) > 50:
        # Long text with high cardinality - likely descriptions
        return "problem"
    
    return "unknown"


# ═══════════════════════════════════════════════════════════════════════════════
# MULTI-FORMAT DATE HANDLING (Improvement #3)
# ═══════════════════════════════════════════════════════════════════════════════

DATE_FORMATS = [
    "%Y-%m-%d", "%d-%m-%Y", "%m-%d-%Y",
    "%Y/%m/%d", "%d/%m/%Y", "%m/%d/%Y",
    "%Y.%m.%d", "%d.%m.%Y",
    "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
    "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
    "%d/%m/%Y %H:%M", "%m/%d/%Y %I:%M %p",
]


def _try_parse_dates(series: pd.Series) -> tuple[bool, Optional[pd.Series]]:
    """
    Try to parse a series as dates using multiple formats.
    
    Returns:
        (success: bool, parsed_series: Optional[pd.Series])
    """
    sample = series.dropna().head(100)
    if len(sample) == 0:
        return False, None
    
    # First try pandas auto-detection
    try:
        parsed = pd.to_datetime(sample, errors="raise", infer_datetime_format=True)
        if parsed.notna().sum() > len(sample) * 0.8:  # 80% success
            return True, pd.to_datetime(series, errors="coerce", infer_datetime_format=True)
    except Exception:
        pass
    
    # Try specific formats
    for fmt in DATE_FORMATS:
        try:
            parsed = pd.to_datetime(sample, format=fmt, errors="raise")
            if parsed.notna().sum() > len(sample) * 0.8:
                return True, pd.to_datetime(series, format=fmt, errors="coerce")
        except Exception:
            continue
    
    return False, None


# ═══════════════════════════════════════════════════════════════════════════════
# COLUMN TYPE DETECTION (Enhanced)
# ═══════════════════════════════════════════════════════════════════════════════


def _infer_column_type(series: pd.Series, col_name: str = "") -> str:
    """
    Infer semantic type of a column for query processing.

    Types (in detection order):
      empty      — all nulls
      boolean    — True/False values
      date       — datetime dtype or parseable date strings (multi-format)
      percentage — numeric values in 0-100 range with % in column name
      currency   — numeric col whose name implies monetary value
      identifier — high-cardinality text that looks like IDs/keys
      numeric    — generic numbers
      categorical — low-cardinality text (< 30% unique, < 25 distinct values)
      text       — everything else
    """
    non_null = series.dropna()
    if len(non_null) == 0:
        return "empty"

    dtype_str = str(series.dtype)
    col_lower = col_name.lower()

    # Boolean
    if "bool" in dtype_str:
        return "boolean"
    unique_vals = set(str(v).lower().strip() for v in non_null.unique()[:20])
    if unique_vals.issubset({"0", "1", "yes", "no", "true", "false", "y", "n", "t", "f"}):
        return "boolean"

    # Datetime (native)
    if "datetime" in dtype_str:
        return "date"

    # Numeric dtypes — further classify
    if "int" in dtype_str or "float" in dtype_str:
        # Percentage column
        if any(k in col_lower for k in ("perc", "pct", "percent", "ratio", "completion", "rate")):
            if float(non_null.max()) <= 100.0:
                return "percentage"
        # Currency column
        if any(k in col_lower for k in ("value", "revenue", "cost", "amount", "budget", "salary",
                                         "price", "fee", "charge", "income", "profit", "loss")):
            return "currency"
        return "numeric"

    # Object dtype — try multi-format date detection (Improvement #3)
    is_date, _ = _try_parse_dates(non_null)
    if is_date:
        return "date"

    # Identifier: high cardinality + looks like codes (short, alphanumeric)
    sample = non_null.head(100)
    unique_count = len(sample.unique())
    unique_ratio = unique_count / len(sample) if len(sample) > 0 else 0
    if unique_ratio > 0.8:
        # Check if values look like IDs/codes
        sample_str = sample.astype(str)
        avg_len = sample_str.str.len().mean()
        has_codes = sample_str.str.match(r"^[A-Za-z0-9_\-\.]+$").mean() > 0.8
        if avg_len < 25 and has_codes:
            return "identifier"

    # Categorical: low cardinality
    if unique_ratio < 0.3 and unique_count < 25:
        return "categorical"

    return "text"


def _compute_column_profile(series: pd.Series, col_type: str, col_name: str = "") -> dict:
    """Compute profile stats for a column based on its semantic type."""
    profile = {
        "null_count": int(series.isnull().sum()),
        "unique_count": int(series.nunique()),
    }

    if col_type in ("numeric", "currency", "percentage"):
        non_null = series.dropna()
        if len(non_null) > 0:
            profile["min"] = float(non_null.min())
            profile["max"] = float(non_null.max())
            profile["mean"] = float(non_null.mean())
            profile["sum"] = float(non_null.sum())
            profile["median"] = float(non_null.median())

    elif col_type in ("categorical", "identifier", "boolean"):
        value_counts = series.value_counts().head(15).to_dict()
        profile["top_values"] = {str(k): int(v) for k, v in value_counts.items()}

    elif col_type == "date":
        try:
            # Use multi-format parsing
            is_date, parsed = _try_parse_dates(series)
            if is_date and parsed is not None:
                dates = parsed.dropna()
            else:
                dates = pd.to_datetime(series.dropna(), errors="coerce").dropna()
            
            if len(dates) > 0:
                profile["min_date"] = str(dates.min().date())
                profile["max_date"] = str(dates.max().date())
                profile["date_count"] = int(len(dates))
                # Add date range in days
                profile["date_range_days"] = (dates.max() - dates.min()).days
        except Exception:
            pass

    elif col_type == "text":
        # Add sample values for text columns (helps LLM understand content)
        non_null = series.dropna()
        if len(non_null) > 0:
            samples = non_null.head(5).tolist()
            # Truncate long texts
            profile["sample_values"] = [str(s)[:100] for s in samples]
            # Average text length
            profile["avg_length"] = int(non_null.astype(str).str.len().mean())
    
    # Detect semantic role (Improvement #1)
    profile["role"] = _detect_column_role(col_name, col_type, profile)

    return profile


# ═══════════════════════════════════════════════════════════════════════════════
# EXCEL METADATA EXTRACTION
# ═══════════════════════════════════════════════════════════════════════════════


def extract_excel_metadata(file_path: str, use_cache: bool = True) -> dict:
    """
    Extract comprehensive metadata from an Excel file.
    
    Returns:
        {
            "sheets": ["Sheet1", "Sheet2"],
            "column_profiles": {
                "Sheet1": {
                    "ColumnA": {"type": "numeric", "role": "metric", "min": 0, "max": 100, ...},
                    ...
                }
            },
            "aggregates": {
                "Sheet1": {"row_count": 100, "col_count": 5, ...}
            },
            "has_pivot_sheet": False,
            "role_map": {
                "Sheet1": {"id": ["Issue key"], "solution": ["Resolution Remarks"], ...}
            }
        }
    """
    # Check cache first (Improvement #6)
    if use_cache:
        cached = _get_cached_metadata(file_path)
        if cached:
            return cached
    
    try:
        path = Path(file_path)
        if not path.exists():
            logger.warning("excel_file_not_found", path=file_path)
            return {"sheets": [], "column_profiles": {}, "aggregates": {}, "has_pivot_sheet": False, "role_map": {}}
        
        # Read all sheets
        dfs = pd.read_excel(file_path, sheet_name=None)
        
        sheets = list(dfs.keys())
        column_profiles = {}
        aggregates = {}
        role_map = {}  # New: maps roles to columns
        has_pivot_sheet = False
        
        for sheet_name, df in dfs.items():
            # Detect pivot sheets (named "Pivot" or have "pivot" in name)
            if "pivot" in sheet_name.lower():
                has_pivot_sheet = True
            
            # Column profiles
            sheet_profiles = {}
            sheet_roles: dict[str, list[str]] = {}  # role -> [columns]
            
            for col in df.columns:
                col_str = str(col)
                col_type = _infer_column_type(df[col], col_name=col_str)
                profile = _compute_column_profile(df[col], col_type, col_name=col_str)
                profile["type"] = col_type
                profile["name"] = col_str
                sheet_profiles[col_str] = profile
                
                # Build role map (Improvement #1)
                role = profile.get("role", "unknown")
                if role != "unknown":
                    sheet_roles.setdefault(role, []).append(col_str)

            column_profiles[sheet_name] = sheet_profiles
            role_map[sheet_name] = sheet_roles

            # Sheet-level aggregates — classify columns by semantic type
            type_map: dict[str, list[str]] = {}
            for col in df.columns:
                t = sheet_profiles[str(col)]["type"]
                type_map.setdefault(t, []).append(str(col))

            sheet_agg: dict = {
                "row_count": len(df),
                "col_count": len(df.columns),
                "columns": [str(c) for c in df.columns],
                "numeric_columns":    type_map.get("numeric", []),
                "currency_columns":   type_map.get("currency", []),
                "percentage_columns": type_map.get("percentage", []),
                "categorical_columns":type_map.get("categorical", []),
                "identifier_columns": type_map.get("identifier", []),
                "date_columns":       type_map.get("date", []),
                "boolean_columns":    type_map.get("boolean", []),
                "text_columns":       type_map.get("text", []),
                # Role-based column lists (Improvement #1)
                "id_columns":         sheet_roles.get("id", []),
                "problem_columns":    sheet_roles.get("problem", []),
                "solution_columns":   sheet_roles.get("solution", []),
                "status_columns":     sheet_roles.get("status", []),
                "priority_columns":   sheet_roles.get("priority", []),
                "category_columns":   sheet_roles.get("category", []),
            }

            # ── Derived: duration / SLA stats ────────────────────────────────
            # If there are two date columns (e.g. Created + Resolved), compute
            # resolution-time distribution so DURATION handler can serve
            # SLA queries from metadata alone (no Qdrant needed).
            date_cols = type_map.get("date", [])
            if len(date_cols) >= 2:
                try:
                    d1 = pd.to_datetime(df[date_cols[0]], errors="coerce")
                    d2 = pd.to_datetime(df[date_cols[1]], errors="coerce")
                    delta_hrs = ((d2 - d1).dt.total_seconds() / 3600).dropna()
                    delta_hrs = delta_hrs[delta_hrs > 0]  # ignore negative deltas
                    if len(delta_hrs) > 0:
                        sheet_agg["derived_duration"] = {
                            "start_col": date_cols[0],
                            "end_col":   date_cols[1],
                            "avg_hours":    round(float(delta_hrs.mean()), 1),
                            "median_hours": round(float(delta_hrs.median()), 1),
                            "max_hours":    round(float(delta_hrs.max()), 1),
                            "min_hours":    round(float(delta_hrs.min()), 1),
                            "count":        int(len(delta_hrs)),
                            "sla_buckets": {
                                "lt_4h":     int((delta_hrs < 4).sum()),
                                "lt_24h":    int((delta_hrs < 24).sum()),
                                "1_7_days":  int(((delta_hrs >= 24) & (delta_hrs < 168)).sum()),
                                "gt_7_days": int((delta_hrs >= 168).sum()),
                            },
                        }
                except Exception as dur_err:
                    logger.debug("duration_calc_skipped", error=str(dur_err))

            aggregates[sheet_name] = sheet_agg
        
        result = {
            "sheets": sheets,
            "column_profiles": column_profiles,
            "aggregates": aggregates,
            "has_pivot_sheet": has_pivot_sheet,
            "role_map": role_map,  # New: semantic role mapping
        }
        
        # Cache the result (Improvement #6)
        if use_cache:
            _set_cached_metadata(file_path, result)
        
        return result
    
    except Exception as e:
        logger.error("excel_metadata_extraction_failed", path=file_path, error=str(e))
        return {"sheets": [], "column_profiles": {}, "aggregates": {}, "has_pivot_sheet": False, "role_map": {}}


# ═══════════════════════════════════════════════════════════════════════════════
# CONTEXT BUILDER
# ═══════════════════════════════════════════════════════════════════════════════


def build_excel_context(
    doc_ids: list[str],
    db: Session,
) -> Optional[ExcelContext]:
    """
    Build ExcelContext for the given document IDs.
    
    Only builds context if at least one document is an Excel file.
    
    Args:
        doc_ids: List of document IDs selected by user
        db: Database session
    
    Returns:
        ExcelContext if Excel files found, None otherwise
    """
    if not doc_ids:
        return None
    
    # Query documents
    docs = db.query(Document).filter(Document.doc_id.in_(doc_ids)).all()
    
    if not docs:
        logger.warning("no_documents_found", doc_ids=doc_ids)
        return None
    
    # Filter to Excel files only
    # Check both file_path extension AND file_type field — some uploads store
    # UUID-only paths (no extension), so we need the file_type fallback.
    excel_extensions = {'.xlsx', '.xls', '.xlsm', '.xlsb'}
    excel_file_types = {'xlsx', 'xls', 'xlsm', 'xlsb',
                        'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                        'application/vnd.ms-excel'}
    excel_docs = [
        d for d in docs
        if Path(d.file_path).suffix.lower() in excel_extensions
        or (d.file_type or "").lower().split("/")[-1].split(".")[-1] in excel_file_types
        or (d.file_type or "").lower() in excel_file_types
    ]

    if not excel_docs:
        # No Excel files in selection
        return None
    
    # Build context from Excel files
    context = ExcelContext()
    
    for doc in excel_docs:
        context.doc_ids.append(doc.doc_id)
        context.doc_names.append(doc.title)
        context.excel_types.append(Path(doc.file_path).suffix.lower().lstrip('.'))
        
        # Extract metadata from file
        metadata = extract_excel_metadata(doc.file_path)
        
        context.sheet_names.append(metadata["sheets"])
        context.column_profiles.append(metadata["column_profiles"])
        context.aggregates.append(metadata["aggregates"])
        context.has_pivot_sheet.append(metadata["has_pivot_sheet"])
    
    logger.info(
        "excel_context_built",
        doc_count=len(excel_docs),
        total_sheets=sum(len(s) for s in context.sheet_names),
    )
    
    return context


def get_sheet_dataframe(
    file_path: str,
    sheet_name: Optional[str] = None,
) -> Optional[pd.DataFrame]:
    """
    Load a specific sheet from an Excel file as a DataFrame.
    
    Args:
        file_path: Path to Excel file
        sheet_name: Sheet to load (first sheet if None)
    
    Returns:
        DataFrame or None if loading fails
    """
    try:
        if sheet_name:
            return pd.read_excel(file_path, sheet_name=sheet_name)
        else:
            # Load first sheet
            return pd.read_excel(file_path)
    except Exception as e:
        logger.error("sheet_load_failed", path=file_path, sheet=sheet_name, error=str(e))
        return None


def get_all_sheets(file_path: str) -> dict[str, pd.DataFrame]:
    """
    Load all sheets from an Excel file.
    
    Returns:
        Dict mapping sheet names to DataFrames
    """
    try:
        return pd.read_excel(file_path, sheet_name=None)
    except Exception as e:
        logger.error("excel_load_failed", path=file_path, error=str(e))
        return {}


# ═══════════════════════════════════════════════════════════════════════════════
# SEMANTIC COLUMN MAPPING (Improvement #2)
# ═══════════════════════════════════════════════════════════════════════════════

# Question keywords that map to column roles
QUESTION_ROLE_MAPPING = {
    "id": ["id", "key", "number", "reference", "ticket", "issue", "defect", "case", "incident"],
    "problem": ["problem", "issue", "error", "bug", "defect", "fault", "symptom", "question", "topic"],
    "solution": ["solution", "fix", "resolution", "answer", "workaround", "remedy", "how to solve", 
                 "root cause", "action", "what was done", "remarks"],
    "status": ["status", "state", "stage", "open", "closed", "pending", "resolved", "progress"],
    "priority": ["priority", "severity", "urgency", "critical", "high", "medium", "low", "impact"],
    "category": ["category", "type", "department", "team", "product", "module", "area", "group"],
    "assignee": ["assigned", "owner", "developer", "engineer", "analyst", "who", "responsible"],
    "date_created": ["created", "opened", "raised", "reported", "submitted", "when was", "start date"],
    "date_resolved": ["resolved", "closed", "completed", "fixed", "end date", "finish"],
    "customer": ["customer", "client", "user", "requester", "account", "company"],
}


def map_question_to_columns(
    question: str,
    aggregates: dict,
    column_profiles: dict,
) -> dict[str, list[str]]:
    """
    Map a user question to relevant columns based on semantic understanding.
    
    This helps the query engine focus on the right columns when searching
    for answers, especially for questions like:
    - "What is the solution for X?" → maps to solution_columns
    - "Who is assigned to X?" → maps to assignee columns
    - "What is the status of X?" → maps to status columns
    
    Args:
        question: User's question text
        aggregates: Sheet aggregates with column type lists
        column_profiles: Column profiles with roles
    
    Returns:
        Dict mapping roles to relevant column names:
        {"solution": ["Resolution Remarks", "Solution Notes"], "id": ["Issue key"]}
    """
    q_lower = question.lower()
    matched_roles: dict[str, list[str]] = {}
    
    # Check which roles are relevant to the question
    for role, keywords in QUESTION_ROLE_MAPPING.items():
        for keyword in keywords:
            if keyword in q_lower:
                # Get columns with this role from aggregates
                role_key = f"{role}_columns"
                if role_key in aggregates:
                    cols = aggregates[role_key]
                    if cols:
                        matched_roles[role] = cols
                        break
                
                # Fallback: search column profiles for matching role
                for col_name, profile in column_profiles.items():
                    if profile.get("role") == role:
                        matched_roles.setdefault(role, []).append(col_name)
                break
    
    # If asking about solution/fix, also include problem columns for context
    if "solution" in matched_roles and "problem" not in matched_roles:
        if "problem_columns" in aggregates and aggregates["problem_columns"]:
            matched_roles["problem"] = aggregates["problem_columns"]
    
    # Always include ID column if available (for reference)
    if "id" not in matched_roles:
        if "id_columns" in aggregates and aggregates["id_columns"]:
            matched_roles["id"] = aggregates["id_columns"]
        elif "identifier_columns" in aggregates and aggregates["identifier_columns"]:
            matched_roles["id"] = aggregates["identifier_columns"]
    
    logger.debug("semantic_column_mapping", question=question[:50], matched_roles=matched_roles)
    return matched_roles


def get_relevant_columns_for_search(
    question: str,
    aggregates: dict,
    column_profiles: dict,
) -> list[str]:
    """
    Get ordered list of columns most relevant to the question for searching.
    
    Priority order:
    1. Solution columns (if asking about fix/resolution)
    2. Problem columns (if asking about issues)
    3. ID columns (for lookups)
    4. Text columns (general search)
    """
    role_map = map_question_to_columns(question, aggregates, column_profiles)
    
    columns = []
    # Priority order
    for role in ["solution", "problem", "id", "status", "category"]:
        if role in role_map:
            for col in role_map[role]:
                if col not in columns:
                    columns.append(col)
    
    # Add remaining text columns
    for col in aggregates.get("text_columns", []):
        if col not in columns:
            columns.append(col)
    
    return columns
