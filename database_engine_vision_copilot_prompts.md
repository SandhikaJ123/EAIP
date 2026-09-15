# Database Query Engine — Vision Implementation Copilot Prompts
# All 5 Layers · 19 Prompts · Apply in sequence within each layer

> **File in scope:** `database_query_engine.py`
> **Prerequisite:** Apply the Phase 1–3 bug-fix and enhancement prompts first.
> Each prompt is self-contained. New files/modules referenced should be created
> alongside `database_query_engine.py` in the same package.

---

# ██████████████████████████████████████████
# LAYER 1 — UNDERSTANDING
# ██████████████████████████████████████████

---

## Prompt L1.1 — Semantic Business Glossary + Embedding-based Column Mapping

```
Create a new module `semantic_mapper.py` in the same package as
`database_query_engine.py`. This module provides two capabilities:
(1) a business glossary that maps natural language terms to column names, and
(2) embedding-based column similarity scoring.

### Part A — Business Glossary

Add a class `BusinessGlossary`:

class BusinessGlossary:
    """
    Maps natural language business terms to actual database column names.
    Loaded from a JSON config file or database table at startup.
    """
    def __init__(self, glossary: dict[str, list[str]]):
        # glossary = { "revenue": ["total_amount", "sale_value", "invoice_total"], ... }
        self.term_to_columns: dict[str, list[str]] = glossary

    def resolve(self, term: str) -> list[str]:
        """Return candidate column names for a business term."""
        term_lower = term.lower().strip()
        for key, cols in self.term_to_columns.items():
            if key in term_lower or term_lower in key:
                return cols
        return []

    @classmethod
    def from_json(cls, path: str) -> "BusinessGlossary":
        import json
        with open(path) as f:
            return cls(json.load(f))

### Part B — Embedding-based Column Similarity

Add a class `SemanticColumnMapper`:

class SemanticColumnMapper:
    """
    Ranks columns by semantic similarity to a natural language question
    using sentence embeddings.
    """
    def __init__(self, embed_fn):
        # embed_fn: async callable (text: str) -> list[float]
        self.embed_fn = embed_fn
        self._cache: dict[str, list[float]] = {}

    async def embed(self, text: str) -> list[float]:
        if text not in self._cache:
            self._cache[text] = await self.embed_fn(text)
        return self._cache[text]

    async def rank_columns(
        self,
        question: str,
        columns: list[dict],
        top_k: int = 10,
    ) -> list[dict]:
        """
        Return columns sorted by semantic similarity to the question.
        Each column dict has 'name', 'data_type', 'description'.
        """
        from math import sqrt

        def cosine(a, b):
            dot = sum(x * y for x, y in zip(a, b))
            na = sqrt(sum(x**2 for x in a))
            nb = sqrt(sum(x**2 for x in b))
            return dot / (na * nb) if na and nb else 0.0

        q_vec = await self.embed(question)
        scored = []
        for col in columns:
            col_text = f"{col.get('name', '')} {col.get('description', '')}"
            col_vec = await self.embed(col_text)
            scored.append((cosine(q_vec, col_vec), col))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [col for _, col in scored[:top_k]]

### Integration in `database_query_engine.py`

In `DatabaseQueryEngine.__init__()`, instantiate:
    self.semantic_mapper = SemanticColumnMapper(embed_fn=call_embedding)
    self.glossary = BusinessGlossary.from_json("config/glossary.json")

In `_handle_query()`, before calling `self.nl2sql.translate()`:
1. Call `self.glossary.resolve(question)` to get candidate column hints.
2. Call `await self.semantic_mapper.rank_columns(question, columns, top_k=10)`
   to get the most relevant columns.
3. Pass the ranked columns (not all columns) to `nl2sql.translate()` as
   a new `relevant_columns` parameter.

Also update `_select_best_view()` to use `SemanticColumnMapper.rank_columns()`
against each view's description, replacing the current bag-of-words approach.
```

---

## Prompt L1.2 — Multi-turn Conversational Memory

```
Add multi-turn conversation memory to `DatabaseQueryEngine` so users can ask
follow-up questions like "now show that by region" or "filter by last month"
without restating context.

### Step 1 — Conversation Turn Model

Add a dataclass above `DatabaseQueryEngine`:

@dataclass
class ConversationTurn:
    question: str
    intent: str
    sql_used: str
    view_id: str
    view_name: str
    row_count: int
    timestamp: str = field(default_factory=lambda: datetime.utcnow().isoformat())

### Step 2 — Session Store

Add a module-level session store:

_CONVERSATION_SESSIONS: dict[str, list[ConversationTurn]] = {}
_SESSION_MAX_TURNS: int = 10

### Step 3 — Session helpers in `DatabaseQueryEngine`

def _get_history(self, session_id: str) -> list[ConversationTurn]:
    return _CONVERSATION_SESSIONS.get(session_id, [])

def _append_turn(self, session_id: str, turn: ConversationTurn):
    history = _CONVERSATION_SESSIONS.setdefault(session_id, [])
    history.append(turn)
    _CONVERSATION_SESSIONS[session_id] = history[-_SESSION_MAX_TURNS:]

### Step 4 — Context-aware question rewriting

Add an async method:

async def _rewrite_with_context(
    self,
    question: str,
    history: list[ConversationTurn],
) -> str:
    """
    If the question is a follow-up (contains pronouns or relative references),
    rewrite it as a standalone question using conversation history.
    Returns the original question unchanged if no rewrite is needed.
    """
    if not history:
        return question

    followup_signals = ["that", "this", "it", "same", "those", "them",
                        "also", "again", "now show", "but only", "instead"]
    is_followup = any(s in question.lower() for s in followup_signals)

    if not is_followup:
        return question

    history_text = "\n".join(
        f"Q{i+1}: {t.question} [view: {t.view_name}, intent: {t.intent}]"
        for i, t in enumerate(history[-3:])
    )

    prompt = f"""Given this conversation history:
{history_text}

Rewrite the follow-up question as a complete, standalone question:
Follow-up: "{question}"

Respond with ONLY the rewritten question, no explanation."""

    response = await call_haiku(
        messages=[LLMMessage(role="user", content=prompt)],
        system="You rewrite follow-up questions into standalone questions.",
        max_tokens=100,
        temperature=0.1,
    )
    return response.content.strip().strip('"')

### Step 5 — Wire into `query()`

Add `session_id: Optional[str] = None` to the `query()` method signature.

At the top of `query()`, after user info extraction:
    history = self._get_history(session_id) if session_id else []
    question = await self._rewrite_with_context(question, history)

At the end of `query()`, before returning (on success):
    if session_id:
        self._append_turn(session_id, ConversationTurn(
            question=original_question,   # store original, not rewritten
            intent=intent.value,
            sql_used=response.sql_used,
            view_id=view_id,
            view_name=view_name,
            row_count=response.row_count,
        ))

Store `original_question = question` before the rewrite step.
```

---

## Prompt L1.3 — Intent Confidence Clarification (Low-confidence Recovery)

```
When `_classify_intent()` returns a confidence below a threshold, the engine
should not guess — it should ask the user a clarifying question or offer two
interpretations to choose from.

### Step 1 — Add clarification output type

In `OutputType` enum, add:
    CLARIFICATION = "CLARIFICATION"

In `DatabaseQueryResponsePayload`, add:
    clarification_question: Optional[str] = None
    clarification_options: list[str] = []
    needs_clarification: bool = False

### Step 2 — Confidence threshold constant

In `DatabaseQueryEngine`, add class constant:
    CLARIFICATION_THRESHOLD: float = 0.55

### Step 3 — Clarification generator

Add async method:

async def _generate_clarification(
    self,
    question: str,
    top_intents: list[tuple[DatabaseIntent, float]],
    db_context: DatabaseContext,
) -> DatabaseQueryResponsePayload:
    """
    Generate a clarifying question when intent confidence is too low.
    top_intents: list of (intent, score) sorted by score descending.
    """
    intent_a, score_a = top_intents[0]
    intent_b, score_b = top_intents[1] if len(top_intents) > 1 else (DatabaseIntent.GENERAL, 0.0)

    option_a = f"Show me aggregated metrics (totals, counts, averages)"
    option_b = f"Show me filtered/detailed records"

    # Map intents to human-readable options
    intent_labels = {
        DatabaseIntent.AGGREGATE: "Calculate totals, counts, or averages",
        DatabaseIntent.TREND: "Show how data changes over time",
        DatabaseIntent.COMPARISON: "Compare categories or rank results",
        DatabaseIntent.FILTER: "Show specific matching records",
        DatabaseIntent.LOOKUP: "Find a specific record by ID or name",
        DatabaseIntent.INSIGHT: "Detect anomalies or unusual patterns",
        DatabaseIntent.OVERVIEW: "Describe what this data contains",
        DatabaseIntent.SAMPLE: "Show sample rows from the data",
        DatabaseIntent.GENERAL: "Run a general data query",
    }

    option_a = intent_labels.get(intent_a, intent_a.value)
    option_b = intent_labels.get(intent_b, intent_b.value)

    return DatabaseQueryResponsePayload(
        output_type=OutputType.CLARIFICATION,
        intent=intent_a.value,
        confidence=score_a,
        needs_clarification=True,
        clarification_question=(
            f"I'm not sure exactly what you're looking for. Did you mean to:"
        ),
        clarification_options=[option_a, option_b, "Something else — let me rephrase"],
        answer="Could you clarify your intent? I want to make sure I give you the right answer.",
    )

### Step 4 — Wire into `query()`

After `_classify_intent()` returns, check:

    if confidence < self.CLARIFICATION_THRESHOLD and intent not in [
        DatabaseIntent.OVERVIEW, DatabaseIntent.SCHEMA_INFO, DatabaseIntent.SAMPLE
    ]:
        # Gather top 2 intents from pattern_scores for options
        # (pass them through from _classify_intent or recompute here)
        return await self._generate_clarification(
            question=question,
            top_intents=intent_result.top_intents,  # add this field to IntentClassification
            db_context=db_context,
        )

Add `top_intents: list[tuple[DatabaseIntent, float]] = []` to `IntentClassification`.
Populate it in `_classify_intent()` by sorting pattern_scores descending.
```

---

## Prompt L1.4 — Auto-JOIN Detection Across Multiple Views

