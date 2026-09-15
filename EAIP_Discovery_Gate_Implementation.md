# EAIP Document Discovery Gate — Implementation Prompt

## Context

You are working on the **EAIP (Enterprise AI Intelligence Platform)** — a RAG-based
enterprise chatbot for a banking/lending organization. The system uses:

- **Backend**: Python FastAPI, Qdrant (vector DB), SQLAlchemy (SQL metadata)
- **Frontend**: React + TypeScript, Zustand store, SSE streaming
- **RAG pipeline**: Hybrid search (vector + BM25) → Cohere rerank → LLM answer

### The Problem

When a user selects a specific document, chat works perfectly. When they search
**without selecting any document** (whole-KB search), the system fails — even with
only 5–6 documents, let alone the target scale of **1000+ documents**.

**Root cause**: There is no document-level pre-filter stage. The pipeline jumps
straight to chunk-level retrieval across all documents, diluting vector scores and
returning noisy, low-confidence context.

### The Solution

Add a **Document Discovery Gate** — a new Phase 0 before the RAG pipeline:

```
Query (no doc selected)
    │
    ▼
discover_relevant_documents()         ← NEW
    │
    ├── 0 matches          → "no results" (existing behaviour)
    ├── 1–3, score ≥ 0.70  → auto-proceed, run RAG on those docs
    ├── 4–15 matches       → emit doc_candidates SSE → user confirms → re-query
    └── 16+ matches        → cap at 15, emit doc_candidates
```

When `doc_candidates` is emitted, the frontend renders a confirmation card. The
user selects which documents to search, then re-submits — the second request
arrives with `context_doc_ids` populated, bypassing the gate and running normal RAG.

---

## Constraints

- **Do NOT change any existing function signatures** that are called from outside
  the file being edited.
- **Do NOT touch** `scope_resolver.py`, `query_router.py`, or any test files.
- **Do NOT modify** the selected-document path (when `context_doc_ids` is already
  set on entry to `document_query`).
- All new code must be additive — wrapped in its own functions/blocks so existing
  behaviour is preserved exactly.

---

## File 1 of 7 — `agent/src/eaip/core/hybrid_search.py`

**Change**: Add one new async function at the **bottom** of the file. Touch nothing
else.

