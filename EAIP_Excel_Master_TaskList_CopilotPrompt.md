# EAIP V2 — Excel Intelligence: Master Task List
## Consolidated GitHub Copilot Implementation Prompt

> **Consolidates:** Excel DocType Enhancement + ADCB Deep-Dive + Universal Intelligence Framework + Engine Routing + Feature Map
> **Total tasks:** 32 across 7 layers
> **Build order:** Layer 1 → 7 (each layer depends on the previous)

---

## Implementation Layers

```
Layer 1 — File Handling          Tasks 1–3    (ingestion foundation)
Layer 2 — Sheet Intelligence     Tasks 4–6    (layout + header detection)
Layer 3 — Data Intelligence      Tasks 7–10   (profiling, normalisation, aggregation)
Layer 4 — Indexing & Storage     Tasks 11–13  (Qdrant, metadata, chunking)
Layer 5 — Query Engine           Tasks 14–20  (all query intent handlers)
Layer 6 — API & Routing          Tasks 21–23  (engine router, endpoints)
Layer 7 — Frontend               Tasks 24–26  (filter, response card, sheet selector)

Advanced (build after Layer 7)   Tasks 27–32
```

---

## Layer 1 — File Handling

### Task 1 — Multi-Format Ingestion Entry Point
**File:** `agent/src/eaip/services/document_processor.py`
**Priority:** P0 — foundation for everything

- [ ] Route `.xlsx`, `.xls`, `.csv` files to `ExcelIntelligenceEngine.process()` instead of the current `_extract_xlsx()` flat extractor
- [ ] For `.csv`: wrap in a single-sheet structure before passing to ExcelIntelligenceEngine (treat as one sheet named `Data`)
- [ ] Return `ExcelProcessingResult` containing: extracted text, chunk list, column profiles, aggregates, sheet names
- [ ] Store the following in `Document.extra_metadata` (JSON field) after processing:
  ```json
  {
    "doc_type": "xlsx",
    "excel_type": "defect_tracker",
    "sheet_names": ["All Defects", "Pivot"],
    "total_row_count": 1189,
    "total_col_count": 9,
    "column_profiles": { "All Defects": { ... } },
    "aggregates": { "All Defects": { ... } },
    "aggregates_text": "=== Aggregates ===\n...",
    "dq_notes": [ ... ]
  }
  ```

---

### Task 2 — Large File Streaming (100K+ rows)
**File:** `agent/src/eaip/services/document_processor.py`, `agent/src/eaip/services/excel_intelligence/sheet_analyser.py`
**Priority:** P1

- [ ] Check row count before loading full file into memory: use `openpyxl` in `read_only=True` mode for files > 50MB or > 50,000 rows
- [ ] In streaming mode, process rows in batches of 5,000:
  ```python
  STREAM_THRESHOLD_ROWS = 50_000
  STREAM_THRESHOLD_MB   = 50
  BATCH_SIZE            = 5_000

  def _should_stream(file_path: str) -> bool:
      size_mb = os.path.getsize(file_path) / (1024 * 1024)
      return size_mb > STREAM_THRESHOLD_MB
  ```
- [ ] In streaming mode, compute aggregates incrementally (running sum/count/min/max) — do not accumulate all rows in RAM
- [ ] Emit chunks as they are produced (do not wait for full file)
- [ ] Log `excel_streaming_mode=True` when activated

---

### Task 3 — Password-Protected File Handling
**File:** `agent/src/eaip/api/routes/documents.py`, `agent/src/eaip/services/document_processor.py`
**Priority:** P2

- [ ] On upload, attempt to open with `msoffcrypto-tool`; if `InvalidKeyError` is raised, respond with HTTP 422 and `{"error": "password_protected", "message": "This file is password-protected. Please provide the password."}`
- [ ] Add optional `file_password` field to the upload API request
- [ ] Decrypt with `msoffcrypto` before passing to `ExcelIntelligenceEngine`; never store the password
- [ ] Add `is_encrypted` flag to `Document.extra_metadata`

---

## Layer 2 — Sheet Intelligence