```
Add the ability to detect when a user's question requires data from two views
and auto-generate a JOIN query.

### Step 1 — Relationship Registry

Create `view_relationship_registry.py` in the same package:

@dataclass
class ViewRelationship:
    view_a: str           # schema.view_name
    view_b: str
    join_column_a: str    # column in view_a
    join_column_b: str    # column in view_b
    join_type: str = "INNER"   # INNER, LEFT, RIGHT

class ViewRelationshipRegistry:
    def __init__(self, relationships: list[ViewRelationship]):
        self._rels = relationships

    def find_join(self, view_a: str, view_b: str) -> Optional[ViewRelationship]:
        for rel in self._rels:
            if (rel.view_a == view_a and rel.view_b == view_b) or \
               (rel.view_a == view_b and rel.view_b == view_a):
                return rel
        return None

    @classmethod
    def from_json(cls, path: str) -> "ViewRelationshipRegistry":
        import json
        with open(path) as f:
            data = json.load(f)
        return cls([ViewRelationship(**r) for r in data])

### Step 2 — Multi-view scoring in `_select_best_view()`

Rename `_select_best_view()` to `_select_views()` and change its return type
to `list[int]` (can return 1 or 2 view indices):

def _select_views(self, question: str, context: DatabaseContext) -> list[int]:
    """Returns indices of 1 or 2 best views for the question."""
    # Score all views (existing logic)
    scores = self._score_views(question, context)
    sorted_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)

    # Check if top-2 views have a known relationship
    if len(sorted_indices) >= 2:
        idx_a, idx_b = sorted_indices[0], sorted_indices[1]
        view_a = f"{context.views[idx_a].schema_name}.{context.views[idx_a].view_name}"
        view_b = f"{context.views[idx_b].schema_name}.{context.views[idx_b].view_name}"
        rel = self.relationship_registry.find_join(view_a, view_b)
        if rel and scores[idx_b] > 3:   # second view must be meaningful
            return [idx_a, idx_b]

    return [sorted_indices[0]]

### Step 3 — JOIN SQL generation

Add async method:

async def _generate_join_sql(
    self,
    question: str,
    view_a: ViewInfo,
    view_b: ViewInfo,
    relationship: ViewRelationship,
    row_limit: int,
) -> str:
    """Use LLM to generate a JOIN query given two view schemas and a relationship."""
    cols_a = ", ".join(c.get("name","") for c in view_a.column_metadata[:15])
    cols_b = ", ".join(c.get("name","") for c in view_b.column_metadata[:15])

    prompt = f"""Generate a MSSQL SELECT query joining two views.

View A: [{view_a.schema_name}].[{view_a.view_name}]
Columns: {cols_a}

View B: [{view_b.schema_name}].[{view_b.view_name}]
Columns: {cols_b}

Join on: A.{relationship.join_column_a} = B.{relationship.join_column_b}
Join type: {relationship.join_type}

User question: "{question}"
Row limit: {row_limit}

Return ONLY the SQL query, no explanation."""

    response = await call_haiku(
        messages=[LLMMessage(role="user", content=prompt)],
        system="You generate valid MSSQL SELECT queries. Return SQL only.",
        max_tokens=400,
        temperature=0.1,
    )
    return response.content.strip().strip("```sql").strip("```").strip()

### Step 4 — Wire into `_handle_query()`

If `_select_views()` returns two indices, call `_generate_join_sql()` instead
of `nl2sql.translate()`. Assign the result to `sql` and proceed with execution.

In `DatabaseQueryEngine.__init__()`, add:
    self.relationship_registry = ViewRelationshipRegistry.from_json(
        "config/view_relationships.json"
    )
```

---

# ██████████████████████████████████████████
# LAYER 2 — ANALYSIS
# ██████████████████████████████████████████

---

## Prompt L2.1 — Predictive Forecasting (Time-series with Prophet / ARIMA)

```
Add a forecasting capability so users can ask "what will next month look like?"
or "predict the next 3 quarters."

### Step 1 — New OutputType

In `OutputType` enum, add:
    FORECAST = "FORECAST"

In `DatabaseQueryResponsePayload`, add:
    forecast_data: list[dict] = []   # [{label, actual, forecast, lower, upper}]
    forecast_periods: int = 0
    forecast_model: str = ""         # "prophet" or "arima"

### Step 2 — Forecast intent detection

In `DatabaseQueryEngine`, add:
    FORECAST_PATTERNS = [
        r"\bpredict\b", r"\bforecast\b", r"\bnext \d+\b", r"\bfuture\b",
        r"\bprojection\b", r"\bexpected\b", r"\bwill.*be\b", r"\bgoing forward\b",
    ]

Add `DatabaseIntent.FORECAST = "forecast"` to the `DatabaseIntent` enum.
Add to `pattern_scores` dict in `_classify_intent()`.
Add to the LLM prompt in `_llm_classify_intent()`.

### Step 3 — ForecastEngine module

Create `forecast_engine.py` in the same package:

class ForecastEngine:
    """Runs time-series forecasting on query results."""

    @staticmethod
    def _try_prophet(
        dates: list[str],
        values: list[float],
        periods: int,
    ) -> Optional[dict]:
        try:
            from prophet import Prophet
            import pandas as pd

            df = pd.DataFrame({"ds": pd.to_datetime(dates), "y": values})
            model = Prophet(yearly_seasonality=True, daily_seasonality=False)
            model.fit(df)
            future = model.make_future_dataframe(periods=periods, freq="MS")
            forecast = model.predict(future)

            result_rows = []
            hist_set = set(dates)
            for _, row in forecast.iterrows():
                label = row["ds"].strftime("%Y-%m")
                result_rows.append({
                    "label": label,
                    "actual": round(df[df["ds"] == row["ds"]]["y"].values[0], 2)
                              if label in hist_set else None,
                    "forecast": round(row["yhat"], 2),
                    "lower": round(row["yhat_lower"], 2),
                    "upper": round(row["yhat_upper"], 2),
                    "is_future": label not in hist_set,
                })
            return {"rows": result_rows, "model": "prophet"}
        except ImportError:
            return None

    @staticmethod
    def _try_arima(
        values: list[float],
        dates: list[str],
        periods: int,
    ) -> Optional[dict]:
        try:
            from statsmodels.tsa.arima.model import ARIMA
            import pandas as pd

            model = ARIMA(values, order=(1, 1, 1))
            fit = model.fit()
            forecast_vals = fit.forecast(steps=periods)
            conf_int = fit.get_forecast(steps=periods).conf_int()

            result_rows = [
                {"label": d, "actual": v, "forecast": v,
                 "lower": v, "upper": v, "is_future": False}
                for d, v in zip(dates, values)
            ]
            for i, val in enumerate(forecast_vals):
                result_rows.append({
                    "label": f"Forecast +{i+1}",
                    "actual": None,
                    "forecast": round(float(val), 2),
                    "lower": round(float(conf_int.iloc[i, 0]), 2),
                    "upper": round(float(conf_int.iloc[i, 1]), 2),
                    "is_future": True,
                })
            return {"rows": result_rows, "model": "arima"}
        except ImportError:
            return None

    def run(
        self,
        rows: list[dict],
        time_col: str,
        value_col: str,
        periods: int = 3,
    ) -> Optional[dict]:
        dates = [str(r[time_col]) for r in rows]
        values = [float(r[value_col] or 0) for r in rows]

        result = self._try_prophet(dates, values, periods)
        if not result:
            result = self._try_arima(values, dates, periods)
        return result

### Step 4 — Wire into `_handle_query()`

After result rows are returned, if `intent == DatabaseIntent.FORECAST`:
1. Detect the time column (reuse logic from `_format_trend_chart`).
2. Detect the primary numeric column.
3. Extract forecast periods from the question (default 3):
   `periods_match = re.search(r'(\d+)\s*(month|quarter|week|year)', question)`
4. Call `ForecastEngine().run(rows, time_col, value_col, periods)`.
5. Set `output_type = OutputType.FORECAST`.
6. Populate `response.forecast_data` and `response.forecast_model`.
```

---

## Prompt L2.2 — Root Cause Analysis (Auto Drill-down)

```
When the engine detects a significant metric spike or drop in the results,
automatically run sub-queries to find the contributing dimension.

### Step 1 — Add to OutputType and payload

Add to `OutputType`:
    ROOT_CAUSE = "ROOT_CAUSE"

Add to `DatabaseQueryResponsePayload`:
    root_cause_findings: list[dict] = []
    # Each: {"dimension": col, "top_contributor": val, "contribution_pct": float}

### Step 2 — Spike/drop detector

Add to `DatabaseQueryEngine`:

def _detect_spike_or_drop(
    self,
    rows: list[dict],
    value_col: str,
) -> Optional[str]:
    """
    Returns "spike" or "drop" if the last value deviates > 30% from the mean,
    else None.
    """
    if len(rows) < 4:
        return None
    values = [float(r.get(value_col, 0) or 0) for r in rows]
    mean = sum(values[:-1]) / len(values[:-1])
    last = values[-1]
    if mean == 0:
        return None
    change = (last - mean) / mean
    if change > 0.30:
        return "spike"
    if change < -0.30:
        return "drop"
    return None

### Step 3 — Root cause sub-query runner

Add async method:

async def _run_root_cause_analysis(
    self,
    question: str,
    view: DBViewSource,
    db_context: DatabaseContext,
    original_sql: str,
    spike_direction: str,
    numeric_col: str,
    dimension_cols: list[str],
) -> list[dict]:
    """
    For each dimension column, run a GROUP BY sub-query and find the
    top contributor to the spike/drop.
    """
    findings = []
    client = get_mssql_client(db_context.connection_id, self.db)

    for dim_col in dimension_cols[:3]:   # max 3 dimensions
        try:
            sql = (
                f"SELECT TOP 5 [{dim_col}], SUM([{numeric_col}]) AS metric_total "
                f"FROM [{view.schema_name}].[{view.view_name}] "
                f"GROUP BY [{dim_col}] ORDER BY metric_total DESC"
            )
            rows = client.execute_query(sql, row_limit=5)
            if rows:
                total = sum(float(r.get("metric_total", 0) or 0) for r in rows)
                top = rows[0]
                top_val = float(top.get("metric_total", 0) or 0)
                pct = round((top_val / total * 100), 1) if total else 0
                findings.append({
                    "dimension": dim_col,
                    "top_contributor": str(top.get(dim_col, "Unknown")),
                    "contribution_pct": pct,
                    "metric_value": top_val,
                })
        except Exception:
            continue

    return findings

### Step 4 — Wire into `_format_query_response()`

After `output_type` is classified:
- If `output_type == OutputType.TREND_CHART` and rows have a numeric column:
  1. Call `_detect_spike_or_drop()`.
  2. If a spike/drop is found, identify categorical columns (non-numeric, non-date).
  3. Call `await _run_root_cause_analysis()`.
  4. Populate `response.root_cause_findings`.
  5. Set `output_type = OutputType.ROOT_CAUSE` if findings are non-empty.
  6. Append findings to `response.insights` for text display.
```

