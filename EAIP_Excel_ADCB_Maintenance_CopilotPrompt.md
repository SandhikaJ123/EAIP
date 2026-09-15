# EAIP V2 — Excel Intelligence: ADCB Maintenance Data
## GitHub Copilot Implementation Prompt

> **Based on deep analysis of:** `ADCB_Maintanence_Data.xlsx`
> This prompt is grounded in the actual data structure, column types, data quality issues,
> and query patterns specific to defect/maintenance tracking Excel files in the EAIP platform.

---

## File Profile (from analysis)

| Property | Detail |
|----------|--------|
| Sheets | 2 — `Pivot` (summary, 19 rows × 25 cols), `All Defects` (raw, 1189 rows × 9 cols) |
| Date range | Jan 2025 – May 2026 (17 months) |
| Total defects | 1,189 |
| Open defects | 274 (141 Critical unresolved) |
| Resolved | 915 (avg resolution 4.6 days, median 9.6h) |
| Products | CC (most), AL, PIL, ML, Profile, PL, OD |
| Priority split | Critical 566, Medium 370, High 22, Low 3, Unknown 211 |

**Columns in `All Defects` sheet:**

| Column | Type | Notes |
|--------|------|-------|
| Issue key | text | Unique ID e.g. ADCB-1464 |
| Summary | text | Short title, often LP reference codes |
| Issue Description | long text | Multi-line, can be 500+ chars |
| Product | text | **DIRTY** — 25+ variants for 8 actual products (see Task 1) |
| Resolution Remarks | long text | Multi-line resolution notes + Jira links |
| Defect Priority | text | **DIRTY** — product codes (AL/CC/ML) appear here instead of priority |
| Created | datetime | Ingestion timestamp |
| Resolution Date | datetime | NULL = still open |
| Incident No | text | INC-prefixed ITSM ticket, NULL for 257 records |

---

## Critical Data Quality Issues Found

### DQ-1: Product column has 25+ variants for 8 actual products
```
'ML','ml'  → ML
'AL','al','ALL','all','Auto Loan'  → AL
'CC','cc','Credit Card','Supplementary CC'  → CC
'PIL','Pil','PiL'  → PIL
'Profile','profile','Master Profile','Customer Profile'  → Profile
'PL'  → PL
'OD'  → OD
'Commercial','RBL','CID','LP','HL','NA','Report'  → keep as-is or map
None  → Unknown (305 rows)
```

### DQ-2: Defect Priority column contains product codes
- 16 rows have `AL`, `CC`, or `ML` in the Priority column — these are data entry errors
- Correct values: `Critical`, `High`, `Medium`, `Low`
- 211 rows have NULL priority

### DQ-3: Resolution time outliers
- Min: 0.0h (same-day, valid)
- Max: 7,252h = 302 days (likely data entry error or re-opened ticket)
- 97 defects took > 7 days to resolve

### DQ-4: Pivot sheet is a nested Excel pivot table
- Contains pre-computed weekly defect counts, open defect status breakdowns
- Format is multi-header, merged cells — not directly parseable as flat rows
- Values like `Fix Released To Prod: 45`, `Under Monitoring: 16`, `Duplicate: 44` are embedded

---

## Implementation Tasks

### Task 1 — Column Normalisation at Extraction Time
**File:** `agent/src/eaip/services/document_processor.py` → `_extract_xlsx()`

- [ ] Define a **product normalisation map** specific to defect-tracking Excel files:
  ```python
  PRODUCT_NORM = {
      'ml': 'ML', 'al': 'AL', 'ALL': 'AL', 'all': 'AL', 'Auto Loan': 'AL',
      'cc': 'CC', 'Credit Card': 'CC', 'Supplementary CC': 'CC',
      'pil': 'PIL', 'Pil': 'PIL', 'PiL': 'PIL',
      'profile': 'Profile', 'master profile': 'Profile', 'customer profile': 'Profile',
  }
  ```
- [ ] Define a **priority normalisation + validation** map:
  ```python
  VALID_PRIORITIES = {'Critical', 'High', 'Medium', 'Low'}
  PRIORITY_NORM = {'medium': 'Medium'}
  # If value is in PRODUCT_NORM keys → it's a product-in-priority mistake → set priority to 'Unknown'
  ```
- [ ] Apply normalisation during `_extract_xlsx()` before emitting row text — so both structured and NL row forms use clean values
- [ ] Add a **Data Quality block** to the aggregates section:
  ```
  === Data Quality ===
  Product: 305 rows with unknown product
  Priority: 211 rows with missing priority, 16 rows with product code in priority field (corrected to Unknown)
  Resolution Date: 274 rows open (no resolution date)
  ```
