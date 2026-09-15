# Copilot Prompt: Enhance `query_understanding.py` to Best-in-Class Chat Experience

---

## Context

You are enhancing `agent/src/eaip/core/query_understanding.py` in the EAIP (Enterprise AI Intelligence Platform).

The current file uses a single Haiku LLM call to classify intent, detect output format, resolve pronouns, and enrich queries for retrieval. It has an in-memory cache and keyword-based fallback heuristics.

The goal is to elevate this to the level of Claude, ChatGPT, and GitHub Copilot in terms of conversational intelligence, latency, and user experience.

---

## Best-in-Class Standards Reference

| System | Key Technique | We Should Adopt |
|--------|--------------|-----------------|
| **ChatGPT** | Chain-of-thought reasoning, tool use detection | Multi-step reasoning before classification |
| **Claude** | Constitutional AI, self-critique | Safety guardrails, confidence calibration |
| **GitHub Copilot** | Context-aware code understanding | Multi-source context fusion |
| **Perplexity** | Query decomposition, parallel search | Atomic query splitting |
| **Google Bard** | Grounding with search, fact-checking | Source attribution confidence |
| **Bing Chat** | Intent + entity + slot unified model | Single-call comprehensive extraction |

---

## Enhancement 1 — Streaming Response Support

**What to add:** Implement `stream_understand_query()` as an async generator that yields tokens in real time. The frontend should consume these via SSE or WebSocket so the user sees output immediately.

```python
async def stream_understand_query(
    query: str,
    selected_doc_names: Optional[list[str]] = None,
    department: str = "",
    conversation_history: Optional[list] = None,
) -> AsyncIterator[str]:
    """
    Streaming variant of understand_query.
    Yields response tokens as they arrive from the LLM.
    Use for document summaries, generation, and long answers.
    """
    ...
```

- Use `call_haiku_stream()` (or equivalent streaming API call from `llm_client.py`)
- Downstream engines (document_engine, generate_engine) must also support streaming
- Frontend: connect via `EventSource` (SSE) or WebSocket; display tokens as they arrive

---

## Enhancement 2 — Clarification Request on Low Confidence

**What to add:** When LLM returns `confidence < 0.70`, do not silently route. Instead return a `ClarificationRequest` that the frontend renders as a choice card.

```python
@dataclass
class ClarificationRequest:
    message: str
    options: list[str]
    original_query: str
    suggested_intent: str

# In understand_query():
if result.confidence < 0.70:
    return ClarificationRequest(
        message="I'm not sure what you're looking for. Did you mean:",
        options=["Search Documents", "Analytics Data", "Generate Content", "Web Search"],
        original_query=query,
        suggested_intent=result.intent,
    )
```

- Return type of `understand_query()` becomes `Union[QueryUnderstanding, ClarificationRequest]`
- Frontend must handle both types; render `ClarificationRequest` as a button group
- When user selects an option, re-call `understand_query()` with the resolved intent injected into context

---

## Enhancement 3 — Multi-Intent Detection

**What to add:** Detect compound queries like *"summarize the contract and export as Word"* — two intents in one message.

Add fields to `QueryUnderstanding`:

```python
secondary_intent: Optional[str] = None       # e.g., "export"
secondary_output_format: Optional[str] = None # e.g., "word"
chained: bool = False                          # true when both intents must be executed in sequence
```

Update the LLM system prompt to return:
```json
{
  "secondary_intent": "export|null",
  "secondary_output_format": "word|excel|pdf|null",
  "chained": true
}
```

- Router executes primary intent first, passes result to secondary (e.g., document summary → export to Word)
- Only set `chained=True` when intents are sequential, not parallel

---

## Enhancement 4 — Slot Filling for Incomplete Queries

**What to add:** Detect when a query is actionable but missing required parameters, and ask for them before routing.

```python
@dataclass
class SlotFillRequest:
    message: str            # "Which time period are you interested in?"
    missing_slots: list[str]  # ["time_range", "department"]
    partial_query: str
    intent: str

# LLM prompt addition — add to JSON schema:
# "missing_slots": ["time_range", "department"],
# "slot_prompt": "Which time period and department?"
```

- Return `SlotFillRequest` when `missing_slots` is non-empty
- Frontend renders as a short follow-up text input or dropdown
- Once filled, merge slot values into query and re-call `understand_query()`

**Examples of slots by intent:**
- `analytics`: `time_range`, `department`, `status`
- `generate`: `recipient`, `tone`, `document_type`
- `web`: `jurisdiction`, `date_range`