---

## Prompt L2.3 — Correlation Engine

```
Add a correlation analysis capability that surfaces the strongest statistical
relationships between numeric columns in a query result.

### Step 1 — Add to payload

Add to `DatabaseQueryResponsePayload`:
    correlations: list[dict] = []
    # Each: {"col_a": str, "col_b": str, "pearson_r": float, "strength": str}

### Step 2 — Correlation calculator

Add to `DatabaseQueryEngine`:

def _compute_correlations(
    self,
    rows: list[dict],
    min_rows: int = 10,
) -> list[dict]:
    """
    Compute pairwise Pearson correlation for all numeric column pairs.
    Returns top correlations sorted by |r| descending.
    """
    if len(rows) < min_rows:
        return []

    from math import sqrt

    # Extract numeric columns
    numeric_cols = [
        col for col in rows[0].keys()
        if isinstance(rows[0][col], (int, float))
    ]

    def pearson(xs, ys):
        n = len(xs)
        if n < 2:
            return 0.0
        mx = sum(xs) / n
        my = sum(ys) / n
        num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        dx = sqrt(sum((x - mx) ** 2 for x in xs))
        dy = sqrt(sum((y - my) ** 2 for y in ys))
        return num / (dx * dy) if dx and dy else 0.0

    results = []
    cols = numeric_cols[:8]   # max 8 cols to keep O(n²) reasonable
    for i in range(len(cols)):
        for j in range(i + 1, len(cols)):
            a, b = cols[i], cols[j]
            xs = [float(r.get(a, 0) or 0) for r in rows]
            ys = [float(r.get(b, 0) or 0) for r in rows]
            r = pearson(xs, ys)
            abs_r = abs(r)
            strength = (
                "strong" if abs_r >= 0.7 else
                "moderate" if abs_r >= 0.4 else
                "weak"
            )
            if abs_r >= 0.4:   # only meaningful correlations
                results.append({
                    "col_a": a, "col_b": b,
                    "pearson_r": round(r, 3),
                    "strength": strength,
                    "direction": "positive" if r > 0 else "negative",
                })

    return sorted(results, key=lambda x: abs(x["pearson_r"]), reverse=True)[:5]

### Step 3 — Wire into `_format_query_response()`

After building the base response and before returning:
    response.correlations = self._compute_correlations(rows)

If `len(response.correlations) > 0`, append to `response.insights`:
    for corr in response.correlations[:2]:
        response.insights.append(
            f"📊 {corr['strength'].title()} {corr['direction']} correlation "
            f"between `{corr['col_a']}` and `{corr['col_b']}` "
            f"(r = {corr['pearson_r']})"
        )
```

---

## Prompt L2.4 — What-if Scenario Simulator

```
Allow users to ask "what if X changed by Y?" and get a projected result.

### Step 1 — Add to OutputType and payload

Add to `OutputType`:
    WHATIF = "WHATIF"

Add to `DatabaseQueryResponsePayload`:
    whatif_baseline: list[dict] = []     # original data
    whatif_scenario: list[dict] = []     # adjusted data
    whatif_description: str = ""         # human-readable scenario description

### Step 2 — What-if pattern detection

Add class constant:
    WHATIF_PATTERNS = [
        r"\bwhat if\b", r"\bif.*changed?\b", r"\bif.*increased?\b",
        r"\bif.*decreased?\b", r"\bif.*grew?\b", r"\bif.*dropped?\b",
        r"\bscenario\b", r"\bassume\b", r"\bsuppose\b",
    ]

Add `DatabaseIntent.WHATIF = "whatif"` to the enum.
Add to `pattern_scores` and the LLM prompt.

### Step 3 — What-if parameter extractor

Add async method:

async def _extract_whatif_params(self, question: str) -> Optional[dict]:
    """
    Extract: target column, change direction, change amount.
    Returns dict: {"column_hint": str, "direction": "increase"|"decrease",
                   "amount": float, "unit": "percent"|"absolute"}
    """
    prompt = f"""Extract what-if parameters from this question:
"{question}"

Respond in JSON:
{{"column_hint": "the column or metric to change",
  "direction": "increase or decrease",
  "amount": 10.0,
  "unit": "percent or absolute"}}

If you cannot extract clear parameters, respond: {{"error": "unclear"}}"""

    response = await call_haiku(
        messages=[LLMMessage(role="user", content=prompt)],
        system="Extract numerical scenario parameters from user questions. Return JSON only.",
        max_tokens=100,
        temperature=0.1,
    )
    try:
        result = json.loads(response.content.strip())
        return None if "error" in result else result
    except Exception:
        return None

### Step 4 — Scenario applier

def _apply_whatif_scenario(
    self,
    rows: list[dict],
    column: str,
    direction: str,
    amount: float,
    unit: str,
) -> list[dict]:
    """Apply the what-if change to a copy of the rows."""
    import copy
    scenario_rows = copy.deepcopy(rows)
    for row in scenario_rows:
        val = row.get(column)
        if isinstance(val, (int, float)):
            if unit == "percent":
                delta = val * (amount / 100)
            else:
                delta = amount
            row[column] = round(val + delta if direction == "increase" else val - delta, 2)
    return scenario_rows

### Step 5 — Wire into `_handle_query()`

If `intent == DatabaseIntent.WHATIF`:
1. First run the base NL2SQL query to get baseline rows.
2. Call `await _extract_whatif_params(question)`.
3. Find best-matching numeric column using `params["column_hint"]` against column names.
4. Call `_apply_whatif_scenario()` to produce scenario rows.
5. Set `output_type = OutputType.WHATIF`.
6. Set `response.whatif_baseline = rows`.
7. Set `response.whatif_scenario = scenario_rows`.
8. Set `response.whatif_description`:
   f"{params['direction'].title()} {column} by {params['amount']}{'%' if unit=='percent' else ''}"
```

---

# ██████████████████████████████████████████
# LAYER 3 — PRESENTATION
# ██████████████████████████████████████████

---

## Prompt L3.1 — Rich Chart Library (Heatmap, Geo, Funnel, Waterfall, Sankey)

```
Extend `ChartConfig` to support advanced chart types and add a smart chart
type selector that chooses the best visualization for the data shape.

### Step 1 — Extend ChartConfig

Replace the current `ChartConfig` model with:

class ChartConfig(BaseModel):
    type: Literal[
        "bar", "line", "pie", "scatter", "bubble",
        "heatmap", "funnel", "waterfall", "sankey", "choropleth"
    ] = "bar"
    labels: list[str] = []
    datasets: list[dict] = []
    options: dict = {}   # Chart.js/Plotly options passthrough
    geo_data: Optional[dict] = None   # GeoJSON for choropleth
    sankey_nodes: list[dict] = []     # [{id, label}]
    sankey_links: list[dict] = []     # [{source, target, value}]

### Step 2 — Smart chart type selector

Add method to `DatabaseQueryEngine`:

def _select_chart_type(
    self,
    intent: DatabaseIntent,
    rows: list[dict],
    columns: list[str],
    question: str,
) -> str:
    """
    Select the best chart type based on data shape and question keywords.
    """
    q = question.lower()
    col_names = [c.lower() for c in columns]

    # Explicit keyword overrides
    if any(w in q for w in ["heatmap", "heat map", "matrix"]):
        return "heatmap"
    if any(w in q for w in ["funnel", "conversion", "pipeline stage"]):
        return "funnel"
    if any(w in q for w in ["waterfall", "bridge", "cumulative change"]):
        return "waterfall"
    if any(w in q for w in ["flow", "sankey", "from.*to"]):
        return "sankey"
    if any(w in q for w in ["map", "region", "state", "country", "geographic"]):
        return "choropleth"
    if any(w in q for w in ["scatter", "correlation", "distribution"]):
        return "scatter"

    # Data-shape heuristics
    numeric_cols = [c for c in columns if isinstance(rows[0].get(c), (int, float))]
    has_time = any(tk in col for col in col_names
                   for tk in ["date", "month", "year", "week", "day"])

    if has_time and intent in [DatabaseIntent.TREND, DatabaseIntent.FORECAST]:
        return "line"
    if intent == DatabaseIntent.COMPARISON:
        return "bar"
    if len(numeric_cols) == 2 and len(rows) > 20:
        return "scatter"
    return "bar"

### Step 3 — Formatters for new chart types

Add `_format_heatmap()`, `_format_funnel()`, `_format_waterfall()`,
`_format_sankey()` methods to `DatabaseQueryEngine`.

_format_heatmap: Use first column as Y-axis, subsequent columns as X-axis,
cell values as a 2D `datasets` matrix.

_format_funnel: Expect 2 columns [stage, count]. Sort descending. Build labels
and a single dataset of values.

_format_waterfall: Expect columns [category, value]. Compute cumulative running
total; alternating positive/negative bars.

_format_sankey: Expect 3 columns [source, target, value]. Build `sankey_nodes`
(unique values from source+target) and `sankey_links` with numeric indices.

### Step 4 — Wire into `_classify_output()` and `_format_query_response()`

In `_classify_output()`, call `_select_chart_type()` when intent is TREND or
COMPARISON to refine the OutputType (still TREND_CHART or COMPARISON but store
the selected chart type in the response).

Add `chart_type: str = "bar"` to `DatabaseQueryResponsePayload` and set it
from `_select_chart_type()` output.
```

---

## Prompt L3.2 — Smart KPI Cards (Sparklines, Period Delta, RAG Status)