```python
async def discover_relevant_documents(
    query: str,
    query_embedding: list[float],
    db,                          # SQLAlchemy Session
    department_filter: list[str],
    access_level_filter: list[int],
    top_n: int = 15,
) -> list[dict]:
    """
    Document-level relevance discovery for whole-KB search.

    Two-pronged approach:
      A. SQL metadata search  — fast keyword match on title + description
      B. Qdrant vector search — aggregate max chunk score per doc_id

    Combined score = 0.5 * metadata_score + 0.5 * vector_score

    Returns up to top_n dicts:
      {doc_id, title, department, file_type, relevance_score, match_reason}
    sorted by relevance_score descending.
    """
    from qdrant_client import QdrantClient
    from qdrant_client.models import Filter, FieldCondition, MatchAny
    from ..db.models import Document
    from ..config import get_settings
    import sqlalchemy

    settings = get_settings()
    scores: dict[str, dict] = {}   # doc_id → {metadata_score, vector_score, ...}

    # ── A. SQL metadata keyword search ────────────────────────────────────────
    query_terms = _tokenize(query)  # reuse existing tokenizer in this file

    try:
        doc_query = db.query(Document).filter(Document.status == "indexed")

        if department_filter and "*" not in department_filter:
            doc_query = doc_query.filter(Document.department.in_(department_filter))

        if access_level_filter:
            doc_query = doc_query.filter(Document.access_level.in_(access_level_filter))

        all_docs = doc_query.all()

        for doc in all_docs:
            metadata_score = 0.0
            match_reason = ""

            title_lower = (doc.title or "").lower()
            desc_lower  = (doc.description or "").lower()

            # Exact full-query match in title → highest score
            if query.lower() in title_lower:
                metadata_score = 1.0
                match_reason = "title exact"
            else:
                # Token-level title match
                title_hits = sum(1 for t in query_terms if t in title_lower)
                if title_hits:
                    metadata_score = max(metadata_score, 0.6 + 0.1 * min(title_hits, 4))
                    match_reason = f"title ({title_hits} terms)"

                # Description match (lower weight)
                desc_hits = sum(1 for t in query_terms if t in desc_lower)
                if desc_hits:
                    desc_score = 0.3 + 0.05 * min(desc_hits, 4)
                    if desc_score > metadata_score:
                        metadata_score = desc_score
                        match_reason = f"description ({desc_hits} terms)"

            if metadata_score > 0:
                scores[doc.doc_id] = {
                    "doc_id":        doc.doc_id,
                    "title":         doc.title,
                    "department":    doc.department or "",
                    "file_type":     doc.file_type or "",
                    "metadata_score": metadata_score,
                    "vector_score":  0.0,
                    "match_reason":  match_reason,
                }

    except Exception as e:
        logger.warning("discovery_sql_failed", error=str(e))

    # ── B. Qdrant vector search — aggregate by doc_id ─────────────────────────
    try:
        client = QdrantClient(url=settings.qdrant_url)

        filter_conditions = []
        if department_filter and "*" not in department_filter:
            filter_conditions.append(
                FieldCondition(key="department", match=MatchAny(any=department_filter))
            )
        if access_level_filter:
            filter_conditions.append(
                FieldCondition(key="access_level", match=MatchAny(any=access_level_filter))
            )

        results = client.query_points(
            collection_name=settings.qdrant_collection_name,
            query=query_embedding,
            limit=60,                # fetch top-60 chunks, aggregate to doc level
            query_filter=Filter(must=filter_conditions) if filter_conditions else None,
        )

        for point in results.points:
            payload  = point.payload or {}
            doc_id   = payload.get("doc_id", "")
            if not doc_id:
                continue

            if doc_id not in scores:
                scores[doc_id] = {
                    "doc_id":        doc_id,
                    "title":         payload.get("doc_name") or payload.get("title", "Unknown"),
                    "department":    payload.get("department", ""),
                    "file_type":     "",
                    "metadata_score": 0.0,
                    "vector_score":  0.0,
                    "match_reason":  "semantic match",
                }

            # Keep max chunk score as the doc-level vector score
            if point.score > scores[doc_id]["vector_score"]:
                scores[doc_id]["vector_score"] = point.score
                if not scores[doc_id]["match_reason"]:
                    scores[doc_id]["match_reason"] = "semantic match"

    except Exception as e:
        logger.warning("discovery_vector_failed", error=str(e))

    if not scores:
        return []

    # ── C. Combine scores and rank ─────────────────────────────────────────────
    candidates = []
    for doc_id, info in scores.items():
        combined = 0.5 * info["metadata_score"] + 0.5 * info["vector_score"]
        candidates.append({**info, "relevance_score": round(combined, 4)})

    candidates.sort(key=lambda x: x["relevance_score"], reverse=True)
    return candidates[:top_n]
```

---

## File 2 of 7 — `agent/src/eaip/engines/document_engine.py`

**Change**: Add two private helper functions near the top of the module (after the
existing imports and constants), then add a single discovery gate block inside
`document_query()`.

### 2a — Add helper constants near the other threshold constants (around line 74)

```python
# ── Discovery Gate thresholds ─────────────────────────────────────────────────
DISCOVERY_AUTO_SKIP_MAX_DOCS   = 3     # ≤ this many candidates → skip gate if confident
DISCOVERY_AUTO_SKIP_MIN_SCORE  = 0.70  # auto-skip only when top candidate ≥ this score
DISCOVERY_MAX_CANDIDATES       = 15    # cap shown to user
```

### 2b — Add `_run_discovery_gate()` after `_is_comparison_intent()` (around line 405)

```python
async def _run_discovery_gate(
    query: str,
    user,           # UserContext
    db,             # SQLAlchemy Session
    embed_fn,       # async callable: str → list[float]
) -> tuple[list[dict], str]:
    """
    Run document-level discovery when no documents are pre-selected.

    Returns:
      (candidates, decision) where decision is one of:
        "skip"     — high-confidence, few docs, proceed with RAG using these doc_ids
        "confirm"  — show confirmation card to user
        "empty"    — nothing found
    """
    from ..core.hybrid_search import discover_relevant_documents

    try:
        embedding = await embed_fn(query)
        candidates = await discover_relevant_documents(
            query=query,
            query_embedding=embedding,
            db=db,
            department_filter=user.permitted_departments,
            access_level_filter=user.permitted_levels,
            top_n=DISCOVERY_MAX_CANDIDATES,
        )
    except Exception as e:
        logger.warning("discovery_gate_failed", error=str(e))
        return [], "skip"   # fail-open: fall through to normal RAG

    if not candidates:
        return [], "empty"

    top_score = candidates[0]["relevance_score"]

    # Auto-skip: few high-confidence candidates → proceed with RAG
    if len(candidates) <= DISCOVERY_AUTO_SKIP_MAX_DOCS and top_score >= DISCOVERY_AUTO_SKIP_MIN_SCORE:
        logger.info(
            "discovery_auto_skip",
            count=len(candidates),
            top_score=top_score,
            top_doc=candidates[0]["title"],
        )
        return candidates, "skip"

    # Show confirmation card
    logger.info(
        "discovery_confirmation_required",
        count=len(candidates),
        top_score=top_score,
    )
    return candidates, "confirm"
```

