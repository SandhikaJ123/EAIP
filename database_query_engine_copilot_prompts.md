# Copilot Prompts — `database_query_engine.py` Enhancements

> Use these prompts sequentially with GitHub Copilot Chat, Cursor, or any AI coding assistant.
> Each prompt is self-contained. Apply Phase 1 before Phase 2, and Phase 2 before Phase 3.

---

## PHASE 1 — Bug Fixes

---

### Prompt 1.1 — Fix unreachable branch in `_classify_intent()`

```
In `database_query_engine.py`, the method `_classify_intent()` has a logic bug.

Current flow:
  if best_score >= 2:  → fast pattern match return
  if best_score <= 1:  → call LLM, return if result
  if best_score == 1:  → THIS IS UNREACHABLE (already handled above)
  return GENERAL fallback

The `if best_score == 1` block at the end is dead code. When best_score is 1,
the LLM is called; if LLM fails and returns None, control falls straight to the
GENERAL fallback, silently discarding the weak pattern match.

Fix the control flow so that:
- best_score >= 2 → return pattern match with high confidence
- best_score == 1 → call LLM; if LLM fails, fall back to the weak pattern match
  (confidence 0.6), NOT to GENERAL
- best_score == 0 → call LLM; if LLM fails, fall back to GENERAL (confidence 0.5)

Use if/elif/else. Do not change any other logic.
```

---

### Prompt 1.2 — Remove dead code (`_format_response` and related methods)

```
In `database_query_engine.py`, the following methods are dead code — they are
never called anywhere in the class. The active formatting path goes through
`_format_query_response()` (async).

Dead methods to remove:
- `_format_response()` (line ~1096) — also references `OutputType.RECOMMENDATION`
  which does not exist in the OutputType enum, making it a latent crash.
- `_format_tabular()` — only called from `_format_response()`
- `_format_recommendation()` — only called from `_format_response()`

Action:
1. Delete all three methods entirely.
2. Verify that `_format_kpi()`, `_format_trend_chart()`, `_format_comparison()`,
   and `_format_insight()` are still present (they are used by `_format_query_response()`).
3. Do not modify any other code.
```

---

### Prompt 1.3 — Fix `locals()` anti-pattern in `_handle_query()`

```
In `database_query_engine.py`, inside `_handle_query()`, the `MSSQLQueryError`
exception handler references `sql_result` using `locals()`:

    sql=sql_result.sql if 'sql_result' in locals() else ""

This is fragile and non-idiomatic. Fix it by:
1. Initializing `sql_result = None` immediately before the `try:` block.
2. Replacing the `locals()` check with:
    sql=sql_result.sql if sql_result is not None else ""

Do not change any other logic in the method.
```

---

### Prompt 1.4 — Add `LOOKUP` intent support

```
In `database_query_engine.py`, `DatabaseIntent.LOOKUP` is defined in the enum
but is never classified — there are no patterns for it, it is missing from the
`pattern_scores` dict in `_classify_intent()`, and the LLM prompt in
`_llm_classify_intent()` does not mention it.

Make the following changes:

1. Add a `LOOKUP_PATTERNS` class variable alongside the other pattern lists:
   LOOKUP_PATTERNS = [
       r"\bfind\b", r"\bget\b", r"\bfetch\b", r"\blook up\b",
       r"\brecord for\b", r"\bdetails (for|of|about)\b",
       r"\bwhere id\b", r"\bby id\b", r"\bspecific\b",
   ]

2. In `_classify_intent()`, add `DatabaseIntent.LOOKUP` to the `pattern_scores`
   dict with `count_matches(self.LOOKUP_PATTERNS)`.

3. In the LLM prompt inside `_llm_classify_intent()`, add LOOKUP to the intent
   list:
   - LOOKUP: User wants a specific record by identifier (e.g., "find record for",
     "get details of", "look up by ID")

No other changes needed.
```

---

## PHASE 2 — Architecture Cleanup

---