```
Enhance `KPIItem` and `_format_kpi()` to include sparklines, period-over-period
delta, and RAG (Red/Amber/Green) status.

### Step 1 — Extend KPIItem

Replace the existing `KPIItem` model with:

class KPIItem(BaseModel):
    label: str
    value: str
    raw_value: Optional[float] = None
    delta: Optional[str] = None       # e.g., "+5.2%"
    delta_direction: Optional[str] = None  # "up", "down", "stable"
    rag_status: Optional[str] = None  # "red", "amber", "green"
    sparkline: list[float] = []       # last N data points for mini chart
    unit: Optional[str] = None        # "$", "%", "count", etc.
    threshold_min: Optional[float] = None
    threshold_max: Optional[float] = None

### Step 2 — KPI threshold config

Add to `DatabaseQueryEngine`:
    KPI_THRESHOLDS: dict[str, dict] = {}
    # Loaded from config: {"headcount": {"min": 50, "max": 500}, ...}

    @classmethod
    def load_kpi_thresholds(cls, path: str):
        import json
        with open(path) as f:
            cls.KPI_THRESHOLDS = json.load(f)

### Step 3 — Enhanced `_format_kpi()`

Rewrite `_format_kpi()`:

def _format_kpi(self, response, rows) -> DatabaseQueryResponsePayload:
    if not rows:
        return response

    row = rows[0]
    kpis = []

    for col, value in row.items():
        if not isinstance(value, (int, float)):
            continue

        # Format display value
        raw = float(value)
        if raw >= 1_000_000:
            formatted = f"{raw/1_000_000:.1f}M"
        elif raw >= 1_000:
            formatted = f"{raw/1_000:.1f}K"
        elif isinstance(value, float):
            formatted = f"{raw:,.2f}"
        else:
            formatted = f"{int(raw):,}"

        # Period delta: compare with second row if available
        delta = delta_dir = None
        if len(rows) > 1:
            prev = float(rows[1].get(col, 0) or 0)
            if prev != 0:
                pct = (raw - prev) / prev * 100
                delta = f"{'+' if pct >= 0 else ''}{pct:.1f}%"
                delta_dir = "up" if pct > 0 else "down" if pct < 0 else "stable"

        # Sparkline: last N values across all rows for this column
        sparkline = [
            float(r.get(col, 0) or 0)
            for r in rows[-10:]
            if isinstance(r.get(col), (int, float))
        ]

        # RAG status from thresholds config
        rag = None
        thresholds = self.KPI_THRESHOLDS.get(col.lower(), {})
        if thresholds:
            mn = thresholds.get("min")
            mx = thresholds.get("max")
            if mn is not None and raw < mn:
                rag = "red"
            elif mx is not None and raw > mx:
                rag = "red"
            elif mn is not None and raw < mn * 1.1:
                rag = "amber"
            else:
                rag = "green"

        kpis.append(KPIItem(
            label=col.replace("_", " ").title(),
            value=formatted,
            raw_value=raw,
            delta=delta,
            delta_direction=delta_dir,
            rag_status=rag,
            sparkline=sparkline,
        ))

    response.kpis = kpis
    return response
```

---

## Prompt L3.3 — Full-dataset Narrative Summary

```
Replace the 5-row LLM summary in `_generate_query_answer()` with a full-dataset
narrative that includes statistical highlights, trend direction, and key findings.

### Rewrite `_generate_query_answer()`

async def _generate_query_answer(
    self,
    question: str,
    rows: list[dict],
    output_type: OutputType,
    view: DBViewSource,
) -> str:
    try:
        row_count = len(rows)
        columns = list(rows[0].keys()) if rows else []
        numeric_cols = [c for c in columns if isinstance(rows[0].get(c), (int, float))]

        # Build statistical summary for numeric columns
        stats_lines = []
        for col in numeric_cols[:5]:
            values = [float(r.get(col, 0) or 0) for r in rows]
            total = sum(values)
            avg = total / len(values)
            mn, mx = min(values), max(values)
            stats_lines.append(
                f"  - {col}: total={total:,.1f}, avg={avg:,.1f}, min={mn:,.1f}, max={mx:,.1f}"
            )
        stats_text = "\n".join(stats_lines) or "  No numeric columns."

        # For TREND output: include all rows as CSV
        if output_type in [OutputType.TREND_CHART, OutputType.FORECAST]:
            import csv, io
            buf = io.StringIO()
            writer = csv.DictWriter(buf, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows[:50])
            data_repr = f"Full time-series data (CSV):\n{buf.getvalue()}"
            max_tokens = 500
        else:
            # JSON sample for other types — up to 20 rows, all columns
            sample = [{k: str(v)[:80] for k, v in r.items()} for r in rows[:20]]
            data_repr = f"Sample data (up to 20 rows):\n{json.dumps(sample, indent=2, default=str)}"
            max_tokens = 350

        prompt = f"""Generate a concise, insightful narrative for database query results.

User Question: "{question}"
Data Source: {view.display_name}
Total Rows: {row_count:,}
Columns: {', '.join(columns)}

Statistical Summary:
{stats_text}

{data_repr}

Write a 2–5 sentence answer that:
1. Directly and specifically answers the question using exact numbers
2. Highlights the most important finding or pattern
3. Notes any significant outlier, peak, or trend direction
4. Is professional but conversational

Use markdown for numbers and key terms (bold). Do not pad with filler."""

        response = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            system="You are a precise data analyst. Use exact numbers from the data. Be concise.",
            max_tokens=max_tokens,
            temperature=0.2,
        )
        return response.content.strip()

    except Exception as e:
        logger.warning("query_answer_generation_failed", error=str(e))
        return f"Found **{len(rows):,}** records from **{view.display_name}**."
```

---

## Prompt L3.4 — Paginated, Sortable Drill-down Table Metadata

```
Add pagination and sort metadata to the response payload so the frontend can
render a fully interactive table with server-side paging.

### Step 1 — Extend DatabaseQueryResponsePayload

Add:
    total_row_count: int = 0
    current_page: int = 1
    page_size: int = 100
    total_pages: int = 0
    sort_column: Optional[str] = None
    sort_direction: str = "asc"    # "asc" or "desc"
    column_types: dict[str, str] = {}   # {"col_name": "numeric"|"text"|"date"}

### Step 2 — Column type detector

Add to `DatabaseQueryEngine`:

def _detect_column_types(self, rows: list[dict]) -> dict[str, str]:
    if not rows:
        return {}
    types = {}
    for col, val in rows[0].items():
        if isinstance(val, (int, float)):
            types[col] = "numeric"
        elif isinstance(val, str):
            # Try to detect dates
            import re
            if re.match(r'\d{4}-\d{2}-\d{2}', val):
                types[col] = "date"
            else:
                types[col] = "text"
        else:
            types[col] = "text"
    return types

### Step 3 — Update `query()` signature

Add parameters:
    page: int = 1,
    page_size: int = 100,
    sort_column: Optional[str] = None,
    sort_direction: str = "asc",

### Step 4 — Apply pagination and sort in `_handle_query()`

After getting `rows` from `client.execute_query()`:

1. Apply sort (Python-side, since SQL sorting is handled by NL2SQL):
   if sort_column and sort_column in (rows[0] if rows else {}):
       rows.sort(
           key=lambda r: (r.get(sort_column) is None, r.get(sort_column)),
           reverse=(sort_direction == "desc"),
       )

2. Compute pagination:
   total = len(rows)
   start = (page - 1) * page_size
   rows_page = rows[start: start + page_size]
   total_pages = (total + page_size - 1) // page_size

3. Set on response:
   response.total_row_count = total
   response.current_page = page
   response.page_size = page_size
   response.total_pages = total_pages
   response.sort_column = sort_column
   response.sort_direction = sort_direction
   response.table_rows = self._serialize_rows(rows_page)
   response.column_types = self._detect_column_types(rows)
```

---

# ██████████████████████████████████████████
# LAYER 4 — DELIVERY
# ██████████████████████████████████████████

---

## Prompt L4.1 — Export Engine (Excel, PDF, Shareable Link)

```
Add export capabilities so users can download results as Excel or PDF and
generate shareable links.

### Step 1 — New ExportEngine module

Create `export_engine.py` in the same package:

class ExportEngine:
    """Converts DatabaseQueryResponsePayload to downloadable formats."""

    def to_excel(self, payload: "DatabaseQueryResponsePayload", path: str) -> str:
        """Export table data to a formatted Excel file. Returns file path."""
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = payload.source_view[:31] or "Results"

        # Header row
        headers = payload.table_columns
        header_fill = PatternFill("solid", fgColor="1D4ED8")
        for col_idx, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center")

        # Data rows
        for row_idx, row in enumerate(payload.table_rows, 2):
            for col_idx, header in enumerate(headers, 1):
                ws.cell(row=row_idx, column=col_idx, value=row.get(header))

        # Auto-width
        for col in ws.columns:
            max_len = max((len(str(cell.value or "")) for cell in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)

        # Summary sheet
        ws2 = wb.create_sheet("Summary")
        ws2["A1"] = "Query"
        ws2["B1"] = payload.answer
        ws2["A2"] = "Source"
        ws2["B2"] = payload.source_view
        ws2["A3"] = "Row Count"
        ws2["B3"] = payload.total_row_count or payload.row_count
        ws2["A4"] = "SQL Used"
        ws2["B4"] = payload.sql_used

        wb.save(path)
        return path

    def to_pdf_report(
        self,
        payload: "DatabaseQueryResponsePayload",
        path: str,
        title: str = "Data Report",
    ) -> str:
        """Export a branded PDF report with narrative, KPIs, and table."""
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, Spacer
        from reportlab.lib import colors

        doc = SimpleDocTemplate(path, pagesize=A4)
        styles = getSampleStyleSheet()
        elements = []

        # Title
        elements.append(Paragraph(title, styles["Title"]))
        elements.append(Paragraph(f"Source: {payload.source_view}", styles["Normal"]))
        elements.append(Spacer(1, 12))

        # Narrative
        elements.append(Paragraph("Summary", styles["Heading2"]))
        elements.append(Paragraph(payload.answer or payload.summary_text, styles["Normal"]))
        elements.append(Spacer(1, 12))

        # KPIs
        if payload.kpis:
            elements.append(Paragraph("Key Metrics", styles["Heading2"]))
            kpi_data = [["Metric", "Value", "Change"]] + [
                [k.label, k.value, k.delta or "—"] for k in payload.kpis
            ]
            kpi_table = Table(kpi_data, colWidths=[200, 100, 100])
            kpi_table.setStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1D4ED8")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ])
            elements.append(kpi_table)
            elements.append(Spacer(1, 12))

        # Data table (first 50 rows)
        if payload.table_columns and payload.table_rows:
            elements.append(Paragraph("Data", styles["Heading2"]))
            tbl_data = [payload.table_columns] + [
                [str(r.get(c, ""))[:30] for c in payload.table_columns]
                for r in payload.table_rows[:50]
            ]
            tbl = Table(tbl_data)
            tbl.setStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F9FAFB")]),
            ])
            elements.append(tbl)

        doc.build(elements)
        return path

### Step 2 — Add export methods to DatabaseQueryEngine

def export_to_excel(
    self,
    payload: DatabaseQueryResponsePayload,
    output_path: str,
) -> str:
    return ExportEngine().to_excel(payload, output_path)

def export_to_pdf(
    self,
    payload: DatabaseQueryResponsePayload,
    output_path: str,
    title: str = "Data Report",
) -> str:
    return ExportEngine().to_pdf_report(payload, output_path, title)

### Step 3 — Add to payload

Add to `DatabaseQueryResponsePayload`:
    export_excel_url: Optional[str] = None
    export_pdf_url: Optional[str] = None
    share_token: Optional[str] = None

Populate `share_token` using `secrets.token_urlsafe(16)` on every successful
query response, so the frontend can build a shareable URL.
```

