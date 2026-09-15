# EAIP Phase 14 — Rewriter Harm Detection
## Copilot Task List · Strict 0% Impact on Existing Functionality

> **Project:** EAIP Chat — Enterprise AI Knowledge Intelligence Base  
> **Sprint:** Phase 14  
> **Goal:** Wire `query_rewriter` into pipeline + detect when it hurts retrieval  
> **Risk Level:** LOW — all changes are additive; existing paths unchanged  

---

## ⛔ STRICT RULES — READ BEFORE ANY CODE CHANGE

> Copilot: enforce these rules on every task below. If any task would violate a rule, stop and flag it.

### RULE 1 — NEVER CHANGE EXISTING FUNCTION SIGNATURES
- Only **ADD** optional params with safe defaults — never remove or reorder existing params
- `log_query()` in `query_analytics.py`: new params go at the **end**, with `= False` / `= None` defaults
- `document_query()` in `document_engine.py`: no param changes — insert code **inside the body only**
- `rewrite_query()` in `query_rewriter.py`: **no changes at all** to the existing function
- All existing callers must work with **zero changes on their side**

### RULE 2 — NEVER CHANGE EXISTING DB COLUMNS
- Only **ADD** new columns — never rename, remove, or change type of existing columns
- New columns must be nullable or have a safe default so existing rows are unaffected
- No Alembic in this project — use raw `ALTER TABLE` with `IF NOT EXISTS`

### RULE 3 — FEATURE FLAG IS MANDATORY
- `ENABLE_QUERY_REWRITING = False` must be the **deployed value** until staging validation passes
- Flag must **completely bypass** the rewriter — with flag off, behaviour is identical to today
- Pattern: same as existing `ENABLE_AGENTIC_REASONING` at line 72 of `document_engine.py`

### RULE 4 — ORIGINAL QUERY ALWAYS GOES TO GENERATION
- `rewritten_query` is used **only** in `hybrid_search` / `embed_query` calls
- `generate_with_context()` must **always** receive the original `query` variable — never `rewritten_query`
- Violating this causes hallucination risk and citation mismatches

### RULE 5 — ALL NEW PARAMS MUST HAVE SAFE DEFAULTS
- `was_rewritten: bool = False` — callers that omit it get `False`
- `rewritten_query: Optional[str] = None` — callers that omit it get `None`
- Use `result.get("was_rewritten", False)` and `result.get("rewritten_query")` — safe if key absent

### RULE 6 — ADDITIVE-ONLY ANALYTICS
- `get_rewriter_harm_report()` is a **new function** — do not modify `get_feedback_analytics()`
- `purge_rewrite_cache()` is a **new function** — do not modify `_cache_rewrite()` or `_get_cached_rewrite()`
- Add new exports to `__all__` lists — do not remove or rename existing exports
- `harm_detected = True` only when rewritten sample count **>= 30** (minimum sample guard)

---

## Task Dependency Map

| Task | Title | Depends On | Can Start? |
|------|-------|------------|------------|
| T-1 | Feature flag + import | — | ✅ YES |
| T-2 | Wire rewriter into pipeline | T-1 | After T-1 |
| T-3 | QueryLog model columns | — | ✅ YES |
| T-4 | SQL migration script | — | ✅ YES |
| T-5 | Update `log_query()` signature | T-3, T-4 | After T-3 + T-4 |
| T-6 | Pass rewriter fields to `log_query()` | T-2, T-5 | After T-2 + T-5 |
| T-7 | `get_rewriter_harm_report()` | — | ✅ YES |
| T-8 | `purge_rewrite_cache()` | — | ✅ YES |
| T-9 | Staged verification | T-2 through T-8 | **LAST** |

---

## Phase 1 — Wire Rewriter Into Pipeline

---

### T-1 · Add `ENABLE_QUERY_REWRITING` Feature Flag

**File:** `agent/src/eaip/engines/document_engine.py`  
**Location:** After `ENABLE_AGENTIC_REASONING = True` line (~line 72) + top-of-file imports

