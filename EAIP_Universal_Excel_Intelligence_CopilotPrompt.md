# EAIP V2 — Universal Excel Intelligence Framework
## GitHub Copilot Implementation Prompt

> **Goal:** EAIP must intelligently read, understand, and answer queries on ANY complex Excel file —
> regardless of structure, sheet count, column types, layout pattern, or data quality.
> This prompt defines a generic, self-adapting Excel processing pipeline.

---

## Architecture Overview

```
Excel Upload
     │
     ▼
┌─────────────────────────────┐
│   ExcelIntelligenceEngine   │  ← Master orchestrator (NEW)
└────────────┬────────────────┘
             │
    ┌────────▼─────────┐
    │  SheetAnalyser   │  ← Detects sheet type, headers, layout
    └────────┬─────────┘
             │
    ┌────────▼─────────┐
    │  ColumnProfiler  │  ← Infers semantic type per column
    └────────┬─────────┘
             │
    ┌────────▼─────────┐
    │  DataNormaliser  │  ← Cleans dirty values, standardises
    └────────┬─────────┘
             │
    ┌────────▼─────────┐
    │  AggregateEngine │  ← Computes summaries per column type
    └────────┬─────────┘
             │
    ┌────────▼─────────┐
    │ UniversalChunker │  ← Chunks based on detected layout
    └────────┬─────────┘
             │
    ┌────────▼─────────┐
    │  QdrantIndexer   │  ← Enriched payloads + payload indexes
    └─────────────────-┘
```

---

## Task 1 — Sheet Analyser
**File:** `agent/src/eaip/services/excel_intelligence/sheet_analyser.py` (new)

Every sheet in a workbook can have a different layout. The `SheetAnalyser` must detect the layout before any extraction.

### 1a — Sheet Layout Types

```python
class SheetLayout(Enum):
    FLAT_TABLE       = "flat_table"       # Standard header row + data rows (most common)
    PIVOT_TABLE      = "pivot_table"      # Excel pivot table — multi-header, subtotals
    DASHBOARD        = "dashboard"        # KPI cards, sparse values, labels + numbers mixed
    MATRIX           = "matrix"           # Row labels × Column labels (cross-tab, no standard header)
    MULTI_HEADER     = "multi_header"     # 2–4 merged header rows before data starts
    REPORT           = "report"           # Narrative text mixed with data
    TRANSPOSED       = "transposed"       # Headers in column A, data in rows (rotated)
    EMPTY            = "empty"            # Blank or near-blank
```

### 1b — Layout Detection Rules

```python
def detect_layout(ws) -> SheetLayout:
    """
    Heuristics to detect sheet layout from openpyxl worksheet.
    Check in order — first match wins.
    """
    # 1. EMPTY: < 5 non-empty cells total
    non_empty = sum(1 for row in ws.iter_rows() for c in row if c.value is not None)
    if non_empty < 5:
        return SheetLayout.EMPTY

    # 2. PIVOT_TABLE: contains 'Grand Total' or 'Row Labels' or 'Column Labels' in first 10 rows
    pivot_markers = {'grand total', 'row labels', 'column labels', '(multiple items)', '(blank)'}
    first_10 = [str(c.value).lower() for row in list(ws.iter_rows())[:10] for c in row if c.value]
    if any(m in first_10 for m in pivot_markers):
        return SheetLayout.PIVOT_TABLE

    # 3. MULTI_HEADER: first 4 rows have merged cells OR many None cells in data area
    merge_ranges = list(ws.merged_cells.ranges)
    top_merges = [m for m in merge_ranges if m.min_row <= 4]
    if len(top_merges) > 3:
        return SheetLayout.MULTI_HEADER

    # 4. TRANSPOSED: column A is dense with labels, row 1 is sparse
    col_a_filled = sum(1 for row in ws.iter_rows(min_col=1, max_col=1) if row[0].value)
    row_1_filled = sum(1 for c in ws[1] if c.value)
    if col_a_filled > row_1_filled * 2:
        return SheetLayout.TRANSPOSED

    # 5. DASHBOARD: sparse grid with < 30% fill density, mixed text+numbers
    total_cells = ws.max_row * ws.max_column
    fill_density = non_empty / total_cells if total_cells > 0 else 0
    if fill_density < 0.3 and ws.max_row < 50:
        return SheetLayout.DASHBOARD

    # 6. MATRIX: row 1 has mostly numeric column headers, col 1 has row labels
    row1_vals = [c.value for c in ws[1] if c.value is not None]
    numeric_headers = sum(1 for v in row1_vals if isinstance(v, (int, float)))
    if numeric_headers > len(row1_vals) * 0.5:
        return SheetLayout.MATRIX

    # 7. FLAT_TABLE: default — header row + data rows
    return SheetLayout.FLAT_TABLE
```

### 1c — Multi-row Header Detection

