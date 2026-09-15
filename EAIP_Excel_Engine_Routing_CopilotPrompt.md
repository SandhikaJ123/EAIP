# EAIP V2 — Dedicated Excel Engine with Filter-Triggered Routing
## GitHub Copilot Implementation Prompt

> **Goal:** When a user selects an Excel (.xlsx/.xls/.csv) file in the document filter,
> EAIP must automatically bypass the generic document RAG pipeline and route ALL queries
> to a dedicated `ExcelQueryEngine` — regardless of query wording.
> This prompt covers the full routing chain: API schema → engine router → engine → response.

---

## Current State (what exists today)

```
QueryRequest.context_doc_ids   → list of doc_ids (any type)
engine_router.route_to_engine() → scores keywords only, no doc_type awareness
EngineType enum                 → DOCUMENT, ANALYTICS, GENERATION, FILE, WEB, GENERAL, AGENTIC
```

**Problem:** When user selects `ADCB_Maintenance_Data.xlsx` in filter and asks
"how many open defects?", the router sees no analytics keywords → scores DOCUMENT highest
→ goes through prose RAG → returns generic "I couldn't find that in the document."

---

## Target State (after implementation)

```
QueryRequest + selected_doc_type = "xlsx"
         │
         ▼
engine_router.route_to_engine(context=ExcelContext)
         │
         ├── doc_type == xlsx/xls/csv → EngineType.EXCEL  ← GUARANTEED, score=1.0
         │
         ▼
ExcelQueryEngine.query(question, excel_context)
         │
         ├── intent: AGGREGATE  → metadata lookup → KPI response
         ├── intent: FILTER     → Qdrant filtered search → table response
         ├── intent: TREND      → aggregate + chart_config → line chart
         ├── intent: COMPARISON → group-by query → bar chart
         ├── intent: LOOKUP     → exact ID match → record card
         └── intent: GENERAL    → hybrid RAG on excel chunks → text + table
```

---

## Task 1 — Add `EngineType.EXCEL` to the Router
**File:** `agent/src/eaip/core/engine_router.py`

### 1a — Add to EngineType enum

```python
class EngineType(str, Enum):
    DOCUMENT  = "document"
    ANALYTICS = "analytics"
    GENERATION= "generation"
    FILE      = "file"
    WEB       = "web"
    GENERAL   = "general"
    AGENTIC   = "agentic"
    EXCEL     = "excel"     # ← ADD THIS
```

### 1b — Add ExcelContext dataclass

```python
@dataclass
class ExcelContext:
    """
    Passed to route_to_engine() when user has selected one or more Excel files.
    Populated from Document.extra_metadata at query time.
    """
    doc_ids: list[str]                      # selected Excel doc IDs
    doc_names: list[str]                    # filenames for display
    excel_types: list[str]                  # e.g. ['defect_tracker', 'financial_report']
    sheet_names: list[list[str]]            # sheet names per doc
    column_profiles: list[dict]             # ColumnProfile dicts per doc
    aggregates: list[dict]                  # pre-computed aggregates per doc
    has_pivot_sheet: list[bool]             # whether each doc has a Pivot/Summary sheet
```

### 1c — Modify `route_to_engine()` signature and logic

```python
def route_to_engine(
    query: str,
    intent_hint: Optional[str] = None,
    confidence_threshold: float = 0.3,
    allow_multi_engine: bool = True,
    excel_context: Optional[ExcelContext] = None,   # ← ADD THIS PARAMETER
) -> RoutingDecision:
    """
    If excel_context is provided (user selected Excel files in filter),
    ALWAYS route to EngineType.EXCEL — skip keyword scoring entirely.
    """
    # ── EXCEL SHORT-CIRCUIT ──────────────────────────────────────────────────
    if excel_context and excel_context.doc_ids:
        logger.info(
            "excel_engine_forced",
            doc_ids=excel_context.doc_ids,
            excel_types=excel_context.excel_types,
            query=query[:60],
        )
        return RoutingDecision(
            primary_engine=EngineType.EXCEL,
            primary_confidence=1.0,
            strategy=RoutingStrategy.SINGLE,
            reasoning=f"Excel file(s) selected: {', '.join(excel_context.doc_names)}",
            suggested_prompt_hints={"excel_context": excel_context},
        )
    # ── EXISTING KEYWORD SCORING (unchanged below) ───────────────────────────
    ...
```

---