- [ ] Store normalised values in `Document.extra_metadata` under `dq_notes`

---

### Task 2 — Multi-Sheet Extraction Strategy
**File:** `agent/src/eaip/services/document_processor.py` → `_extract_xlsx()`

The two sheets serve completely different purposes and must be extracted differently:

#### Sheet 1: `All Defects` — flat row extraction (enhanced)
- [ ] Extract as structured rows (existing approach, enhanced per Task 1 + Task 3)
- [ ] Emit a **computed status field per row** — derive `Status` from `Resolution Date`:
  ```python
  status = "Resolved" if row['Resolution Date'] else "Open"
  ```
  Append as an extra field: `STATUS: Open` or `STATUS: Resolved` in every row's text
- [ ] Emit **resolution time in hours** for resolved rows:
  ```python
  if row['Resolution Date'] and row['Created']:
      hours = (row['Resolution Date'] - row['Created']).total_seconds() / 3600
      row_text += f" | RESOLUTION_HOURS: {hours:.1f}"
  ```

#### Sheet 2: `Pivot` — summary extraction (special handling)
- [ ] Detect sheet named `Pivot` / `pivot` / `Summary` → activate pivot extraction mode
- [ ] Parse pivot tables by scanning for `Grand Total` row/col markers to extract totals
- [ ] Extract these specific values from the Pivot sheet (confirmed present in the file):
  ```
  Weekly defects 2026: Jan=60, Feb=49, Mar=34, Apr=38, May=42, Total=223
  Resolution categories: Fix Released To Prod=45, Duplicate=44, Not An Issue=49,
                         Under Monitoring=16, Fix Released To UAT=24,
                         Pending Clarification=9, Workaround=2, Other System Issue=8,
                         Data Patch Shared=19
  Open defects by status: New=2, Resolved=4, Grand Total=6 (2026)
  ```
- [ ] Store pivot summary as a dedicated section `=== Pivot Summary ===` at the start of extracted text — this makes summary queries instant without scanning all 1189 rows

---

### Task 3 — Defect-Aware Row Formatting
**File:** `agent/src/eaip/services/document_processor.py` → `_extract_xlsx()`

Plain `col: value | col: value` format is poor for defect data because:
- Long `Issue Description` and `Resolution Remarks` fields drown out key fields in the chunk
- Users query by priority, product, status — these should be prominent in the text

- [ ] For defect-tracking Excel files (detected by presence of `Issue key`, `Defect Priority`, `Created` columns), emit rows in a **defect-optimised format**:

  **Structured form (for exact lookup):**
  ```
  [ADCB-1462] Priority=Medium | Product=ML | Status=Resolved | Created=2026-05-25 | ResolutionHours=6.9h | IncidentNo=INC0385850 | Summary=LP02722
  ```

  **Natural language form (for semantic search):**
  ```
  ADCB-1462 is a Medium priority ML defect reported on 25 May 2026, resolved in 6.9 hours.
  Incident INC0385850. Issue: User unable to move application to Analyst for Rejection.
  ```

  **Description block (separate chunk — do NOT inline):**
  ```
  [ADCB-1462-DESC] Issue Description: User is unable to move the application to Analyst for Rejection.
  Resolution: Similar defect ADCB-796. Application created 08/05/2026, CBS ID published 21/05/2026. Data patch required.
  ```

- [ ] Split `Issue Description` and `Resolution Remarks` into **separate child chunks** — these are long text fields that pollute the main row chunk and cause retrieval misfires
- [ ] Link the description chunk to the main row via `parent_issue_key` metadata in Qdrant payload

---

### Task 4 — Aggregates Block for Defect Excel
**File:** `agent/src/eaip/services/document_processor.py` → `_extract_xlsx()`

Build a rich aggregates block specifically for defect/maintenance data:

- [ ] Compute and emit these aggregates from `All Defects` sheet:
  ```
  === Aggregates — All Defects ===
  Total: 1189 defects (Jan 2025 – May 2026, 17 months)

  By Priority:    Critical=566, Medium=370, High=22, Low=3, Unknown=211
  By Product:     CC=361, AL=213, PIL=182, ML=51, Profile=36, PL=15, OD=7, Other=324
  By Status:      Resolved=915 (76.9%), Open=274 (23.1%)
  Open Critical:  141 defects (unresolved Critical priority)

  Resolution Time (840 resolved with timestamps):
    Avg=111h (4.6 days), Median=9.6h
    ≤24h: 463 (55%), 1-3 days: 162 (19%), 3-7 days: 118 (14%), >7 days: 97 (12%)

  Monthly trend (2026): Jan=60, Feb=49, Mar=34, Apr=38, May=42

  Top open Critical by age (oldest first):
    ADCB-1104 (Oct 2025, Unknown product), ADCB-1149 (Nov 2025, CC),
    ADCB-1181 (Dec 2025, AL), ADCB-1188 (Dec 2025, AL)
  ```
