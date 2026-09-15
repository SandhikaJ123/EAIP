# EAIP — Thumbs Down Feedback Fix
## Copilot Task List · Strict 0% Impact on Existing Functionality

> **Project:** EAIP Chat — Enterprise AI Knowledge Intelligence Base  
> **Sprint:** Hotfix — Feedback Pipeline  
> **Goal:** Fix thumbs-down doing nothing — wire `query_feedback` table into the feedback route  
> **Risk Level:** LOW — all changes are additive; existing turn feedback column untouched  

---

## Root Cause Summary

| # | Bug | Effect |
|---|-----|--------|
| 1 | `conversations.py` feedback route only sets `turn.feedback` — never calls `query_analytics.submit_feedback()` | `query_feedback` table is always empty; harm detection always returns zeros |
| 2 | `ConversationTurn` model has no `query_log_id` FK | No link from a turn to its `QueryLog` row; route cannot call `submit_feedback()` even if it wanted to |
| 3 | Frontend sends `'up'`/`'down'` (strings); `submit_feedback()` expects `rating: int` (-1/0/1) | Would crash if Bug 2 were fixed but Bug 3 wasn't |

---

## ⛔ STRICT RULES — READ BEFORE ANY CODE CHANGE

### RULE 1 — NEVER CHANGE EXISTING FUNCTION SIGNATURES
- Only **ADD** optional params with safe defaults — never remove or reorder existing params
- `ConversationTurn` model: new column goes **after** existing `feedback` column — no reordering
- Existing `turn.feedback = feedback` line in the route stays **unchanged**

### RULE 2 — NEVER CHANGE EXISTING DB COLUMNS
- Only **ADD** `query_log_id` nullable column — never rename or alter existing columns
- Use raw `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` — no Alembic

### RULE 3 — ANALYTICS FAILURE MUST NEVER BREAK THE USER-FACING RESPONSE
- The `log_feedback()` call inside the route must be wrapped in `try/except`
- If analytics write fails, the route still returns `{"message": "Feedback submitted"}`
- User never sees a 500 because of an analytics side-effect

### RULE 4 — ADDITIVE ONLY
- Do not modify `query_analytics.submit_feedback()` — it is correct as-is
- Do not modify the existing `turn.feedback = feedback` line — keep it; add the analytics call **after** it
- Do not change the frontend — the fix is entirely backend

---

## Task Dependency Map

| Task | Title | Depends On | Can Start? |
|------|-------|------------|------------|
| F-1 | Add `query_log_id` to `ConversationTurn` model | — | ✅ YES |
| F-2 | SQL migration for `conversation_turns` | — | ✅ YES |
| F-3 | Store `query_log_id` on turn after engine call | F-1, F-2 | After F-1 + F-2 |
| F-4 | Update feedback route to call `submit_feedback()` | F-1, F-3 | After F-3 |
| F-5 | Verification | F-1 through F-4 | **LAST** |

---

## F-1 · Add `query_log_id` Column to `ConversationTurn` Model

**File:** `agent/src/eaip/db/models.py`  
**Location:** Inside `class ConversationTurn` — **after** the `feedback` column (~line 174)

> **Note:** Use search pattern `CheckConstraint("feedback IN ('up', 'down', NULL)")` to find exact location.

- [ ] Add the following column immediately after the `feedback` column:
  ```python
  query_log_id: Mapped[Optional[str]] = mapped_column(
      String(36), ForeignKey("query_log.id"), nullable=True
  )
  ```
- [ ] Confirm `Optional` is already imported from `typing` in this file (it is — used on other columns)
- [ ] Confirm `ForeignKey` is already imported from `sqlalchemy` in this file (it is)

**Safety checks:**
- [ ] Column is nullable — existing rows silently get `NULL`; no data loss
- [ ] Column added **after** all existing columns — no reordering
- [ ] No changes to any existing column, relationship, or index in `ConversationTurn`

---

## F-2 · SQL Migration for `conversation_turns`

**File:** `agent/src/eaip/db/migrations/feedback_fix_query_log_id.sql` *(new file)*

- [ ] Create the file with the following content:
  ```sql
  -- Feedback fix: link conversation_turns to query_log for analytics
  -- Idempotent — safe to re-run.

  ALTER TABLE conversation_turns
      ADD COLUMN IF NOT EXISTS query_log_id VARCHAR(36) REFERENCES query_log(id);

  CREATE INDEX IF NOT EXISTS ix_conversation_turns_query_log_id
      ON conversation_turns (query_log_id);
  ```
- [ ] Run against dev DB to verify column is added and index created
- [ ] Include this script in the deployment runbook **before** application startup

**Safety checks:**
- [ ] `IF NOT EXISTS` on every statement — idempotent, safe to re-run
- [ ] Nullable FK — existing rows get `NULL` automatically; no constraint violation
- [ ] Do **not** use Alembic — this project uses `Base.metadata.create_all()`