> **Note:** Use search pattern `ENABLE_AGENTIC_REASONING = True` to find exact location — line numbers may drift.

- [ ] Add import alongside existing core imports at top of file:
  ```python
  from ..core.query_rewriter import rewrite_query
  ```
- [ ] Add module-level flag at line 72:
  ```python
  ENABLE_QUERY_REWRITING = True  # Phase 14: Rewriter harm detection
  ```

**Safety checks:**
- [ ] No changes to any existing function — this task is one import + one line only
- [ ] Comment must read `# Phase 14` to match project sprint convention
- [ ] Run existing tests after this change — all must pass (flag not yet used anywhere)
- [ ] Confirm `rewrite_query` is already exported from `core/__init__.py` before adding import

---

### T-2 · Wire `rewrite_query()` into `document_query()` Pipeline

**File:** `agent/src/eaip/engines/document_engine.py`  
**Location:** Inside `document_query()` — after `route_query` call, before `hybrid_search`

> **Note:** Use search pattern `result["query_type"] = strategy.query_type` to find exact location — line numbers may drift.

- [ ] Find the line: `result["query_type"] = strategy.query_type` (approx line 738)
- [ ] Insert the following block **immediately after** that line:
  ```python
  # Phase 14: Query rewriting for retrieval optimisation
  was_rewritten = False
  rewritten_query = query
  if ENABLE_QUERY_REWRITING:
      try:
          rewritten_query, was_rewritten = await rewrite_query(
              query=query,
              intent=intent,
              department=context_department or getattr(user, "department", "") or "",
          )
          if was_rewritten:
              logger.info(
                  "query_rewritten_for_retrieval",
                  original=query[:80],
                  rewritten=rewritten_query[:80],
              )
      except Exception as e:
          logger.warning("query_rewrite_error", error=str(e))
          rewritten_query = query  # safe fallback

  result["was_rewritten"] = was_rewritten
  result["rewritten_query"] = rewritten_query if was_rewritten else None
  ```
- [ ] **Only modify the standard hybrid search path (approx lines 1130-1145)**:
  - Replace `query_embedding = await embed_query(query)` → `query_embedding = await embed_query(rewritten_query)`
  - Replace `query=query` → `query=rewritten_query` in the `hybrid_search_with_fusion()` call
- [ ] **DO NOT modify these paths** (they have their own query variables):
  - `agent_search_fn` closure (~line 776) — uses `search_query` parameter from agent
  - Sub-query decomposition path (~lines 1098-1120) — uses decomposed `sq` variables
- [ ] Confirm `generate_with_context()` still receives the original `query` variable — **never** `rewritten_query`

> **Future Enhancement (Phase 15):** Consider adding rewriter support to `agent_search_fn`
> for agentic reasoning paths. For Phase 14, focus only on the main query path.

**Safety checks:**
- [ ] `was_rewritten = False` and `rewritten_query = query` initialised **before** the `if` block — safe when flag is off
- [ ] Entire rewriter block wrapped in `if ENABLE_QUERY_REWRITING:` — bypassable at any time
- [ ] Rewriter block has its own `try/except` — failure falls back to original query, never raises
- [ ] `result["was_rewritten"]` and `result["rewritten_query"]` are new keys — no clash with existing result keys
- [ ] Grep `generate_with_context` in `document_query` — confirm it still receives `query`, not `rewritten_query`
- [ ] Run search for all `hybrid_search_with_fusion` calls — confirm only the standard path uses `rewritten_query`

---

## Phase 2 — Harm Detection Tracking

---

### T-3 · Add Columns to `QueryLog` Model

**File:** `agent/src/eaip/db/models.py`  
**Location:** Inside `class QueryLog` — after `gap_topic` column (~line 515)

- [ ] Add the following two columns:
  ```python
  # Rewriter tracking (Phase 14)
  was_rewritten: Mapped[bool] = mapped_column(Boolean, default=False)
  rewritten_query: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
  ```