---

## Prompt L4.2 — Scheduled Reports and Threshold Alerts

```
Add the ability to save a query and run it on a schedule, or trigger an alert
when a metric crosses a threshold.

### Step 1 — Database models (add to your ORM)

Create a `ScheduledQuery` model:

class ScheduledQuery(Base):
    __tablename__ = "scheduled_queries"

    id: str (UUID primary key)
    user_id: str
    view_id: str
    question: str
    schedule_cron: Optional[str]      # "0 8 * * 1" = Monday 8am
    alert_column: Optional[str]       # column to monitor
    alert_operator: Optional[str]     # "lt", "gt", "eq"
    alert_threshold: Optional[float]
    delivery_email: str
    last_run_at: Optional[datetime]
    next_run_at: Optional[datetime]
    is_active: bool = True
    created_at: datetime

### Step 2 — ScheduledQueryService

Create `scheduled_query_service.py`:

class ScheduledQueryService:
    def __init__(self, db: Session, engine: DatabaseQueryEngine):
        self.db = db
        self.engine = engine

    async def run_due_queries(self):
        """Called by a cron job. Finds and runs all due scheduled queries."""
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        due = self.db.query(ScheduledQuery).filter(
            ScheduledQuery.is_active == True,
            ScheduledQuery.next_run_at <= now,
        ).all()

        for sq in due:
            await self._run_and_deliver(sq)

    async def _run_and_deliver(self, sq: ScheduledQuery):
        """Execute the saved query and send results via email."""
        context = build_database_context(
            db_view_ids=[sq.view_id], db=self.db
        )
        payload = await self.engine.query(
            question=sq.question,
            db_context=context,
            user_id=sq.user_id,
        )

        # Check alert threshold
        if sq.alert_column and payload.kpis:
            for kpi in payload.kpis:
                if kpi.label.lower().replace(" ", "_") == sq.alert_column.lower():
                    val = kpi.raw_value or 0
                    triggered = (
                        (sq.alert_operator == "gt" and val > sq.alert_threshold) or
                        (sq.alert_operator == "lt" and val < sq.alert_threshold) or
                        (sq.alert_operator == "eq" and val == sq.alert_threshold)
                    )
                    if triggered:
                        await self._send_alert_email(sq, kpi, val)
                        return

        # Regular scheduled report — export and email
        await self._send_report_email(sq, payload)
        self._update_next_run(sq)

    def _update_next_run(self, sq: ScheduledQuery):
        """Compute next run time from cron expression."""
        from croniter import croniter
        from datetime import datetime, timezone
        sq.last_run_at = datetime.now(timezone.utc)
        sq.next_run_at = croniter(sq.schedule_cron).get_next(datetime)
        self.db.commit()

    async def _send_report_email(self, sq, payload):
        # Integrate with your email service (SendGrid, SES, etc.)
        # Export to Excel, attach, send to sq.delivery_email
        pass

    async def _send_alert_email(self, sq, kpi, current_val):
        # Send alert: "ALERT: {kpi.label} is {current_val}, threshold {sq.alert_threshold}"
        pass
```

---

## Prompt L4.3 — Pinned Dashboards (Saved Live Tiles)

```
Allow users to save any query result as a dashboard tile that auto-refreshes.

### Step 1 — Database model

class DashboardTile(Base):
    __tablename__ = "dashboard_tiles"

    id: str (UUID)
    user_id: str
    title: str
    view_id: str
    question: str
    output_type: str
    refresh_interval_minutes: int = 60
    position_x: int = 0
    position_y: int = 0
    width: int = 2
    height: int = 2
    last_refreshed_at: Optional[datetime]
    cached_payload: Optional[str]   # JSON of last result
    is_shared: bool = False
    shared_with_department: Optional[str]
    created_at: datetime

### Step 2 — DashboardService

Create `dashboard_service.py`:

class DashboardService:
    def __init__(self, db: Session, engine: DatabaseQueryEngine):
        self.db = db
        self.engine = engine

    async def pin_result(
        self,
        user_id: str,
        title: str,
        question: str,
        view_id: str,
        payload: DatabaseQueryResponsePayload,
        refresh_interval_minutes: int = 60,
    ) -> DashboardTile:
        tile = DashboardTile(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title,
            view_id=view_id,
            question=question,
            output_type=payload.output_type.value,
            refresh_interval_minutes=refresh_interval_minutes,
            cached_payload=payload.model_dump_json(),
            last_refreshed_at=datetime.utcnow(),
        )
        self.db.add(tile)
        self.db.commit()
        return tile

    async def refresh_tile(self, tile_id: str) -> DashboardTile:
        tile = self.db.get(DashboardTile, tile_id)
        context = build_database_context(db_view_ids=[tile.view_id], db=self.db)
        payload = await self.engine.query(question=tile.question, db_context=context)
        tile.cached_payload = payload.model_dump_json()
        tile.last_refreshed_at = datetime.utcnow()
        self.db.commit()
        return tile

    def get_user_dashboard(self, user_id: str) -> list[DashboardTile]:
        return self.db.query(DashboardTile).filter(
            DashboardTile.user_id == user_id
        ).order_by(DashboardTile.position_y, DashboardTile.position_x).all()

    async def refresh_stale_tiles(self):
        """Called by background task. Refreshes tiles past their interval."""
        from datetime import datetime, timedelta
        now = datetime.utcnow()
        tiles = self.db.query(DashboardTile).filter(
            DashboardTile.last_refreshed_at <
            now - timedelta(minutes=DashboardTile.refresh_interval_minutes)
        ).all()
        for tile in tiles:
            await self.refresh_tile(tile.id)

### Step 3 — Add `pin_to_dashboard` to DatabaseQueryResponsePayload

Add:
    can_pin: bool = True   # False for CLARIFICATION and ERROR outputs
```

---

# ██████████████████████████████████████████
# LAYER 5 — TRUST & GOVERNANCE
# ██████████████████████████████████████████

---

## Prompt L5.1 — PII Redaction Layer

```
Add post-query PII redaction so that columns tagged as sensitive are masked or
excluded based on the user's access level — without modifying the SQL.

### Step 1 — PII column tagging

Add `pii_level: Optional[str]` to column metadata dict schema.
Acceptable values: "L3" (visible to L3+), "L4" (visible to L4 only), None (no restriction).

In `build_database_context()`, include `pii_level` in each column's metadata
dict when building `ViewInfo.column_metadata`.

### Step 2 — Redaction engine

Add to `DatabaseQueryEngine`:

def _redact_rows(
    self,
    rows: list[dict],
    columns_metadata: list[dict],
    user_access_level: str,
) -> tuple[list[dict], list[str]]:
    """
    Mask or remove PII columns the user cannot see.
    Returns: (redacted_rows, list_of_redacted_column_names)
    """
    level_order = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}
    user_level = level_order.get(user_access_level, 1)

    # Determine which columns to redact
    redacted_cols = set()
    for col_meta in columns_metadata:
        pii_level = col_meta.get("pii_level")
        if pii_level:
            required_level = level_order.get(pii_level, 4)
            if user_level < required_level:
                redacted_cols.add(col_meta.get("name", ""))

    if not redacted_cols:
        return rows, []

    # Apply masking
    redacted_rows = []
    for row in rows:
        new_row = {}
        for key, val in row.items():
            if key in redacted_cols:
                new_row[key] = "***RESTRICTED***"
            else:
                new_row[key] = val
        redacted_rows.append(new_row)

    return redacted_rows, list(redacted_cols)

### Step 3 — Wire into `_handle_query()` and `_handle_sample()`

After getting `rows` from `client.execute_query()`:
    rows, redacted = self._redact_rows(rows, columns, user_access_level)

Add to `DatabaseQueryResponsePayload`:
    redacted_columns: list[str] = []   # columns that were masked

Set `response.redacted_columns = redacted`.

If `len(redacted) > 0`, prepend to `response.answer`:
    f"ℹ️ {len(redacted)} column(s) are restricted at your access level.\n\n"
```

---

## Prompt L5.2 — Full Audit Trail Dashboard Query Support

```
Extend `SQLAuditLog` and `_log_audit()` to capture richer telemetry, and add
a `get_audit_summary()` method so the audit log itself is queryable.

### Step 1 — Extend SQLAuditLog (add columns to ORM model)

Add to `SQLAuditLog`:
    intent: Optional[str]            # classified intent
    confidence: Optional[float]      # intent classification confidence
    output_type: Optional[str]
    view_id: Optional[str]
    department: Optional[str]
    session_id: Optional[str]
    was_cached: bool = False
    was_rewritten: bool = False      # True if multi-turn rewrite occurred
    pii_columns_redacted: int = 0
    feedback: Optional[str]          # "positive", "negative", None

### Step 2 — Update `_log_audit()` signature

Add parameters:
    intent: Optional[str] = None,
    confidence: Optional[float] = None,
    department: Optional[str] = None,
    session_id: Optional[str] = None,
    was_cached: bool = False,
    was_rewritten: bool = False,
    pii_columns_redacted: int = 0,

Populate them in all `_log_audit()` calls from `_handle_query()` and
`_handle_sample()`.

### Step 3 — Audit summary query method

Add to `DatabaseQueryEngine`:

def get_audit_summary(
    self,
    user_id: Optional[str] = None,
    days: int = 30,
) -> dict:
    """
    Return aggregated audit statistics for the last N days.
    Useful for an admin dashboard.
    """
    from datetime import datetime, timedelta
    from sqlalchemy import func

    cutoff = datetime.utcnow() - timedelta(days=days)
    q = self.db.query(SQLAuditLog).filter(SQLAuditLog.created_at >= cutoff)

    if user_id:
        q = q.filter(SQLAuditLog.user_id == user_id)

    logs = q.all()

    return {
        "total_queries": len(logs),
        "success_rate": round(sum(1 for l in logs if l.success) / len(logs) * 100, 1) if logs else 0,
        "avg_duration_ms": round(sum(l.duration_ms or 0 for l in logs) / len(logs)) if logs else 0,
        "queries_by_intent": {
            intent: sum(1 for l in logs if l.intent == intent)
            for intent in set(l.intent for l in logs if l.intent)
        },
        "top_views": sorted(
            {v: sum(1 for l in logs if l.view_id == v) for v in set(l.view_id for l in logs if l.view_id)}.items(),
            key=lambda x: x[1], reverse=True
        )[:5],
        "cache_hit_rate": round(sum(1 for l in logs if l.was_cached) / len(logs) * 100, 1) if logs else 0,
    }
```

---

## Prompt L5.3 — SQL Explainer (Plain English + Raw SQL Transparency)