## Task 2 — Update QueryRequest API Schema
**File:** `agent/src/eaip/api/routes/query.py`

### 2a — Add `selected_doc_type` to QueryRequest

```python
class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4000)
    stream: bool = False
    output_format: Literal["auto","chat","excel","pdf","word","chart"] = "auto"
    context_doc_id: Optional[str] = None
    context_doc_ids: Optional[list[str]] = None
    context_department: Optional[str] = None

    # ── NEW FIELDS ────────────────────────────────────────────────────────────
    selected_doc_type: Optional[str] = Field(
        default=None,
        description="File type of selected document(s). One of: 'xlsx','xls','csv','pdf','docx'."
                    " When 'xlsx'/'xls'/'csv', routes to ExcelQueryEngine.",
    )
    excel_sheet_filter: Optional[str] = Field(
        default=None,
        description="Optional sheet name to restrict query to (e.g. 'All Defects').",
    )
```

### 2b — Add `ExcelQueryResponse` to QueryResponse

```python
class QueryResponse(BaseModel):
    answer: str
    intent: str
    engine: str
    confidence: float
    sources: list[SourceDetail] = []
    file_url: Optional[str] = None
    chart_data: Optional[dict] = None
    cost_usd: float
    followup_suggestions: list[str] = []
    # ...existing fields...

    # ── NEW: structured Excel response payload ────────────────────────────────
    excel_response: Optional[ExcelQueryResponsePayload] = None


class ExcelQueryResponsePayload(BaseModel):
    """Structured response from ExcelQueryEngine — consumed by frontend DBResponseCard."""
    output_type: str                          # AGGREGATE | FILTER | TREND | COMPARISON | LOOKUP | GENERAL
    kpis: list[dict] = []                     # [{label, value, sub}]
    chart_config: Optional[dict] = None       # {type, labels, datasets}
    table_rows: list[dict] = []               # rows for mini-table
    table_columns: list[str] = []             # column headers for table
    insights: list[str] = []                  # insight callout strings
    source_view: str = ""                     # doc name + sheet name
    row_count: int = 0                        # rows scanned
    filters_applied: dict = {}               # {col: value} filters used
    sql_equivalent: Optional[str] = None      # "equivalent query" shown in footer
```

---

## Task 3 — Excel Context Builder
**File:** `agent/src/eaip/services/excel_context_builder.py` (new)

Called in the query handler before `route_to_engine()` when `selected_doc_type` is xlsx/xls/csv.

```python
async def build_excel_context(
    doc_ids: list[str],
    db: Session,
) -> ExcelContext:
    """
    Load Excel metadata from Document.extra_metadata for all selected Excel docs.
    Returns ExcelContext ready for the router and ExcelQueryEngine.
    """
    docs = db.query(Document).filter(
        Document.doc_id.in_(doc_ids),
        Document.status == "active",
    ).all()

    context = ExcelContext(
        doc_ids=[], doc_names=[], excel_types=[],
        sheet_names=[], column_profiles=[], aggregates=[],
        has_pivot_sheet=[],
    )

    for doc in docs:
        meta = doc.extra_metadata or {}
        context.doc_ids.append(doc.doc_id)
        context.doc_names.append(doc.title)
        context.excel_types.append(meta.get("excel_type", "generic_data"))
        context.sheet_names.append(meta.get("sheet_names", []))
        context.column_profiles.append(meta.get("column_profiles", {}))
        context.aggregates.append(meta.get("aggregates", {}))
        context.has_pivot_sheet.append(
            any("pivot" in s.lower() or "summary" in s.lower()
                for s in meta.get("sheet_names", []))
        )

    return context
```

---

## Task 4 — ExcelQueryEngine (Full Implementation)
**File:** `agent/src/eaip/engines/excel_query_engine.py` (new)

