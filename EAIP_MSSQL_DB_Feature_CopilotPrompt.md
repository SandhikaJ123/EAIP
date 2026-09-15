# EAIP V2 — MSSQL Database Linking Feature
## GitHub Copilot Implementation Prompt

> **Platform context:** EAIP V2 is an enterprise RAG-based knowledge intelligence platform.
> Backend: FastAPI + SQLAlchemy (Python). Frontend: React + TypeScript.
> Existing chat pipeline: NL → intent classifier → hybrid search (Qdrant) → Claude (Anthropic SDK) → SSE stream.
> New feature: extend the chat pipeline to also query MSSQL views/tables via natural language, returning rich responses (tables, charts, insights, recommendations).

---

## Feature Overview

Add an MSSQL database source to the EAIP chat pipeline so users can ask natural language questions against live database views. The system must translate NL to SQL (NL2SQL), execute read-only queries, and return one of six structured output types — including inline charts rendered in the chat bubble.

**Key design constraints agreed:**
- Read-only access via a dedicated `eaip_reader` service account
- Only allowlisted views/tables in a dedicated `eaip` schema are queryable
- No chunking of DB values — schema metadata only is indexed in Qdrant
- Six output types: Tabular, Summary/KPI, Trend+Chart, Comparison, Insight/Anomaly, Recommendation
- Source selector filter: Auto / Documents / Database / Both
- Chart toggle (Bar / Line / Pie) rendered inline in the chat bubble using Chart.js

---

## Implementation Tasks

### Task 1 — MSSQL Connection & Configuration
**File:** `agent/src/eaip/core/config.py`, `agent/src/eaip/db/mssql_client.py` (new)

- [ ] Add MSSQL connection settings to `Settings` class:
  ```python
  MSSQL_SERVER: str = ""
  MSSQL_DATABASE: str = ""
  MSSQL_USERNAME: str = ""
  MSSQL_PASSWORD: SecretStr = ""
  MSSQL_DRIVER: str = "ODBC Driver 17 for SQL Server"
  MSSQL_POOL_SIZE: int = 5
  MSSQL_QUERY_TIMEOUT_SEC: int = 30
  ```
- [ ] Create `MSSQLClient` class using `pyodbc` + `SQLAlchemy` with connection pooling
- [ ] Implement `execute_query(sql: str) -> list[dict]` — always appends `WITH (NOLOCK)` and enforces `TOP 1000` row limit
- [ ] Add health check method `ping() -> bool` used by `/health` endpoint
- [ ] Store connection string in `.env`; never hardcode credentials

---

### Task 2 — Allowlist Registry (Schema Browser)
**File:** `agent/src/eaip/db/allowlist_registry.py` (new), `agent/src/eaip/models/db_source.py` (new)

- [ ] Create `DBSource` SQLAlchemy model with fields: `id`, `view_name`, `schema_name`, `description`, `columns` (JSON), `is_active`, `added_by`, `created_at`
- [ ] Create `AllowlistRegistry` service:
  - `register_view(view_name, description)` — introspects column names/types from `INFORMATION_SCHEMA.COLUMNS` and stores in `DBSource`
  - `get_active_views() -> list[DBSource]`
  - `is_allowed(view_name: str) -> bool`
- [ ] Enforce: generated SQL may only reference views in the allowlist — reject any query referencing unlisted objects
- [ ] Admin API endpoints (see Task 5)

---

### Task 3 — Schema Metadata Indexing
**File:** `agent/src/eaip/services/db_schema_indexer.py` (new)

- [ ] On view registration, index schema metadata (not data values) into Qdrant under a dedicated `db_schema` collection
- [ ] Qdrant payload per view: `{ view_name, column_names, column_types, description, source_type: "database" }`
- [ ] Embedding text: `"{view_name}: {description}. Columns: {col1} ({type}), {col2} ({type}), ..."`
- [ ] This enables the intent classifier to route DB queries correctly without indexing raw data rows
- [ ] Add `db_schema` collection creation to startup initialisation in `lifespan()`

---

### Task 4 — NL2SQL Engine
**File:** `agent/src/eaip/core/nl2sql_engine.py` (new)

- [ ] Create `NL2SQLEngine` with method `translate(question: str, view_name: str, columns: list) -> str`
- [ ] Use Claude Haiku for SQL generation with a strict system prompt:
  ```
  You are a read-only SQL generator for MSSQL. 
  Generate a single SELECT statement only. 
  Never use INSERT, UPDATE, DELETE, DROP, EXEC, or subqueries against non-allowlisted tables.
  Always use TOP 1000. Use column names exactly as provided.
  ```
- [ ] Post-generation validation: parse generated SQL with `sqlglot` library, reject if:
  - Contains DML keywords (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `TRUNCATE`, `EXEC`)
  - References any table/view not in the allowlist
  - Has more than one statement (semicolon check)