- [ ] Store this full aggregates block in `Document.extra_metadata['aggregates_text']`
- [ ] Also store structured JSON: `{ "total": 1189, "open": 274, "open_critical": 141, "resolved": 915, "by_product": {...}, "by_priority": {...}, "avg_resolution_hours": 111 }`

---

### Task 5 — Excel-Aware Chunking for Defect Data
**File:** `agent/src/eaip/services/vector_indexer.py` → `_chunk_excel_rows()`

- [ ] Detect **defect Excel** format: if column headers include `Issue key` + `Defect Priority` → activate defect chunking mode
- [ ] In defect mode, chunk by **Priority group** not just character count:
  - Chunk 1: All Critical defects (or up to `max_chunk_size`)
  - Chunk 2: High + Medium defects
  - Chunk 3: Low + Unknown
  - This ensures "show me all Critical defects" retrieves a single focused chunk
- [ ] Each chunk's Qdrant payload must include:
  ```python
  {
      "doc_type": "xlsx",
      "excel_type": "defect_tracker",   # NEW — identifies this as defect data
      "sheet_name": "All Defects",
      "priority_filter": ["Critical"],  # priorities present in this chunk
      "product_filter": ["CC", "AL"],   # products present in this chunk
      "status_filter": ["Open", "Resolved"],
      "row_range": "1-85",
      "issue_keys": ["ADCB-1464", "ADCB-1463", ...]  # list of issue keys in chunk
  }
  ```
- [ ] Register `priority_filter`, `product_filter`, `status_filter` as **Qdrant payload indexes** (keyword type) — enables filter-then-search instead of scan-then-filter
- [ ] Description chunks (from Task 3) get payload: `{ "excel_type": "defect_description", "issue_key": "ADCB-1462" }` — so they are only retrieved when querying a specific ticket

---

### Task 6 — Defect Query Engine
**File:** `agent/src/eaip/engines/excel_query_engine.py` → add `DefectQueryMode`

Extend `ExcelQueryEngine` with a defect-specific query mode, activated when `excel_type == "defect_tracker"`:

- [ ] **Aggregate queries** — served from `extra_metadata['aggregates']` without Qdrant lookup:
  - "How many open Critical defects?" → `metadata.open_critical` = 141
  - "What is the average resolution time?" → `metadata.avg_resolution_hours` / 24 = 4.6 days
  - "How many defects this month?" → `metadata.monthly_trend['2026-05']` = 42

- [ ] **Filter queries** — use Qdrant payload filters (`priority_filter`, `product_filter`, `status_filter`):
  - "Show me all open CC defects" → filter `status_filter contains Open` AND `product_filter contains CC`
  - "List Critical defects raised in May 2026" → filter `priority_filter contains Critical` + date range

- [ ] **Ticket lookup** — direct issue key retrieval:
  - "What is the status of ADCB-1462?" → exact match on `issue_keys` payload field
  - Return: structured form + description chunk + resolution remarks

- [ ] **Trend queries** → return `chart_config` (bar chart, x=month, y=count):
  - "Show defect trend by month" → `chart_config` from `monthly_trend` in metadata
  - "Compare open vs resolved by product" → grouped bar chart

- [ ] **SLA/Resolution queries**:
  - "Which defects took more than 7 days to resolve?" → filter resolved rows with `RESOLUTION_HOURS > 168`
  - "Show resolution time distribution" → chart_config with SLA buckets

- [ ] **Smart response format selection** for defect queries:

  | Query type | Output format |
  |-----------|--------------|
  | Count/aggregate | KPI card |
  | List of tickets | Mini-table with Issue key, Product, Priority, Status, Age |
  | Single ticket | Record card with all fields |
  | Monthly trend | Line chart |
  | Product comparison | Grouped bar chart |
  | SLA breakdown | Pie/donut chart |
  | Open Critical list | Table sorted by age (oldest first) |

---

### Task 7 — Excel Summary for Defect Files
**File:** `agent/src/eaip/services/ingestion_service.py` → `generate_document_summary()`

When `excel_type == defect_tracker`, generate this summary template from metadata (no Haiku call):