### Task 4 — Sheet Layout Detector
**File:** `agent/src/eaip/services/excel_intelligence/sheet_analyser.py` (new)
**Priority:** P0 — all extraction depends on this

Detect one of 8 layout types per sheet. Implement `detect_layout(ws) -> SheetLayout`:

| Layout | Detection heuristic |
|--------|---------------------|
| `FLAT_TABLE` | Header row + data rows, > 30% fill density — default |
| `PIVOT_TABLE` | Contains "Grand Total", "Row Labels", "Column Labels", "(Multiple Items)" in first 10 rows |
| `MULTI_HEADER` | > 3 merged cells in top 4 rows |
| `MATRIX` | > 50% of row 1 headers are numeric |
| `DASHBOARD` | Fill density < 30%, < 50 rows |
| `TRANSPOSED` | Column A has more filled cells than row 1 |
| `REPORT` | Long strings mixed with numbers, no clear header row |
| `EMPTY` | < 5 non-empty cells |

Also implement:
- [ ] `detect_header_rows(ws) -> int` — returns 1–4, number of header rows before data
- [ ] `flatten_headers(ws, header_rows) -> list[str]` — merges multi-row headers into single names (e.g. `Revenue_Q1`) by forward-filling merged cell values

---

### Task 5 — Named Range & Formula Awareness
**File:** `agent/src/eaip/services/excel_intelligence/sheet_analyser.py`
**Priority:** P2

- [ ] Extract Excel named ranges from `wb.defined_names` — store as `{ range_name: cell_range }` in `extra_metadata.named_ranges`
- [ ] Detect formula-derived columns: if > 50% of cells in a column contain a formula (`cell.data_type == 'f'`), tag column as `formula_derived=True` in its `ColumnProfile`
- [ ] Extract data validation rules per column from `ws.data_validations` — store allowed values list as `ColumnProfile.allowed_values`; use this to improve normalisation in Task 8

---

### Task 6 — Embedded Chart Data Extraction
**File:** `agent/src/eaip/services/excel_intelligence/sheet_analyser.py`
**Priority:** P3 — advanced

- [ ] Iterate `ws._charts` (openpyxl chart list) to find embedded charts
- [ ] For each chart, extract: chart type, title, series labels, series data ranges
- [ ] Convert data ranges to actual values by resolving cell references
- [ ] Store in `extra_metadata.embedded_charts` as list of `{ title, type, series: [{label, data}] }`
- [ ] Index chart descriptions as additional Qdrant chunks with payload `{ chunk_type: "chart_description" }`

---

## Layer 3 — Data Intelligence

### Task 7 — Column Profiler
**File:** `agent/src/eaip/services/excel_intelligence/column_profiler.py` (new)
**Priority:** P0

Implement `profile_column(col_name, values) -> ColumnProfile` detecting these 9 semantic types in order:

```
IDENTIFIER  → regex ID pattern (e.g. ADCB-\d+), high cardinality, short strings
DATE        → isinstance datetime/date check
BOOLEAN     → values subset of {yes,no,true,false,y,n,1,0}
PERCENTAGE  → 0–1 float range OR column name contains %, perc, rate, ratio, pct
CURRENCY    → column name contains revenue, amount, value, cost, price, budget, fee, po_value
CATEGORY    → text with ≤ 30 unique values
FREE_TEXT   → avg string length > 80 chars
COUNT       → all integers
MEASURE     → default numeric fallback
```

`ColumnProfile` dataclass fields: `name`, `semantic`, `dtype`, `null_pct`, `unique_count`, `top_values`, `min_val`, `max_val`, `avg_val`, `sample`, `is_key_column`, `allowed_values`, `formula_derived`

---

### Task 8 — Data Normaliser
**File:** `agent/src/eaip/services/excel_intelligence/data_normaliser.py` (new)
**Priority:** P0

- [ ] `auto_normalise_categories(values) -> dict` — groups by lowercase+stripped form, picks most-frequent variant as canonical. Example: `{ml, ML, Machine Learning} → ML`
- [ ] `clean_value(value, semantic) -> Any` — per-type cleaning:
  - `CURRENCY`: strip ₹, $, AED, commas → float
  - `PERCENTAGE`: normalise to 0–1 range if values > 1
  - `DATE`: try 6 common formats; return None if unparseable
  - `FREE_TEXT`: strip Jira smart-links, URLs, collapse whitespace, cap at 2000 chars
  - `CATEGORY`: strip + apply norm_map
