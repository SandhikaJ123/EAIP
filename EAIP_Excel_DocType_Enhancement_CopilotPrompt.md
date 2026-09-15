# EAIP V2 — Excel Document Type Enhancement
## GitHub Copilot Implementation Prompt

> **Problem:** When a user uploads an Excel (.xlsx) file as a document and queries its data via chat,
> EAIP returns a generic response instead of actual data values.
> Root cause: the Excel-to-text extraction and chunking pipeline loses numeric precision,
> column context, and aggregate-ability — so the RAG retriever cannot surface exact cells,
> and the LLM has no structured data to reason over.

---

## Root Cause Analysis

### Issue 1 — Extraction loses structure (`document_processor.py` → `_extract_xlsx`)
Current output per row:
```
[Row 1] CLIENT_CODE: UBI | PO_VALUE: 26737303 | TOTAL_REVENUE: 2548119 | ...
```
Problems:
- All 24 columns flattened into a single `|`-delimited string
- No sheet-level header repeated per chunk — LLM loses column context after first chunk
- Numeric values stored as raw integers; no formatting (`26737303` vs `₹2.67Cr`)
- No column type metadata (numeric vs text vs date) embedded

### Issue 2 — Chunking breaks row groups (`vector_indexer.py` → `_chunk_excel_rows`)
- `max_chunk_size=2000` chars groups ~5–8 rows per chunk
- New chunk does NOT carry forward column header row — LLM sees values without column names
- `_is_valid_excel_row` filter drops rows with < 30 chars of content, silently losing data
- Sheet header is re-prepended only when `not current_sheet.startswith("===")` — that condition is always false, so **sheet header is never re-prepended** to a new chunk

### Issue 3 — Vector search retrieves wrong chunks for numeric queries
- Query: "What is UBI revenue?" → embedding similarity matches chunks containing "UBI" + text, but the revenue number may be in a different chunk
- No metadata payload filtering on `sheet_name` or `column_names` in Qdrant
- Parent-child retrieval in `chunker.py` is not used for Excel — falls back to `chunk_text()` in `vector_indexer.py` which bypasses the semantic chunker entirely

### Issue 4 — Haiku summary for Excel is useless
- `generate_document_summary()` sends the raw row-dump text to Haiku
- Haiku produces a prose paragraph summarising the text blob, not the actual data
- `doc_summarise` intent then serves this summary instead of computed aggregates

### Issue 5 — Intent classifier routes Excel data queries wrong
- Query "show me UBI revenue" on an uploaded Excel → intent classified as `DOCUMENT_QA`
- Goes through prose-RAG pipeline which is designed for text documents, not tabular data
- Should detect `doc_type == xlsx` + numeric/aggregate keywords → route to a structured Excel query path

---

## Enhancement Tasks

### Task 1 — Richer Excel extraction (`document_processor.py`)
**File:** `agent/src/eaip/services/document_processor.py` → `_extract_xlsx()`

- [ ] Prepend a **column schema block** at the top of extracted text, before any row data:
  ```
  === Sheet: Sheet1 ===
  Columns (24): CLIENT_CODE [text], COST_CODE [text], PO_VALUE [number], 
                TOTAL_EFFORTS [number], TOTAL_REVENUE [number], PERC_COMPLETION [number], ...
  Total rows: 83
  ```
- [ ] Detect column dtype using `df.dtypes`: map `int64/float64` → `number`, `object` → `text`, `datetime` → `date`
- [ ] Emit **two representations per row**:
  1. Structured: `[Row 1] CLIENT_CODE=UBI | COST_CATEGORY=PS-POC | PO_VALUE=26737303 | TOTAL_REVENUE=2548119`
  2. Natural language: `UBI has a PS-POC PO worth 26737303 with total revenue 2548119 and 94.8% completion.`
  - Natural language form improves embedding similarity for conversational queries
- [ ] Add an **aggregates summary block** after all rows:
  ```
  === Aggregates ===
  PO_VALUE: sum=748234560, max=157240500 (CBK), min=0
  TOTAL_REVENUE: sum=10382479, max=2548119 (UBI)
  PERC_COMPLETION: avg=67.3%, count_100pct=15, count_zero=12
  CLIENT_CODE: 19 unique values
  COST_CATEGORY: PS-POC (16 rows), PS-T&M (24 rows), G&A (8 rows), ...
  ```
- [ ] Preserve this aggregates block separately as `excel_metadata` and store in `Document.extra_metadata` (JSON field)

---

### Task 2 — Fix chunk header carry-forward (`vector_indexer.py`)
**File:** `agent/src/eaip/services/vector_indexer.py` → `_chunk_excel_rows()`