### Prompt 2.1 — Refactor `DatabaseContext` parallel arrays into `ViewInfo` dataclass

```
In `database_query_engine.py`, `DatabaseContext` stores view data as ten
parallel lists (view_ids, view_names, view_schemas, etc.) indexed together.
This is fragile — if any list is shorter, you get silent bugs.

Refactor as follows:

1. Add a new `ViewInfo` dataclass above `DatabaseContext`:

   @dataclass
   class ViewInfo:
       view_id: str
       view_name: str
       schema_name: str
       description: str
       display_name: str
       column_metadata: list[dict] = field(default_factory=list)
       example_queries: list[dict] = field(default_factory=list)
       keywords: list[str] = field(default_factory=list)
       row_limit: int = 1000
       row_count: int = 0

2. Replace `DatabaseContext` with:

   @dataclass
   class DatabaseContext:
       connection_id: str
       views: list[ViewInfo] = field(default_factory=list)

3. Update `build_database_context()` to construct `ViewInfo` objects and
   append them to `context.views`.

4. Update `_select_best_view()` to iterate over `context.views` using
   `view.view_name`, `view.description`, `view.keywords`.

5. Update all index-based access in `query()` (view_idx lookups) to use
   `context.views[view_idx]` attributes directly.

6. Do not change any external interfaces — `DatabaseContext` is still
   constructed via `build_database_context()`.
```

---

### Prompt 2.2 — Fix multi-connection support in `build_database_context()`

```
In `database_query_engine.py`, `build_database_context()` only stores the
connection ID of the first valid view:

    if not context.connection_id:
        context.connection_id = view.connection_id

After the Phase 2.1 refactor (ViewInfo dataclass), each `ViewInfo` already has
access to its view object. The fix is:

1. Add `connection_id: str = ""` to the `ViewInfo` dataclass.

2. In `build_database_context()`, set `view_info.connection_id = view.connection_id`
   for each view when constructing `ViewInfo`.

3. In `_handle_query()` and `_handle_sample()`, pass the selected view's
   `connection_id` to `get_mssql_client()` instead of `db_context.connection_id`.
   Use the `ViewInfo` object resolved from `context.views[view_idx]`.

4. Keep `DatabaseContext.connection_id` for backward compatibility — set it to
   the first view's connection_id as before.
```

---

### Prompt 2.3 — Make `_log_audit()` non-blocking

```
In `database_query_engine.py`, `_log_audit()` is a synchronous method that
does `self.db.add()` and `self.db.commit()` — blocking SQLAlchemy calls made
from within async callers (`_handle_query()`, `_handle_sample()`). This blocks
the event loop.

Fix:
1. Convert `_log_audit()` to an async method:
   `async def _log_audit(...)`

2. Wrap the synchronous DB operations using `asyncio.get_event_loop().run_in_executor`:

   import asyncio

   async def _log_audit(self, ...) -> Optional[str]:
       if not user_id:
           return None
       loop = asyncio.get_event_loop()
       return await loop.run_in_executor(None, self._log_audit_sync, 
           user_id, view, question, sql, row_count, output_type,
           duration_ms, success, error_message)

3. Add a private synchronous helper `_log_audit_sync()` that contains the
   existing DB logic (SQLAuditLog creation, db.add, db.commit).

4. Update all callers (`_handle_query()`, `_handle_sample()`) to `await`
   the new async `_log_audit()`.
```

---

### Prompt 2.4 — Fix `_classify_output()` to respect intent for single-row results

```
In `database_query_engine.py`, `_classify_output()` always returns `OutputType.KPI`
when `row_count == 1 and col_count <= 3`, regardless of intent. This incorrectly
formats FILTER and LOOKUP results (a single matching record) as KPI cards.

Fix the single-row check to also consider the intent:

Current:
    if row_count == 1 and col_count <= 3:
        return OutputType.KPI

Replace with:
    kpi_intents = {DatabaseIntent.AGGREGATE, DatabaseIntent.GENERAL}
    if row_count == 1 and col_count <= 3 and intent in kpi_intents:
        return OutputType.KPI

This ensures FILTER and LOOKUP results with one row are returned as TABULAR.
No other changes needed.
```