### 2c — Add the discovery gate block inside `document_query()`

Find this comment block (around line 462):
```python
# ═══════════════════════════════════════════════════════════════════════════
# NOTE: Query understanding is now done at the process_query level
```

**Immediately before that comment**, insert:

```python
        # ═══════════════════════════════════════════════════════════════════
        # DISCOVERY GATE: No documents selected → find relevant docs first
        # ═══════════════════════════════════════════════════════════════════
        if not context_doc_ids and not context_doc_id:
            from ..core.knowledge_loader import embed_query   # same embedder used elsewhere

            disc_candidates, disc_decision = await _run_discovery_gate(
                query=query,
                user=user,
                db=db,
                embed_fn=embed_query,
            )

            if disc_decision == "empty":
                result["answer"] = _NO_RESULTS_TEMPLATE
                return result

            elif disc_decision == "confirm":
                # Return candidates — frontend will show confirmation card
                result["doc_candidates"] = disc_candidates
                result["answer"] = ""          # no answer yet
                result["engine"] = "document"
                result["intent"] = "doc_qa"
                return result

            elif disc_decision == "skip":
                # Auto-selected: scope remaining pipeline to these docs
                context_doc_ids = [c["doc_id"] for c in disc_candidates]
                logger.info(
                    "discovery_auto_selected",
                    doc_ids=context_doc_ids,
                )
        # ═══════════════════════════════════════════════════════════════════
```

> **Important**: The `embed_query` import path may differ in your codebase. Search
> for where `query_embedding = await embed_query(query)` or similar is called inside
> `document_query()` and use the same import. If the function is defined locally in
> the engines `__init__.py`, pass it in or replicate the import.

---

## File 3 of 7 — `agent/src/eaip/api/routes/conversations.py`

**Change**: In `generate_stream()`, after the line:

```python
result = await process_query(...)
```

Add handling for the `doc_candidates` result **before** the existing
`response_text = result.get("answer", "")` line:

```python
            # ── Discovery Gate: candidates need user confirmation ──────────
            if result.get("doc_candidates") is not None and not result.get("answer"):
                candidates = result["doc_candidates"]

                # Emit structured candidates event for the frontend card
                yield f"data: {json.dumps({'type': 'doc_candidates', 'data': {'candidates': candidates, 'total_found': len(candidates)}})}\n\n"

                # Emit a human-readable token that gets saved to conversation history
                names_preview = ", ".join(c["title"] for c in candidates[:4])
                ellipsis = "…" if len(candidates) > 4 else ""
                hint_text = (
                    f"I found {len(candidates)} relevant document(s): "
                    f"{names_preview}{ellipsis}. "
                    f"Please select which documents to search and confirm."
                )
                yield f"data: {json.dumps({'type': 'token', 'data': {'text': hint_text}})}\n\n"
                response_text = hint_text
                intent  = result.get("intent", "doc_qa")
                engine  = result.get("engine", "document")
                sources = []

                # Jump straight to saving turn + turn_end — skip all RAG emission
                latency_ms = int((time.time() - start_time) * 1000)

                assistant_turn = ConversationTurn(
                    conversation_id=conversation_id,
                    role="assistant",
                    content=response_text,
                    intent=intent,
                    engine=engine,
                    sources=None,
                    cost_usd=0,
                    latency_ms=latency_ms,
                )
                db.add(assistant_turn)
                db.commit()

                yield f"data: {json.dumps({'type': 'turn_end', 'data': {'turn_id': assistant_turn.id, 'cost_usd': 0, 'latency_ms': latency_ms}})}\n\n"
                return
            # ── End Discovery Gate handling ────────────────────────────────
```

Place this block so it executes before:
```python
response_text = result.get("answer", "")
```

---

## File 4 of 7 — `frontend/src/lib/eaipApi.ts`

### 4a — Add new types near the other response types

```typescript
export interface DocCandidate {
  doc_id: string;
  title: string;
  department: string;
  file_type?: string;
  relevance_score: number;
  match_reason: string;
}
```

### 4b — Add `doc_candidates` to `EaipTurn` interface

Find the `EaipTurn` interface and add:
```typescript
doc_candidates?: DocCandidate[];
```

### 4c — Add `doc_candidates` to the `sendMessage` return type