```python
def detect_header_rows(ws, max_check: int = 5) -> int:
    """
    Returns the number of header rows (1-4) before data begins.
    Heuristic: header rows have high text density; first data row has numbers.
    """
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=max_check, values_only=True)):
        numeric_count = sum(1 for v in row if isinstance(v, (int, float)))
        text_count    = sum(1 for v in row if isinstance(v, str))
        # If > 30% of row is numeric → this is the first data row
        if numeric_count / max(len(row), 1) > 0.3 and i > 0:
            return i  # header rows = rows above this
    return 1  # default single header row
```

### 1d — Column Header Flattening for Multi-Header Sheets

```python
def flatten_headers(ws, header_row_count: int) -> list[str]:
    """
    Merge multi-row headers into single column names.
    e.g. Row1='Revenue', Row2='Q1' → 'Revenue_Q1'
    Handles merged cells by forward-filling the merged value.
    """
    header_parts = []
    for r in range(1, header_row_count + 1):
        row_vals = []
        for c in ws.iter_cols(min_row=r, max_row=r):
            cell = c[0]
            # Resolve merged cell value
            val = _get_merged_cell_value(ws, cell)
            row_vals.append(str(val).strip() if val else "")
        header_parts.append(row_vals)

    # Combine rows: skip empty parts, join with '_'
    n_cols = len(header_parts[0])
    flat = []
    for col_idx in range(n_cols):
        parts = [header_parts[r][col_idx] for r in range(len(header_parts))
                 if header_parts[r][col_idx]]
        flat.append("_".join(parts) if parts else f"Col_{col_idx+1}")
    return flat
```

---

## Task 2 — Column Profiler
**File:** `agent/src/eaip/services/excel_intelligence/column_profiler.py` (new)

For every column in a flat/multi-header sheet, detect semantic type automatically.

### 2a — Column Semantic Types

```python
class ColumnSemantic(Enum):
    IDENTIFIER   = "identifier"    # Unique IDs, codes (e.g. ADCB-1462, INV-001)
    DATE         = "date"          # Date/datetime values
    CURRENCY     = "currency"      # Monetary amounts (detect from values > 1000 or header keywords)
    PERCENTAGE   = "percentage"    # 0-100 or 0.0-1.0 values
    COUNT        = "count"         # Integer counts
    CATEGORY     = "category"      # Low-cardinality text (< 20 unique values)
    FREE_TEXT    = "free_text"     # High-cardinality text, descriptions (long strings)
    BOOLEAN      = "boolean"       # Yes/No, True/False, 1/0
    MEASURE      = "measure"       # Generic numeric metric
    IGNORED      = "ignored"       # Mostly empty, formulaic, or irrelevant
```

### 2b — Column Profiling Logic

```python
def profile_column(col_name: str, values: list) -> ColumnProfile:
    """
    Returns ColumnProfile with: semantic_type, dtype, null_count,
    unique_count, sample_values, min, max, top_values.
    """
    non_null = [v for v in values if v is not None and str(v).strip() not in ('', 'nan', 'NaN', 'None')]
    null_count = len(values) - len(non_null)
    unique_vals = list(set(str(v) for v in non_null))
    unique_count = len(unique_vals)

    # --- Type detection ---
    # DATE
    if all(isinstance(v, (datetime, date)) for v in non_null[:20]):
        return ColumnProfile(semantic=ColumnSemantic.DATE, ...)

    # IDENTIFIER — regex: starts with letters + digits, high cardinality, short
    if unique_count == len(non_null) and all(re.match(r'^[A-Z]{2,6}[-_]\d+', str(v)) for v in non_null[:10]):
        return ColumnProfile(semantic=ColumnSemantic.IDENTIFIER, ...)

    # BOOLEAN
    bool_vals = {'yes','no','true','false','y','n','1','0'}
    if set(str(v).lower() for v in non_null).issubset(bool_vals):
        return ColumnProfile(semantic=ColumnSemantic.BOOLEAN, ...)

    # PERCENTAGE — values 0-100 or 0.0-1.0, or column name has '%' or 'perc' or 'rate'
    if any(kw in col_name.lower() for kw in ['%','perc','rate','ratio','pct']):
        return ColumnProfile(semantic=ColumnSemantic.PERCENTAGE, ...)
    if all(isinstance(v, float) and 0.0 <= v <= 1.0 for v in non_null[:20]):
        return ColumnProfile(semantic=ColumnSemantic.PERCENTAGE, ...)

    # CURRENCY — large numbers, or column name has money keywords
    money_kw = ['revenue','amount','value','cost','price','budget','fee','payment','salary','po_value']
    if any(kw in col_name.lower() for kw in money_kw):
        return ColumnProfile(semantic=ColumnSemantic.CURRENCY, ...)

    # CATEGORY — text with < 30 unique values
    if unique_count <= 30 and all(isinstance(v, str) for v in non_null):
        return ColumnProfile(semantic=ColumnSemantic.CATEGORY, ...)

    # FREE_TEXT — long strings
    avg_len = sum(len(str(v)) for v in non_null[:20]) / max(len(non_null[:20]), 1)
    if avg_len > 80:
        return ColumnProfile(semantic=ColumnSemantic.FREE_TEXT, ...)

    # COUNT — small integers
    if all(isinstance(v, int) for v in non_null[:20]):
        return ColumnProfile(semantic=ColumnSemantic.COUNT, ...)

    return ColumnProfile(semantic=ColumnSemantic.MEASURE, ...)
```