- [ ] `detect_misplaced_values(df, profiles) -> list[dict]` — finds values from one CATEGORY column that appear in another (e.g. product codes in priority column); marks them as `null` with a DQ note
- [ ] Apply `allowed_values` from data validation (Task 5) as an additional normalisation constraint

---

### Task 9 — Universal Aggregate Engine
**File:** `agent/src/eaip/services/excel_intelligence/aggregate_engine.py` (new)
**Priority:** P0

`compute_aggregates(df, profiles) -> dict` — auto-selects stats by semantic type:

| Column type | Computed stats |
|-------------|---------------|
| `DATE` | min, max, span_days, monthly_counts (dict), weekday_counts |
| `CURRENCY` / `MEASURE` | sum, mean, median, min, max, std, max_row (identifier of row with max), min_row |
| `PERCENTAGE` | mean_pct, count_100pct, count_zero, quartile distribution |
| `COUNT` | sum, mean, median, min, max |
| `CATEGORY` | unique_count, top_values (dict, top 20), null_count |
| `FREE_TEXT` | avg_length, max_length, empty_count |
| Two DATE columns | derived_duration: avg_hours, median_hours, max_hours, sla_buckets (lt_24h, 1-3d, 3-7d, gt_7d) |

Also compute:
- [ ] `outliers` per numeric column: rows where value > mean + 2σ or < mean − 2σ, stored as list of `{row_identifier, col, value, z_score}`
- [ ] `completeness` per column: `1 − null_pct`
- [ ] `derived_ratios`: if two numeric columns exist where one could be a % of the other (e.g. `TOTAL_PUNCHED / TOTAL_EFFORTS`), compute and store

Implement `aggregates_to_text(aggregates, profiles) -> str` — produces `=== Aggregates ===` text block for embedding in extracted text.

---

### Task 10 — Excel Type Classifier & DQ Report
**File:** `agent/src/eaip/services/excel_intelligence/__init__.py`
**Priority:** P1

- [ ] `detect_excel_type(profiles) -> str` — classifies workbook from column name keywords:
  ```python
  EXCEL_TYPE_SIGNALS = {
      "defect_tracker":   ["issue key","defect priority","resolution date","incident"],
      "financial_report": ["revenue","po_value","billing","invoice","amount","budget"],
      "hr_data":          ["employee","salary","department","designation","hire date"],
      "inventory":        ["sku","stock","quantity","warehouse","reorder"],
      "project_tracker":  ["milestone","sprint","task","assignee","due date","status"],
      "bank_data":        ["client_code","bank","disbursement","loan","emi"],
      "generic_data":     [],   # fallback
  }
  ```
- [ ] Build `dq_report` dict:
  ```python
  {
    "total_rows": 1189,
    "columns_with_nulls": [{"col": "Product", "null_count": 305, "null_pct": 25.7}],
    "misplaced_values": [{"col": "Defect Priority", "contaminated_by": "Product", "count": 16}],
    "normalisation_applied": [{"col": "Product", "variants_merged": 18, "canonical_count": 8}],
    "outliers_detected": 12,
    "formula_columns": ["PERC_COMPLETION"],
  }
  ```
- [ ] Store `dq_report` in `Document.extra_metadata['dq_report']`

---

## Layer 4 — Indexing & Storage

### Task 11 — Universal Chunking Strategy
**File:** `agent/src/eaip/services/excel_intelligence/universal_chunker.py` (new)
**Priority:** P0

`chunk_sheet(df, profiles, layout, sheet_name) -> list[ExcelChunk]` dispatches by layout:

| Layout | Strategy |
|--------|----------|
| `FLAT_TABLE` | Group by primary CATEGORY key column (e.g. Priority, Product, Status); sub-split oversized groups |
| `PIVOT_TABLE` | Scan for label-value pairs using Grand Total markers; emit as KV text block |
| `MATRIX` | Each row = one chunk; prepend row label + column headers |
| `DASHBOARD` | Scan in 3×3 windows; emit non-empty regions as KV chunks |
| `MULTI_HEADER` | Use flattened headers from Task 4; then flat-table strategy |
| `TRANSPOSED` | Transpose df → then flat-table strategy |
| `REPORT` / fallback | Fixed 50-row blocks with full header prepended |