- [ ] On validation failure: raise `UnsafeSQLError` and return a user-friendly message
- [ ] Log every generated SQL to audit table `eaip_sql_audit` (view_name, question, generated_sql, executed_at, row_count)

---

### Task 5 — DB Source Admin API
**File:** `agent/src/eaip/api/routes/db_admin.py` (new)

- [ ] `POST /api/db-sources/register` — register a new view (admin only, L4 access)
  - Body: `{ view_name, schema_name, description }`
  - Auto-introspects columns from INFORMATION_SCHEMA
- [ ] `GET /api/db-sources` — list all registered views with column info
- [ ] `DELETE /api/db-sources/{id}` — deactivate a view (soft delete)
- [ ] `GET /api/db-sources/{id}/preview` — returns `TOP 10` rows for preview
- [ ] All endpoints require `access_level >= L3`; registration/deletion requires `L4`

---

### Task 6 — Intent Classification Update
**File:** `agent/src/eaip/core/intent_classifier.py`

- [ ] Add new intent type: `DB_QUERY` alongside existing `DOCUMENT_QA`, `CONVERSATIONAL`, `SUMMARIZATION`
- [ ] Pass 1 (rule-based): detect DB intent if question contains data keywords — `show`, `list`, `how many`, `total`, `compare`, `trend`, `revenue`, `count`, `average`, `sum`, `which bank`, `top N`
- [ ] Pass 2 (Haiku LLM): when Pass 1 confidence < 0.80, include active view names + descriptions in context so Haiku can match the question to the right view
- [ ] Add `source_filter` parameter from frontend (`auto` / `documents` / `database` / `both`) — override intent routing when explicitly set
- [ ] Return `IntentResult` with: `intent`, `source_filter`, `matched_view` (if DB_QUERY), `confidence`

---

### Task 7 — DB Query Pipeline
**File:** `agent/src/eaip/services/db_query_service.py` (new)

- [ ] Create `DBQueryService.execute(question, matched_view, user) -> DBQueryResult`
- [ ] Pipeline steps:
  1. Load view schema from `AllowlistRegistry`
  2. Call `NL2SQLEngine.translate()` → get SQL
  3. Validate SQL (allowlist + DML check)
  4. Execute via `MSSQLClient.execute_query()`
  5. Call `OutputClassifier.classify(question, rows)` → determine output type
  6. Call `ResponseFormatter.format(output_type, rows, question)` → structured response
- [ ] Implement `OutputClassifier` using keyword + row-shape heuristics:
  - Single aggregate value → `SUMMARY_KPI`
  - Time/week columns detected → `TREND_CHART`
  - Two categorical groups → `COMPARISON`
  - `anomaly`, `flag`, `issue` in question → `INSIGHT_ANOMALY`
  - `suggest`, `recommend`, `what should` → `RECOMMENDATION`
  - Default → `TABULAR`
- [ ] Implement `ResponseFormatter` — returns structured dict consumed by frontend:
  ```python
  {
    "output_type": "TREND_CHART",
    "summary_text": "...",
    "kpis": [{"label": "...", "value": "..."}],
    "chart_config": {
      "type": "bar",         # bar | line | pie
      "labels": [...],
      "datasets": [{"label": "...", "data": [...], "color": "..."}]
    },
    "table_rows": [...],
    "insights": [...],
    "recommendations": [...],
    "sql_used": "SELECT ...",
    "row_count": 83,
    "source_view": "VIEW_BANKWISE_REVENUE"
  }
  ```

---

### Task 8 — Chat API Update (SSE Stream)
**File:** `agent/src/eaip/api/routes/chat.py`

- [ ] Update `POST /api/chat` request schema to include `source_filter: Literal["auto","documents","database","both"] = "auto"`
- [ ] In the chat handler, after intent classification:
  - If `intent == DB_QUERY` or `source_filter == "database"`: route to `DBQueryService`
  - If `source_filter == "both"`: run document RAG + DB query in parallel (`asyncio.gather`), merge results
  - Else: existing document RAG pipeline
- [ ] Stream DB results via SSE in chunks — emit `kpis` first, then `chart_config`, then `table_rows`, then `insights`
- [ ] Add `source_indicator` field to every SSE event: `{ source: "database", view: "VIEW_BANKWISE_REVENUE" }`

---

### Task 9 — Frontend: Source Selector Filter
**File:** `frontend/src/components/ChatFilters.tsx` (new), `frontend/src/components/ChatInput.tsx`

- [ ] Add `SourceSelector` component with four options: Auto / Documents / Database / Both
  - Renders as pill-style toggle chips (matching department filter UX)
  - Persists selection in React state, passed as `source_filter` in every chat request