### 2c — Column Profile Output

```python
@dataclass
class ColumnProfile:
    name: str
    semantic: ColumnSemantic
    dtype: str                # 'int', 'float', 'str', 'datetime'
    null_pct: float           # 0.0 - 1.0
    unique_count: int
    top_values: list          # top 5 most frequent (for CATEGORY)
    min_val: Any              # for numeric/date
    max_val: Any
    avg_val: float | None     # for numeric
    sample: list              # 3 sample values
    is_key_column: bool       # likely an important/grouping column
```

---

## Task 3 — Data Normaliser
**File:** `agent/src/eaip/services/excel_intelligence/data_normaliser.py` (new)

### 3a — Auto-Normalisation for CATEGORY columns

```python
def auto_normalise_categories(values: list[str]) -> dict[str, str]:
    """
    Build a normalisation map for a CATEGORY column automatically.
    Groups variants by: lowercase, stripped, common abbreviation expansion.

    Algorithm:
    1. Group values by their lowercase+stripped form
    2. Within each group, pick the most frequent variant as canonical
    3. Return {variant: canonical} map

    Example:
    Input:  ['ML', 'ml', 'ML', 'Machine Learning', 'ML']
    Groups: {'ml': ['ML','ML','ML','ml'], 'machine learning': ['Machine Learning']}
    Output: {'ml': 'ML', 'machine learning': 'ML'}  # ML is most frequent → canonical
    """
    from collections import Counter
    groups = defaultdict(list)
    for v in values:
        key = str(v).strip().lower()
        groups[key].append(str(v).strip())

    norm_map = {}
    for key, variants in groups.items():
        canonical = Counter(variants).most_common(1)[0][0]
        for v in set(variants):
            if v != canonical:
                norm_map[v] = canonical
    return norm_map
```

### 3b — Whitespace and Type Cleaning

```python
def clean_value(value: Any, semantic: ColumnSemantic) -> Any:
    """Universal value cleaner per semantic type."""
    if value is None: return None

    if semantic == ColumnSemantic.CATEGORY:
        return str(value).strip()  # normalisation handled by norm_map

    if semantic == ColumnSemantic.CURRENCY:
        # Remove currency symbols, commas; convert to float
        s = str(value).replace(',', '').replace('₹','').replace('$','').replace('AED','').strip()
        try: return float(s)
        except: return None

    if semantic == ColumnSemantic.PERCENTAGE:
        v = float(value) if isinstance(value, (int, float)) else None
        if v and v > 1.0: v = v / 100  # normalise to 0-1 range
        return v

    if semantic == ColumnSemantic.DATE:
        if isinstance(value, (datetime, date)): return value
        # Try common string formats
        for fmt in ('%d/%m/%Y','%m/%d/%Y','%Y-%m-%d','%d-%m-%Y','%d %b %Y'):
            try: return datetime.strptime(str(value).strip(), fmt)
            except: continue
        return None

    if semantic == ColumnSemantic.FREE_TEXT:
        # Strip Jira-style markup, extra whitespace, URLs
        text = re.sub(r'\[.*?\|.*?\|.*?\]', '', str(value))  # Jira smart-links
        text = re.sub(r'https?://\S+', '[url]', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text[:2000]  # hard cap long descriptions

    return value
```

### 3c — Cross-Column Validation

```python
def detect_misplaced_values(df, profiles: dict[str, ColumnProfile]) -> list[dict]:
    """
    Detect values that belong to a different column.
    Example: product codes (AL/CC/ML) appearing in a Priority column.

    Strategy: for each CATEGORY column, check if any of its values
    match the top_values of another CATEGORY column in the same sheet.
    Flag as 'misplaced' and set to None.
    """
    issues = []
    category_cols = {name: p for name, p in profiles.items() if p.semantic == ColumnSemantic.CATEGORY}
    for col_a, prof_a in category_cols.items():
        for col_b, prof_b in category_cols.items():
            if col_a == col_b: continue
            contamination = set(prof_a.top_values) & set(prof_b.top_values)
            if contamination:
                issues.append({
                    "column": col_a,
                    "contaminated_by": col_b,
                    "values": list(contamination),
                    "action": "set_to_null"
                })
    return issues
```

---

## Task 4 — Universal Aggregate Engine
**File:** `agent/src/eaip/services/excel_intelligence/aggregate_engine.py` (new)

Computes the right aggregates automatically based on column semantics — no hardcoding.