Row-to-text always emits TWO forms per row:
1. Structured: `COL=val | COL=val` — key fields (Identifier, Date, Category) first; FREE_TEXT truncated to 200 chars inline
2. Natural language: auto-sentence from column semantics

`ExcelChunk` dataclass:
```python
@dataclass
class ExcelChunk:
    text: str               # structured + NL forms
    sheet_name: str
    row_start: int
    row_end: int
    row_count: int
    group_by: dict          # {col: value} — grouping dimension
    filter_tags: dict       # Qdrant payload fields
    column_names: list[str]
    free_text_chunk_ids: list[str]  # IDs of separate description chunks
```

Free-text columns (`FREE_TEXT` semantic — Issue Description, Remarks, Notes) are extracted as **separate child chunks** with payload `{ chunk_type: "description", parent_row_id: "..." }` — not inlined into the main row chunk.

---

### Task 12 — Qdrant Payload Enrichment & Dynamic Indexes
**File:** `agent/src/eaip/services/vector_indexer.py`
**Priority:** P0

For every Excel chunk, add to Qdrant payload:
```python
{
    "doc_id": "...",
    "doc_type": "xlsx",
    "excel_type": "defect_tracker",   # from Task 10
    "sheet_name": "All Defects",
    "row_range": "1-85",
    "row_count": 85,
    "column_names": ["Issue key", "Priority", ...],
    "chunk_type": "data_rows",         # or "description", "pivot_summary", "aggregates"
    **filter_tags,                     # dynamic: Priority="Critical", Product="CC", etc.
}
```

After profiling each new Excel file, **dynamically register Qdrant payload indexes**:
```python
def register_excel_payload_indexes(collection_name, profiles, qdrant_client):
    for col, prof in profiles.items():
        if prof.semantic == ColumnSemantic.CATEGORY:
            field_key = col.lower().replace(' ', '_')
            qdrant_client.create_payload_index(
                collection_name=collection_name,
                field_name=field_key,
                field_schema=PayloadSchemaType.KEYWORD,
            )
        elif prof.semantic == ColumnSemantic.DATE:
            qdrant_client.create_payload_index(
                collection_name=collection_name,
                field_name=col.lower().replace(' ', '_') + "_month",
                field_schema=PayloadSchemaType.KEYWORD,
            )
```

---

### Task 13 — Excel-Specific Document Summary
**File:** `agent/src/eaip/services/ingestion_service.py`
**Priority:** P0

When `doc_type == xlsx/xls/csv`, skip Haiku summarisation entirely. Build `cached_summary` from `aggregates_to_text()` output:

```python
def build_excel_summary(extra_metadata: dict) -> str:
    """
    Template-based summary from pre-computed aggregates.
    No LLM call — zero hallucination risk.
    """
    et = extra_metadata.get("excel_type", "spreadsheet")
    sheets = extra_metadata.get("sheet_names", [])
    rows = extra_metadata.get("total_row_count", 0)
    agg_text = extra_metadata.get("aggregates_text", "")

    header = f"{et.replace('_',' ').title()} — {rows:,} rows across {len(sheets)} sheet(s): {', '.join(sheets)}."
    return f"{header}\n\n{agg_text}"
```

---

## Layer 5 — Query Engine

### Task 14 — ExcelQueryEngine Orchestrator
**File:** `agent/src/eaip/engines/excel_query_engine.py` (new)
**Priority:** P0

Main `query(question, excel_context, sheet_filter) -> ExcelQueryResponsePayload` method:
1. Load profiles + aggregates from `excel_context`
2. Auto-pick best sheet via `_pick_best_sheet()` (pivot-sheet for summary queries, data sheet for detail queries)
3. Detect intent via `_detect_intent()` → route to handler
4. Return `ExcelQueryResponsePayload`