- [ ] Always prepend the **column header line** (from `=== Columns ===` block) at the start of every new chunk — so the LLM always knows what each column means
- [ ] Fix the sheet header re-prepend bug: change the condition on line 192 from:
  ```python
  if current_sheet and not current_sheet.startswith("==="):
  ```
  to:
  ```python
  if current_sheet:
  ```
- [ ] Increase `max_chunk_size` for Excel from `2000` to `3000` to keep more rows together per chunk
- [ ] Add `sheet_name` and `row_range` (e.g., `rows 1–12`) to each chunk's metadata dict:
  ```python
  chunks.append({
      "text": '\n'.join(current_chunk),
      "index": index,
      "sheet_name": current_sheet_name,   # clean name without ===
      "row_start": chunk_row_start,
      "row_end": chunk_row_end,
  })
  ```
- [ ] Relax `_is_valid_excel_row` minimum length from `30` to `10` — short rows like `CLIENT_CODE: UBI` are valid data

---

### Task 3 — Excel Qdrant payload enrichment (`vector_indexer.py`)
**File:** `agent/src/eaip/services/vector_indexer.py` → `index_single_document_to_qdrant()`

- [ ] When `doc_type == "xlsx"`, add these extra fields to the Qdrant point payload:
  ```python
  payload = {
      ...existing fields...,
      "doc_type": "xlsx",
      "sheet_name": chunk.get("sheet_name", ""),
      "row_range": f"{chunk.get('row_start')}-{chunk.get('row_end')}",
      "column_names": excel_metadata.get("columns", []),   # from Task 1
  }
  ```
- [ ] Create a **Qdrant payload index** on `doc_type` field (same way `department` and `access_level` are indexed) so queries can filter `doc_type == "xlsx"` at search time

---

### Task 4 — Excel-aware intent routing (`intent_classifier.py` + `engine_router.py`)
**File:** `agent/src/eaip/core/intent_classifier.py`

- [ ] When the user's selected document filter includes a `.xlsx` file, add doc_type context to the intent classifier input
- [ ] Add a new intent path: `EXCEL_DATA_QUERY` — triggered when:
  - Active document is `doc_type == xlsx` **AND**
  - Query contains aggregate/data keywords: `total`, `sum`, `average`, `how many`, `which`, `top`, `compare`, `revenue`, `percentage`, `count`, `max`, `min`, `trend`
- [ ] `EXCEL_DATA_QUERY` routes to a dedicated `ExcelQueryEngine` (Task 5) instead of the generic document RAG pipeline

**File:** `agent/src/eaip/core/engine_router.py`

- [ ] Add `EXCEL_DATA` to `EngineType` enum
- [ ] In `route()`, check: if `doc_type == "xlsx"` and aggregate keywords present → return `EngineType.EXCEL_DATA`

---

### Task 5 — Excel Query Engine (`excel_query_engine.py`)
**File:** `agent/src/eaip/engines/excel_query_engine.py` (new)

- [ ] Create `ExcelQueryEngine` class with method `query(question, doc_id, user) -> dict`
- [ ] **Step 1 — Load aggregates from metadata**: retrieve `Document.extra_metadata` (stored in Task 1) — this has pre-computed sums, counts, unique values per column
- [ ] **Step 2 — Qdrant filtered retrieval**: search only chunks where `doc_id == selected_doc` and `doc_type == xlsx`; use `sheet_name` filter if question mentions a specific sheet
- [ ] **Step 3 — Structured prompt construction**: build a Claude prompt that includes:
  - Column schema block (names + types)
  - Aggregates summary block
  - Top-k retrieved row chunks (most relevant rows)
  - The user's question
  - Instruction: "Answer using only the data provided. Return exact values. If the answer is a number, include the column name it came from."
- [ ] **Step 4 — Response format detection**: classify the question intent:
  - Single value lookup → plain answer with cell citation (`UBI total revenue: ₹25.4L from column TOTAL_REVENUE`)
  - Aggregation → computed answer with formula shown (`Sum of PS-POC revenue across 6 banks = ₹1.04Cr`)
  - Comparison → table format
  - Trend → chart_config (same structure as DB output)
  - Ranking → ordered list
- [ ] Return structured response dict (same `output_type` + `chart_config` schema used by DB pipeline for UI consistency)

---

### Task 6 — Excel-specific summary generation (`ingestion_service.py`)
**File:** `agent/src/eaip/services/ingestion_service.py` → `generate_document_summary()`