---

## PHASE 3 — Feature Quality

---

### Prompt 3.1 — Improve `_select_best_view()` with embedding-based similarity

```
In `database_query_engine.py`, `_select_best_view()` uses simple keyword
bag-of-words overlap, acknowledged in a comment as a weak approach.

Enhance it with cosine similarity over sentence embeddings:

1. Add an optional `embeddings: list[list[float]]` field to `ViewInfo` (from
   Phase 2.1 refactor). This stores a pre-computed embedding for each view's
   combined text (display_name + description + keywords joined).

2. In `_select_best_view()`:
   - Check if any view in `context.views` has a non-empty `embeddings` field.
   - If yes: embed the `question` using the same embedding model (inject or lazy-
     load the embedder), compute cosine similarity against each view's embedding,
     and return the index of the highest similarity.
   - If no embeddings available: fall back to the existing keyword scoring logic.

3. Add a helper `_cosine_similarity(a: list[float], b: list[float]) -> float`
   that computes dot product / (norm_a * norm_b) without external dependencies.

4. Add a `_embed_text(text: str) -> list[float]` method that calls the existing
   embedding infrastructure (assume `call_embedding()` is available from
   `..core.llm_client` — add the import). Make it async and cache the result.

5. Update `build_database_context()` to pre-compute and store view embeddings
   when constructing each `ViewInfo`.
```

---

### Prompt 3.2 — Improve LLM summarization in `_generate_query_answer()`

```
In `database_query_engine.py`, `_generate_query_answer()` only passes 5 rows
and 5 columns to the LLM, which is insufficient for trend and aggregate queries.

Make the following improvements:

1. Increase the sample to `rows[:20]` and include all columns (no column slice).

2. For TREND intents, serialize the full result set as a compact CSV string
   instead of JSON, to fit more data in fewer tokens:

   import csv, io
   def _rows_to_csv(rows: list[dict], max_rows: int = 50) -> str:
       buf = io.StringIO()
       if not rows:
           return ""
       writer = csv.DictWriter(buf, fieldnames=rows[0].keys())
       writer.writeheader()
       writer.writerows(rows[:max_rows])
       return buf.getvalue()

3. In the prompt, add a branch:
   - If `output_type == OutputType.TREND_CHART`: include the CSV representation
     of up to 50 rows and ask the LLM to describe the trend direction, peak, and
     trough.
   - Otherwise: use the existing JSON format with 20 rows.

4. Pass `output_type` as a parameter to `_generate_query_answer()` (it already
   receives it indirectly — make it explicit).
```

---

### Prompt 3.3 — Improve anomaly detection in `_format_insight()`

```
In `database_query_engine.py`, `_format_insight()` uses a very naive outlier
check (max > 2× avg, min < 0). Improve it with z-score and IQR-based detection.

Replace the existing per-column analysis block with:

import statistics

def _detect_outliers(self, col: str, values: list) -> list[str]:
    findings = []
    numeric = [v for v in values if isinstance(v, (int, float))]
    if len(numeric) < 4:
        return findings

    mean = statistics.mean(numeric)
    stdev = statistics.stdev(numeric)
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
    return findings

In `_format_insight()`, replace the existing loop body with a call to
`_detect_outliers()` for each numeric column and flatten the results into
`insights`. Keep the "No significant anomalies detected" fallback.
```

---

### Prompt 3.4 — Add pagination support