`ExcelIntent` enum: `AGGREGATE | LOOKUP | TREND | COMPARISON | FILTER | DURATION | RANKING | CROSS_SHEET | ANOMALY | GENERAL`

`ExcelQueryResponsePayload` fields: `output_type`, `kpis`, `chart_config`, `table_rows`, `table_columns`, `insights`, `recommendations`, `source_view`, `row_count`, `filters_applied`, `sql_equivalent`

---

### Task 15 — Aggregate Intent Handler
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P0 — most common query type

- [ ] Served **100% from `extra_metadata`** — zero Qdrant queries
- [ ] Match question keywords to available aggregate dimensions (category columns, numeric columns, date columns)
- [ ] Auto-detect which KPIs are relevant: count queries → category distributions; sum/revenue queries → numeric summaries; "how long" → derived_duration
- [ ] Return up to 6 KPI cards + optional `chart_config`
- [ ] Also handle **ratio/percentage queries**: "what % of defects are Critical?" → compute from category distribution

---

### Task 16 — Filter Intent Handler
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P0

- [ ] `_extract_filters(question, profiles, aggregates) -> dict` — match question words against known category values from `top_values`
- [ ] Build Qdrant `Filter(must=[...])` from extracted filters + `doc_id` + `sheet_name`
- [ ] Parse returned chunks back into row dicts via `_parse_rows_from_chunks()`
- [ ] Return table with columns ordered by importance (Identifier first, FREE_TEXT last)
- [ ] Include `sql_equivalent` field: `SELECT * FROM [sheet] WHERE Priority='Critical' AND Product='CC'`

---

### Task 17 — Trend Intent Handler
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P0

- [ ] Source: `aggregates['date_range'][col]['monthly_counts']` dict
- [ ] Auto-select chart type: `line` for single series, `bar` for comparison of 2+ categories over time
- [ ] Build `chart_config`: `{ type, labels (months), datasets: [{ label, data, color }] }`
- [ ] Add KPIs: peak month, total for period, month-on-month change for last 2 months
- [ ] If filter is active (e.g. "CC defects by month"), apply filter before building trend — use Qdrant with `date_month` payload field

---

### Task 18 — Comparison Intent Handler
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P0

- [ ] Detect which category column user wants to compare by — match question to column names
- [ ] Source from `category_distributions[col]['top_values']` for count comparisons
- [ ] Source from `numeric_summaries` for value comparisons (e.g. revenue by bank)
- [ ] Build grouped bar `chart_config` with up to 15 categories
- [ ] If two metrics: build multi-dataset chart (e.g. POC efforts vs T&M efforts per bank)

---

### Task 19 — Lookup, Ranking & Duration Handlers
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P1

**Lookup:**
- [ ] Detect identifier pattern in question (e.g. `ADCB-\d+`)
- [ ] Qdrant exact match on `issue_keys` payload array
- [ ] Fetch description chunk via `parent_row_id` link
- [ ] Return record card: all fields + description

**Ranking (Top N / Bottom N):**
- [ ] Parse N from question: "top 5", "bottom 3", "highest 10"
- [ ] Source from `numeric_summaries[col]['max_row']` / sorted `top_values`
- [ ] Return ordered table

**Duration / SLA:**
- [ ] Source from `aggregates['derived_duration']`
- [ ] Return 4 KPI cards (avg, median, < 24h count, > 7d count) + donut `chart_config` for SLA buckets

---

### Task 20 — Anomaly Detection & Recommendation Handler
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P1

**Anomaly:**
- [ ] Source from `aggregates['outliers']` — pre-computed in Task 9
- [ ] Generate plain-English explanation per outlier: "CBK has ₹15.7Cr PO value but zero revenue — largest idle contract"
- [ ] Sort by impact (z-score × column weight)
- [ ] Return insight callout boxes

**Recommendation:**
- [ ] Pattern-match aggregates against threshold rules:
  - Open Critical count > 50 → "Prioritise resolving {n} open Critical defects — oldest is from {date}"
  - Revenue realisation < 5% of PO value → "Only {pct}% of PO value has been billed — review {top_n} high-value idle contracts"
  - Avg resolution > 7 days → "Average resolution time is {n} days — {count} defects took > 7 days"