```python
class ExcelQueryEngine:
    """
    Dedicated engine for all queries against Excel files.
    Activated exclusively when user selects an Excel file in the document filter.
    Handles any Excel type: financial, defect tracker, HR, inventory, generic.
    """

    async def query(
        self,
        question: str,
        excel_context: ExcelContext,
        sheet_filter: Optional[str] = None,
        user=None,
    ) -> ExcelQueryResponsePayload:

        # Use first doc as primary if multiple selected
        doc_id      = excel_context.doc_ids[0]
        profiles    = excel_context.column_profiles[0]   # {sheet: {col: ColumnProfile}}
        aggregates  = excel_context.aggregates[0]        # {sheet: aggregates_dict}
        excel_type  = excel_context.excel_types[0]
        doc_name    = excel_context.doc_names[0]

        # Select active sheet
        active_sheet = sheet_filter or self._pick_best_sheet(
            question, excel_context.sheet_names[0], aggregates
        )
        sheet_profiles  = profiles.get(active_sheet, {})
        sheet_aggregates= aggregates.get(active_sheet, {})

        # Detect intent
        intent  = self._detect_intent(question, sheet_profiles)
        filters = self._extract_filters(question, sheet_profiles, sheet_aggregates)

        log.info("excel_engine_routing", intent=intent, filters=filters,
                 sheet=active_sheet, doc=doc_name)

        # Route to handler
        if intent == ExcelIntent.AGGREGATE:
            return await self._handle_aggregate(question, sheet_aggregates, sheet_profiles, doc_name, active_sheet)

        elif intent == ExcelIntent.LOOKUP:
            return await self._handle_lookup(question, doc_id, sheet_profiles, active_sheet)

        elif intent == ExcelIntent.TREND:
            return await self._handle_trend(question, sheet_aggregates, sheet_profiles, filters, doc_name, active_sheet)

        elif intent == ExcelIntent.COMPARISON:
            return await self._handle_comparison(question, sheet_aggregates, sheet_profiles, filters, doc_name, active_sheet)

        elif intent == ExcelIntent.FILTER:
            return await self._handle_filter(question, doc_id, sheet_profiles, filters, active_sheet)

        elif intent == ExcelIntent.DURATION:
            return await self._handle_duration(sheet_aggregates, sheet_profiles, doc_name, active_sheet)

        else:  # GENERAL — fallback to RAG on Excel chunks
            return await self._handle_general(question, doc_id, sheet_profiles, filters, active_sheet, excel_type)
```

### 4a — Sheet Picker

```python
def _pick_best_sheet(self, question: str, sheet_names: list[str], aggregates: dict) -> str:
    """
    Auto-pick the most relevant sheet based on question content.
    Prefers data sheets over pivot/summary sheets for data queries.
    Prefers pivot/summary sheets for 'overall', 'total', 'summary' queries.
    """
    q = question.lower()
    summary_kw = ['summary', 'overall', 'total', 'overview', 'how many total', 'grand total']
    is_summary_query = any(kw in q for kw in summary_kw)

    for name in sheet_names:
        is_pivot = 'pivot' in name.lower() or 'summary' in name.lower()
        if is_summary_query and is_pivot:
            return name
        if not is_summary_query and not is_pivot:
            return name

    return sheet_names[0] if sheet_names else "Sheet1"
```

### 4b — Intent Detection

```python
class ExcelIntent(str, Enum):
    AGGREGATE  = "aggregate"     # how many, total, count, sum, average
    LOOKUP     = "lookup"        # specific record by ID
    TREND      = "trend"         # over time, by month, weekly pattern
    COMPARISON = "comparison"    # compare A vs B, by category
    FILTER     = "filter"        # show me rows where X = Y
    DURATION   = "duration"      # how long, resolution time, SLA
    GENERAL    = "general"       # open-ended, fallback to RAG

def _detect_intent(self, question: str, profiles: dict) -> ExcelIntent:
    q = question.lower()

    # LOOKUP — specific ID in question
    for col, prof in profiles.items():
        if prof['semantic'] == 'identifier' and prof.get('sample'):
            prefix = str(prof['sample'][0]).split('-')[0]
            if re.search(rf'{re.escape(prefix)}[-_]\d+', question, re.IGNORECASE):
                return ExcelIntent.LOOKUP

    # DURATION
    if re.search(r'\b(how long|resolution time|duration|days to|sla|turnaround|time to resolve)\b', q):
        return ExcelIntent.DURATION

    # TREND
    has_date = any(p['semantic'] == 'date' for p in profiles.values())
    if has_date and re.search(r'\b(trend|over time|by month|weekly|monthly|by week|by year|pattern|each month)\b', q):
        return ExcelIntent.TREND

    # COMPARISON
    if re.search(r'\b(compare|vs|versus|breakdown|by [a-z]+|per [a-z]+|across|each)\b', q):
        return ExcelIntent.COMPARISON

    # FILTER
    if re.search(r'\b(show|list|find|filter|which|all [a-z]+ (that|with|where)|open|closed|pending)\b', q):
        return ExcelIntent.FILTER

    # AGGREGATE
    if re.search(r'\b(how many|total|sum|count|average|avg|mean|max|min|highest|lowest|most|least)\b', q):
        return ExcelIntent.AGGREGATE

    return ExcelIntent.GENERAL
```