- [ ] Detect `doc_type == xlsx` before calling Haiku
- [ ] For Excel, bypass prose summarisation — instead build summary from pre-computed aggregates (Task 1):
  ```python
  def _build_excel_summary(metadata: dict) -> str:
      # e.g.: "Excel workbook with 1 sheet (Sheet1), 83 rows, 24 columns.
      # Key columns: CLIENT_CODE (19 unique banks), PO_VALUE (total ₹74.8Cr),
      # TOTAL_REVENUE (total ₹1.03Cr). Cost categories: PS-POC, PS-T&M, G&A, ..."
  ```
- [ ] Store this structured summary in `cached_summary` — it will be used by `doc_summarise` intent to give factually accurate overviews instead of Haiku prose

---

### Task 7 — Re-ingestion endpoint for existing Excel docs
**File:** `agent/src/eaip/api/routes/documents.py`

- [ ] Add `POST /api/documents/{doc_id}/reindex` endpoint
- [ ] Re-runs extraction (Task 1) + re-chunks (Task 2) + re-indexes Qdrant (Task 3) + regenerates summary (Task 6) for a specific document
- [ ] Required because existing uploaded Excel files were indexed with the old flat extraction — they need to be re-processed to benefit from enhancements

---

### Task 8 — Frontend: Excel doc indicator in filter
**File:** `frontend/src/components/DocumentFilter.tsx` (or equivalent)

- [ ] When a selected document has `doc_type == xlsx`, show a spreadsheet icon badge next to its name in the document filter chip
- [ ] On hover, show a tooltip: "Spreadsheet document — data queries are supported"
- [ ] This signals to the user that numeric/aggregate queries will work on this document

---

## File Change Summary

| File | Change type | What changes |
|------|------------|--------------|
| `services/document_processor.py` | Modify | `_extract_xlsx()` — add column schema, NL row form, aggregates block |
| `services/vector_indexer.py` | Modify | `_chunk_excel_rows()` — fix header carry-forward bug, add sheet/row metadata |
| `services/vector_indexer.py` | Modify | `index_single_document_to_qdrant()` — add `doc_type`, `sheet_name`, `column_names` to payload |
| `services/ingestion_service.py` | Modify | `generate_document_summary()` — skip Haiku for xlsx, build from aggregates |
| `core/intent_classifier.py` | Modify | Add `EXCEL_DATA_QUERY` intent detection |
| `core/engine_router.py` | Modify | Add `EngineType.EXCEL_DATA`, route xlsx + aggregate keywords |
| `engines/excel_query_engine.py` | **New** | Structured query engine for Excel documents |
| `api/routes/documents.py` | Modify | Add `/reindex` endpoint |
| `frontend/DocumentFilter.tsx` | Modify | xlsx badge + tooltip |

---

## Quick Validation Test (after implementation)

Upload `VIEW_BANKWISE_REVENUE.xlsx` and run these queries — all should return actual data values:

| Query | Expected response type | Key value to verify |
|-------|----------------------|-------------------|
| "What is UBI's total revenue?" | Single value | ₹25.4L |
| "Which bank has the highest PO value?" | Single value | CBK at ₹15.7Cr |
| "Compare PS-POC vs PS-T&M total efforts" | Comparison table | POC 91,157 / T&M 1,95,331 |
| "Show revenue by bank as a chart" | Trend+Chart | Bar chart, 6 banks with non-zero revenue |
| "How many banks have zero revenue?" | Aggregate | 13 |
| "Summarise this document" | Summary | Uses aggregates, not prose |

---

## Copilot Chat prompts per task

| Task | Copilot prompt |
|------|---------------|
| Task 1 | `Enhance _extract_xlsx() in document_processor.py to output: (1) a column schema block with dtype detection, (2) each row in both structured and natural language form, (3) an aggregates summary block with sum/max/min/count per numeric column. Store aggregates in Document.extra_metadata as JSON.` |
| Task 2 | `Fix _chunk_excel_rows() in vector_indexer.py: always prepend the column header to every new chunk, fix the sheet header re-prepend condition bug, increase max_chunk_size to 3000, add sheet_name and row_range to each chunk dict, relax _is_valid_excel_row min length to 10.` |
| Task 5 | `Create ExcelQueryEngine in engines/excel_query_engine.py. It loads pre-computed aggregates from Document.extra_metadata, fetches relevant row chunks from Qdrant filtered by doc_id and doc_type=xlsx, builds a structured Claude prompt with column schema + aggregates + row data, and returns a response dict with output_type, chart_config, and cited cell values.` |
| Task 6 | `Modify generate_document_summary() in ingestion_service.py: detect doc_type=xlsx and bypass Haiku — instead build the cached_summary from the pre-computed aggregates in Document.extra_metadata, producing a factual summary of row count, column names, key totals and unique value counts.` |