- [ ] Confirm `Optional` is already imported from `typing` in this file

**Safety checks:**
- [ ] Both columns added **after** existing columns — no reordering of existing fields
- [ ] `was_rewritten` defaults to `False` — all existing rows silently get `False` when DB is altered
- [ ] `rewritten_query` is nullable — all existing rows get `NULL` when DB is altered
- [ ] No changes to any existing column definition, relationship, or index

---

### T-4 · Write SQL Migration Script

**File:** `agent/src/eaip/db/migrations/phase14_rewriter_tracking.sql` *(new file)*  
**Location:** Create `migrations/` directory if it does not exist

- [ ] Create directory `agent/src/eaip/db/migrations/` if it does not exist
- [ ] Create the file with the following content:
  ```sql
  -- Phase 14: Rewriter harm detection columns
  -- Idempotent — safe to re-run. Both columns have safe defaults.

  ALTER TABLE query_log
      ADD COLUMN IF NOT EXISTS was_rewritten BOOLEAN NOT NULL DEFAULT FALSE;

  ALTER TABLE query_log
      ADD COLUMN IF NOT EXISTS rewritten_query TEXT NULL;

  -- Index for analytics queries (filter by was_rewritten = TRUE)
  CREATE INDEX IF NOT EXISTS ix_query_log_was_rewritten
      ON query_log (was_rewritten);
  ```
- [ ] Run against dev DB to verify columns are added correctly
- [ ] Include this script in the deployment runbook before application startup

**Safety checks:**
- [ ] `IF NOT EXISTS` on every statement — idempotent, safe to re-run
- [ ] `NOT NULL DEFAULT FALSE` on `was_rewritten` — existing rows get `False` automatically
- [ ] `NULL` on `rewritten_query` — existing rows get `NULL` automatically
- [ ] Do **not** use Alembic — this project uses `Base.metadata.create_all()`

---

### T-5 · Update `log_query()` Signature

**File:** `agent/src/eaip/core/query_analytics.py`  
**Location:** `log_query()` function definition — end of parameter list

> **Note:** Use search pattern `def log_query(` to find exact location.

- [ ] Add two optional params **at the end** of the param list (after `cost_usd`):
  ```python
  was_rewritten: bool = False,
  rewritten_query: Optional[str] = None,
  ```
- [ ] Inside the `QueryLog()` constructor call, add the two new fields:
  ```python
  was_rewritten=was_rewritten,
  rewritten_query=rewritten_query,
  ```

**Safety checks:**
- [ ] Default values mean **all existing callers work without any change**
- [ ] New params go at the **end** of the signature — never between existing params
- [ ] Only the constructor call changes — no other logic inside `log_query()` is touched
- [ ] Existing gap detection, feedback logic, and cache logic all unchanged
- [ ] Quick import check: `python -c "from eaip.core.query_analytics import log_query"`

---

### T-6 · Pass Rewriter Fields into `log_query()` Call

**File:** `agent/src/eaip/engines/__init__.py`  
**Location:** Existing `log_query()` call block in Phase 13 analytics section

> **Note:** Use search pattern `query_log = log_query(` to find exact location (~line 1469).

- [ ] Find the `log_query(...)` call inside the Phase 13 analytics `try` block
- [ ] Add two keyword args **at the end** of the call (after `cost_usd` line):
  ```python
  was_rewritten=result.get("was_rewritten", False),
  rewritten_query=result.get("rewritten_query"),
  ```

**Safety checks:**
- [ ] Only add 2 lines inside the existing `log_query()` call — no other changes
- [ ] `result.get()` with default means non-document engine paths log `False`/`None` safely
- [ ] The entire `log_query()` call is already inside a `try/except` (Phase 13 block) — no new error handling needed
- [ ] Do not touch `RESPONSE_TYPE_*` imports or any other part of the Phase 13 block

---

### T-7 · Add `get_rewriter_harm_report()` Analytics Function