- [ ] Return recommendations as ordered list with supporting data

---

### Task 21 — Cross-Sheet Query Handler
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P2

- [ ] Detect cross-sheet intent: query mentions two sheet names, or asks for "overall" + "detail" in same question
- [ ] Execute `_pick_best_sheet()` for each dimension of the question independently
- [ ] Run two sub-queries (one per sheet), merge results into a single response
- [ ] If Pivot sheet is present + question is a summary query → use Pivot sheet KVs as primary, data sheet as evidence

---

## Layer 6 — API & Routing

### Task 22 — Add EngineType.EXCEL & Short-Circuit Routing
**File:** `agent/src/eaip/core/engine_router.py`
**Priority:** P0

- [ ] Add `EXCEL = "excel"` to `EngineType` enum
- [ ] Add `ExcelContext` dataclass: `doc_ids`, `doc_names`, `excel_types`, `sheet_names`, `column_profiles`, `aggregates`, `has_pivot_sheet`
- [ ] Modify `route_to_engine()` to accept optional `excel_context` parameter
- [ ] When `excel_context` is provided: **skip all keyword scoring**, immediately return `RoutingDecision(primary_engine=EXCEL, confidence=1.0)`

---

### Task 23 — API Schema Updates & Metadata Endpoint
**File:** `agent/src/eaip/api/routes/query.py`, `agent/src/eaip/api/routes/documents.py`
**Priority:** P0

**Query API (`query.py`):**
- [ ] Add `selected_doc_type: Optional[str]` to `QueryRequest`
- [ ] Add `excel_sheet_filter: Optional[str]` to `QueryRequest`
- [ ] Add `ExcelQueryResponsePayload` Pydantic model
- [ ] Add `excel_response: Optional[ExcelQueryResponsePayload]` to `QueryResponse`
- [ ] Add `_infer_doc_type(doc_ids, db) -> str` fallback — reads extension from `Document.title`
- [ ] Wire `ExcelQueryEngine` dispatch when `EngineType.EXCEL` is routed

**Documents API (`documents.py`):**
- [ ] Add `GET /api/documents/{doc_id}/metadata` — returns `doc_type`, `excel_type`, `sheet_names`, `row_count`, `column_count`, `aggregates_summary`
- [ ] Add `POST /api/documents/{doc_id}/reindex` — re-runs full ExcelIntelligenceEngine pipeline for an existing document (for re-processing after engine improvements)
- [ ] Add `excel_context_builder.py` service: `build_excel_context(doc_ids, db) -> ExcelContext`

---

## Layer 7 — Frontend

### Task 24 — Document Filter Enhancement
**File:** `frontend/src/components/DocumentFilter.tsx`
**Priority:** P0

- [ ] Detect file type from `doc.title` extension when document is selected
- [ ] Pass `selected_doc_type` in every API request payload
- [ ] For xlsx/xls/csv selections: show spreadsheet icon badge on filter chip
- [ ] On hover: show tooltip "Spreadsheet — data queries supported"
- [ ] Call `GET /api/documents/{doc_id}/metadata` when Excel file selected → populate sheet selector

---

### Task 25 — Sheet Selector Dropdown
**File:** `frontend/src/components/SheetSelector.tsx` (new)
**Priority:** P1

- [ ] Renders as a secondary filter dropdown below the document filter — visible only when an Excel file is selected
- [ ] Populated from `metadata.sheet_names`
- [ ] Default: "Auto-detect" (let engine pick best sheet per query)
- [ ] Options: "All sheets" + individual sheet names
- [ ] Sends `excel_sheet_filter` in API payload when a specific sheet is chosen
- [ ] Show row count per sheet as a sub-label: `All Defects (1189 rows)`

---

### Task 26 — Excel Response Card
**File:** `frontend/src/components/chat/ExcelResponseCard.tsx` (new)
**Priority:** P0

Renders `ExcelQueryResponsePayload` — replaces plain text bubble for Excel queries:

```
┌──────────────────────────────────────────────────────┐
│ [xlsx icon] ADCB_Maintenance_Data.xlsx › All Defects  │  ← source tag
│ AGGREGATE — 1,189 records                             │  ← response label
│ ┌──────────┐ ┌──────────┐ ┌──────────┐               │
│ │ Total    │ │ Open     │ │ Avg res. │               │  ← KPI cards
│ │ 1,189    │ │ 274      │ │ 4.6 days │               │
│ └──────────┘ └──────────┘ └──────────┘               │
│ [Bar] [Line] [Pie]                                    │  ← chart toggle
│ [Chart.js inline chart]                               │
│ [Show raw data ▼]                                     │  ← collapsible table
│ Equivalent query: SELECT COUNT(*) FROM [All Defects]  │  ← SQL footer
│ [Refresh]                                             │
└──────────────────────────────────────────────────────┘
```

Components:
- [ ] `SourceTag` — xlsx icon + filename + sheet name
- [ ] `KPIStrip` — 2–4 metric cards, label above + value below
- [ ] `ChartToggle` — Bar / Line / Pie switch (client-side only, no re-query)
- [ ] `InlineChart` — Chart.js via `react-chartjs-2`, inside the chat bubble
- [ ] `MiniTable` — hidden by default, toggled by "Show raw data"; columns sorted by importance
- [ ] `InsightPills` — amber callout boxes for anomalies/recommendations
- [ ] `SQLFooter` — collapsed SQL equivalent + row count + Refresh button
- [ ] **Drill-down**: clicking a KPI card value sends: `sendMessage("Show the ${n} rows behind this ${label} figure")`

---

## Advanced Features (Layer 8 — build after Layer 7)

### Task 27 — Multi-File Comparison
**File:** `agent/src/eaip/engines/excel_query_engine.py`, `agent/src/eaip/api/routes/query.py`
**Priority:** P3

- [ ] When `context_doc_ids` contains 2+ Excel files, detect comparison intent
- [ ] Load both `extra_metadata` sets and diff: schema changes, row count changes, column value distribution shifts
- [ ] Return side-by-side KPI comparison + delta chart: `File A: 1189 rows vs File B: 1320 rows (+131)`

---

### Task 28 — Version Delta Detection
**File:** `agent/src/eaip/services/excel_intelligence/delta_analyser.py` (new)
**Priority:** P3

- [ ] Store a hash of each row's key fields at ingestion time in `Document.extra_metadata['row_hashes']`
- [ ] On re-upload of same filename: compare row hashes, identify added/removed/modified rows
- [ ] Return delta report: `{ added: 12, removed: 3, modified: 8, unchanged: 1166 }`

---

### Task 29 — What-If Scenario Analysis
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P3

- [ ] Detect "what if" intent: `r"\bwhat if\b|\bif .* increase|\bif .* decrease|\bscenario\b"`
- [ ] Parse the condition: column name + delta (10%, +5, ×1.2)
- [ ] Apply scenario to pre-computed aggregates (no Qdrant needed for simple cases)
- [ ] Return original vs scenario KPI comparison side by side

---

### Task 30 — Export Filtered Results to Excel
**File:** `agent/src/eaip/engines/excel_query_engine.py`, `agent/src/eaip/services/file_service.py`
**Priority:** P2

- [ ] When user says "download / export as Excel": take the current filter result rows, build `.xlsx` with `openpyxl`, preserve column formatting
- [ ] Apply column colour formatting based on semantic type (dates = blue header, currency = green)
- [ ] Save to `data/generated/{user_id}/` via `file_service.save_generated_file()`
- [ ] Return download URL in `QueryResponse.file_url`

---

### Task 31 — Cohort Analysis
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P3

- [ ] Detect cohort intent: "by creation month", "cohort", "track over time per group"
- [ ] Group records by their creation date (monthly buckets)
- [ ] For each cohort, compute: count, avg resolution time, resolution rate
- [ ] Return multi-series line chart: one series per cohort

---

### Task 32 — On-The-Fly Pivot Table
**File:** `agent/src/eaip/engines/excel_query_engine.py`
**Priority:** P3

- [ ] Detect pivot intent: "show X by Y by Z", "cross-tab", "matrix of"
- [ ] Extract row dimension, column dimension, value from question
- [ ] Compute pivot using pandas `df.pivot_table(values, index, columns, aggfunc)`
- [ ] Return as formatted table in response + optional heat-map chart config