---

## Enhancement 5 — Persistent Conversation Memory

**What to add:** Replace raw message history with a structured `ConversationMemory` object that summarizes the session.

```python
@dataclass
class ConversationMemory:
    session_id: str
    summary: str              # "User is analyzing HR invoices for Q1 2024"
    active_entities: dict     # {"department": "HR", "period": "Q1 2024", "doc": "contract.pdf"}
    last_intent: str
    last_sub_intent: Optional[str]
    selected_docs: list[str]
    turn_count: int

async def update_memory(
    memory: ConversationMemory,
    query: QueryUnderstanding,
    response_summary: str,
) -> ConversationMemory:
    """Update memory after each turn. Compress if turn_count > 10."""
    ...
```

- Inject `memory.summary` + `memory.active_entities` into the LLM context instead of raw messages
- Compress memory every 10 turns via a separate cheap Haiku call: *"Summarize this conversation in 2 sentences"*
- Store memory in Redis (or SQLite for single-instance deployments) keyed by `session_id`
- Memory prevents context window overflow in long sessions

---

## Enhancement 6 — Proactive Follow-Up Suggestions

**What to add:** After every successful response, generate 2–3 contextual follow-up suggestions.

```python
@dataclass
class ResponseWithSuggestions:
    answer: str
    suggestions: list[str]
    intent_used: str

async def generate_suggestions(
    query: QueryUnderstanding,
    response_summary: str,
    memory: ConversationMemory,
) -> list[str]:
    """
    One cheap Haiku call after the main response.
    Returns 2-3 short follow-up actions relevant to the current result.
    Example: ["Compare with last month", "Export to Excel", "Show by department"]
    """
    ...
```

- Run `generate_suggestions()` as a background task (do not block the main response)
- Frontend renders suggestions as clickable chips below the response
- On click, send suggestion text as the next user message

---

## Enhancement 7 — Semantic Cache (Redis + Vector Store)

**What to add:** Replace the SHA-256 exact-match cache with a two-layer cache:

```
Layer 1: Redis exact-match (current approach, just moved to Redis)
Layer 2: Vector similarity cache — embed query, search pgvector/Qdrant, return if cosine > 0.95
```

```python
async def semantic_cache_lookup(query: str) -> Optional[QueryUnderstanding]:
    vec = await embed_query(query)                         # use text-embedding-3-small or equivalent
    hit = await vector_store.search(vec, threshold=0.95)  # pgvector or Qdrant
    return hit

async def semantic_cache_store(query: str, result: QueryUnderstanding) -> None:
    vec = await embed_query(query)
    await vector_store.upsert(vec, result)
```

- Semantic cache handles paraphrases: *"show me unpaid invoices"* ≈ *"list pending bills"*
- TTL: 1 hour for analytics queries, 24 hours for document queries
- Skip semantic cache for follow-ups (same rule as current cache)

---

## Enhancement 8 — Confidence-Weighted Model Escalation

**What to add:** If Haiku returns low confidence, retry with Sonnet before giving up.

```python
# In understand_query(), after getting LLM result:
if result.confidence < 0.60:
    logger.info("escalating_to_sonnet", query=query[:50], haiku_confidence=result.confidence)
    result = await _call_sonnet_understanding(user_message)  # same prompt, stronger model

if result.confidence < 0.50:
    return ClarificationRequest(...)  # still low after Sonnet — ask user
```

- Sonnet escalation adds ~$0.001 cost and ~500ms latency — only trigger when needed
- Log escalations for monitoring: track escalation rate as a quality metric

---

## Enhancement 9 — Understanding Quality Tracking

**What to add:** Add `UnderstandingQuality` enum to `QueryUnderstanding` for observability and frontend feedback.

```python
from enum import Enum

class UnderstandingQuality(Enum):
    LLM_FULL     = "llm_full"      # confident LLM result (confidence >= 0.70)
    LLM_LOW_CONF = "llm_low"       # LLM result but confidence 0.50–0.70
    ESCALATED    = "escalated"      # Sonnet used after low Haiku confidence
    FALLBACK     = "fallback"       # keyword heuristics used (LLM failed)
    FAILED       = "failed"         # neither LLM nor heuristics worked

# Add to QueryUnderstanding dataclass:
quality: UnderstandingQuality = UnderstandingQuality.LLM_FULL
```

- When `quality == FALLBACK`, show subtle UI indicator: *"I may have misunderstood — did you mean X?"*
- Log quality distribution as a Prometheus/Datadog metric: `eaip.query_understanding.quality`