```python
def compute_aggregates(df, profiles: dict[str, ColumnProfile]) -> dict:
    """
    Auto-compute relevant aggregates per column type.
    Returns a structured dict stored in Document.extra_metadata['aggregates'].
    """
    result = {
        "row_count": len(df),
        "columns": {},
        "date_range": {},
        "category_distributions": {},
        "numeric_summaries": {},
        "text_stats": {},
        "completeness": {},
    }

    for col, prof in profiles.items():
        series = df[col].dropna()
        completeness = 1 - prof.null_pct
        result["completeness"][col] = round(completeness, 3)

        if prof.semantic == ColumnSemantic.DATE:
            result["date_range"][col] = {
                "min": series.min().isoformat() if len(series) else None,
                "max": series.max().isoformat() if len(series) else None,
                "span_days": (series.max() - series.min()).days if len(series) > 1 else 0,
                "monthly_counts": series.dt.to_period('M').value_counts().to_dict(),
            }

        elif prof.semantic in (ColumnSemantic.CURRENCY, ColumnSemantic.MEASURE, ColumnSemantic.COUNT):
            result["numeric_summaries"][col] = {
                "sum": float(series.sum()),
                "mean": float(series.mean()),
                "median": float(series.median()),
                "min": float(series.min()),
                "max": float(series.max()),
                "max_row": df.loc[series.idxmax()].to_dict() if len(series) else {},
                "min_row": df.loc[series.idxmin()].to_dict() if len(series) else {},
                "std": float(series.std()),
            }

        elif prof.semantic == ColumnSemantic.PERCENTAGE:
            result["numeric_summaries"][col] = {
                "mean_pct": float(series.mean() * 100),
                "count_100pct": int((series >= 0.99).sum()),
                "count_zero": int((series == 0).sum()),
                "distribution": {
                    "0-25%": int(((series >= 0) & (series < 0.25)).sum()),
                    "25-50%": int(((series >= 0.25) & (series < 0.50)).sum()),
                    "50-75%": int(((series >= 0.50) & (series < 0.75)).sum()),
                    "75-100%": int((series >= 0.75).sum()),
                }
            }

        elif prof.semantic == ColumnSemantic.CATEGORY:
            vc = series.value_counts()
            result["category_distributions"][col] = {
                "unique_count": int(vc.shape[0]),
                "top_values": vc.head(20).to_dict(),
                "null_count": int(df[col].isna().sum()),
            }

        elif prof.semantic == ColumnSemantic.FREE_TEXT:
            result["text_stats"][col] = {
                "avg_length": int(series.str.len().mean()),
                "max_length": int(series.str.len().max()),
                "empty_count": int((series.str.strip() == '').sum()),
            }

    # Auto-compute derived metrics: if two DATE columns exist, compute duration
    date_cols = [c for c, p in profiles.items() if p.semantic == ColumnSemantic.DATE]
    if len(date_cols) >= 2:
        c1, c2 = date_cols[0], date_cols[1]
        duration_hours = (df[c2] - df[c1]).dt.total_seconds() / 3600
        resolved = duration_hours.dropna()
        if len(resolved) > 0:
            result["derived_duration"] = {
                "col_from": c1, "col_to": c2,
                "avg_hours": float(resolved.mean()),
                "median_hours": float(resolved.median()),
                "max_hours": float(resolved.max()),
                "sla_buckets": {
                    "lt_24h": int((resolved <= 24).sum()),
                    "1_to_3_days": int(((resolved > 24) & (resolved <= 72)).sum()),
                    "3_to_7_days": int(((resolved > 72) & (resolved <= 168)).sum()),
                    "gt_7_days": int((resolved > 168).sum()),
                }
            }

    return result
```

### 4a — Aggregates Text Block Generator

```python
def aggregates_to_text(aggregates: dict, profiles: dict) -> str:
    """
    Convert the aggregates dict to a human-readable text block
    suitable for embedding in the extracted text and Haiku summarisation.
    """
    lines = [f"=== Aggregates ===", f"Total rows: {aggregates['row_count']}"]

    for col, dist in aggregates.get('category_distributions', {}).items():
        top = ', '.join(f"{k}={v}" for k, v in list(dist['top_values'].items())[:8])
        lines.append(f"{col} ({dist['unique_count']} unique): {top}")

    for col, stats in aggregates.get('numeric_summaries', {}).items():
        sem = profiles[col].semantic.value
        if sem == 'currency':
            lines.append(f"{col}: total={stats['sum']:,.0f}, avg={stats['mean']:,.0f}, max={stats['max']:,.0f}")
        elif sem == 'percentage':
            lines.append(f"{col}: avg={stats['mean_pct']:.1f}%, 100% completions={stats['count_100pct']}")
        else:
            lines.append(f"{col}: sum={stats['sum']:,.0f}, avg={stats['mean']:,.2f}, max={stats['max']:,.2f}")

    for col, dr in aggregates.get('date_range', {}).items():
        lines.append(f"{col}: {dr['min'][:10]} to {dr['max'][:10]} ({dr['span_days']} days)")

    if 'derived_duration' in aggregates:
        d = aggregates['derived_duration']
        lines.append(f"Duration ({d['col_from']}→{d['col_to']}): avg={d['avg_hours']:.1f}h, "
                     f"median={d['median_hours']:.1f}h, max={d['max_hours']:.1f}h")

    return '\n'.join(lines)
```