### 4c — Aggregate Handler (no Qdrant, pure metadata)

```python
async def _handle_aggregate(self, question, agg, profiles, doc_name, sheet) -> ExcelQueryResponsePayload:
    """
    Answer aggregate queries directly from pre-computed metadata.
    No Qdrant query needed — instant response.
    """
    q = question.lower()
    kpis = []
    answer_parts = []

    # Match question to available aggregate dimensions
    cat_dists = agg.get('category_distributions', {})
    num_stats  = agg.get('numeric_summaries', {})
    date_range = agg.get('date_range', {})
    derived    = agg.get('derived_duration', {})

    # Total rows
    kpis.append({"label": "Total records", "value": f"{agg.get('row_count', 0):,}", "sub": sheet})

    # Category counts — match question keywords to category columns
    for col, dist in cat_dists.items():
        col_lower = col.lower().replace('_', ' ')
        if col_lower in q or any(str(v).lower() in q for v in list(dist['top_values'].keys())[:5]):
            # User is asking about this category
            top = dist['top_values']
            for val, count in list(top.items())[:5]:
                kpis.append({"label": f"{col}: {val}", "value": f"{count:,}", "sub": f"of {dist['unique_count']} unique"})
            answer_parts.append(f"{col} breakdown: {', '.join(f'{k}={v}' for k,v in list(top.items())[:8])}")

    # Numeric totals
    for col, stats in num_stats.items():
        col_lower = col.lower().replace('_', ' ')
        if col_lower in q or any(kw in q for kw in ['total','sum','revenue','amount','value']):
            sem = profiles.get(col, {}).get('semantic', 'measure')
            if sem == 'currency':
                kpis.append({"label": f"Total {col}", "value": f"{stats['sum']:,.0f}", "sub": f"avg {stats['mean']:,.0f}"})
            else:
                kpis.append({"label": f"Total {col}", "value": f"{stats['sum']:,.0f}"})

    # Duration
    if derived and any(kw in q for kw in ['resolution','how long','sla','average time','days']):
        hrs = derived.get('avg_hours', 0)
        med = derived.get('median_hours', 0)
        kpis = [
            {"label": "Avg resolution", "value": f"{hrs/24:.1f} days", "sub": f"{hrs:.1f} hours"},
            {"label": "Median resolution", "value": f"{med:.1f} hours"},
            {"label": "< 24h resolved", "value": f"{derived['sla_buckets']['lt_24h']:,}"},
            {"label": "> 7 days", "value": f"{derived['sla_buckets']['gt_7_days']:,}"},
        ]

    summary = await self._llm_summarise_kpis(question, kpis, doc_name) if kpis else \
              "No matching aggregates found for this question."

    return ExcelQueryResponsePayload(
        output_type="AGGREGATE",
        kpis=kpis[:6],
        source_view=f"{doc_name} › {sheet}",
        row_count=agg.get('row_count', 0),
        filters_applied={},
        sql_equivalent=f"SELECT COUNT(*), ... FROM [{sheet}] GROUP BY ...",
    )
```

### 4d — Filter Handler (Qdrant with payload filters)

```python
async def _handle_filter(self, question, doc_id, profiles, filters, sheet) -> ExcelQueryResponsePayload:
    """
    Retrieve matching rows using Qdrant payload filters.
    Filters are extracted from question by _extract_filters().
    """
    from ..core.hybrid_search import hybrid_search

    # Build Qdrant filter conditions from extracted filters
    must_conditions = [
        FieldCondition(key="doc_id", match=MatchValue(value=doc_id)),
        FieldCondition(key="sheet_name", match=MatchValue(value=sheet)),
    ]
    for col, val in filters.items():
        field_key = col.lower().replace(' ', '_')
        must_conditions.append(FieldCondition(key=field_key, match=MatchValue(value=str(val))))

    qdrant_filter = Filter(must=must_conditions)

    results = await hybrid_search(
        query=question,
        doc_ids=[doc_id],
        qdrant_filter=qdrant_filter,
        top_k=20,
    )

    # Parse rows from chunk text
    table_rows, table_cols = self._parse_rows_from_chunks(results, profiles)

    return ExcelQueryResponsePayload(
        output_type="FILTER",
        table_rows=table_rows[:50],
        table_columns=table_cols,
        source_view=f"{doc_id} › {sheet}",
        row_count=len(table_rows),
        filters_applied=filters,
        sql_equivalent=f"SELECT * FROM [{sheet}] WHERE {' AND '.join(f'{k}={v}' for k,v in filters.items())}",
    )
```