In the `sendMessage` function signature, add `doc_candidates` to the resolve type:
```typescript
doc_candidates?: DocCandidate[];
```

### 4d — Declare and parse the new event in the stream reader

In `sendMessage`, after the other `let` declarations at the top of the stream
reader block:
```typescript
let doc_candidates: DocCandidate[] | undefined = undefined;
```

In the event switch block, add after the `downloadable_file` branch:
```typescript
} else if (data.type === 'doc_candidates') {
  doc_candidates = data.data.candidates;
}
```

### 4e — Include in the `resolve()` call

Add `doc_candidates` to the object passed to `resolve(...)` at stream end:
```typescript
resolve({ answer, sources, intent, engine, followups, cost_usd, latency_ms,
          turn_id, understood_as, excel_response, database_response,
          downloadable_file, doc_candidates });
```

---

## File 5 of 7 — `frontend/src/stores/chatStore.ts`

### 5a — Add `doc_candidates` to the `EaipTurn` usage in `sendMessage`

Find the `assistantTurn` object construction and add:
```typescript
doc_candidates: response.doc_candidates,
```

No other changes needed.

---

## File 6 of 7 — `frontend/src/components/chat/DocCandidatesCard.tsx`  *(new file)*

Create this file at `frontend/src/components/chat/DocCandidatesCard.tsx`:

```tsx
/**
 * DocCandidatesCard
 *
 * Rendered when the backend returns doc_candidates instead of an answer.
 * Lets the user select which documents to search, then re-submits the
 * original query scoped to the confirmed doc_ids.
 */

import { useState } from 'react';
import { FileText, Search, ChevronDown, ChevronUp } from 'lucide-react';
import type { DocCandidate } from '@/lib/eaipApi';

interface Props {
  candidates: DocCandidate[];
  originalQuery: string;
  onConfirm: (docIds: string[]) => void;
}

export function DocCandidatesCard({ candidates, originalQuery, onConfirm }: Props) {
  const [selected, setSelected] = useState<Set<string>>(
    new Set(candidates.map((c) => c.doc_id))  // all pre-checked
  );
  const [expanded, setExpanded] = useState(true);

  const toggle = (docId: string) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(docId)) {
        next.delete(docId);
      } else {
        next.add(docId);
      }
      return next;
    });
  };

  const handleConfirm = () => {
    const confirmed = [...selected];
    if (confirmed.length === 0) return;
    onConfirm(confirmed);
  };

  const relevancePct = (score: number) => Math.round(score * 100);

  return (
    <div className="mt-3 border border-border rounded-xl overflow-hidden bg-background">
      {/* Header */}
      <button
        className="w-full flex items-center justify-between px-4 py-3 bg-muted/40 hover:bg-muted/60 transition-colors text-left"
        onClick={() => setExpanded((v) => !v)}
      >
        <div className="flex items-center gap-2">
          <Search className="w-4 h-4 text-blue-500 shrink-0" />
          <span className="text-sm font-medium text-foreground">
            Found {candidates.length} relevant document{candidates.length !== 1 ? 's' : ''} — confirm which to search
          </span>
        </div>
        {expanded ? (
          <ChevronUp className="w-4 h-4 text-muted-foreground" />
        ) : (
          <ChevronDown className="w-4 h-4 text-muted-foreground" />
        )}
      </button>

      {expanded && (
        <>
          {/* Document list */}
          <ul className="divide-y divide-border max-h-72 overflow-y-auto">
            {candidates.map((doc) => (
              <li
                key={doc.doc_id}
                className="flex items-start gap-3 px-4 py-3 hover:bg-muted/20 cursor-pointer transition-colors"
                onClick={() => toggle(doc.doc_id)}
              >
                {/* Checkbox */}
                <div
                  className={`mt-0.5 w-4 h-4 rounded border shrink-0 flex items-center justify-center transition-colors ${
                    selected.has(doc.doc_id)
                      ? 'bg-blue-500 border-blue-500'
                      : 'border-border bg-background'
                  }`}
                >
                  {selected.has(doc.doc_id) && (
                    <svg className="w-2.5 h-2.5 text-white" fill="none" viewBox="0 0 12 12">
                      <path d="M2 6l3 3 5-5" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                    </svg>
                  )}
                </div>

                {/* Doc info */}
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <FileText className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                    <span className="text-sm font-medium text-foreground truncate">{doc.title}</span>
                    {doc.department && (
                      <span className="text-xs px-1.5 py-0.5 rounded bg-muted text-muted-foreground shrink-0">
                        {doc.department}
                      </span>
                    )}
                  </div>
                  {/* Relevance bar */}
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="flex-1 h-1 rounded-full bg-muted overflow-hidden">
                      <div
                        className="h-full rounded-full bg-blue-500 transition-all"
                        style={{ width: `${relevancePct(doc.relevance_score)}%` }}
                      />
                    </div>
                    <span className="text-xs text-muted-foreground shrink-0 tabular-nums">
                      {relevancePct(doc.relevance_score)}%
                    </span>
                  </div>
                </div>
              </li>
            ))}
          </ul>

          {/* Footer */}
          <div className="px-4 py-3 flex items-center justify-between gap-3 border-t border-border bg-muted/20">
            <span className="text-xs text-muted-foreground">
              {selected.size} of {candidates.length} selected
            </span>
            <div className="flex items-center gap-2">
              <button
                className="text-xs px-3 py-1.5 rounded-lg border border-border text-muted-foreground hover:bg-muted transition-colors"
                onClick={() =>
                  setSelected(
                    selected.size === candidates.length
                      ? new Set()
                      : new Set(candidates.map((c) => c.doc_id))
                  )
                }
              >
                {selected.size === candidates.length ? 'Deselect all' : 'Select all'}
              </button>
              <button
                disabled={selected.size === 0}
                className="text-xs px-4 py-1.5 rounded-lg bg-blue-500 text-white font-medium hover:bg-blue-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                onClick={handleConfirm}
              >
                Search selected ({selected.size})
              </button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
```