---

## Task 5 — Universal Chunking Strategy
**File:** `agent/src/eaip/services/excel_intelligence/universal_chunker.py` (new)

```python
def chunk_sheet(df, profiles, layout: SheetLayout, sheet_name: str) -> list[ExcelChunk]:
    """
    Choose the right chunking strategy based on detected layout.
    All strategies produce ExcelChunk objects with rich metadata.
    """
    if layout == SheetLayout.FLAT_TABLE:
        return _chunk_flat_table(df, profiles, sheet_name)

    elif layout == SheetLayout.PIVOT_TABLE:
        return _chunk_pivot_table(df, sheet_name)

    elif layout == SheetLayout.MATRIX:
        return _chunk_matrix(df, sheet_name)

    elif layout == SheetLayout.DASHBOARD:
        return _chunk_dashboard(df, sheet_name)

    elif layout == SheetLayout.MULTI_HEADER:
        return _chunk_multi_header(df, profiles, sheet_name)

    elif layout == SheetLayout.TRANSPOSED:
        df_T = df.set_index(df.columns[0]).T.reset_index()
        return _chunk_flat_table(df_T, profiles, sheet_name)

    else:  # REPORT / fallback
        return _chunk_as_text_blocks(df, sheet_name)
```

### 5a — Flat Table Chunking (primary strategy)

```python
def _chunk_flat_table(df, profiles, sheet_name) -> list[ExcelChunk]:
    """
    Smart grouping: chunk by primary CATEGORY column if present.
    Falls back to fixed-row-count chunking.
    """
    # Find best grouping column: highest-cardinality CATEGORY that is also an ID or key dimension
    category_cols = [c for c, p in profiles.items()
                     if p.semantic == ColumnSemantic.CATEGORY and p.is_key_column]

    if category_cols:
        # Group by primary category (e.g. Priority, Product, Status, Department)
        group_col = category_cols[0]
        chunks = []
        for group_val, group_df in df.groupby(group_col, sort=False):
            text = _rows_to_text(group_df, profiles)
            chunks.append(ExcelChunk(
                text=text,
                sheet_name=sheet_name,
                row_start=group_df.index.min(),
                row_end=group_df.index.max(),
                group_by={group_col: str(group_val)},
                filter_tags={group_col: str(group_val)},
                row_count=len(group_df),
            ))
        # Sub-split any chunk exceeding MAX_CHUNK_CHARS
        return _split_oversized_chunks(chunks, profiles)

    else:
        # Fixed row-count chunking — 50 rows per chunk (adjustable)
        return _chunk_by_row_count(df, profiles, sheet_name, rows_per_chunk=50)
```

### 5b — Row to Text Conversion (two forms always)

```python
def _row_to_text(row: dict, profiles: dict) -> tuple[str, str]:
    """
    Returns (structured_line, natural_language_sentence) for any row.
    structured_line: KEY=val | KEY=val | ...  (key fields first, long text last)
    natural_language: auto-generated sentence from column semantics
    """
    # Order: IDENTIFIER → DATE → CATEGORY → COUNT/CURRENCY/MEASURE → PERCENTAGE → FREE_TEXT (last)
    order = [ColumnSemantic.IDENTIFIER, ColumnSemantic.DATE, ColumnSemantic.CATEGORY,
             ColumnSemantic.COUNT, ColumnSemantic.CURRENCY, ColumnSemantic.MEASURE,
             ColumnSemantic.PERCENTAGE, ColumnSemantic.BOOLEAN, ColumnSemantic.FREE_TEXT]

    ordered_cols = sorted(row.keys(), key=lambda c: order.index(profiles[c].semantic)
                          if c in profiles and profiles[c].semantic in order else 99)

    # Structured line — skip nulls, truncate FREE_TEXT to 200 chars inline
    parts = []
    for col in ordered_cols:
        val = row.get(col)
        if val is None or str(val).strip() == '': continue
        if profiles.get(col) and profiles[col].semantic == ColumnSemantic.FREE_TEXT:
            val = str(val)[:200] + ('...' if len(str(val)) > 200 else '')
        parts.append(f"{col}={val}")
    structured = " | ".join(parts)

    # Natural language — template-based using column semantics
    nl_parts = []
    id_col = next((c for c in ordered_cols if profiles.get(c) and
                   profiles[c].semantic == ColumnSemantic.IDENTIFIER and row.get(c)), None)
    subject = f"Record {row.get(id_col)}" if id_col else "This record"

    cats = [(c, row[c]) for c in ordered_cols if profiles.get(c) and
            profiles[c].semantic == ColumnSemantic.CATEGORY and row.get(c)]
    nums = [(c, row[c]) for c in ordered_cols if profiles.get(c) and
            profiles[c].semantic in (ColumnSemantic.CURRENCY, ColumnSemantic.MEASURE,
                                      ColumnSemantic.COUNT) and row.get(c)]
    dates = [(c, row[c]) for c in ordered_cols if profiles.get(c) and
             profiles[c].semantic == ColumnSemantic.DATE and row.get(c)]

    nl = subject
    if cats:
        nl += " is " + ", ".join(f"{v} ({c})" for c, v in cats[:3])
    if nums:
        nl += ". " + ", ".join(f"{c} is {v:,.2f}" if isinstance(v, float) else f"{c} is {v:,}" for c, v in nums[:4])
    if dates:
        nl += ". " + ", ".join(f"{c}: {v.strftime('%d %b %Y') if hasattr(v,'strftime') else v}" for c, v in dates[:2])

    return structured, nl.strip()
```