### 4e — Trend Handler (chart_config from date aggregates)

```python
async def _handle_trend(self, question, agg, profiles, filters, doc_name, sheet) -> ExcelQueryResponsePayload:
    """Build line/bar chart from date-based aggregates."""
    date_cols = agg.get('date_range', {})
    kpis = []
    chart_config = None

    for col, dr in date_cols.items():
        monthly = dr.get('monthly_counts', {})
        if monthly:
            sorted_months = sorted(monthly.items())
            labels = [str(k) for k, _ in sorted_months]
            data   = [v for _, v in sorted_months]

            chart_config = {
                "type": "line",
                "labels": labels,
                "datasets": [{
                    "label": f"{col} count by month",
                    "data": data,
                    "color": "#185FA5",
                }]
            }
            kpis.append({"label": f"Peak month", "value": labels[data.index(max(data))], "sub": f"{max(data)} records"})
            kpis.append({"label": "Total (period)", "value": f"{sum(data):,}"})
            break  # use first date column

    return ExcelQueryResponsePayload(
        output_type="TREND",
        kpis=kpis,
        chart_config=chart_config,
        source_view=f"{doc_name} › {sheet}",
        row_count=agg.get('row_count', 0),
        filters_applied=filters,
    )
```

### 4f — Comparison Handler (grouped bar chart from category aggregates)

```python
async def _handle_comparison(self, question, agg, profiles, filters, doc_name, sheet) -> ExcelQueryResponsePayload:
    """Build grouped bar chart comparing categories."""
    q = question.lower()
    cat_dists = agg.get('category_distributions', {})
    num_stats  = agg.get('numeric_summaries', {})

    # Find the category column the user is asking about
    target_cat = None
    for col in cat_dists:
        if col.lower().replace('_', ' ') in q:
            target_cat = col
            break
    if not target_cat:
        target_cat = next(iter(cat_dists), None)  # default: first category column

    chart_config = None
    if target_cat:
        dist = cat_dists[target_cat]
        top_vals = list(dist['top_values'].items())[:15]
        chart_config = {
            "type": "bar",
            "labels": [str(k) for k, _ in top_vals],
            "datasets": [{
                "label": f"Count by {target_cat}",
                "data": [v for _, v in top_vals],
                "color": "#185FA5",
            }]
        }

    return ExcelQueryResponsePayload(
        output_type="COMPARISON",
        chart_config=chart_config,
        source_view=f"{doc_name} › {sheet}",
        row_count=agg.get('row_count', 0),
    )
```

### 4g — General Handler (RAG on Excel chunks — fallback)

```python
async def _handle_general(self, question, doc_id, profiles, filters, sheet, excel_type) -> ExcelQueryResponsePayload:
    """
    Fallback: RAG retrieval on Excel-only chunks with structured prompt.
    Used for open-ended questions not matching other intents.
    """
    from ..core.hybrid_search import hybrid_search
    from ..core.llm_client import call_sonnet

    results = await hybrid_search(
        query=question,
        doc_ids=[doc_id],
        top_k=10,
        metadata_filter={"sheet_name": sheet},
    )

    context = "\n\n".join(r['content'] for r in results)
    col_schema = ", ".join(f"{c} ({p.get('semantic','?')})" for c, p in profiles.items())

    system_prompt = f"""You are analysing data from an Excel spreadsheet ({excel_type}).
Column schema: {col_schema}
Answer using ONLY the data provided. Cite exact values with column names.
If the answer involves numbers, compute them precisely. Never guess."""

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Data:\n{context}\n\nQuestion: {question}"},
    ]

    answer, cost = await call_sonnet(messages, max_tokens=600)

    return ExcelQueryResponsePayload(
        output_type="GENERAL",
        kpis=[],
        table_rows=[],
        source_view=f"{doc_id} › {sheet}",
        row_count=len(results),
        sql_equivalent=None,
        insights=[answer],
    )
```

---