```
Add a SQL explanation feature so users can understand what query ran and why,
building trust in AI-generated results.

### Step 1 — Add to DatabaseQueryResponsePayload

Add:
    sql_explanation: Optional[str] = None   # plain English explanation of the SQL
    sql_warning: Optional[str] = None       # e.g. "This query scans all rows — may be slow"

### Step 2 — SQL explainer

Add async method to `DatabaseQueryEngine`:

async def _explain_sql(self, sql: str, question: str) -> tuple[str, Optional[str]]:
    """
    Generate a plain-English explanation of the SQL and any performance warnings.
    Returns: (explanation, warning_or_None)
    """
    try:
        prompt = f"""Explain this SQL query in plain English for a non-technical user.

Original question: "{question}"

SQL:
{sql}

Write:
1. A 1-2 sentence plain English explanation of what the query does
2. A brief note if the query might be slow (e.g., no WHERE clause, SELECT *, large table scan)

Format:
EXPLANATION: <your explanation>
WARNING: <performance note or NONE>"""

        response = await call_haiku(
            messages=[LLMMessage(role="user", content=prompt)],
            system="You explain SQL queries in plain English. Be brief and accurate.",
            max_tokens=150,
            temperature=0.1,
        )
        content = response.content.strip()

        explanation = ""
        warning = None

        for line in content.split("\n"):
            if line.startswith("EXPLANATION:"):
                explanation = line.replace("EXPLANATION:", "").strip()
            elif line.startswith("WARNING:") and "NONE" not in line:
                warning = line.replace("WARNING:", "").strip()

        return explanation or "This query retrieves data from the database.", warning

    except Exception:
        return "This query retrieves data from the database.", None

### Step 3 — Wire into `_handle_query()`

After SQL is generated by NL2SQL:
    explanation, sql_warning = await self._explain_sql(sql, question)
    # Attach to response after it's built:
    response.sql_explanation = explanation
    response.sql_warning = sql_warning

Also add a simple scan detector (no await needed):

def _detect_sql_warnings(self, sql: str) -> Optional[str]:
    sql_upper = sql.upper()
    if "SELECT *" in sql_upper and "WHERE" not in sql_upper:
        return "⚠️ This query returns all columns and rows — may be slow on large views."
    if "SELECT *" in sql_upper:
        return "ℹ️ This query returns all columns."
    return None
```

---

## Prompt L5.4 — Query Feedback Loop (Thumbs + NL2SQL Improvement)

```
Add user feedback collection on query results and a mechanism to surface
low-rated queries for review and NL2SQL fine-tuning.

### Step 1 — Feedback model

Add to `SQLAuditLog` (or create a separate `QueryFeedback` table):

class QueryFeedback(Base):
    __tablename__ = "query_feedback"

    id: str (UUID)
    audit_id: str (FK → SQLAuditLog.id)
    user_id: str
    rating: str     # "positive" or "negative"
    comment: Optional[str]
    corrected_sql: Optional[str]   # admin can provide the correct SQL
    is_reviewed: bool = False
    created_at: datetime

### Step 2 — Feedback API method

Add to `DatabaseQueryEngine`:

def submit_feedback(
    self,
    audit_id: str,
    user_id: str,
    rating: str,        # "positive" or "negative"
    comment: Optional[str] = None,
) -> bool:
    """Record user feedback for a query result."""
    try:
        feedback = QueryFeedback(
            id=str(uuid.uuid4()),
            audit_id=audit_id,
            user_id=user_id,
            rating=rating,
            comment=comment,
            created_at=datetime.utcnow(),
        )
        self.db.add(feedback)

        # Also update the audit log feedback field
        audit = self.db.get(SQLAuditLog, audit_id)
        if audit:
            audit.feedback = rating
        self.db.commit()
        return True
    except Exception as e:
        logger.error("feedback_submission_failed", error=str(e))
        return False

### Step 3 — Negative feedback recovery

When a query gets negative feedback, the next time the same (or similar)
question is asked, bypass the cache and use a refined prompt.

Add to `DatabaseQueryEngine`:

async def _get_negative_feedback_examples(
    self,
    view_id: str,
    question: str,
) -> list[dict]:
    """
    Fetch recent negative-feedback examples for this view to include in the
    NL2SQL prompt as "avoid these patterns."
    """
    from sqlalchemy import func
    recent = (
        self.db.query(SQLAuditLog, QueryFeedback)
        .join(QueryFeedback, SQLAuditLog.id == QueryFeedback.audit_id)
        .filter(
            SQLAuditLog.view_id == view_id,
            QueryFeedback.rating == "negative",
            QueryFeedback.corrected_sql.isnot(None),
        )
        .order_by(SQLAuditLog.created_at.desc())
        .limit(3)
        .all()
    )
    return [
        {
            "bad_question": log.question,
            "bad_sql": log.generated_sql,
            "correct_sql": fb.corrected_sql,
        }
        for log, fb in recent
    ]

Pass these examples to `nl2sql.translate()` as a `negative_examples` parameter
so the NL2SQL prompt can learn what NOT to generate for similar questions.
```

---

# ██████████████████████████████████████████
# CROSS-CUTTING CONCERNS — APPLY TO ALL LAYERS
# ██████████████████████████████████████████

---

## CC.1 — Error Handling Patterns

All prompts should include robust error handling. Add these patterns to every module:

### Standard Error Response Factory

```python
# Add to each engine module

from typing import Optional
from enum import Enum
import traceback
import structlog

logger = structlog.get_logger(__name__)

class ErrorCode(Enum):
    """Standardized error codes for database engine operations."""
    DB_CONNECTION_FAILED = "DB_CONNECTION_FAILED"
    SQL_EXECUTION_FAILED = "SQL_EXECUTION_FAILED"
    LLM_CALL_FAILED = "LLM_CALL_FAILED"
    EMBEDDING_FAILED = "EMBEDDING_FAILED"
    TIMEOUT_EXCEEDED = "TIMEOUT_EXCEEDED"
    INVALID_INPUT = "INVALID_INPUT"
    ACCESS_DENIED = "ACCESS_DENIED"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    RATE_LIMITED = "RATE_LIMITED"
    FORECAST_FAILED = "FORECAST_FAILED"
    EXPORT_FAILED = "EXPORT_FAILED"
    CONFIG_MISSING = "CONFIG_MISSING"

def build_error_response(
    error_code: ErrorCode,
    user_message: str,
    technical_detail: Optional[str] = None,
    recoverable: bool = True,
    suggested_action: Optional[str] = None,
) -> dict:
    """Build a standardized error response dict."""
    return {
        "error_code": error_code.value,
        "message": user_message,
        "technical_detail": technical_detail,
        "recoverable": recoverable,
        "suggested_action": suggested_action,
    }
```

### Layer-Specific Error Handling

#### L1 (Understanding) — Graceful Degradation

```python
# For SemanticColumnMapper and BusinessGlossary

async def rank_columns_safe(
    self,
    question: str,
    columns: list[dict],
    top_k: int = 10,
) -> list[dict]:
    """Rank columns with fallback to string matching on failure."""
    try:
        return await self.rank_columns(question, columns, top_k)
    except Exception as e:
        logger.warning("embedding_fallback", error=str(e))
        # Fallback: simple keyword matching
        q_lower = question.lower()
        scored = []
        for col in columns:
            col_text = f"{col.get('name', '')} {col.get('description', '')}".lower()
            score = sum(1 for word in q_lower.split() if word in col_text)
            scored.append((score, col))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [col for _, col in scored[:top_k]]
```

#### L2 (Analysis) — Safe Analytics with Limits

```python
# For ForecastEngine, CorrelationEngine, WhatIfEngine

MAX_ROWS_FOR_ANALYSIS = 100_000
ANALYSIS_TIMEOUT_SECONDS = 30

async def forecast_safe(
    self,
    data: list[dict],
    date_column: str,
    value_column: str,
    periods: int = 30,
) -> dict:
    """Run forecast with row limits and timeout."""
    import asyncio

    if len(data) > MAX_ROWS_FOR_ANALYSIS:
        logger.warning("forecast_data_sampled", 
                       original=len(data), 
                       sampled=MAX_ROWS_FOR_ANALYSIS)
        # Sample evenly across the dataset
        step = len(data) // MAX_ROWS_FOR_ANALYSIS
        data = data[::step][:MAX_ROWS_FOR_ANALYSIS]

    try:
        result = await asyncio.wait_for(
            self._run_forecast(data, date_column, value_column, periods),
            timeout=ANALYSIS_TIMEOUT_SECONDS,
        )
        return result
    except asyncio.TimeoutError:
        return build_error_response(
            ErrorCode.TIMEOUT_EXCEEDED,
            "The forecast calculation took too long. Try with a smaller date range.",
            recoverable=True,
            suggested_action="Filter your data to the last 12 months",
        )
    except ImportError as e:
        return build_error_response(
            ErrorCode.CONFIG_MISSING,
            "Forecasting feature requires additional packages.",
            technical_detail=str(e),
            suggested_action="Install prophet or statsforecast package",
        )
    except Exception as e:
        logger.error("forecast_failed", error=str(e), traceback=traceback.format_exc())
        return build_error_response(
            ErrorCode.FORECAST_FAILED,
            "Unable to generate forecast. The data may not be suitable for time-series analysis.",
            technical_detail=str(e),
        )
```

#### L3 (Presentation) — Chart Generation Safety

```python
# For chart and KPI generators

def generate_chart_config_safe(
    self,
    data: list[dict],
    chart_type: str,
    x_col: str,
    y_col: str,
) -> dict:
    """Generate chart config with validation and fallbacks."""
    try:
        # Validate data is plottable
        if not data:
            return {"error": "No data to display", "fallback": "table"}
        
        # Check column existence
        if x_col not in data[0]:
            return {"error": f"Column '{x_col}' not found", "fallback": "table"}
        if y_col not in data[0]:
            return {"error": f"Column '{y_col}' not found", "fallback": "table"}

        return self._generate_chart_config(data, chart_type, x_col, y_col)
    except Exception as e:
        logger.warning("chart_fallback_to_table", error=str(e), chart_type=chart_type)
        return {
            "error": str(e),
            "fallback": "table",
            "message": f"Could not render {chart_type} chart. Showing data as table.",
        }
```

#### L4 (Delivery) — Export Error Handling