**File:** `agent/src/eaip/core/query_analytics.py`  
**Location:** New function — add **after** `get_feedback_analytics()`, before `__all__`

- [ ] Add the following new function:
  ```python
  def get_rewriter_harm_report(
      db: Session,
      days: int = 7,
  ) -> dict[str, Any]:
      """
      Correlate was_rewritten flag with feedback ratings to detect rewriter harm.

      Returns negative rates for rewritten vs non-rewritten queries.
      harm_detected=True when rewriter negative rate exceeds non-rewriter rate
      by more than 10 percentage points AND sample size >= 30.
      """
      cutoff = datetime.utcnow() - timedelta(days=days)

      rows = (
          db.query(
              QueryLog.was_rewritten,
              func.count(QueryFeedback.id).label("total"),
              func.sum(
                  func.cast(QueryFeedback.rating == -1, Integer)
              ).label("negative_count"),
              func.avg(QueryLog.retrieval_confidence).label("avg_retrieval_conf"),
          )
          .join(QueryFeedback, QueryLog.id == QueryFeedback.query_log_id)
          .filter(QueryLog.created_at >= cutoff)
          .group_by(QueryLog.was_rewritten)
          .all()
      )

      groups = {}
      for row in rows:
          key = "rewritten" if row.was_rewritten else "not_rewritten"
          total = row.total or 0
          negative = int(row.negative_count or 0)
          groups[key] = {
              "total": total,
              "negative_count": negative,
              "negative_rate": round(negative / total, 4) if total > 0 else 0.0,
              "avg_retrieval_confidence": round(float(row.avg_retrieval_conf or 0), 4),
          }

      rewritten = groups.get("rewritten", {"total": 0, "negative_count": 0, "negative_rate": 0.0})
      not_rewritten = groups.get("not_rewritten", {"total": 0, "negative_count": 0, "negative_rate": 0.0})

      delta = round(rewritten["negative_rate"] - not_rewritten["negative_rate"], 4)
      harm_detected = delta > 0.10 and rewritten["total"] >= 30

      return {
          "period_days": days,
          "rewritten": rewritten,
          "not_rewritten": not_rewritten,
          "rewriter_harm_delta": delta,
          "harm_detected": harm_detected,
          "note": "harm_detected=True means rewriter is increasing negative rate by >10pp on >=30 samples",
      }
  ```
- [ ] Add `"get_rewriter_harm_report"` to the `__all__` list at the bottom of the file
- [ ] **Add `Integer` to the sqlalchemy import** — change line 18 from:
  ```python
  from sqlalchemy import desc, func
  ```
  to:
  ```python
  from sqlalchemy import desc, func, Integer
  ```

**Safety checks:**
- [ ] `get_feedback_analytics()` is **not modified** — this is a new standalone function
- [ ] Minimum sample guard (`>= 30`) prevents false alarms on low-traffic periods
- [ ] Returns safe zero-values when no data exists — never raises on empty result
- [ ] `harm_detected` is informational only — function does not mutate any DB rows

---

### T-8 · Add `purge_rewrite_cache()` Utility

**File:** `agent/src/eaip/core/query_rewriter.py`  
**Location:** New function — add **after** `_cache_rewrite()` helper function

- [ ] Add the following new function:
  ```python
  def purge_rewrite_cache(query: str, intent: str, department: str) -> bool:
      """
      Purge a specific cached rewrite when feedback signals it causes harm.

      Called by the harm detection pipeline when a (query, rewrite) pair
      consistently correlates with negative feedback.

      Returns True if key was deleted, False if not found or Redis unavailable.
      """
      try:
          from .cache_service import _get_client
          client = _get_client()
          key = _rewrite_cache_key(query, intent, department)
          deleted = client.delete(key)
          logger.info(
              "rewrite_cache_purged",
              query=query[:50],
              deleted=bool(deleted),
          )
          return bool(deleted)
      except Exception as e:
          logger.warning("rewrite_cache_purge_failed", error=str(e))
          return False
  ```