## Task 5 — Wire Into Query Handler
**File:** `agent/src/eaip/api/routes/query.py`

```python
@router.post("/query", response_model=QueryResponse)
async def process_query(
    request: QueryRequest,
    current_user: UserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    EXCEL_TYPES = {"xlsx", "xls", "csv"}

    # ── Detect if Excel files are selected ───────────────────────────────────
    excel_context = None
    selected_doc_type = request.selected_doc_type or _infer_doc_type(
        request.context_doc_ids or ([request.context_doc_id] if request.context_doc_id else []),
        db
    )

    if selected_doc_type in EXCEL_TYPES and (request.context_doc_ids or request.context_doc_id):
        doc_ids = request.context_doc_ids or [request.context_doc_id]
        excel_context = await build_excel_context(doc_ids, db)

    # ── Route ────────────────────────────────────────────────────────────────
    routing = route_to_engine(
        query=request.query,
        intent_hint=None,
        excel_context=excel_context,   # ← triggers EXCEL engine when set
    )

    # ── Execute ──────────────────────────────────────────────────────────────
    if routing.primary_engine == EngineType.EXCEL:
        engine = ExcelQueryEngine()
        excel_payload = await engine.query(
            question=request.query,
            excel_context=excel_context,
            sheet_filter=request.excel_sheet_filter,
            user=current_user,
        )
        return QueryResponse(
            answer=excel_payload.insights[0] if excel_payload.insights else
                   f"Found {excel_payload.row_count} matching records.",
            intent="excel_data_query",
            engine="excel",
            confidence=0.95,
            excel_response=excel_payload,   # ← structured payload for frontend
            cost_usd=0.0,
        )

    # ...existing engine dispatch (DOCUMENT, ANALYTICS, etc.) unchanged...


def _infer_doc_type(doc_ids: list[str], db: Session) -> Optional[str]:
    """
    Infer doc_type from Document.title extension when not explicitly provided.
    Called as fallback so frontend doesn't have to always send selected_doc_type.
    """
    if not doc_ids:
        return None
    doc = db.query(Document).filter(Document.doc_id == doc_ids[0]).first()
    if doc and doc.title:
        ext = doc.title.rsplit('.', 1)[-1].lower()
        return ext if ext in {'xlsx', 'xls', 'csv', 'pdf', 'docx'} else None
    return None
```

---

## Task 6 — Frontend: Pass `selected_doc_type` in Filter
**File:** `frontend/src/components/DocumentFilter.tsx` (or equivalent)

- [ ] When user selects a document in the filter chip, read the file extension from the document object
- [ ] Pass `selected_doc_type` in every chat API request payload:
  ```ts
  const docType = selectedDoc?.title?.split('.').pop()?.toLowerCase()  // 'xlsx', 'pdf', etc.

  const payload = {
      query: userInput,
      context_doc_ids: [selectedDoc.doc_id],
      selected_doc_type: docType,     // ← new field
      excel_sheet_filter: selectedSheet ?? null,  // optional
  }
  ```
- [ ] When `selected_doc_type` is `xlsx`/`xls`/`csv`:
  - Show a **Sheet Selector** dropdown populated from the document's sheet names (stored in `extra_metadata.sheet_names`)
  - Replace the generic "Document" filter label with the Excel icon + filename
  - After response, render `ExcelResponseCard` (with KPIs + chart + table) instead of the plain text bubble

- [ ] The sheet selector:
  ```ts
  // Fetch sheet names when Excel doc is selected
  const { data: docMeta } = useQuery(['docMeta', doc.doc_id], () =>
      api.get(`/api/documents/${doc.doc_id}/metadata`)
  )
  const sheets = docMeta?.extra_metadata?.sheet_names ?? []
  ```

---

## Task 7 — Sheet Metadata API Endpoint
**File:** `agent/src/eaip/api/routes/documents.py`

- [ ] Add `GET /api/documents/{doc_id}/metadata` — returns lightweight metadata for frontend use:
  ```python
  @router.get("/{doc_id}/metadata")
  async def get_document_metadata(doc_id: str, db: Session = Depends(get_db)):
      doc = db.query(Document).filter(Document.doc_id == doc_id).first()
      meta = doc.extra_metadata or {}
      return {
          "doc_id": doc_id,
          "title": doc.title,
          "doc_type": meta.get("doc_type", "unknown"),
          "excel_type": meta.get("excel_type"),
          "sheet_names": meta.get("sheet_names", []),
          "row_count": meta.get("total_row_count"),
          "column_count": meta.get("total_col_count"),
          "aggregates_summary": meta.get("aggregates_text", ""),  # text block for display
      }
  ```