---

## F-3 · Store `query_log_id` on Turn After Engine Call

**File:** `agent/src/eaip/engines/__init__.py`  
**Location:** Where `ConversationTurn` is created/saved after a query response

> **Note:** Use search pattern `turn = ConversationTurn(` or `db.add(turn)` to find exact location.

- [ ] Find where the assistant `ConversationTurn` is constructed and saved to DB
- [ ] After the existing turn fields, add:
  ```python
  query_log_id=result.get("query_log_id"),
  ```
  Or if the turn is constructed first and then fields are set:
  ```python
  turn.query_log_id = result.get("query_log_id")
  ```
  (place this **before** `db.add(turn)` or `db.commit()`)

**Safety checks:**
- [ ] `result.get("query_log_id")` — safe; returns `None` if key absent (non-document engines)
- [ ] Only one line added — no other logic changed
- [ ] `query_log_id` is `None` for non-document engines (analytics, generation, file, web) — that is correct and expected

---

## F-4 · Update Feedback Route to Call `submit_feedback()`

**File:** `agent/src/eaip/api/routes/conversations.py`  
**Location:** `submit_feedback` route at `@router.post("/{conversation_id}/turns/{turn_id}/feedback")`

> **Note:** Use search pattern `turn.feedback = feedback` to find exact location (~line 987).

- [ ] Add import at the top of the file (alongside existing core imports):
  ```python
  from ...core.query_analytics import submit_feedback as log_feedback
  ```
- [ ] After the existing `turn.feedback = feedback` + `db.commit()` lines, add:
  ```python
  # Write to query_feedback table for analytics (Phase 14 harm detection)
  rating = 1 if feedback == "up" else -1
  if turn.query_log_id:
      try:
          log_feedback(
              db,
              query_log_id=turn.query_log_id,
              rating=rating,
              user_id=user.user_id,
          )
      except Exception:
          pass  # analytics failure must never break the feedback response
  ```
- [ ] Confirm the final `return {"message": "Feedback submitted"}` stays **unchanged**

**Safety checks:**
- [ ] `turn.feedback = feedback` line is **not removed** — existing behaviour preserved
- [ ] `if turn.query_log_id:` guard — no-ops silently for old turns and non-document turns
- [ ] `try/except` wraps the entire analytics call — analytics failure cannot raise a 500
- [ ] `rating` conversion: `'up'` → `1`, `'down'` → `-1` — matches `QueryFeedback` CHECK constraint
- [ ] `log_feedback` is imported with alias — no clash with route function name `submit_feedback`
- [ ] No changes to route signature, path, or query param pattern

---

## F-5 · Verification (Execute In Order)

> ⚠️ Run all steps before merging.

- [ ] **STEP 1** — Run SQL migration against dev DB; confirm `query_log_id` column exists on `conversation_turns`
- [ ] **STEP 2** — Restart backend; confirm server starts without import errors
- [ ] **STEP 3** — Send a test chat message; confirm the response saves with a non-null `query_log_id` on the turn row (check DB directly)
- [ ] **STEP 4** — Click thumbs down on that response; confirm:
  - `conversation_turns.feedback = 'down'` is set (existing behaviour)
  - A new row appears in `query_feedback` with `rating = -1` and correct `query_log_id`
- [ ] **STEP 5** — Click thumbs up on a different response; confirm `query_feedback` row with `rating = 1`
- [ ] **STEP 6** — Click thumbs down on an **old turn** (pre-migration, `query_log_id = NULL`); confirm it sets `turn.feedback` correctly and does **not** crash (the `if turn.query_log_id:` guard silently skips analytics)
- [ ] **STEP 7** — Call `get_rewriter_harm_report()` after a few thumbs-down; confirm it returns non-zero counts

---

## Zero-Impact Guarantee Summary

| Risk | Mitigation | Guaranteed By |
|------|-----------|---------------|
| Old turns with NULL `query_log_id` crash | `if turn.query_log_id:` guard | F-4 |
| Analytics write failure returns 500 | `try/except` swallows exception | F-4 |
| Non-document engines (analytics/file) get NULL | `result.get()` returns None safely | F-3 |
| Existing `turn.feedback` column broken | Column untouched — new column added separately | F-1 |
| Migration breaks existing rows | Nullable FK, `IF NOT EXISTS` | F-2 |
| Import clash with route function name | Aliased as `log_feedback` | F-4 |

---

## Sign-off

| | Developer | Reviewer |
|--|-----------|----------|
| **Name** | | |
| **Date** | | |
| **Dev DB verified** | ☐ Yes ☐ No | ☐ Approved ☐ Rejected |
| **Production cleared** | | |

---

*CONFIDENTIAL — Internal Engineering Use Only*  
*Do not modify existing function signatures or DB schema without following the strict rules in this document.*