---

## File Creation Checklist

| # | File | Type | Layer |
|---|------|------|-------|
| 1 | `services/excel_intelligence/__init__.py` | New | 1 |
| 2 | `services/excel_intelligence/sheet_analyser.py` | New | 2 |
| 3 | `services/excel_intelligence/column_profiler.py` | New | 3 |
| 4 | `services/excel_intelligence/data_normaliser.py` | New | 3 |
| 5 | `services/excel_intelligence/aggregate_engine.py` | New | 3 |
| 6 | `services/excel_intelligence/universal_chunker.py` | New | 4 |
| 7 | `services/excel_intelligence/models.py` | New | 4 |
| 8 | `services/excel_intelligence/delta_analyser.py` | New | Adv |
| 9 | `services/excel_context_builder.py` | New | 6 |
| 10 | `engines/excel_query_engine.py` | New | 5 |
| 11 | `services/document_processor.py` | Modify | 1 |
| 12 | `services/ingestion_service.py` | Modify | 4 |
| 13 | `services/vector_indexer.py` | Modify | 4 |
| 14 | `core/engine_router.py` | Modify | 6 |
| 15 | `core/intent_classifier.py` | Modify | 6 |
| 16 | `api/routes/query.py` | Modify | 6 |
| 17 | `api/routes/documents.py` | Modify | 6 |
| 18 | `frontend/DocumentFilter.tsx` | Modify | 7 |
| 19 | `frontend/SheetSelector.tsx` | New | 7 |
| 20 | `frontend/chat/ExcelResponseCard.tsx` | New | 7 |

---

## Sprint Plan (recommended build order)

| Sprint | Tasks | Deliverable |
|--------|-------|------------|
| Sprint 1 | 4, 7, 8, 9, 10, 1 | ExcelIntelligenceEngine — any Excel ingested with profiles + aggregates |
| Sprint 2 | 11, 12, 13 | Chunks stored in Qdrant with rich payloads; structured summary generated |
| Sprint 3 | 22, 23, 14 | Excel engine routing live; any Excel query routed to ExcelQueryEngine |
| Sprint 4 | 15, 16, 17, 18 | Core query handlers: Aggregate, Filter, Trend, Comparison |
| Sprint 5 | 19, 20, 21 | Lookup, Ranking, Duration, Anomaly, Recommendation, Cross-sheet |
| Sprint 6 | 24, 25, 26 | Full frontend: filter badge, sheet selector, ExcelResponseCard |
| Sprint 7 | 2, 3, 5, 6 | Large files, passwords, named ranges, embedded charts |
| Sprint 8 | 27–32 | Advanced: multi-file, delta, what-if, export, cohort, pivot |

---

## Validation Test Suite

After Sprint 6, all these queries must return actual data values (not generic responses):

| Query on ADCB_Maintenance_Data.xlsx | Expected |
|-------------------------------------|---------|
| "How many open Critical defects?" | KPI: 141 |
| "What is the average resolution time?" | KPI: 4.6 days |
| "Show defect trend by month as a chart" | Line chart, Jan=115 to May=42 |
| "List all open CC defects" | Filtered table, CC + Open rows |
| "Status of ADCB-1462?" | Record card: Medium, ML, Resolved 6.9h |
| "Compare defects by product" | Bar chart: CC=361, AL=213, PIL=182 |
| "Which defects took > 7 days to resolve?" | KPI: 97 + table |
| "What are the top anomalies?" | CBK ₹15.7Cr idle, UJJ 69K unresolved hrs |

| Query on VIEW_BANKWISE_REVENUE.xlsx | Expected |
|------------------------------------|---------|
| "Total revenue across all banks" | KPI: ₹1.03Cr |
| "Which bank has highest revenue?" | KPI: UBI ₹25.4L |
| "Compare PS-POC vs PS-T&M efforts" | Grouped bar chart |
| "Show revenue trend by week" | Bar chart W1–W5 |
| "Banks with zero revenue but large PO" | Table: CBK, UJJ, FBK |