```
Maintenance defect tracker for ADCB LendPerfect — 1,189 defects from Jan 2025 to May 2026.
Products covered: CC, AL, PIL, ML, Profile, PL, OD.
Status: 915 resolved (76.9%), 274 open (23.1%) — including 141 unresolved Critical defects.
Average resolution time: 4.6 days (median 9.6 hours).
2026 activity: 223 defects (Jan–May), peak in January (60 defects).
Top resolution categories: Not An Issue (49), Fix Released To Prod (45), Duplicate (44).
Data quality notes: 305 rows with missing product, 211 rows with missing priority.
```

---

### Task 8 — Intent Examples for Defect Excel Queries
**File:** `agent/src/eaip/core/intent_classifier.py`

When active document is `excel_type == defect_tracker`, add these query pattern recognitions:

- [ ] Ticket lookup: `r"ADCB-\d+"` in query → `TICKET_LOOKUP` intent → direct issue key search
- [ ] SLA query: `resolution time|how long|days to fix|SLA` → `SLA_QUERY` intent
- [ ] Trend query: `trend|month.*defect|weekly|over time` → `TREND_QUERY` → chart output
- [ ] Open/critical alert: `open critical|unresolved|pending critical|how many open` → `OPEN_DEFECTS_QUERY` → table sorted by age
- [ ] Product filter: `CC defects|AL issues|PIL bugs` → `PRODUCT_FILTER_QUERY` → filtered table
- [ ] Resolution analysis: `fix released|duplicate|not an issue|workaround` → `RESOLUTION_BREAKDOWN` → pie chart

---

## Sample Queries EAIP Must Answer (Validation Tests)

| Query | Expected output type | Expected answer |
|-------|---------------------|----------------|
| "How many open Critical defects are there?" | KPI card | 141 |
| "Show me the oldest unresolved Critical defects" | Table (age sorted) | ADCB-1104 (Oct 2025), ADCB-1149 (Nov 2025)… |
| "What is the average resolution time?" | KPI card | 4.6 days |
| "How many defects were raised in May 2026?" | KPI card | 42 |
| "Show defect trend by month as a chart" | Line chart | Jan=115 (2025) to May=42 (2026) |
| "What is the status of ADCB-1462?" | Record card | Medium, ML, Resolved in 6.9h, INC0385850 |
| "List all open CC defects" | Table | Filtered CC + Open rows |
| "Compare defects by product" | Bar chart | CC=361, AL=213, PIL=182, ML=51… |
| "How many defects were duplicates?" | KPI card | 44 (from Pivot sheet) |
| "Show resolution category breakdown" | Pie chart | Fix Prod=45, Duplicate=44, Not Issue=49… |
| "Which products have the most Critical defects?" | Bar chart | CC=243, PIL=121, AL=104… |
| "How many defects took more than 7 days to resolve?" | KPI card | 97 |

---

## Copilot Chat Prompts Per Task

| Task | Copilot prompt |
|------|---------------|
| Task 1 | `Add product and priority normalisation to _extract_xlsx() in document_processor.py. Use the PRODUCT_NORM and VALID_PRIORITIES maps defined in the prompt. Detect product-codes-in-priority mistakes (AL/CC/ML in Defect Priority column) and correct them to Unknown. Append a Data Quality block to the aggregates section.` |
| Task 2 | `In _extract_xlsx(), detect sheet named "Pivot" and switch to pivot extraction mode. Parse Grand Total markers to extract weekly counts and resolution category totals. Emit as === Pivot Summary === block at the top of extracted text. For "All Defects" sheet, compute and append a STATUS field (Open/Resolved) and RESOLUTION_HOURS per row.` |
| Task 3 | `In _extract_xlsx(), detect defect-tracking Excel (columns: Issue key, Defect Priority, Created). Emit two text forms per row: (1) compact structured line with key fields only, (2) natural language sentence. Split Issue Description and Resolution Remarks into separate child chunks linked via parent_issue_key metadata.` |
| Task 4 | `Add a compute_defect_aggregates(df) function that returns a structured dict: total, open, open_critical, resolved, by_product, by_priority, avg_resolution_hours, monthly_trend, resolution_sla_buckets, top_aged_open_critical. Store in Document.extra_metadata. Also emit as === Aggregates === text block.` |
| Task 5 | `In _chunk_excel_rows(), detect excel_type=defect_tracker and chunk by priority group (Critical / High+Medium / Low+Unknown). Add priority_filter, product_filter, status_filter, issue_keys arrays to each chunk metadata dict. Register these as Qdrant payload indexes on the xlsx collection.` |
| Task 6 | `In ExcelQueryEngine, add DefectQueryMode. Route aggregate queries to extra_metadata lookup (no Qdrant). Route filter queries to Qdrant with payload filters on priority_filter/product_filter/status_filter. Add TICKET_LOOKUP for "ADCB-\d+" patterns. Return chart_config for trend and comparison queries.` |