```python
# For ExportEngine

def to_excel_safe(
    self,
    payload: "DatabaseQueryResponsePayload",
    path: str,
) -> dict:
    """Export to Excel with comprehensive error handling."""
    try:
        import openpyxl
    except ImportError:
        return build_error_response(
            ErrorCode.CONFIG_MISSING,
            "Excel export requires the openpyxl package.",
            suggested_action="pip install openpyxl",
        )

    try:
        result_path = self.to_excel(payload, path)
        return {"success": True, "path": result_path}
    except PermissionError:
        return build_error_response(
            ErrorCode.EXPORT_FAILED,
            "Could not write to the export location. Check file permissions.",
            technical_detail=f"Permission denied: {path}",
        )
    except Exception as e:
        logger.error("excel_export_failed", error=str(e))
        return build_error_response(
            ErrorCode.EXPORT_FAILED,
            "Failed to generate Excel file.",
            technical_detail=str(e),
        )


def to_pdf_safe(
    self,
    payload: "DatabaseQueryResponsePayload",
    path: str,
    title: str = "Data Report",
) -> dict:
    """Export to PDF with comprehensive error handling."""
    try:
        from reportlab.lib.pagesizes import A4
    except ImportError:
        return build_error_response(
            ErrorCode.CONFIG_MISSING,
            "PDF export requires the reportlab package.",
            suggested_action="pip install reportlab",
        )

    try:
        result_path = self.to_pdf_report(payload, path, title)
        return {"success": True, "path": result_path}
    except Exception as e:
        logger.error("pdf_export_failed", error=str(e))
        return build_error_response(
            ErrorCode.EXPORT_FAILED,
            "Failed to generate PDF report.",
            technical_detail=str(e),
        )
```

#### L5 (Trust) — Audit and PII Safety

```python
# For PII redaction and audit logging

def _redact_rows_safe(
    self,
    rows: list[dict],
    columns_metadata: list[dict],
    user_access_level: str,
) -> tuple[list[dict], list[str], Optional[str]]:
    """
    Redact PII with error handling.
    Returns: (rows, redacted_columns, error_message_if_any)
    """
    try:
        redacted, cols = self._redact_rows(rows, columns_metadata, user_access_level)
        return redacted, cols, None
    except Exception as e:
        logger.error("pii_redaction_failed", error=str(e))
        # SECURITY: If redaction fails, return empty data rather than unredacted
        return [], [], "Data access error. Please contact your administrator."


def _log_audit_safe(self, **kwargs):
    """Log audit entry, never fail the main operation."""
    try:
        self._log_audit(**kwargs)
    except Exception as e:
        # Audit logging should never block the user's query
        logger.error("audit_log_failed", error=str(e), **kwargs)
```

---

## CC.2 — Rate Limiting Strategy

```python
# Add to database_query_engine.py or a shared utils module

import time
from collections import defaultdict
from typing import Optional
import asyncio

class RateLimiter:
    """
    Token bucket rate limiter for expensive operations.
    Use separate limiters for different operation types.
    """
    def __init__(
        self,
        max_tokens: int = 10,
        refill_rate: float = 1.0,  # tokens per second
        name: str = "default",
    ):
        self.max_tokens = max_tokens
        self.refill_rate = refill_rate
        self.name = name
        self._buckets: dict[str, float] = defaultdict(lambda: max_tokens)
        self._last_refill: dict[str, float] = defaultdict(time.time)

    def _refill(self, key: str):
        now = time.time()
        elapsed = now - self._last_refill[key]
        self._buckets[key] = min(
            self.max_tokens,
            self._buckets[key] + elapsed * self.refill_rate
        )
        self._last_refill[key] = now

    def try_acquire(self, key: str, tokens: int = 1) -> bool:
        """Try to acquire tokens. Returns False if rate limited."""
        self._refill(key)
        if self._buckets[key] >= tokens:
            self._buckets[key] -= tokens
            return True
        return False

    async def acquire(self, key: str, tokens: int = 1, timeout: float = 10.0):
        """Acquire tokens, waiting if necessary. Raises if timeout."""
        start = time.time()
        while not self.try_acquire(key, tokens):
            if time.time() - start > timeout:
                raise RateLimitExceeded(f"Rate limit exceeded for {self.name}")
            await asyncio.sleep(0.1)


class RateLimitExceeded(Exception):
    pass


# Recommended rate limiters for each layer
RATE_LIMITERS = {
    # L1: Understanding - moderate limits
    "embedding": RateLimiter(max_tokens=50, refill_rate=10, name="embedding"),
    "glossary": RateLimiter(max_tokens=100, refill_rate=20, name="glossary"),
    
    # L2: Analysis - strict limits (expensive operations)
    "forecast": RateLimiter(max_tokens=5, refill_rate=0.1, name="forecast"),  # 6/min
    "correlation": RateLimiter(max_tokens=5, refill_rate=0.1, name="correlation"),
    "whatif": RateLimiter(max_tokens=10, refill_rate=0.2, name="whatif"),
    
    # L3: Presentation - moderate limits
    "chart": RateLimiter(max_tokens=30, refill_rate=5, name="chart"),
    "narrative": RateLimiter(max_tokens=20, refill_rate=2, name="narrative"),
    
    # L4: Delivery - strict limits (I/O heavy)
    "export_excel": RateLimiter(max_tokens=10, refill_rate=0.5, name="export_excel"),
    "export_pdf": RateLimiter(max_tokens=5, refill_rate=0.2, name="export_pdf"),
    "schedule": RateLimiter(max_tokens=20, refill_rate=1, name="schedule"),
    
    # L5: Trust - moderate limits
    "audit_query": RateLimiter(max_tokens=20, refill_rate=2, name="audit_query"),
}


# Usage in DatabaseQueryEngine methods:

async def query(self, question: str, ...):
    user_key = f"user:{user_id}"
    
    # Check rate limit
    if not RATE_LIMITERS["embedding"].try_acquire(user_key):
        return build_error_response(
            ErrorCode.RATE_LIMITED,
            "You've made too many requests. Please wait a moment.",
            suggested_action="Wait 10 seconds and try again",
        )
    
    # Proceed with query...
```

---

## CC.3 — Caching Strategy

```python
# Add to database_query_engine.py or create cache_utils.py

from functools import lru_cache
import hashlib
import json
from typing import Any, Optional
from datetime import datetime, timedelta

class QueryCache:
    """
    In-memory cache with TTL for query results.
    For production, replace with Redis.
    """
    def __init__(self, max_size: int = 1000, default_ttl: int = 300):
        self.max_size = max_size
        self.default_ttl = default_ttl
        self._cache: dict[str, tuple[Any, datetime]] = {}

    def _make_key(self, **kwargs) -> str:
        """Create a cache key from kwargs."""
        sorted_items = sorted(kwargs.items())
        key_str = json.dumps(sorted_items, default=str)
        return hashlib.sha256(key_str.encode()).hexdigest()[:16]

    def get(self, **kwargs) -> Optional[Any]:
        """Get cached value if exists and not expired."""
        key = self._make_key(**kwargs)
        if key in self._cache:
            value, expiry = self._cache[key]
            if datetime.utcnow() < expiry:
                return value
            else:
                del self._cache[key]
        return None

    def set(self, value: Any, ttl: Optional[int] = None, **kwargs):
        """Set cache value with TTL."""
        if len(self._cache) >= self.max_size:
            self._evict_oldest()
        key = self._make_key(**kwargs)
        expiry = datetime.utcnow() + timedelta(seconds=ttl or self.default_ttl)
        self._cache[key] = (value, expiry)

    def _evict_oldest(self):
        """Remove oldest 10% of entries."""
        if not self._cache:
            return
        sorted_keys = sorted(
            self._cache.keys(),
            key=lambda k: self._cache[k][1]
        )
        for key in sorted_keys[:len(sorted_keys) // 10 + 1]:
            del self._cache[key]

    def invalidate(self, **kwargs):
        """Invalidate a specific cache entry."""
        key = self._make_key(**kwargs)
        self._cache.pop(key, None)


# Cache instances per layer
CACHES = {
    # L1: Understanding - long TTL (glossary/embeddings rarely change)
    "glossary": QueryCache(max_size=500, default_ttl=3600),      # 1 hour
    "embeddings": QueryCache(max_size=5000, default_ttl=3600),   # 1 hour
    "column_ranks": QueryCache(max_size=1000, default_ttl=600),  # 10 min
    
    # L2: Analysis - short TTL (data changes)
    "forecast": QueryCache(max_size=100, default_ttl=300),       # 5 min
    "correlation": QueryCache(max_size=100, default_ttl=300),    # 5 min
    
    # L3: Presentation - medium TTL
    "chart_config": QueryCache(max_size=500, default_ttl=600),   # 10 min
    "narrative": QueryCache(max_size=200, default_ttl=300),      # 5 min
    
    # L4: Delivery - no caching (file generation)
    # L5: Trust - no caching (real-time audit data needed)
}


# Usage in SemanticColumnMapper:

async def rank_columns(self, question: str, columns: list[dict], top_k: int = 10):
    # Check cache first
    cache_key = {
        "question": question,
        "columns": tuple(c.get("name") for c in columns),
        "top_k": top_k,
    }
    cached = CACHES["column_ranks"].get(**cache_key)
    if cached:
        return cached
    
    # Compute and cache
    result = await self._compute_ranks(question, columns, top_k)
    CACHES["column_ranks"].set(result, **cache_key)
    return result
```

---

## CC.4 — Alternative Dependencies

Some prompts use packages that may have licensing or installation issues:

| Original Package | Issue | Alternative | Notes |
|-----------------|-------|-------------|-------|
| `prophet` | Requires pystan, heavy | `statsforecast` | Lighter, pip-installable |
| `reportlab` | AGPL license | `weasyprint` or `fpdf2` | Check your licensing needs |
| `openpyxl` | None | `xlsxwriter` | Faster for write-only |
| `croniter` | None | `apscheduler` | More features, heavier |

### Alternative Forecast Implementation (statsforecast)

```python
# Alternative to Prophet for L2.1

def forecast_with_statsforecast(
    data: list[dict],
    date_column: str,
    value_column: str,
    periods: int = 30,
) -> dict:
    """Lightweight forecast using statsforecast."""
    try:
        import pandas as pd
        from statsforecast import StatsForecast
        from statsforecast.models import AutoARIMA, SeasonalNaive
    except ImportError:
        raise ImportError("pip install statsforecast pandas")

    df = pd.DataFrame(data)
    df["ds"] = pd.to_datetime(df[date_column])
    df["y"] = df[value_column].astype(float)
    df["unique_id"] = "series"
    df = df[["unique_id", "ds", "y"]].sort_values("ds")

    sf = StatsForecast(
        models=[AutoARIMA(season_length=7), SeasonalNaive(season_length=7)],
        freq="D",
    )
    sf.fit(df)
    forecast = sf.predict(h=periods)

    return {
        "forecast_dates": forecast["ds"].dt.strftime("%Y-%m-%d").tolist(),
        "forecast_values": forecast["AutoARIMA"].round(2).tolist(),
        "model_used": "AutoARIMA",
    }
```