### 5c — Pivot Table Chunking

```python
def _chunk_pivot_table(df, sheet_name) -> list[ExcelChunk]:
    """
    For pivot-layout sheets: extract key-value pairs from sparse grid.
    Scan for label-value pairs using a sliding window.
    """
    kv_pairs = []
    for i, row in df.iterrows():
        vals = [v for v in row if v is not None and str(v).strip()]
        # Pattern: [label, value] pairs
        for j in range(0, len(vals) - 1, 2):
            label = str(vals[j]).strip()
            value = vals[j+1]
            if label and not label.startswith('(') and len(label) > 2:
                kv_pairs.append(f"{label}: {value}")

    text = f"=== Sheet: {sheet_name} (Summary/Pivot) ===\n" + '\n'.join(kv_pairs)
    return [ExcelChunk(text=text, sheet_name=sheet_name, row_count=len(kv_pairs),
                       filter_tags={"sheet_type": "pivot_summary"})]
```

---

## Task 6 — ExcelChunk Data Model & Qdrant Payload
**File:** `agent/src/eaip/services/excel_intelligence/models.py` (new)

```python
@dataclass
class ExcelChunk:
    text: str                      # combined structured + NL text
    sheet_name: str
    row_start: int = 0
    row_end: int = 0
    row_count: int = 0
    group_by: dict = field(default_factory=dict)    # {col: value} this chunk is grouped by
    filter_tags: dict = field(default_factory=dict) # Qdrant payload filter fields
    column_names: list = field(default_factory=list)
    free_text_chunks: list = field(default_factory=list)  # separate desc chunks

# Qdrant payload built from ExcelChunk:
def to_qdrant_payload(chunk: ExcelChunk, doc_id: str, extra_meta: dict) -> dict:
    return {
        "doc_id": doc_id,
        "doc_type": "xlsx",
        "sheet_name": chunk.sheet_name,
        "row_range": f"{chunk.row_start}-{chunk.row_end}",
        "row_count": chunk.row_count,
        "column_names": chunk.column_names,
        **chunk.filter_tags,   # e.g. Priority=Critical, Product=CC, Status=Open
        # Qdrant will index any field whose key is registered as a payload index
    }
```

**Register dynamic payload indexes** — after profiling any new Excel file:
```python
def register_payload_indexes(collection_name: str, profiles: dict, qdrant_client):
    """Register a Qdrant keyword payload index for every CATEGORY column."""
    for col, prof in profiles.items():
        if prof.semantic == ColumnSemantic.CATEGORY:
            qdrant_client.create_payload_index(
                collection_name=collection_name,
                field_name=col.lower().replace(' ', '_'),
                field_schema=PayloadSchemaType.KEYWORD,
            )
```

---

## Task 7 — Universal Excel Query Resolver
**File:** `agent/src/eaip/engines/excel_query_engine.py` — enhance `ExcelQueryEngine`

### 7a — Query Intent Detection for Any Excel

```python
def detect_excel_query_intent(question: str, profiles: dict) -> ExcelQueryIntent:
    """
    Detect query intent from question text + column profile context.
    Works for any Excel — no hardcoded domain knowledge.
    """
    q = question.lower()

    # LOOKUP: mentions a specific value that matches an IDENTIFIER column
    for col, prof in profiles.items():
        if prof.semantic == ColumnSemantic.IDENTIFIER:
            # Check if any identifier pattern appears in question
            sample_pattern = re.escape(str(prof.sample[0]).split('-')[0]) if prof.sample else None
            if sample_pattern and re.search(rf'{sample_pattern}[-_]\d+', question, re.IGNORECASE):
                return ExcelQueryIntent.LOOKUP

    # AGGREGATE: count/sum/average keywords
    if re.search(r'\b(how many|total|sum|count|average|avg|mean|max|min|highest|lowest)\b', q):
        return ExcelQueryIntent.AGGREGATE

    # TREND: time-based keywords + DATE column present
    has_date_col = any(p.semantic == ColumnSemantic.DATE for p in profiles.values())
    if has_date_col and re.search(r'\b(trend|over time|by month|by week|by year|monthly|weekly|pattern)\b', q):
        return ExcelQueryIntent.TREND

    # COMPARISON: compare/versus keywords + CATEGORY column present
    has_cat_col = any(p.semantic == ColumnSemantic.CATEGORY for p in profiles.values())
    if has_cat_col and re.search(r'\b(compare|vs|versus|difference|breakdown|by [a-z]+)\b', q):
        return ExcelQueryIntent.COMPARISON

    # FILTER: "show me X where Y = Z" pattern
    if re.search(r'\b(show|list|find|filter|where|only|that are|which are)\b', q):
        return ExcelQueryIntent.FILTER

    # DURATION: resolution time, how long, SLA
    if re.search(r'\b(how long|resolution time|duration|days to|sla|turnaround)\b', q):
        return ExcelQueryIntent.DURATION

    return ExcelQueryIntent.GENERAL
```