- [ ] Add `DBViewSelector` dropdown — appears when `source_filter` is `database` or `both`
  - Populated from `GET /api/db-sources` on mount
  - Allows selecting a specific view or "All active views"
- [ ] Update `ChatInput.tsx` to include `source_filter` and `selected_view` in the API payload

---

### Task 10 — Frontend: Chart Response Renderer
**File:** `frontend/src/components/chat/DBResponseCard.tsx` (new)

- [ ] Create `DBResponseCard` component that renders a DB query response:
  - `SourceTag` — badge showing view name + "Database" icon
  - `KPIStrip` — horizontal row of metric cards (label + value)
  - `ChartToggle` — Bar / Line / Pie switcher (updates chart type without re-query)
  - `InlineChart` — Chart.js chart rendered inside the chat bubble using `react-chartjs-2`
  - `MiniTable` — collapsible scrollable table for raw rows (hidden by default, "Show data" toggle)
  - `InsightPills` — highlighted callout boxes for anomalies/recommendations
  - `SQLFooter` — collapsed SQL used, row count, refresh button
- [ ] `ChartToggle` must update chart type client-side only — no new API call
- [ ] "Refresh" button in `SQLFooter` re-runs the same query and updates all sections
- [ ] All sections stream in progressively via SSE — show skeleton loaders while pending

---

### Task 11 — Access Control & Audit
**File:** `agent/src/eaip/core/access_control.py`, `agent/src/eaip/db/audit_log.py`

- [ ] Extend `AccessControl` to check DB source permissions: user's `access_level` must be `>= L2` to query DB sources
- [ ] Per-view access control: `DBSource` model includes optional `required_access_level` field
- [ ] Log every DB query to `eaip_sql_audit` table: `user_id`, `view_name`, `question`, `generated_sql`, `row_count`, `output_type`, `executed_at`, `duration_ms`
- [ ] Expose audit log via `GET /api/db-sources/audit` (L4 admin only)

---

### Task 12 — Testing
**File:** `tests/test_nl2sql.py`, `tests/test_db_query_service.py`, `tests/test_db_allowlist.py`

- [ ] Unit test `NL2SQLEngine` — mock Claude Haiku, assert SQL shape for 10 sample questions
- [ ] Unit test SQL validator — assert DML keywords are rejected, allowlist enforcement works
- [ ] Unit test `OutputClassifier` — 6 test cases, one per output type
- [ ] Integration test `DBQueryService` — use a test MSSQL view with seeded data
- [ ] Test `source_filter` routing in chat handler — assert correct pipeline branch taken
- [ ] Test chart_config structure — assert `labels`, `datasets`, `type` always present for TREND_CHART output

---

## File Creation Checklist

| File | Status |
|------|--------|
| `agent/src/eaip/db/mssql_client.py` | 🔲 New |
| `agent/src/eaip/db/allowlist_registry.py` | 🔲 New |
| `agent/src/eaip/db/audit_log.py` | 🔲 New |
| `agent/src/eaip/models/db_source.py` | 🔲 New |
| `agent/src/eaip/core/nl2sql_engine.py` | 🔲 New |
| `agent/src/eaip/services/db_schema_indexer.py` | 🔲 New |
| `agent/src/eaip/services/db_query_service.py` | 🔲 New |
| `agent/src/eaip/api/routes/db_admin.py` | 🔲 New |
| `agent/src/eaip/core/intent_classifier.py` | 🔲 Modify |
| `agent/src/eaip/api/routes/chat.py` | 🔲 Modify |
| `agent/src/eaip/core/config.py` | 🔲 Modify |
| `frontend/src/components/ChatFilters.tsx` | 🔲 New |
| `frontend/src/components/chat/DBResponseCard.tsx` | 🔲 New |

---

## How to Use This Prompt with GitHub Copilot

1. Open the target file in VS Code
2. Add this file as context: `@workspace /EAIP_MSSQL_DB_Feature_CopilotPrompt.md`
3. Reference the task you are working on, e.g.:
   > "Implement Task 4 — NL2SQL Engine as described in the prompt"
4. For new files, start with the class skeleton and let Copilot fill methods
5. For modifications, highlight the function to change and reference the task number

### Suggested Copilot Chat prompts per task:

| Task | Copilot prompt |
|------|----------------|
| Task 1 | `Implement MSSQLClient class from Task 1 of the DB feature prompt. Use pyodbc + SQLAlchemy, enforce query timeout and TOP 1000.` |
| Task 4 | `Implement NL2SQLEngine from Task 4. Use Claude Haiku for generation, sqlglot for validation, reject DML keywords.` |
| Task 7 | `Implement OutputClassifier from Task 7 using keyword + row-shape heuristics to return one of 6 output types.` |
| Task 10 | `Create DBResponseCard React component from Task 10 with KPIStrip, ChartToggle, InlineChart using react-chartjs-2, and collapsible MiniTable.` |