---

## CC.5 — Computational Cost Guidelines

| Operation | Max Rows | Timeout | Sampling Strategy |
|-----------|----------|---------|-------------------|
| Forecast (L2.1) | 100,000 | 30s | Every Nth row |
| Correlation (L2.3) | 50,000 | 20s | Random sample |
| What-if (L2.4) | 100,000 | 15s | Every Nth row |
| Chart gen (L3.1) | 10,000 | 5s | Aggregate/bucket |
| Narrative (L3.3) | 1,000 rows for summary | 10s | Top/bottom N |
| Excel export (L4.1) | 1,000,000 | 60s | None (paginate) |
| PDF export (L4.1) | 50 rows shown | 30s | Show sample |

### Chunking for Large Datasets

```python
async def process_in_chunks(
    data: list[dict],
    processor: callable,
    chunk_size: int = 10000,
) -> list:
    """Process large datasets in chunks to avoid memory issues."""
    results = []
    for i in range(0, len(data), chunk_size):
        chunk = data[i:i + chunk_size]
        result = await processor(chunk)
        results.append(result)
    return results
```

---

## CC.6 — Test Case Templates

Each prompt should include test cases. Here are templates:

### L1 Test Template (Understanding)

```python
# tests/test_semantic_mapper.py

import pytest
from agent.src.eaip.engines.semantic_mapper import BusinessGlossary, SemanticColumnMapper


class TestBusinessGlossary:
    def test_resolve_exact_match(self):
        glossary = BusinessGlossary({"revenue": ["total_amount", "sale_value"]})
        assert glossary.resolve("revenue") == ["total_amount", "sale_value"]

    def test_resolve_partial_match(self):
        glossary = BusinessGlossary({"revenue": ["total_amount"]})
        assert glossary.resolve("total revenue") == ["total_amount"]

    def test_resolve_no_match(self):
        glossary = BusinessGlossary({"revenue": ["total_amount"]})
        assert glossary.resolve("unknown_term") == []

    def test_from_json(self, tmp_path):
        import json
        config = {"cost": ["expense_amount", "cost_value"]}
        path = tmp_path / "glossary.json"
        path.write_text(json.dumps(config))
        glossary = BusinessGlossary.from_json(str(path))
        assert glossary.resolve("cost") == ["expense_amount", "cost_value"]


class TestSemanticColumnMapper:
    @pytest.fixture
    def mock_embed_fn(self):
        async def embed(text: str) -> list[float]:
            # Simple mock: hash-based vector
            import hashlib
            h = hashlib.md5(text.encode()).hexdigest()
            return [int(h[i:i+2], 16) / 255.0 for i in range(0, 16, 2)]
        return embed

    @pytest.mark.asyncio
    async def test_rank_columns(self, mock_embed_fn):
        mapper = SemanticColumnMapper(mock_embed_fn)
        columns = [
            {"name": "customer_name", "description": "Name of customer"},
            {"name": "order_total", "description": "Total order amount"},
            {"name": "order_date", "description": "Date of order"},
        ]
        ranked = await mapper.rank_columns("total sales amount", columns, top_k=2)
        assert len(ranked) == 2
        # order_total should rank higher for "total sales amount"
        assert ranked[0]["name"] == "order_total"
```

### L2 Test Template (Analysis)

```python
# tests/test_forecast_engine.py

import pytest
from datetime import datetime, timedelta
from agent.src.eaip.engines.forecast_engine import ForecastEngine


class TestForecastEngine:
    @pytest.fixture
    def sample_data(self):
        """Generate sample time series data."""
        base_date = datetime(2024, 1, 1)
        return [
            {"date": (base_date + timedelta(days=i)).strftime("%Y-%m-%d"), "value": 100 + i * 2}
            for i in range(365)
        ]

    def test_forecast_basic(self, sample_data):
        engine = ForecastEngine()
        result = engine.forecast(sample_data, "date", "value", periods=30)
        assert "forecast_dates" in result
        assert "forecast_values" in result
        assert len(result["forecast_dates"]) == 30

    def test_forecast_insufficient_data(self):
        engine = ForecastEngine()
        short_data = [{"date": "2024-01-01", "value": 100}]
        result = engine.forecast(short_data, "date", "value", periods=30)
        assert "error" in result or result.get("success") is False

    def test_forecast_missing_column(self, sample_data):
        engine = ForecastEngine()
        with pytest.raises(KeyError):
            engine.forecast(sample_data, "nonexistent", "value", periods=30)

    @pytest.mark.timeout(35)
    def test_forecast_large_dataset(self):
        """Ensure large datasets don't hang."""
        large_data = [
            {"date": f"2020-01-{(i % 28) + 1:02d}", "value": i}
            for i in range(200_000)
        ]
        engine = ForecastEngine()
        result = engine.forecast(large_data, "date", "value", periods=30)
        # Should either succeed with sampling or return gracefully
        assert result is not None
```

### L4 Test Template (Delivery)

```python
# tests/test_export_engine.py

import pytest
from pathlib import Path
from agent.src.eaip.engines.export_engine import ExportEngine
from agent.src.eaip.models import DatabaseQueryResponsePayload


class TestExportEngine:
    @pytest.fixture
    def sample_payload(self):
        return DatabaseQueryResponsePayload(
            source_view="test_view",
            answer="Test summary",
            table_columns=["id", "name", "value"],
            table_rows=[
                {"id": 1, "name": "A", "value": 100},
                {"id": 2, "name": "B", "value": 200},
            ],
            row_count=2,
        )

    def test_to_excel(self, sample_payload, tmp_path):
        engine = ExportEngine()
        output_path = tmp_path / "test.xlsx"
        result = engine.to_excel(sample_payload, str(output_path))
        assert Path(result).exists()
        assert Path(result).suffix == ".xlsx"

    def test_to_pdf(self, sample_payload, tmp_path):
        engine = ExportEngine()
        output_path = tmp_path / "test.pdf"
        result = engine.to_pdf_report(sample_payload, str(output_path))
        assert Path(result).exists()
        assert Path(result).suffix == ".pdf"

    def test_excel_with_empty_data(self, tmp_path):
        engine = ExportEngine()
        payload = DatabaseQueryResponsePayload(
            source_view="empty",
            table_columns=[],
            table_rows=[],
            row_count=0,
        )
        output_path = tmp_path / "empty.xlsx"
        result = engine.to_excel_safe(payload, str(output_path))
        assert result.get("success") or "error" in result
```

### L5 Test Template (Trust)

```python
# tests/test_pii_redaction.py

import pytest
from agent.src.eaip.engines.database_query_engine import DatabaseQueryEngine


class TestPIIRedaction:
    @pytest.fixture
    def sample_rows(self):
        return [
            {"id": 1, "name": "John Doe", "ssn": "123-45-6789", "salary": 50000},
            {"id": 2, "name": "Jane Doe", "ssn": "987-65-4321", "salary": 60000},
        ]

    @pytest.fixture
    def column_metadata(self):
        return [
            {"name": "id", "pii_level": None},
            {"name": "name", "pii_level": "L2"},
            {"name": "ssn", "pii_level": "L4"},
            {"name": "salary", "pii_level": "L3"},
        ]

    def test_redact_l1_user(self, sample_rows, column_metadata):
        engine = DatabaseQueryEngine(db=None)
        redacted, cols = engine._redact_rows(sample_rows, column_metadata, "L1")
        # L1 user should see only 'id'
        assert "***RESTRICTED***" in redacted[0]["name"]
        assert "***RESTRICTED***" in redacted[0]["ssn"]
        assert "***RESTRICTED***" in str(redacted[0]["salary"])

    def test_redact_l3_user(self, sample_rows, column_metadata):
        engine = DatabaseQueryEngine(db=None)
        redacted, cols = engine._redact_rows(sample_rows, column_metadata, "L3")
        # L3 user can see name and salary, but not SSN
        assert redacted[0]["name"] == "John Doe"
        assert redacted[0]["salary"] == 50000
        assert "***RESTRICTED***" in redacted[0]["ssn"]

    def test_redact_l4_user(self, sample_rows, column_metadata):
        engine = DatabaseQueryEngine(db=None)
        redacted, cols = engine._redact_rows(sample_rows, column_metadata, "L4")
        # L4 user can see everything
        assert redacted[0]["ssn"] == "123-45-6789"
```

---

## CC.7 — Implementation Priority Matrix

| ID | Prompt | Effort | Impact | Dependencies | Priority |
|----|--------|--------|--------|--------------|----------|
| L1.1 | Semantic Glossary | Low | High | Config file | **P0** |
| L3.4 | Pagination | Low | High | None | **P0** |
| L5.3 | SQL Explainer | Low | Medium | None | **P0** |
| L1.2 | Multi-turn Memory | Medium | High | Session store | **P1** |
| L3.2 | KPI Cards | Medium | High | Thresholds config | **P1** |
| L4.1 | Export Engine | Medium | High | openpyxl, reportlab | **P1** |
| L1.3 | Clarification | Medium | Medium | None | **P2** |
| L1.4 | Auto-JOIN | Medium | Medium | Relationship config | **P2** |
| L5.1 | PII Redaction | Medium | High | Access policy | **P2** |
| L5.4 | Feedback Loop | Medium | Medium | Feedback table | **P2** |
| L3.1 | Rich Charts | High | Medium | Frontend work | **P3** |
| L3.3 | Narrative | Medium | Medium | None | **P3** |
| L2.1 | Forecasting | High | Medium | prophet/statsforecast | **P3** |
| L2.2 | Root Cause | High | Medium | None | **P3** |
| L2.3 | Correlation | High | Medium | None | **P4** |
| L2.4 | What-if | High | Low | None | **P4** |
| L4.2 | Scheduled Reports | High | Medium | Cron worker, email | **P4** |
| L4.3 | Dashboards | High | Medium | Frontend work | **P4** |
| L5.2 | Audit Dashboard | Medium | Low | None | **P4** |

**Priority Key:**
- **P0**: Implement immediately (quick wins, high ROI)
- **P1**: Implement in Sprint 1
- **P2**: Implement in Sprint 2
- **P3**: Implement in Sprint 3
- **P4**: Backlog / Future consideration

---

*Generated from vision analysis of `database_query_engine.py`*
*Apply Layers in order: L1 → L2 → L3 → L4 → L5*
*Each prompt within a layer is independent unless noted*
*Cross-cutting concerns (CC.1-CC.7) should be applied alongside all layers*