---

## Enhancement 10 — HyDE for Retrieval (Document Engine Integration)

**What to add:** In the document engine (not in `query_understanding.py` itself), use Hypothetical Document Embedding for RAG queries.

```python
async def hyde_embed(query: QueryUnderstanding) -> list[float]:
    """
    Generate a hypothetical answer to the query, then embed THAT.
    Embedding a plausible answer retrieves better chunks than embedding the question.
    """
    hypothetical = await call_haiku(
        messages=[{
            "role": "user",
            "content": f"Write a short paragraph that would answer: {query.enriched_query}"
        }],
        max_tokens=150,
    )
    return await embed_text(hypothetical)
```

- Only use HyDE for `sub_intent` in `["qa", "extraction", "summary"]`
- Skip HyDE for `is_comparison=True` (both docs need their own embeddings)
- Benchmark: measure retrieval precision with/without HyDE on a test set before enabling in production

---

## Enhancement 11 — Query Decomposition (Perplexity-style)

**What to add:** Complex queries should be broken into atomic sub-queries, executed in parallel, then synthesized.

```python
@dataclass
class DecomposedQuery:
    original: str
    atomic_queries: list[str]       # ["What is the revenue?", "What is the expense?", "Calculate difference"]
    synthesis_strategy: str          # "aggregate", "compare", "sequence"
    requires_synthesis: bool = True

async def decompose_query(query: str) -> DecomposedQuery:
    """
    Detect if query requires decomposition.
    'Compare Q1 and Q2 revenue and show trend' → 3 atomic queries
    """
    prompt = f"""Analyze if this query should be split into simpler sub-queries:
Query: {query}

Return JSON:
{{
    "should_decompose": true/false,
    "atomic_queries": ["query1", "query2"],
    "synthesis_strategy": "aggregate|compare|sequence"
}}"""
    ...
```

**When to decompose:**
- Comparative queries: "compare X and Y"
- Multi-metric queries: "show revenue, expenses, and profit margin"
- Conditional queries: "if revenue > 1M, show breakdown"
- Temporal aggregations: "month-over-month trend for Q1-Q4"

**Execution pattern:**
```python
if decomposed.requires_synthesis:
    results = await asyncio.gather(*[process_query(q) for q in atomic_queries])
    return synthesize(results, decomposed.synthesis_strategy)
```

---

## Enhancement 12 — Chain-of-Thought Intent Reasoning (ChatGPT-style)

**What to add:** Before classifying intent, make the LLM reason through its decision step-by-step.

```python
_COT_SYSTEM_PROMPT = """Before classifying, reason through these steps:

1. **Surface analysis**: What words/phrases indicate the user's goal?
2. **Context check**: Are documents selected? What was the previous topic?
3. **Ambiguity check**: Could this match multiple intents? Which is most likely?
4. **Confidence assessment**: How certain am I? What would make me more certain?

Then provide your classification.

Example:
Query: "how did we do last quarter"
Reasoning:
1. "how did we do" suggests performance metrics
2. "last quarter" is a time period - analytics queries use time filters
3. No document reference, no generation words
4. High confidence this is analytics (95%)
Classification: analytics
"""
```