---

## File 7 of 7 — `frontend/src/pages/Chat.tsx`

### 7a — Import the new component

Add to the import block at the top:
```tsx
import { DocCandidatesCard } from '@/components/chat/DocCandidatesCard';
```

### 7b — Render the card inside the assistant turn

Find the section that renders an assistant message. It will contain something like:

```tsx
{turn.role === 'assistant' && (
  <div ...>
    {/* message content */}
  </div>
)}
```

After the main message bubble (but still inside the assistant turn wrapper), add:

```tsx
{turn.role === 'assistant' &&
 turn.doc_candidates &&
 turn.doc_candidates.length > 0 && (
  <DocCandidatesCard
    candidates={turn.doc_candidates}
    originalQuery={
      // the user message that preceded this assistant turn
      turns[turns.indexOf(turn) - 1]?.content ?? ''
    }
    onConfirm={(docIds) => {
      const originalQuery = turns[turns.indexOf(turn) - 1]?.content ?? '';
      sendMessage(originalQuery, { doc_ids: docIds });
    }}
  />
)}
```

> **Note**: `sendMessage` here is from `useChatStore`. Make sure it is destructured
> at the top of the component. The `doc_ids` key maps to `context_doc_ids` in the
> backend via the existing `contextFilters` parameter in `eaipConversationsApi.sendMessage`.
> Verify that `contextFilters.doc_ids` is correctly forwarded to `context_doc_ids`
> in the POST body inside `eaipApi.ts` — it should already be, based on the
> existing implementation.

---

## Testing Checklist

After implementing, verify the following manually:

1. **Query with no selection, 0 relevant docs** → "No matching documents found" message (unchanged).
2. **Query with no selection, 1–3 high-confidence docs (score ≥ 0.70)** → system auto-selects and answers directly with no confirmation card.
3. **Query with no selection, 4–15 matching docs** → confirmation card appears in chat, user can select/deselect, clicking "Search selected" re-submits and returns a proper RAG answer.
4. **Query with docs already selected** → discovery gate is bypassed entirely, existing behaviour unchanged.
5. **"Select all" / "Deselect all" toggle** works on the card.
6. **Clicking a list row** toggles the checkbox for that document.

---

## Key Constants (tune as needed)

All in `document_engine.py`:

| Constant | Default | Meaning |
|---|---|---|
| `DISCOVERY_AUTO_SKIP_MAX_DOCS` | `3` | Max candidates for auto-skip |
| `DISCOVERY_AUTO_SKIP_MIN_SCORE` | `0.70` | Min top score for auto-skip |
| `DISCOVERY_MAX_CANDIDATES` | `15` | Max shown in confirmation card |

In `hybrid_search.py` inside `discover_relevant_documents`:

| Parameter | Default | Meaning |
|---|---|---|
| Qdrant `limit` | `60` | Chunks fetched for doc-level aggregation |
| `top_n` | `15` | Candidates returned (passed from caller) |

---

## What Is NOT Changed

- `scope_resolver.py` — untouched
- `query_router.py` — untouched
- `hybrid_search.py` existing functions — untouched
- `document_engine.py` existing pipeline — untouched when `context_doc_ids` is set
- All test files — untouched
- Qdrant collection schema — untouched (no re-indexing required)