```
In `database_query_engine.py`, results are silently truncated to 100 rows in
`_format_query_response()`. Add proper pagination.

Changes:

1. Add `offset: int = 0` and `page_size: int = 100` parameters to the `query()`
   method signature.

2. Pass `offset` and `page_size` down to `_handle_query()` and
   `_handle_sample()`.

3. In `_handle_query()`, after getting `rows` from `client.execute_query()`:
   - Store `total_row_count = len(rows)` before slicing.
   - Apply: `rows = rows[offset: offset + page_size]`

4. In `DatabaseQueryResponsePayload`, add:
   - `total_row_count: int = 0`  — total unsliced result count
   - `offset: int = 0`           — current page offset
   - `page_size: int = 100`      — page size used

5. Set these fields in the response payload.

6. In `_format_query_response()`, remove the hardcoded `rows[:100]` slice —
   rows are already paged by the time they arrive here.

7. Update `_handle_sample()` similarly — the SQL already uses `TOP N`, so
   pagination isn't needed there; just document that in a comment.
```

---

### Prompt 3.5 — Add row serialization guard for JSON safety

```
In `database_query_engine.py`, `table_rows` in `DatabaseQueryResponsePayload`
can contain Python types that are not JSON-serializable (datetime, Decimal,
UUID, etc.). Add a serialization guard.

1. Add a static helper method to `DatabaseQueryEngine`:

   @staticmethod
   def _serialize_rows(rows: list[dict]) -> list[dict]:
       from decimal import Decimal
       from datetime import date, datetime
       from uuid import UUID

       def _coerce(v):
           if isinstance(v, (datetime, date)):
               return v.isoformat()
           if isinstance(v, Decimal):
               return float(v)
           if isinstance(v, UUID):
               return str(v)
           if isinstance(v, bytes):
               return v.decode("utf-8", errors="replace")
           return v

       return [{k: _coerce(val) for k, val in row.items()} for row in rows]

2. In `_format_query_response()`, wrap the row assignment:
   table_rows=self._serialize_rows(rows[:100])  # or rows after pagination

3. In `_handle_sample()`, also wrap:
   table_rows=self._serialize_rows(rows)

No other changes needed.
```

---

### Prompt 3.6 — Add short-lived LRU result cache

```
In `database_query_engine.py`, identical questions against the same view
hit the database and LLM on every call. Add a simple in-memory TTL cache.

1. At the top of the file, add:
   from functools import lru_cache
   import hashlib

2. Add a module-level cache dict and TTL constant above the class:
   _QUERY_CACHE: dict[str, tuple[float, "DatabaseQueryResponsePayload"]] = {}
   _CACHE_TTL_SECONDS: int = 300  # 5 minutes

3. Add a helper to `DatabaseQueryEngine`:

   def _cache_key(self, view_id: str, question: str) -> str:
       raw = f"{view_id}::{question.strip().lower()}"
       return hashlib.md5(raw.encode()).hexdigest()

   def _get_cached(self, key: str) -> Optional["DatabaseQueryResponsePayload"]:
       entry = _QUERY_CACHE.get(key)
       if entry and (time.time() - entry[0]) < _CACHE_TTL_SECONDS:
           return entry[1]
       _QUERY_CACHE.pop(key, None)
       return None

   def _set_cached(self, key: str, payload: "DatabaseQueryResponsePayload"):
       _QUERY_CACHE[key] = (time.time(), payload)

4. In `_handle_query()`, before calling NL2SQL:
   - Compute cache_key = self._cache_key(view.id, question)
   - Check cached = self._get_cached(cache_key); if found, return cached directly.
   - After building the response, call self._set_cached(cache_key, response).

5. Do NOT cache INSIGHT, SAMPLE, or OVERVIEW intents (data freshness matters).
   Add an intent check before the cache lookup:
   CACHEABLE_INTENTS = {DatabaseIntent.AGGREGATE, DatabaseIntent.TREND,
                        DatabaseIntent.COMPARISON, DatabaseIntent.FILTER,
                        DatabaseIntent.LOOKUP, DatabaseIntent.GENERAL}
```

---

*Generated from code review of `database_query_engine.py` (v2 - Comprehensive)*
*Apply in order: Phase 1 → Phase 2 → Phase 3*