---

## Routing Flow Diagram

```
User selects ADCB_Maintenance_Data.xlsx in filter
        │
        ▼
Frontend sets: selected_doc_type = "xlsx"
        │
        ▼
POST /api/query { query, context_doc_ids, selected_doc_type: "xlsx" }
        │
        ▼
_infer_doc_type() confirms xlsx
build_excel_context() loads profiles + aggregates from Document.extra_metadata
        │
        ▼
route_to_engine(excel_context=...) → EngineType.EXCEL, confidence=1.0
        │
        ▼ (no keyword scoring, no RAG pipeline)
ExcelQueryEngine.query()
        │
        ├── "how many open critical?"  → AGGREGATE → metadata lookup → KPI cards
        ├── "show CC defects"          → FILTER    → Qdrant payload filter → table
        ├── "defect trend by month"    → TREND     → date aggregates → line chart
        ├── "compare by product"       → COMPARISON→ category dist → bar chart
        ├── "status of ADCB-1462"      → LOOKUP    → exact ID match → record card
        └── "explain the data"         → GENERAL   → RAG on xlsx chunks → text
        │
        ▼
QueryResponse { excel_response: ExcelQueryResponsePayload }
        │
        ▼
Frontend: ExcelResponseCard renders KPIs + chart + table
```

---

## File Change Summary

| File | Change |
|------|--------|
| `core/engine_router.py` | Add `EngineType.EXCEL`, `ExcelContext` dataclass, short-circuit in `route_to_engine()` |
| `api/routes/query.py` | Add `selected_doc_type`, `excel_sheet_filter` to `QueryRequest`; add `excel_response` to `QueryResponse`; wire `ExcelQueryEngine` dispatch |
| `services/excel_context_builder.py` | **New** — loads `extra_metadata` into `ExcelContext` |
| `engines/excel_query_engine.py` | **New** — 7 intent handlers, metadata-first, Qdrant-filtered retrieval |
| `api/routes/documents.py` | Add `GET /{doc_id}/metadata` endpoint |
| `frontend/DocumentFilter.tsx` | Send `selected_doc_type`, sheet selector dropdown for xlsx |
| `frontend/ExcelResponseCard.tsx` | Render `excel_response` payload: KPIs + chart + table |

---

## Copilot Prompts Per Task

| Task | Copilot prompt |
|------|---------------|
| Task 1 | `Add EngineType.EXCEL to the enum in engine_router.py. Add ExcelContext dataclass with doc_ids, doc_names, excel_types, column_profiles, aggregates. Modify route_to_engine() to accept optional excel_context parameter — when provided, skip all keyword scoring and immediately return RoutingDecision(primary_engine=EXCEL, confidence=1.0).` |
| Task 2 | `Add selected_doc_type and excel_sheet_filter fields to QueryRequest in query.py. Add ExcelQueryResponsePayload Pydantic model with: output_type, kpis, chart_config, table_rows, table_columns, insights, source_view, row_count, filters_applied, sql_equivalent. Add optional excel_response field to QueryResponse.` |
| Task 3 | `Create excel_context_builder.py with build_excel_context(doc_ids, db) async function. Query Document table for given doc_ids, read extra_metadata for each, build ExcelContext with profiles, aggregates, sheet names, excel_type. Also implement _infer_doc_type(doc_ids, db) that reads file extension from Document.title.` |
| Task 4 | `Create ExcelQueryEngine in engines/excel_query_engine.py. Implement query() method that detects intent using _detect_intent(), extracts filters using _extract_filters(), and dispatches to: _handle_aggregate (metadata-only, returns KPI list), _handle_filter (Qdrant payload filter query), _handle_trend (chart_config from monthly_counts), _handle_comparison (bar chart from category_distributions), _handle_lookup (exact ID match), _handle_general (RAG fallback with structured system prompt).` |
| Task 5 | `In query.py POST /query handler: after reading request, check if selected_doc_type in xlsx/xls/csv. If yes, call build_excel_context() and pass to route_to_engine(). When routing returns EXCEL engine, instantiate ExcelQueryEngine and call query(), return QueryResponse with excel_response payload. Add _infer_doc_type() fallback.` |