### 7b — Dynamic Filter Extraction

```python
def extract_filters_from_question(question: str, profiles: dict, aggregates: dict) -> dict:
    """
    Extract filter conditions from natural language question.
    Matches question words against known category values from column profiles.

    Example:
      question = "show open Critical CC defects"
      profiles has: Status (CATEGORY, values=['Open','Resolved']),
                    Priority (CATEGORY, values=['Critical','High','Medium']),
                    Product (CATEGORY, values=['CC','AL','PIL'])
      returns: {"Status": "Open", "Priority": "Critical", "Product": "CC"}
    """
    filters = {}
    q_lower = question.lower()

    for col, prof in profiles.items():
        if prof.semantic != ColumnSemantic.CATEGORY: continue
        for val in prof.top_values:
            if str(val).lower() in q_lower:
                filters[col] = val
                break  # take first match per column

    return filters
```

### 7c — Response Format Selection

```python
def select_response_format(intent: ExcelQueryIntent, row_count: int) -> ResponseFormat:
    """Universal response format selection — works for any Excel."""
    return {
        ExcelQueryIntent.LOOKUP:     ResponseFormat.RECORD_CARD,
        ExcelQueryIntent.AGGREGATE:  ResponseFormat.KPI_CARDS,
        ExcelQueryIntent.TREND:      ResponseFormat.LINE_CHART,
        ExcelQueryIntent.COMPARISON: ResponseFormat.BAR_CHART if row_count > 5 else ResponseFormat.TABLE,
        ExcelQueryIntent.FILTER:     ResponseFormat.TABLE,
        ExcelQueryIntent.DURATION:   ResponseFormat.KPI_CARDS_WITH_CHART,
        ExcelQueryIntent.GENERAL:    ResponseFormat.TABLE if row_count <= 20 else ResponseFormat.SUMMARY,
    }[intent]
```

---

## Task 8 — ExcelIntelligenceEngine Orchestrator
**File:** `agent/src/eaip/services/excel_intelligence/__init__.py` (new)

```python
class ExcelIntelligenceEngine:
    """
    Master orchestrator — called at ingestion time for any .xlsx/.xls file.
    Produces: enriched text for Qdrant, aggregates for metadata, column profiles.
    """

    def process(self, file_path: str, doc_id: str) -> ExcelProcessingResult:
        wb = openpyxl.load_workbook(file_path, data_only=True)
        all_chunks = []
        all_profiles = {}
        all_aggregates = {}

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]

            # Step 1: Detect layout
            layout = SheetAnalyser.detect_layout(ws)
            if layout == SheetLayout.EMPTY:
                continue

            header_rows = SheetAnalyser.detect_header_rows(ws)
            headers = SheetAnalyser.flatten_headers(ws, header_rows)

            # Step 2: Load into DataFrame
            df = self._ws_to_df(ws, headers, header_rows)

            # Step 3: Profile columns
            profiles = {col: ColumnProfiler.profile_column(col, df[col].tolist())
                        for col in df.columns}
            all_profiles[sheet_name] = profiles

            # Step 4: Normalise
            norm_maps = {col: DataNormaliser.auto_normalise_categories(df[col].tolist())
                         for col, p in profiles.items() if p.semantic == ColumnSemantic.CATEGORY}
            dq_issues = DataNormaliser.detect_misplaced_values(df, profiles)
            df = DataNormaliser.apply(df, profiles, norm_maps, dq_issues)

            # Step 5: Compute aggregates
            aggregates = AggregateEngine.compute_aggregates(df, profiles)
            aggregates['dq_issues'] = dq_issues
            all_aggregates[sheet_name] = aggregates

            # Step 6: Chunk
            chunks = UniversalChunker.chunk_sheet(df, profiles, layout, sheet_name)
            all_chunks.extend(chunks)

        # Build schema block (prepended to all extracted text)
        schema_text = self._build_schema_block(all_profiles, all_aggregates)
        # Prepend schema to first chunk of each sheet
        self._prepend_schema(all_chunks, schema_text)

        return ExcelProcessingResult(
            chunks=all_chunks,
            profiles=all_profiles,
            aggregates=all_aggregates,
            schema_text=schema_text,
            excel_type=self._detect_excel_type(all_profiles),  # generic classification
        )

    def _detect_excel_type(self, profiles: dict) -> str:
        """
        Classify Excel file type generically from column names.
        Returns a string tag stored in Qdrant payload.
        """
        all_cols = ' '.join(col.lower() for sheet_profiles in profiles.values()
                            for col in sheet_profiles.keys())
        if any(kw in all_cols for kw in ['defect','issue','bug','incident','priority','resolution']):
            return 'defect_tracker'
        if any(kw in all_cols for kw in ['revenue','po_value','billing','invoice','amount']):
            return 'financial_report'
        if any(kw in all_cols for kw in ['employee','salary','department','designation','hiredate']):
            return 'hr_data'
        if any(kw in all_cols for kw in ['inventory','stock','sku','quantity','warehouse']):
            return 'inventory'
        if any(kw in all_cols for kw in ['project','milestone','task','sprint','status','assignee']):
            return 'project_tracker'
        return 'generic_data'
```