**Benefits:**
- More accurate intent classification through explicit reasoning
- Better confidence calibration (LLM explains why it's uncertain)
- Easier debugging ("Why did the model think this was web search?")

---

## Enhancement 13 — Negative Examples in Prompt (Constitutional AI)

**What to add:** Include explicit "DON'T classify as X when Y" rules to reduce common errors.

```python
_NEGATIVE_EXAMPLES = """
═══════════════════════════════════════════════════════════════════════════════
COMMON MISTAKES TO AVOID
═══════════════════════════════════════════════════════════════════════════════

❌ WRONG: "summarize" → generate intent
✅ RIGHT: "summarize" with doc selected → document intent (summary)
   Reason: Summarize EXISTING content = document, Create NEW content = generate

❌ WRONG: "create a comparison" → generate intent  
✅ RIGHT: "compare these documents" → document intent (comparison)
   Reason: Comparing existing docs, not creating new content

❌ WRONG: "what's the policy on X" → web intent
✅ RIGHT: "what's the policy on X" → document intent
   Reason: "policy" implies internal documents, not web search

❌ WRONG: "convert to HTML" → generate intent
✅ RIGHT: "convert to HTML" with doc selected → document intent (transform)
   Reason: Transform EXISTING content format, not create new content

❌ WRONG: Short follow-up "why?" → general intent
✅ RIGHT: "why?" after document answer → document intent (follow-up)
   Reason: Continue the document conversation, same topic
"""
```

---

## Enhancement 14 — User Preference Learning (Personalization)

**What to add:** Track user patterns and adjust understanding accordingly.

```python
@dataclass
class UserPreferences:
    user_id: str
    preferred_output_format: str = "text"      # Most common format they request
    typical_intents: dict[str, float] = None   # {"document": 0.6, "analytics": 0.3}
    department_bias: Optional[str] = None       # Usually asks about HR
    verbosity_preference: str = "concise"       # "concise" | "detailed"
    common_entities: list[str] = None           # ["Q1 2024", "invoices", "Acme Corp"]

async def get_user_preferences(user_id: str) -> UserPreferences:
    """Load from Redis/DB, updated after each query."""
    ...

async def update_user_preferences(user_id: str, query: QueryUnderstanding):
    """Update preferences based on this interaction."""
    ...
```

**Usage in understanding:**
```python
prefs = await get_user_preferences(user.user_id)

# Adjust confidence based on user history
if result.intent == prefs.typical_intents.get("most_common"):
    result.confidence = min(result.confidence + 0.1, 1.0)

# Auto-fill department if user always queries one
if not department and prefs.department_bias:
    department = prefs.department_bias
```

---

## Enhancement 15 — Safety & Guardrails Classification

**What to add:** Classify query safety BEFORE processing to reject harmful requests early.

```python
from enum import Enum

class SafetyClassification(Enum):
    SAFE = "safe"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"

@dataclass
class SafetyResult:
    classification: SafetyClassification
    reason: Optional[str] = None
    categories: list[str] = None  # ["pii_request", "unauthorized_access"]

async def classify_safety(query: str, user) -> SafetyResult:
    """
    Fast safety check BEFORE full understanding.
    Uses lightweight model or rules.
    """
    # Rule-based fast checks
    blocked_patterns = [
        r"show me .*password",
        r"bypass .*security",
        r"access .*without permission",
        r"delete all",
    ]
    
    # LLM safety check for edge cases
    safety_prompt = f"""Is this query safe for an enterprise document/analytics system?
Query: {query}
User role: {user.role_level}

Check for:
- Attempts to access unauthorized data
- PII extraction requests
- System manipulation attempts
- Data destruction requests

Return: {{"safe": true/false, "reason": "...", "categories": []}}"""
    ...
```

**Integration point:**
```python
async def understand_query(...):
    # Safety check FIRST
    safety = await classify_safety(query, user)
    if safety.classification == SafetyClassification.BLOCKED:
        return SafetyBlockedResponse(reason=safety.reason)
    
    # Proceed with normal understanding
    ...
```

---

## Enhancement 16 — Query Complexity Scoring

**What to add:** Score query complexity to adjust processing strategy dynamically.

```python
@dataclass
class QueryComplexity:
    score: float              # 0.0 (trivial) to 1.0 (very complex)
    factors: list[str]        # ["multi_entity", "temporal_range", "comparison"]
    recommended_strategy: str # "simple", "decompose", "multi_step"
    estimated_tokens: int     # Approximate output length

def score_complexity(query: str, understanding: QueryUnderstanding) -> QueryComplexity:
    """
    Score query complexity based on linguistic and semantic factors.
    """
    factors = []
    score = 0.0
    
    # Multi-entity queries are complex
    if len(understanding.entities.get("names", [])) > 2:
        factors.append("multi_entity")
        score += 0.2
    
    # Temporal ranges add complexity
    if understanding.entities.get("dates"):
        factors.append("temporal")
        score += 0.15
    
    # Comparison queries need multiple retrievals
    if understanding.is_comparison:
        factors.append("comparison")
        score += 0.25
    
    # Long queries with conjunctions
    if " and " in query.lower() or " then " in query.lower():
        factors.append("compound")
        score += 0.2
    
    # Aggregation keywords
    if any(w in query.lower() for w in ["total", "average", "sum", "count", "trend"]):
        factors.append("aggregation")
        score += 0.15
    
    # Determine strategy
    if score < 0.3:
        strategy = "simple"
    elif score < 0.6:
        strategy = "standard"
    else:
        strategy = "decompose"
    
    return QueryComplexity(
        score=min(score, 1.0),
        factors=factors,
        recommended_strategy=strategy,
        estimated_tokens=int(200 + score * 800)
    )
```

**Usage:**
```python
complexity = score_complexity(query, understanding)
if complexity.recommended_strategy == "decompose":
    return await handle_complex_query(query, understanding)
```

---

## Enhancement 17 — Temporal Reasoning (Time-Aware Understanding)

**What to add:** Intelligent handling of relative time expressions.

```python
from datetime import datetime, timedelta

@dataclass
class TemporalContext:
    reference_date: datetime          # "now" for the query
    absolute_start: Optional[datetime]
    absolute_end: Optional[datetime]
    granularity: str                  # "day", "week", "month", "quarter", "year"
    is_relative: bool
    original_expression: str          # "last quarter", "this month"

def resolve_temporal(expression: str, reference: datetime = None) -> TemporalContext:
    """
    Convert relative time expressions to absolute ranges.
    'last quarter' on 2024-06-15 → 2024-01-01 to 2024-03-31
    """
    reference = reference or datetime.now()
    expression = expression.lower()
    
    mappings = {
        "today": (reference.replace(hour=0, minute=0), reference),
        "yesterday": (reference - timedelta(days=1), reference - timedelta(days=1)),
        "this week": _get_week_range(reference),
        "last week": _get_week_range(reference - timedelta(weeks=1)),
        "this month": _get_month_range(reference),
        "last month": _get_month_range(reference, offset=-1),
        "this quarter": _get_quarter_range(reference),
        "last quarter": _get_quarter_range(reference, offset=-1),
        "this year": _get_year_range(reference),
        "last year": _get_year_range(reference, offset=-1),
        "ytd": (datetime(reference.year, 1, 1), reference),
        "mtd": (reference.replace(day=1), reference),
    }
    ...
```

**Add to QueryUnderstanding:**
```python
temporal_context: Optional[TemporalContext] = None
```

---

## Enhancement 18 — Ambiguity Detection & Disambiguation

**What to add:** Detect ambiguous queries and ask for clarification intelligently.

```python
@dataclass
class AmbiguityDetection:
    is_ambiguous: bool
    ambiguity_type: str           # "entity", "intent", "scope", "temporal"
    competing_interpretations: list[dict]
    clarification_question: str
    default_interpretation: str   # Best guess if user doesn't clarify

async def detect_ambiguity(query: str, understanding: QueryUnderstanding) -> AmbiguityDetection:
    """
    Detect if query has multiple valid interpretations.
    """
    prompt = f"""Analyze this query for ambiguity:
Query: {query}
Initial understanding: {understanding.intent} - {understanding.sub_intent}

Check for:
1. Entity ambiguity: "the document" when multiple docs selected
2. Intent ambiguity: could be asking for different things
3. Scope ambiguity: "show invoices" - all? filtered? which period?
4. Temporal ambiguity: "recent" - last week? month? year?

Return JSON:
{{
    "is_ambiguous": true/false,
    "ambiguity_type": "entity|intent|scope|temporal|none",
    "interpretations": [
        {{"interpretation": "...", "confidence": 0.6}},
        {{"interpretation": "...", "confidence": 0.4}}
    ],
    "clarification_question": "Did you mean X or Y?",
    "default_interpretation": "..."
}}"""
    ...
```

**Example ambiguity handling:**
```
Query: "summarize this"
→ Multiple documents selected
→ AmbiguityDetection:
    is_ambiguous: true
    ambiguity_type: "entity"
    clarification_question: "Which document would you like me to summarize? You have 3 selected."
    options: ["Contract.pdf", "Policy.docx", "All three together"]
```

---

## Enhancement 19 — Self-Consistency Checking (Multiple Inference)

**What to add:** For critical decisions, run multiple inferences and check consistency.

```python
async def understand_with_self_consistency(
    query: str,
    num_samples: int = 3,
    **kwargs
) -> QueryUnderstanding:
    """
    Run understanding N times with temperature variation.
    Return the most consistent result.
    """
    results = await asyncio.gather(*[
        _single_understanding(query, temperature=0.3 + i*0.2, **kwargs)
        for i in range(num_samples)
    ])
    
    # Find consensus intent
    intent_votes = Counter(r.intent for r in results)
    consensus_intent = intent_votes.most_common(1)[0][0]
    
    # Average confidence
    matching_results = [r for r in results if r.intent == consensus_intent]
    avg_confidence = sum(r.confidence for r in matching_results) / len(matching_results)
    
    # Boost confidence if unanimous, reduce if split
    if len(matching_results) == num_samples:
        avg_confidence = min(avg_confidence + 0.1, 1.0)  # Unanimous boost
    elif len(matching_results) < num_samples / 2:
        avg_confidence = max(avg_confidence - 0.2, 0.3)  # Disagreement penalty
    
    return matching_results[0]._replace(confidence=avg_confidence)
```

**Usage:** Enable for high-stakes queries or when initial confidence is 0.5-0.7.

---

## Enhancement 20 — Real-Time Feedback Loop

**What to add:** Learn from user corrections in real-time.

```python
@dataclass
class QueryFeedback:
    query_id: str
    original_understanding: QueryUnderstanding
    user_correction: Optional[str]       # "This should have been analytics"
    was_helpful: bool
    correction_applied: bool

async def record_feedback(feedback: QueryFeedback):
    """Store feedback for model improvement."""
    await db.execute("""
        INSERT INTO query_feedback (query_id, original_intent, corrected_intent, helpful, timestamp)
        VALUES (?, ?, ?, ?, ?)
    """, ...)

async def apply_feedback_learning():
    """
    Periodically analyze feedback to identify patterns.
    Add to negative examples or adjust prompts.
    """
    # Find queries where user corrected intent
    corrections = await db.fetch("""
        SELECT original_intent, corrected_intent, query_text, COUNT(*) as count
        FROM query_feedback
        WHERE corrected_intent IS NOT NULL
        GROUP BY original_intent, corrected_intent
        HAVING COUNT(*) > 5
    """)
    
    # Generate new negative examples from patterns
    for pattern in corrections:
        add_to_negative_examples(
            wrong=pattern.original_intent,
            right=pattern.corrected_intent,
            example=pattern.query_text
        )
```

---

## Implementation Sequence (Recommended)

### Phase 1: Core Intelligence (Week 1-2)

| Priority | Enhancement | Impact | Effort | Dependency |
|----------|-------------|--------|--------|------------|
| 1 | **Streaming** | Perceived latency — biggest UX win | Medium | llm_client.py |
| 2 | **Clarification on low confidence** | Prevents silent wrong answers | Low | Frontend |
| 3 | **Negative examples in prompt** | Reduces common misclassifications | Low | None |
| 4 | **Chain-of-thought reasoning** | Better accuracy + debugging | Low | None |

### Phase 2: Conversation Intelligence (Week 3-4)

| Priority | Enhancement | Impact | Effort | Dependency |
|----------|-------------|--------|--------|------------|
| 5 | **Conversation memory** | Coherent multi-turn sessions | Medium | Redis |
| 6 | **Proactive suggestions** | Drives follow-on engagement | Low | Phase 1 |
| 7 | **Temporal reasoning** | Time-aware analytics queries | Medium | None |
| 8 | **Slot filling** | Reduces incomplete query failures | Medium | Frontend |

### Phase 3: Advanced Understanding (Week 5-6)

| Priority | Enhancement | Impact | Effort | Dependency |
|----------|-------------|--------|--------|------------|
| 9 | **Query decomposition** | Complex query handling | High | Phase 2 |
| 10 | **Multi-intent detection** | Power user queries | Medium | Router |
| 11 | **Ambiguity detection** | Intelligent clarification | Medium | Phase 2 |
| 12 | **Query complexity scoring** | Adaptive processing | Low | None |

### Phase 4: Optimization & Learning (Week 7-8)

| Priority | Enhancement | Impact | Effort | Dependency |
|----------|-------------|--------|--------|------------|
| 13 | **Semantic cache** | Scalability + paraphrase hits | High | Qdrant |
| 14 | **Model escalation** | Quality ceiling | Low | None |
| 15 | **Self-consistency checking** | Critical query accuracy | Medium | Phase 1 |
| 16 | **HyDE for retrieval** | RAG precision | Medium | document_engine |

### Phase 5: Personalization & Safety (Week 9-10)

| Priority | Enhancement | Impact | Effort | Dependency |
|----------|-------------|--------|--------|------------|
| 17 | **User preference learning** | Personalized experience | Medium | Redis |
| 18 | **Safety guardrails** | Enterprise compliance | High | None |
| 19 | **Quality tracking** | Observability | Low | Monitoring |
| 20 | **Feedback loop** | Continuous improvement | Medium | Database |

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         Query Understanding Pipeline                          │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                               │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐    ┌──────────┐              │
│  │  Safety  │───►│ Semantic │───►│   LLM    │───►│ Validate │              │
│  │  Check   │    │  Cache   │    │ Classify │    │ & Enrich │              │
│  └──────────┘    └──────────┘    └──────────┘    └──────────┘              │
│       │               │               │               │                     │
│       ▼               ▼               ▼               ▼                     │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐    ┌──────────┐              │
│  │  Block   │    │  Cache   │    │  Chain   │    │ Ambiguity│              │
│  │  Query   │    │   Hit    │    │   of     │    │  Detect  │              │
│  │          │    │  Return  │    │ Thought  │    │          │              │
│  └──────────┘    └──────────┘    └──────────┘    └──────────┘              │
│                                       │               │                     │
│                                       ▼               ▼                     │
│                              ┌────────────────────────────┐                 │
│                              │     Confidence Check       │                 │
│                              │ ┌────────┐ ┌────────────┐  │                 │
│                              │ │ < 0.5  │ │ 0.5 - 0.7  │  │                 │
│                              │ │Escalate│ │ Clarify?   │  │                 │
│                              │ └────────┘ └────────────┘  │                 │
│                              └────────────────────────────┘                 │
│                                       │                                     │
│                                       ▼                                     │
│                              ┌────────────────────────────┐                 │
│                              │    Post-Processing         │                 │
│                              │ • Slot filling check       │                 │
│                              │ • Complexity scoring       │                 │
│                              │ • Temporal resolution      │                 │
│                              │ • Query decomposition      │                 │
│                              │ • Multi-intent detection   │                 │
│                              └────────────────────────────┘                 │
│                                       │                                     │
│                                       ▼                                     │
│                              ┌────────────────────────────┐                 │
│                              │   QueryUnderstanding       │                 │
│                              │   or ClarificationRequest  │                 │
│                              │   or SlotFillRequest       │                 │
│                              └────────────────────────────┘                 │
│                                                                               │
└─────────────────────────────────────────────────────────────────────────────┘
```

---

## Best Practices Checklist

### Prompt Engineering
- [ ] Use chain-of-thought prompting for reasoning transparency
- [ ] Include 10+ positive examples covering all intents
- [ ] Include 10+ negative examples showing common mistakes
- [ ] Add temperature variation (0.3-0.7) based on query complexity
- [ ] Use JSON mode for structured output parsing

### Caching Strategy
- [ ] Exact-match cache (Redis) with 1-hour TTL
- [ ] Semantic cache (Qdrant) with 0.95 similarity threshold
- [ ] Skip cache for follow-up queries (context-dependent)
- [ ] Invalidate cache on system prompt changes

### Confidence Calibration
- [ ] Train on user feedback to calibrate confidence scores
- [ ] Use self-consistency for critical queries (confidence 0.5-0.7)
- [ ] Model escalation (Haiku → Sonnet) for low confidence
- [ ] Track confidence-vs-accuracy metrics

### Error Handling
- [ ] Graceful fallback to keyword heuristics when LLM fails
- [ ] Rate limiting with circuit breaker pattern
- [ ] Timeout handling with partial results
- [ ] Structured error responses for frontend handling

### Observability
- [ ] Log all understanding results with query_id
- [ ] Track intent distribution metrics
- [ ] Monitor confidence score distribution
- [ ] Alert on escalation rate > 10%
- [ ] Dashboard for query patterns and failures

---

## Files to Modify

| File | Change |
|------|--------|
| `query_understanding.py` | Add datatypes: `ClarificationRequest`, `SlotFillRequest`, `QueryComplexity`, `TemporalContext`, `AmbiguityDetection`. Add functions: `stream_understand_query()`, `decompose_query()`, `detect_ambiguity()`, `score_complexity()`. Add quality enum, escalation logic, chain-of-thought prompting, negative examples. |
| `llm_client.py` | Add `call_haiku_stream()`, `call_sonnet()`, `embed_query()`. Add self-consistency helpers. |
| `document_engine.py` | Integrate HyDE, consume streaming, handle decomposed queries |
| `engines/__init__.py` | Handle `Union[QueryUnderstanding, ClarificationRequest, SlotFillRequest]` routing. Add complexity-based processing. |
| `conversation_memory.py` (new) | `ConversationMemory` dataclass, `update_memory()`, memory compression, Redis storage |
| `suggestion_engine.py` (new) | `generate_suggestions()` background task, context-aware chip generation |
| `temporal_resolver.py` (new) | `resolve_temporal()`, date range calculations, relative time parsing |
| `safety_classifier.py` (new) | `classify_safety()`, guardrails patterns, safety blocking |
| `user_preferences.py` (new) | `UserPreferences` storage, learning from query patterns |
| `query_feedback.py` (new) | Feedback recording, pattern analysis, prompt improvement |
| `semantic_cache.py` (new) | Vector-based cache lookup/store, similarity threshold tuning |
| Frontend files | WebSocket/SSE handler, clarification card renderer, suggestion chips, slot-fill forms |

---

## Metrics & KPIs

| Metric | Target | How to Measure |
|--------|--------|----------------|
| **Intent Accuracy** | > 95% | User corrections / total queries |
| **Confidence Calibration** | ±5% | Actual accuracy at each confidence level |
| **Escalation Rate** | < 10% | Sonnet calls / total queries |
| **Cache Hit Rate** | > 40% | (Exact + Semantic hits) / total queries |
| **Clarification Rate** | < 5% | Clarification requests / total queries |
| **Avg Latency** | < 300ms | P95 time for understanding (cached) |
| **User Satisfaction** | > 4.5/5 | Feedback ratings |

---

## Testing Strategy

### Unit Tests
```python
# test_query_understanding.py
def test_intent_classification():
    """Test each intent type with 5+ examples."""
    
def test_negative_examples():
    """Verify negative examples don't get misclassified."""
    
def test_confidence_calibration():
    """Check confidence scores match accuracy."""
    
def test_temporal_resolution():
    """Verify date range calculations."""
    
def test_ambiguity_detection():
    """Test ambiguous query identification."""
```

### Integration Tests
```python
def test_end_to_end_streaming():
    """Test full streaming pipeline."""
    
def test_clarification_flow():
    """Test low-confidence → clarification → re-route."""
    
def test_slot_filling_flow():
    """Test incomplete query → slot fill → complete."""
    
def test_decomposition_synthesis():
    """Test complex query decomposition and result synthesis."""
```

### Benchmark Tests
```python
def test_latency_p95():
    """Ensure P95 latency < 500ms."""
    
def test_cache_effectiveness():
    """Measure cache hit rates on production queries."""
    
def test_hyde_retrieval_precision():
    """Compare retrieval with/without HyDE."""
```

---

## Example Interactions

### Example 1: Low Confidence → Clarification
```
User: "get me that thing from yesterday"

Understanding:
  confidence: 0.35
  intent: general (uncertain)

Response: ClarificationRequest
  message: "I'm not sure what you're looking for. Did you mean:"
  options: ["Search Documents", "Analytics Data", "Download a File"]

User clicks: "Analytics Data"

Re-process with intent hint → Returns analytics data
```

### Example 2: Slot Filling
```
User: "show me the revenue"

Understanding:
  intent: analytics
  confidence: 0.85
  missing_slots: ["time_range"]

Response: SlotFillRequest
  message: "For which time period?"
  options: ["This Month", "Last Quarter", "Year to Date", "Custom Range"]

User: "Last Quarter"

Re-process with time_range="Q1 2024" → Returns revenue data
```

### Example 3: Query Decomposition
```
User: "Compare Q1 and Q2 revenue by department and show monthly trend"

Decomposition:
  atomic_queries: [
    "Get Q1 revenue by department",
    "Get Q2 revenue by department",
    "Calculate Q1 vs Q2 difference by department",
    "Get monthly revenue trend Q1-Q2"
  ]
  synthesis_strategy: "compare"

Execution: Run all 4 in parallel, synthesize into comparison table with trend chart
```

### Example 4: Ambiguity Detection
```
User: "summarize this" (3 documents selected)

Ambiguity:
  is_ambiguous: true
  type: "entity"
  clarification: "Which document would you like me to summarize?"
  options: ["Contract.pdf", "Policy.docx", "Manual.pdf", "All three together"]

User: "All three together"

Re-process → Returns combined summary
```

---

## References

- [OpenAI GPT Best Practices](https://platform.openai.com/docs/guides/prompt-engineering)
- [Anthropic Constitutional AI](https://www.anthropic.com/index/constitutional-ai-harmlessness-from-ai-feedback)
- [Google REALM/RAG Paper](https://arxiv.org/abs/2002.08909)
- [HyDE: Hypothetical Document Embeddings](https://arxiv.org/abs/2212.10496)
- [Chain-of-Thought Prompting](https://arxiv.org/abs/2201.11903)
- [Self-Consistency Improves CoT](https://arxiv.org/abs/2203.11171)
- [Perplexity Query Decomposition](https://blog.perplexity.ai/)