- [ ] `purge_rewrite_cache` is importable by default (no `__all__` exists in `query_rewriter.py` — skip this step)

**Safety checks:**
- [ ] `_cache_rewrite()`, `_get_cached_rewrite()`, and `rewrite_query()` are **not modified**
- [ ] Reuses existing `_rewrite_cache_key()` — no duplicate key logic
- [ ] Reuses existing `cache_service._get_client()` pattern — consistent with rest of file
- [ ] Returns `False` on any failure — callers must tolerate this gracefully
- [ ] This function is called by the harm response pipeline, **not** by the live query path

---

## T-9 · Staged Verification (Execute In Order — Do Not Skip Steps)

**File:** `agent/src/eaip/engines/document_engine.py`  
**Location:** `ENABLE_QUERY_REWRITING` flag

> ⚠️ Steps 0–5 must all pass before Step 6. Do not fast-track to production.

- [ ] **STEP 0** — Capture baseline metrics: run `get_feedback_analytics()` and record current thumbs-up/down ratio for harm detection comparison
- [ ] **STEP 1** — Deploy all code with `ENABLE_QUERY_REWRITING = False`
- [ ] **STEP 2** — Run full existing test suite — all tests must pass
- [ ] **STEP 2.5** — Verify flag-off behavior: with `ENABLE_QUERY_REWRITING = False`, confirm `result["rewritten_query"]` is always `None` and `result["was_rewritten"]` is `False`
- [ ] **STEP 3** — Query DB: confirm `query_log` has `was_rewritten` (default `False`) and `rewritten_query` (default `NULL`) on existing rows
- [ ] **STEP 4** — Call `get_rewriter_harm_report()` — confirm it returns zero/empty result without raising
- [ ] **STEP 5** — Call `purge_rewrite_cache("test", "doc_qa", "")` — confirm it returns `bool` without raising
- [ ] **STEP 6** — Set `ENABLE_QUERY_REWRITING = True` in **staging only**
- [ ] **STEP 7** — Record baseline thumbs-up rate in staging **before** Step 6, then monitor for **48 hours**
- [ ] **STEP 8** — Call `get_rewriter_harm_report()` after 48h: `harm_detected` must be `False`
- [ ] **STEP 9** — Enable in production **only** when staging delta is confirmed neutral or positive

**Safety checks:**
- [ ] If `harm_detected = True` at any point in staging — set flag back to `False` and investigate before proceeding
- [ ] Zero production impact is only guaranteed with flag set to `False` (Steps 0–5)
- [ ] 48-hour staging window is the **minimum** — do not shorten
- [ ] Verify rollback works: toggle flag `False` → confirm all queries immediately use original query path

---

## Zero-Impact Guarantee Summary

| Risk | Mitigation | Guaranteed By |
|------|-----------|---------------|
| Rewriter breaks retrieval | Feature flag OFF in prod | `ENABLE_QUERY_REWRITING = False` |
| Redis timeout causes latency | 3s timeout + fallback to original | Existing `query_rewriter.py` logic |
| New DB columns break queries | Both nullable with defaults | T-3 + T-4 (`IF NOT EXISTS` SQL) |
| `log_query()` callers break | New params have safe defaults | T-5 (keyword args with defaults) |
| Non-doc engines log incorrectly | `result.get()` with defaults | T-6 (safe dict access) |
| Harm report raises on empty data | Returns zero-values, not raises | T-7 (safe aggregation logic) |
| Cache purge raises | `try/except` returns `False` | T-8 (non-fatal utility) |

---

## Sign-off

| | Developer | Reviewer |
|--|-----------|----------|
| **Name** | | |
| **Date** | | |
| **Staging validated** | ☐ Yes ☐ No | ☐ Approved ☐ Rejected |
| **Production cleared** | | |

---

*CONFIDENTIAL — Internal Engineering Use Only*  
*Do not modify existing function signatures or DB schema without following the strict rules in this document.*