---

## File Creation Checklist

| File | Type |
|------|------|
| `services/excel_intelligence/__init__.py` | New — orchestrator |
| `services/excel_intelligence/sheet_analyser.py` | New — layout detection |
| `services/excel_intelligence/column_profiler.py` | New — semantic type inference |
| `services/excel_intelligence/data_normaliser.py` | New — cleaning + validation |
| `services/excel_intelligence/aggregate_engine.py` | New — universal aggregation |
| `services/excel_intelligence/universal_chunker.py` | New — layout-aware chunking |
| `services/excel_intelligence/models.py` | New — ExcelChunk, ColumnProfile |
| `services/document_processor.py` | Modify — call ExcelIntelligenceEngine |
| `engines/excel_query_engine.py` | Modify — use dynamic intent + filter extraction |
| `core/intent_classifier.py` | Modify — pass column profiles to intent routing |

---

## Capability Matrix (after implementation)

| Excel File Type | Sheet Types | Auto-detected | Correct Chunking | Accurate Queries |
|----------------|------------|---------------|-----------------|-----------------|
| Defect/Ticket tracker | Flat + Pivot | ✅ defect_tracker | By Priority group | Count open, SLA, trends |
| Financial report | Flat + Dashboard | ✅ financial_report | By time period | Revenue totals, comparisons |
| HR data | Flat | ✅ hr_data | By department | Headcount, salary bands |
| Inventory | Flat | ✅ inventory | By SKU/category | Stock levels, low stock |
| Project tracker | Flat + Matrix | ✅ project_tracker | By status/milestone | Progress, overdue tasks |
| Multi-sheet workbook | Mixed layouts | ✅ per sheet | Per layout type | Cross-sheet queries |
| Pivot-heavy report | Pivot + Dashboard | ✅ pivot_table | KV extraction | Summary values |
| Matrix / cross-tab | Matrix | ✅ matrix | Transposed rows | Cell lookups |
| Any unknown Excel | Auto | ✅ generic_data | Fixed row-count | Aggregate + filter |

---

## Copilot Prompts Per Task

| Task | Prompt |
|------|--------|
| Task 1 | `Create SheetAnalyser in excel_intelligence/sheet_analyser.py. Implement detect_layout() using the 7 SheetLayout enum values and heuristics: pivot markers, merge density, fill density, transposed pattern. Implement detect_header_rows() and flatten_headers() for multi-row merged headers.` |
| Task 2 | `Create ColumnProfiler in excel_intelligence/column_profiler.py. Implement profile_column() returning ColumnProfile with semantic type detection for: IDENTIFIER (regex ID pattern), DATE (isinstance check), BOOLEAN, PERCENTAGE (0-1 range or header keyword), CURRENCY (money keywords), CATEGORY (< 30 unique), FREE_TEXT (avg len > 80), COUNT (integers), MEASURE (default).` |
| Task 3 | `Create DataNormaliser in excel_intelligence/data_normaliser.py. Implement auto_normalise_categories() using Counter to find canonical form per group. Implement clean_value() per ColumnSemantic. Implement detect_misplaced_values() to flag values from one CATEGORY column that appear in another CATEGORY column.` |
| Task 4 | `Create AggregateEngine in excel_intelligence/aggregate_engine.py. compute_aggregates() auto-selects the right stats per ColumnSemantic: date_range + monthly_counts for DATE, sum/mean/median/max for CURRENCY/MEASURE, top_values for CATEGORY, SLA buckets for PERCENTAGE, and auto-computed duration when two DATE columns exist. Also write aggregates_to_text() to produce a readable text block.` |
| Task 5 | `Create UniversalChunker in excel_intelligence/universal_chunker.py. chunk_sheet() dispatches to the right strategy per SheetLayout. _chunk_flat_table() groups by primary CATEGORY column when available, else fixed row count. _row_to_text() always emits two forms: structured (key fields ordered by semantic importance) and natural language (auto-generated sentence). _chunk_pivot_table() extracts label-value pairs.` |
| Task 8 | `Create ExcelIntelligenceEngine in excel_intelligence/__init__.py orchestrating: SheetAnalyser → ColumnProfiler → DataNormaliser → AggregateEngine → UniversalChunker for each sheet in the workbook. Call from document_processor._extract_xlsx(). Auto-classify excel_type from column name keywords. Return ExcelProcessingResult.` |
