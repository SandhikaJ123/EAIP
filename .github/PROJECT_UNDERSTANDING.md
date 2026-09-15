---
applyTo: "**"
---

# EAIP Project Understanding Guide

> Enterprise AI Intelligence Platform - Zero-Hallucination Documentation

This document provides accurate, verified information about the EAIP codebase to help developers understand the system architecture and contribute effectively.

---

## 🎯 Project Vision & Standards

### Mission Statement

Build an **enterprise-grade, robust chat interface** that assists ALL department users with queries answered using **actual data without any hallucination**. The system must handle a **massive volume of documents in multiple formats** while delivering response quality **equivalent to ChatGPT, Claude, and GitHub Copilot**.

### Core Principles

| Principle | Description | Implementation |
|-----------|-------------|----------------|
| **Zero Hallucination** | Every response must be grounded in actual document content | Grounding checks, citation requirements, confidence scoring |
| **Enterprise Scale** | Support thousands of documents across all departments | Efficient indexing, horizontal scaling, caching |
| **Premium Quality** | Responses match ChatGPT/Claude/Copilot standards | LLM synthesis, natural language, structured outputs |
| **Backward Compatible** | New features must NEVER break existing functionality | Comprehensive testing, feature flags, gradual rollouts |
| **Enhancement Focus** | Every change improves existing capabilities | Iterative refinement, performance metrics |

---

## ⚠️ MANDATORY Development Standards

### Before ANY Code Change

```
┌─────────────────────────────────────────────────────────────────┐
│ CHECKLIST: Required Before Every Implementation                 │
├─────────────────────────────────────────────────────────────────┤
│ □ Does this affect existing features? Test them first.         │
│ □ Is this an ENHANCEMENT of existing functionality?            │
│ □ Will responses remain grounded in actual data?               │
│ □ Does it maintain ChatGPT/Claude quality standards?           │
│ □ Are all edge cases handled (empty results, errors, etc.)?    │
│ □ Is backward compatibility preserved?                          │
│ □ Are existing tests still passing?                             │
│ □ Is the change logged for debugging?                           │
└─────────────────────────────────────────────────────────────────┘
```

### Quality Standards (Match ChatGPT/Claude/Copilot)

1. **Response Quality**
   - Natural, conversational language
   - Structured formatting (headers, bullets, tables when appropriate)
   - Clear citations to source documents
   - Confidence indicators when uncertain
   - Graceful handling of "I don't know" scenarios

2. **Accuracy Requirements**
   - NEVER generate information not in source documents
   - ALWAYS cite sources with document name and section
   - Include confidence scores for transparency
   - Flag low-confidence responses explicitly
   - Validate answers against retrieved chunks

3. **Performance Standards**
   - Response time < 5 seconds for simple queries
   - Response time < 15 seconds for complex multi-document queries
   - Support 100+ concurrent users
   - Handle documents up to 50MB

4. **Error Handling**
   - Never expose technical errors to users
   - Provide helpful fallback responses
   - Log all errors for debugging
   - Graceful degradation when services unavailable

### Backward Compatibility Rules

```python
# ❌ WRONG: Breaking change without fallback
def search(query: str, new_required_param: str):  # Breaks existing callers
    ...

# ✅ CORRECT: Backward compatible with default
def search(query: str, new_optional_param: str = None):  # Existing code works
    if new_optional_param:
        # Enhanced behavior
    else:
        # Original behavior preserved
    ...
```

**Rules:**
1. New parameters MUST have defaults
2. Existing function signatures MUST remain valid
3. Return types MUST be compatible or extended (never reduced)
4. Database migrations MUST be additive (no column drops without migration path)
5. API endpoints MUST maintain existing response structure

### Enhancement-First Development

Every code change should answer: **"How does this make the existing feature BETTER?"**

| Change Type | Wrong Approach | Right Approach |
|-------------|----------------|----------------|
| New search feature | Replace existing search | Add as option, keep existing as default |
| New response format | Remove old format | Add new format, support both |
| Performance fix | Rewrite entire module | Optimize hot paths, keep interfaces |
| Bug fix | Change behavior globally | Fix bug, add tests for original behavior |

---

## 📊 Document Support Matrix

### Supported Formats

| Format | Engine | Features | Max Size |
|--------|--------|----------|----------|
| PDF | Document Engine (RAG) | Full text, images, tables | 50MB |
| DOCX | Document Engine (RAG) | Full text, formatting | 50MB |
| XLSX/XLS | Excel Query Engine | Structured queries, aggregations | 50MB |
| CSV | Excel Query Engine | Data analysis, filtering | 50MB |
| TXT/MD | Document Engine (RAG) | Full text search | 50MB |
| PPTX | Document Engine (RAG) | Slide content | 50MB |

### Scale Requirements

- **Document Volume:** 10,000+ documents per department
- **Total System:** 100,000+ documents across all departments
- **Concurrent Users:** 100+ simultaneous queries
- **Response Time:** < 5s (simple), < 15s (complex)

---

## 🛡️ Anti-Hallucination Architecture

### Multi-Layer Verification

```
User Query
    ↓
┌─────────────────────────────────────────────┐
│ Layer 1: Query Understanding                │
│ - Extract EXPLICIT entities only            │
│ - Never assume or infer missing info        │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 2: Document Discovery                 │
│ - Require exact identifier match for IDs   │
│ - Score-based filtering (min 0.35)          │
│ - Department/access level enforcement       │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 3: Chunk Retrieval                    │
│ - Hybrid search (vector + BM25)             │
│ - Reranking for relevance                   │
│ - Maximum chunk limit per response          │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 4: Answer Synthesis                   │
│ - LLM generates from chunks ONLY            │
│ - System prompt enforces grounding          │
│ - Citation requirement in prompt            │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 5: Grounding Verification             │
│ - Check answer against source chunks        │
│ - Confidence scoring                        │
│ - Hallucination detection                   │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 6: Response Delivery                  │
│ - Include citations                         │
│ - Show confidence indicator                 │
│ - Flag uncertainties                        │
└─────────────────────────────────────────────┘
```

### Grounding Prompts (Actual System Prompts Used)

```python
# From core/document_engine.py - THESE ARE ENFORCED
GROUNDING_RULES = """
You MUST follow these rules:
1. ONLY use information from the provided context
2. If the answer is not in the context, say "I don't have information about this"
3. ALWAYS cite sources using [Source: document_name]
4. NEVER make up facts, dates, numbers, or names
5. If uncertain, express uncertainty clearly
6. Do not extrapolate beyond what is explicitly stated
"""
```

---

## Quick Reference

| What | Where | Command |
|------|-------|---------|
| Backend Entry | `run_eaip.py` | `python run_eaip.py` |
| API Server | Port 8000 | `uvicorn agent.src.eaip.api.main:app --reload --port 8000` |
| Frontend | Port 5899 | `cd frontend && npm run dev` |
| API Docs | `/api/docs` | http://localhost:8000/api/docs |
| Database Seed | `scripts/seed_db.py` | `python -m agent.src.eaip.scripts.seed_db` |

**Demo Login:** `admin@eaip.com` / `eaip2024`

---

| What | Where | Command |
|------|-------|---------|
| Backend Entry | `run_eaip.py` | `python run_eaip.py` |
| API Server | Port 8000 | `uvicorn agent.src.eaip.api.main:app --reload --port 8000` |
| Frontend | Port 5899 | `cd frontend && npm run dev` |
| API Docs | `/api/docs` | http://localhost:8000/api/docs |
| Database Seed | `scripts/seed_db.py` | `python -m agent.src.eaip.scripts.seed_db` |

**Demo Login:** `admin@eaip.com` / `eaip2024`

---

## System Architecture

### Request Flow

```
User Query
    ↓
┌─────────────────────────────────────────────┐
│ API Layer (agent/src/eaip/api/)             │
│ routes/query.py or routes/conversations.py  │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Query Understanding (core/query_understanding.py) │
│ - LLM extracts intent, entities, format     │
│ - Returns QueryUnderstanding dataclass      │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Engine Router (engines/__init__.py)         │
│ - Routes based on: document, database,      │
│   analytics, excel, generation intent       │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Specialized Engine                          │
│ - document_engine.py (RAG)                  │
│ - excel_query_engine.py (structured data)   │
│ - database_engine.py (NL2SQL)               │
│ - analytics_engine.py (charts/KPIs)         │
│ - generation_engine.py (content gen)        │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Response Synthesis                          │
│ - Citations, confidence scoring             │
│ - Streaming via SSE                         │
└─────────────────────────────────────────────┘
```

---

## Core Modules (Verified Locations)

### 1. Query Understanding
**File:** `agent/src/eaip/core/query_understanding.py`

**Purpose:** LLM-powered intent extraction (replaces 100+ regex patterns)

**Key Function:**
```python
async def analyze_query(
    query: str,
    conversation_context: list,
    user_departments: list[str],
) -> QueryUnderstanding
```

**Returns:**
- `primary_intent`: document | analytics | generate | database | excel
- `sub_intent`: filter | aggregate | trend | lookup | comparison | etc.
- `output_format`: text | excel | chart | pdf | word
- `entities`: dict of extracted entities (dates, amounts, names)
- `is_followup`: bool indicating follow-up question

---

### 2. Hybrid Search
**File:** `agent/src/eaip/core/hybrid_search.py`

**Purpose:** Combines vector similarity + BM25 keyword search with Reciprocal Rank Fusion

**Key Functions:**
```python
# Document discovery (metadata + embedding search)
async def discover_relevant_documents(
    query: str,
    query_embedding: list[float],
    db: Session,
    department_filter: list[str],
    access_level_filter: list[int],
    top_n: int = 15,
    min_score: float = 0.35,
) -> list[dict]

# Chunk-level search with RRF fusion
async def hybrid_search_with_fusion(
    query: str,
    query_embedding: list[float],
    doc_ids: list[str],
    top_k: int = 10,
) -> list[dict]
```

**Search Parameters (from code):**
- Vector weight: 35%
- Metadata weight: 65%
- BM25 K1: 1.5
- BM25 B: 0.75
- Gap ratio: 3.0

---

### 3. LLM Client
**File:** `agent/src/eaip/core/llm_client.py`

**Providers (in priority order):**
1. Anthropic Claude (primary)
2. GitHub Models (fallback)
3. Ollama (local fallback)

**Key Functions:**
```python
async def call_sonnet(messages: list[LLMMessage], max_tokens: int) -> tuple[str, dict]
async def call_haiku(messages: list[LLMMessage], max_tokens: int) -> tuple[str, dict]
```

---

### 4. Engine Router
**File:** `agent/src/eaip/engines/__init__.py`

**Routing Logic:**
1. Check for explicit Excel file selection → Excel Engine
2. Check for database connection → Database Engine
3. Check intent classification → Route to appropriate engine
4. Default → Document Engine (RAG)

---

### 5. Document Engine
**File:** `agent/src/eaip/engines/document_engine.py`

**Pipeline:**
1. Discovery Gate - find relevant documents
2. Chunk Retrieval - get text chunks via hybrid search
3. Reranking - sort by relevance
4. Synthesis - LLM generates answer with citations
5. Grounding Check - verify answer is supported by sources

---

### 6. Excel Query Engine
**File:** `agent/src/eaip/engines/excel_query_engine.py`

**Intents Supported:**
- `AGGREGATE`: count, sum, average, min, max
- `FILTER`: show rows where condition
- `TREND`: time-based patterns
- `COMPARISON`: compare categories
- `LOOKUP`: specific record by ID
- `DURATION`: time/SLA calculations
- `GENERAL`: fallback RAG

**Note:** Excel files are NOT indexed as text chunks in Qdrant. They're processed directly via pandas.

---

### 7. Database Engine
**File:** `agent/src/eaip/engines/database_engine.py`

**NL2SQL Pipeline:**
1. Schema discovery from connected database
2. Intent classification
3. Entity extraction with semantic mapping
4. SQL generation with safety validation
5. Query execution (60s timeout)
6. Result formatting

---

## Database Models

**File:** `agent/src/eaip/db/models.py`

### User
```python
class User(Base):
    id: int                    # Primary key
    email: str                 # Unique
    hashed_password: str
    display_name: str
    department: str            # Department scope
    role_level: int            # 1-5 (User to SuperAdmin)
    access_level: int          # 1-4 (Public to Restricted)
    is_active: bool
```

### Document
```python
class Document(Base):
    doc_id: str                # UUID primary key
    name: str                  # Display name
    file_path: str             # Storage location
    file_type: str             # pdf, docx, xlsx, csv
    department: str            # Department scope
    access_level: int          # 1-4
    status: str                # pending, indexed, failed
    chunk_count: int           # Number of chunks in Qdrant
    cached_summary: str        # LLM-generated summary
```

### Conversation
```python
class Conversation(Base):
    id: str                    # UUID
    user_id: int               # FK to User
    title: str                 # Auto-generated
    context_doc_ids: list[str] # JSON array
```

### ConversationTurn
```python
class ConversationTurn(Base):
    id: str                    # UUID
    conversation_id: str       # FK to Conversation
    role: str                  # user, assistant
    content: str               # Message text
    metadata: dict             # engine, sources, confidence
```

---

## API Endpoints

**Base:** `agent/src/eaip/api/routes/`

### Authentication (`auth.py`)
| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/auth/login` | JWT login |
| POST | `/api/auth/logout` | Invalidate token |
| POST | `/api/auth/refresh` | Refresh access token |

### Query (`query.py`)
| Method | Endpoint | Purpose |
|--------|----------|---------|
| POST | `/api/query` | Stateless query |

### Conversations (`conversations.py`)
| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/api/conversations` | List user's conversations |
| POST | `/api/conversations` | Create conversation |
| POST | `/api/conversations/{id}/messages` | Send message (SSE streaming) |
| DELETE | `/api/conversations/{id}` | Delete conversation |

### Documents (`documents.py`)
| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/api/documents` | List documents |
| POST | `/api/documents/upload` | Upload (50MB limit) |
| DELETE | `/api/documents/{doc_id}` | Delete document |
| GET | `/api/documents/{doc_id}/download` | Download file |

### Database Sources (`db_sources.py`)
| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/api/db-sources/connections` | List DB connections |
| POST | `/api/db-sources/connections` | Add connection |
| DELETE | `/api/db-sources/connections/{id}` | Remove connection |

---

## Configuration

**File:** `agent/src/eaip/config.py`

### Required Environment Variables
```env
# Security (MUST change in production)
JWT_SECRET_KEY=your-secret-key

# Database
EAIP_DATABASE_URL=sqlite:///./eaip.db

# Vector Store
QDRANT_URL=http://localhost:6333
QDRANT_COLLECTION_NAME=eaip_documents

# LLM (at least one required)
ANTHROPIC_API_KEY=sk-ant-...
GITHUB_TOKEN=ghp_...
OLLAMA_HOST=http://localhost:11434
```

### Default Values (from config.py)
```python
chunk_size = 512
chunk_overlap = 50
top_k = 10
embedding_model = "nomic-embed-text"
access_token_expire_minutes = 480
```

---

## Document Ingestion Pipeline

**Files:**
- `services/ingestion_service.py`
- `services/indexing_service.py`

**Flow:**
1. **Upload** → Save to `data/uploads/{department}/`
2. **Extract** → pypdfium2 (PDF), python-docx (DOCX), openpyxl (XLSX)
3. **Summarize** → LLM generates summary (cached in Document.cached_summary)
4. **Chunk** → Split into 512-token pieces with 50-token overlap
5. **Embed** → Generate embeddings via configured provider
6. **Index** → Store in Qdrant with metadata payload

---

## Search Behavior

### Identifier Detection
**File:** `agent/src/eaip/core/hybrid_search.py`

When query contains identifiers (e.g., `CRDC1402960`):
1. Extract identifiers using regex patterns
2. Search Qdrant chunks for exact match
3. If not found in Qdrant, search Excel files directly
4. Return only documents containing the identifier

### Scoring
```
Combined Score = 0.65 × metadata_score + 0.35 × vector_score
```

Minimum threshold: 0.35

---

## Access Control

### Role Levels
| Level | Role | Permissions |
|-------|------|-------------|
| 1 | User | Query own department |
| 2 | Developer | Query + debug access |
| 3 | Manager | Query + team analytics |
| 4 | Admin | Department admin |
| 5 | SuperAdmin | Full system access |

### Access Levels (Documents)
| Level | Name | Visibility |
|-------|------|------------|
| 1 | Public | All users |
| 2 | Internal | Authenticated users |
| 3 | Confidential | Department + managers |
| 4 | Restricted | C-suite only |

---

## Rate Limiting

**Configured in:** `api/main.py`

- `/api/query`: 60 requests per minute per user
- `/api/conversations`: 60 requests per minute per user

---

## Caching

**Redis-based semantic cache:**
- Exact match threshold: 0.94
- Partial match threshold: 0.85
- TTL: 15 minutes (queries), 1 hour (analytics)

---

## Testing

```bash
# Run all tests
pytest

# With coverage
pytest --cov=agent/src/eaip

# Specific test
pytest tests/test_hybrid_search.py -v
```

---

## Common Development Tasks

### Add New Engine
1. Create `engines/new_engine.py`
2. Register intent in `core/query_understanding.py`
3. Add routing logic in `engines/__init__.py`
4. Write tests in `tests/test_new_engine.py`

### Add New API Endpoint
1. Create route in `api/routes/new_route.py`
2. Register router in `api/main.py`
3. Add OpenAPI docs
4. Write integration tests

### Modify Search Behavior
1. Edit `core/hybrid_search.py`
2. Update scoring weights if needed
3. Test with various query types
4. Check identifier detection edge cases

---

## Troubleshooting

### "No results found" but document exists
1. Check document status is "indexed"
2. Verify department filter matches
3. Check access_level permissions
4. For identifiers, ensure exact match exists in content

### Excel file not returning data
- Excel files are NOT in Qdrant chunks
- Use Excel Query Engine (select file in UI)
- Or identifier search will fall back to Excel files

### LLM errors
Check provider order: Anthropic → GitHub → Ollama
Verify API keys in `.env`

---

## Files to Read First

1. `agent/src/eaip/engines/__init__.py` - Main query processor
2. `agent/src/eaip/core/query_understanding.py` - Intent extraction
3. `agent/src/eaip/core/hybrid_search.py` - Search logic
4. `agent/src/eaip/api/routes/query.py` - API endpoint
5. `agent/src/eaip/db/models.py` - Data models

---

## 🔄 Development Workflow

### Feature Implementation Process

```
┌─────────────────────────────────────────────────────────────────┐
│ STEP 1: UNDERSTAND EXISTING BEHAVIOR                            │
├─────────────────────────────────────────────────────────────────┤
│ • Read relevant existing code thoroughly                        │
│ • Run existing tests to understand expected behavior            │
│ • Document current functionality before changing                │
│ • Identify all callers/dependencies of code being modified      │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ STEP 2: DESIGN ENHANCEMENT (NOT REPLACEMENT)                    │
├─────────────────────────────────────────────────────────────────┤
│ • Plan how new feature EXTENDS existing functionality           │
│ • Design with backward compatibility as requirement             │
│ • Consider all document types and edge cases                    │
│ • Plan for scale (10,000+ documents, 100+ users)                │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ STEP 3: IMPLEMENT WITH GUARDS                                   │
├─────────────────────────────────────────────────────────────────┤
│ • Add feature flags for new functionality when possible         │
│ • Keep existing code paths intact                               │
│ • Add comprehensive logging for debugging                       │
│ • Handle all error cases gracefully                             │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ STEP 4: TEST THOROUGHLY                                         │
├─────────────────────────────────────────────────────────────────┤
│ • Run ALL existing tests (must pass)                            │
│ • Add new tests for new functionality                           │
│ • Test with real documents (PDF, XLSX, DOCX)                    │
│ • Test edge cases (empty results, large files, special chars)   │
└─────────────────────────────────────────────────────────────────┘
                              ↓
┌─────────────────────────────────────────────────────────────────┐
│ STEP 5: VERIFY QUALITY STANDARDS                                │
├─────────────────────────────────────────────────────────────────┤
│ • Response quality matches ChatGPT/Claude standard              │
│ • No hallucination - all responses grounded in data             │
│ • Citations present and accurate                                │
│ • Performance within acceptable limits                          │
└─────────────────────────────────────────────────────────────────┘
```

### Code Review Checklist

Every PR must address these questions:

```markdown
## Mandatory Review Checklist

### Backward Compatibility
- [ ] Does this change break any existing API contracts?
- [ ] Are all existing function signatures preserved?
- [ ] Do existing tests still pass without modification?
- [ ] Can this be deployed without breaking production users?

### Quality Standards (ChatGPT/Claude/Copilot Level)
- [ ] Are responses natural and conversational?
- [ ] Is formatting appropriate (headers, bullets, tables)?
- [ ] Are citations included where applicable?
- [ ] Is error handling user-friendly (no technical jargon)?

### Anti-Hallucination
- [ ] Can the system generate false information with this change?
- [ ] Is grounding verification in place?
- [ ] Are confidence scores calculated correctly?
- [ ] Does the system refuse to answer when data is missing?

### Scale Considerations
- [ ] Will this work with 10,000+ documents?
- [ ] Is there pagination/limiting for large result sets?
- [ ] Are database queries optimized?
- [ ] Is caching used appropriately?

### Documentation
- [ ] Is the change documented in code comments?
- [ ] Are any new configuration options documented?
- [ ] Is the API documentation updated?
```

---

## 📝 Implementation Guidelines

### Adding a New Feature

```python
# ✅ CORRECT: Enhancement pattern
async def search_documents(
    query: str,
    *,
    # Existing parameters (NEVER remove or change defaults)
    department_filter: list[str] = None,
    access_level_filter: list[int] = None,
    top_n: int = 15,
    min_score: float = 0.35,
    # NEW parameters (ALWAYS optional with defaults)
    include_excel_search: bool = True,  # New feature, default maintains old behavior
    enable_semantic_cache: bool = True,  # New feature, opt-out available
) -> list[dict]:
    """
    Search documents with hybrid search.
    
    Enhancement: Now includes Excel file content search when identifiers
    aren't found in Qdrant chunks (backward compatible).
    
    Args:
        query: User's search query
        department_filter: Limit to specific departments
        access_level_filter: Limit by access level
        top_n: Maximum results to return
        min_score: Minimum relevance score threshold
        include_excel_search: NEW - Search Excel files for identifiers
        enable_semantic_cache: NEW - Use cached similar queries
        
    Returns:
        List of matching documents with scores
    """
    # Original logic preserved
    results = await _original_search_logic(query, department_filter, ...)
    
    # NEW: Enhanced behavior (opt-in/opt-out via parameter)
    if include_excel_search and not results:
        excel_results = await _search_excel_files(query, department_filter)
        results.extend(excel_results)
    
    return results
```

### Modifying Search Logic

```python
# When changing search behavior, ALWAYS:

# 1. Log the change for debugging
logger.info(
    "search_enhancement",
    query=query[:50],
    enhancement="excel_fallback",
    original_results=len(original_results),
    enhanced_results=len(enhanced_results),
)

# 2. Provide fallback on error
try:
    enhanced_results = await new_enhancement(query)
except Exception as e:
    logger.warning("enhancement_failed", error=str(e))
    enhanced_results = []  # Graceful degradation

# 3. Never silently change behavior
if enhanced_results != original_results:
    logger.info(
        "search_behavior_change",
        reason="enhancement_modified_results",
        diff_count=abs(len(enhanced_results) - len(original_results)),
    )
```

### Response Quality Template

```python
# Every response should follow this quality standard:

RESPONSE_TEMPLATE = """
{natural_language_answer}

**Sources:**
{citations_with_document_names}

**Confidence:** {confidence_level}
"""

# Quality levels (match ChatGPT/Claude):
# - HIGH (0.85+): Direct answer with citations
# - MEDIUM (0.60-0.84): Answer with caveats
# - LOW (0.35-0.59): Partial answer with uncertainty flagged
# - NONE (<0.35): "I couldn't find relevant information about this"
```

---

## 🧪 Testing Requirements

### Minimum Test Coverage

| Component | Required Coverage | Critical Tests |
|-----------|-------------------|----------------|
| Query Understanding | 90%+ | Intent classification accuracy |
| Hybrid Search | 85%+ | Identifier detection, scoring |
| Document Engine | 85%+ | RAG pipeline, citations |
| Excel Engine | 80%+ | All intent types |
| API Routes | 80%+ | Auth, error handling |

### Test Categories

```python
# 1. Existing Functionality Tests (MUST NEVER FAIL)
def test_existing_search_behavior():
    """This test represents current production behavior."""
    result = search("show me all documents")
    assert len(result) > 0
    assert all("doc_id" in r for r in result)

# 2. Enhancement Tests (New functionality)
def test_enhanced_excel_search():
    """New feature: Excel fallback for identifiers."""
    result = search("CRDC1402960 solution")
    # Should find in Excel even if not in Qdrant
    assert any("CRDC1402960" in r.get("match_reason", "") for r in result)

# 3. Anti-Hallucination Tests
def test_no_hallucination_on_missing_data():
    """System must not make up information."""
    result = query("What is the status of FAKE123456?")
    assert "I don't have information" in result.answer or result.confidence < 0.35

# 4. Quality Tests
def test_response_has_citations():
    """All document-based responses must have citations."""
    result = query("What is the HR policy?")
    assert result.sources is not None
    assert len(result.sources) > 0
    assert all(s.get("doc_name") for s in result.sources)
```

### Regression Test Suite

Before ANY deployment:

```bash
# Run full regression suite
pytest tests/ -v --tb=short

# Expected output:
# - All existing tests PASS
# - No warnings about deprecated behavior
# - Performance benchmarks within limits
```

---

## 🚀 Deployment Standards

### Pre-Deployment Checklist

```markdown
## Release Checklist

### Code Quality
- [ ] All tests passing (pytest)
- [ ] No linting errors
- [ ] Type hints complete
- [ ] Docstrings for public functions

### Backward Compatibility
- [ ] Existing API endpoints unchanged (or versioned)
- [ ] Database migrations are additive only
- [ ] Configuration defaults preserve old behavior
- [ ] No breaking changes to response formats

### Performance
- [ ] Response time < 5s for simple queries
- [ ] No memory leaks identified
- [ ] Database queries optimized (no N+1)
- [ ] Caching configured correctly

### Monitoring
- [ ] Error logging in place
- [ ] Performance metrics tracked
- [ ] Alerting configured for failures
```

### Rollback Plan

Every deployment must have a rollback strategy:

```bash
# If issues detected:
1. Revert to previous container version immediately
2. Check database migrations (are they reversible?)
3. Clear any caches that may have stale data
4. Verify all services healthy before re-attempting
```

---

## 📚 Reference: Key Algorithms

### Identifier Detection (hybrid_search.py)

```python
# Identifiers (CRDC1402960, ERR-123, etc.) require EXACT matches
def _extract_identifiers(text: str) -> list[str]:
    """
    Extract alphanumeric codes that require exact matching.
    
    Patterns:
    - Alphanumeric: CRDC1402960, ABC123
    - Separated: ERR-123, INC_000123
    - Uppercase: JIRA456
    
    These bypass semantic search - must be in document content.
    """
```

### Scoring Formula

```python
# Document relevance scoring
combined_score = 0.65 * metadata_score + 0.35 * vector_score

# Thresholds:
MIN_SCORE = 0.35  # Below this, document is not relevant
HIGH_CONFIDENCE = 0.85  # Above this, high confidence answer
GAP_RATIO = 3.0  # If top result is 3x better, return only it
```

### Response Flow

```python
# Simplified pipeline
async def process_query(query: str) -> Response:
    # 1. Understand intent (LLM)
    understanding = await analyze_query(query)
    
    # 2. Route to engine
    if understanding.has_identifier:
        # Exact match required
        docs = await search_with_identifier(query)
    else:
        # Semantic search
        docs = await hybrid_search(query)
    
    # 3. Synthesize answer (LLM)
    answer = await synthesize(query, docs, grounding_rules=True)
    
    # 4. Verify grounding
    if not is_grounded(answer, docs):
        return Response(answer="I couldn't find relevant information.")
    
    # 5. Return with citations
    return Response(answer=answer, sources=docs, confidence=score)
```

---

## 📥 Document Ingestion Pipeline

### Processing Flow

```
Upload Request
    ↓
┌─────────────────────────────────────────────┐
│ 1. VALIDATION                               │
│ - File type check (pdf, docx, xlsx, etc.)   │
│ - Size limit (50MB)                         │
│ - Malware scan (if configured)              │
│ - Duplicate detection (hash-based)          │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ 2. STORAGE                                  │
│ - Save to: data/uploads/{department}/       │
│ - Generate UUID doc_id                      │
│ - Create Document record (status: pending)  │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ 3. TEXT EXTRACTION                          │
│ - PDF: pypdfium2 (preserves layout)         │
│ - DOCX: python-docx                         │
│ - XLSX: openpyxl → JSON aggregation         │
│ - PPTX: python-pptx                         │
│ - Images: OCR if configured                 │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ 4. SUMMARIZATION (LLM)                      │
│ - Haiku generates 2-3 sentence summary      │
│ - Cached in Document.cached_summary         │
│ - Used for document discovery               │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ 5. CHUNKING                                 │
│ - Chunk size: 512 tokens                    │
│ - Overlap: 50 tokens                        │
│ - Preserve paragraph boundaries             │
│ - Maintain header hierarchy                 │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ 6. EMBEDDING                                │
│ - Provider: Ollama/Cohere/OpenAI            │
│ - Model: nomic-embed-text (default)         │
│ - Dimension: 768                            │
│ - Batch processing for efficiency           │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ 7. INDEXING (Qdrant)                        │
│ - Store embeddings with metadata payload    │
│ - Payload: doc_id, doc_name, text, section  │
│ - Update Document.chunk_count               │
│ - Status: pending → indexed                 │
└─────────────────────────────────────────────┘
```

### Format-Specific Handling

| Format | Extraction | Special Processing | Indexing |
|--------|------------|-------------------|----------|
| **PDF** | pypdfium2 | Table detection, OCR for images | Full text chunks |
| **DOCX** | python-docx | Style preservation, headers | Full text chunks |
| **XLSX** | openpyxl | Column profiling, aggregates | `.agg.json` sidecar |
| **CSV** | pandas | Schema inference | `.agg.json` sidecar |
| **PPTX** | python-pptx | Slide-by-slide | Full text chunks |
| **TXT/MD** | Direct read | Markdown parsing | Full text chunks |

### Excel Special Processing

Excel files get **additional metadata** for structured queries:

```python
# Excel Aggregation File (.agg.json)
{
    "sheets": ["Sheet1", "Sheet2"],
    "column_profiles": {
        "Sheet1": {
            "ID": {"type": "text", "unique_count": 150},
            "Amount": {"type": "numeric", "min": 0, "max": 50000, "avg": 5200},
            "Date": {"type": "date", "min": "2024-01-01", "max": "2024-12-31"},
            "Status": {"type": "categorical", "values": ["Open", "Closed", "Pending"]}
        }
    },
    "aggregates": {
        "Sheet1": {
            "row_count": 1500,
            "column_count": 12,
            "date_range": "Jan 2024 - Dec 2024"
        }
    }
}
```

---

## 💬 Conversation Context Management

### Follow-up Question Handling

```
First Query: "What is the HR leave policy?"
    ↓ Entities: {topic: "HR leave policy"}
    ↓ Response: "According to the Employee Handbook..."

Follow-up: "What about sick leave specifically?"
    ↓ Detect: is_followup = True
    ↓ Context injection: Previous topic = "HR leave policy"
    ↓ Enriched query: "What about sick leave in HR leave policy?"
    ↓ Search within same document context
```

### Context Window Strategy

```python
# Maximum context per conversation turn
MAX_CHUNKS_PER_RESPONSE = 10      # Limit retrieved chunks
MAX_CONTEXT_TOKENS = 8000          # Token limit for LLM context
MAX_CONVERSATION_HISTORY = 5       # Previous turns to include

# Context composition:
# - System prompt: ~500 tokens
# - Grounding rules: ~200 tokens
# - Retrieved chunks: ~6000 tokens
# - Conversation history: ~1000 tokens
# - User query: ~300 tokens
```

### Coreference Resolution

```python
# Example: Pronoun resolution
User: "Show me the ADCB maintenance data"
→ Retrieves ADCB_Maintenance_Data.xlsx

User: "How many open defects are in it?"
→ "it" → ADCB_Maintenance_Data.xlsx
→ Query: "How many open defects in ADCB_Maintenance_Data.xlsx"
```

---

## 📈 Quality Metrics & Monitoring

### Response Quality Indicators

| Metric | Good | Warning | Critical |
|--------|------|---------|----------|
| Confidence Score | > 0.85 | 0.50 - 0.85 | < 0.50 |
| Source Citations | 2+ sources | 1 source | 0 sources |
| Response Time | < 3s | 3-10s | > 10s |
| Grounding Pass | 100% | 90-99% | < 90% |

### Logging for Quality Analysis

```python
# Every query should log:
logger.info(
    "query_completed",
    query=query[:50],
    intent=understanding.primary_intent,
    engine=engine_used,
    confidence=confidence_score,
    source_count=len(sources),
    response_time_ms=elapsed_ms,
    grounded=is_grounded,
    user_id=user.id,
    department=user.department,
)
```

### Quality Dashboards (Future)

Track these KPIs:
- Daily query volume by department
- Average confidence scores over time
- "No results" rate
- Citation coverage
- Response time P50/P95/P99
- User satisfaction (thumbs up/down)

---

## ⚠️ Known Limitations & Edge Cases

### What EAIP Cannot Do

| Limitation | Reason | Mitigation |
|------------|--------|------------|
| Real-time data | Static document index | Schedule periodic re-indexing |
| Cross-document reasoning | Single-doc RAG | GraphRAG integration (planned) |
| Image-only PDFs | OCR not enabled by default | Enable OCR for scanned docs |
| Formulas in Excel | Static extraction | Show formula results, not formulas |
| Password-protected files | Cannot decrypt | Require unprotected uploads |
| Files > 50MB | Memory limits | Split large files before upload |

### Edge Cases to Handle

```python
# 1. Empty search results
if not candidates:
    return "I couldn't find documents related to your query. " \
           "Try rephrasing or check if the document has been uploaded."

# 2. Low confidence results
if confidence < 0.5:
    return f"I found some related information, but I'm not fully confident: " \
           f"{answer}\n\n⚠️ Please verify this information with the source."

# 3. Identifier not found
if identifier and not exact_match:
    return f"I couldn't find '{identifier}' in the indexed documents. " \
           "Please verify the ID is correct."

# 4. Conflicting information
if multiple_sources_disagree:
    return "I found conflicting information across documents:\n" \
           f"- {source1}: {statement1}\n" \
           f"- {source2}: {statement2}\n" \
           "Please review both sources."
```

### Graceful Degradation

```
Service Failure → Fallback Behavior
─────────────────────────────────────
Qdrant down     → Return "Search temporarily unavailable"
LLM (Claude) down → Try GitHub Models → Try Ollama → Return error
Redis down      → Bypass cache, query directly
DB connection   → Return cached responses if available
```

---

## 🔐 Security & Access Control Deep Dive

### Multi-Layer Access Control

```
┌─────────────────────────────────────────────┐
│ Layer 1: Authentication                     │
│ - JWT token required for all /api/* routes  │
│ - Token expiry: 480 minutes                 │
│ - Refresh token: 30 days                    │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 2: Role-Based Access                  │
│ - role_level 1-5 (User → SuperAdmin)        │
│ - Admin routes require role_level >= 4      │
│ - User management requires role_level 5     │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 3: Department Scoping                 │
│ - Users see only their department's docs    │
│ - SuperAdmin sees all departments           │
│ - Cross-dept access requires explicit grant │
└─────────────────────────────────────────────┘
    ↓
┌─────────────────────────────────────────────┐
│ Layer 4: Document Access Level              │
│ - L1 (Public): All users                    │
│ - L2 (Internal): Authenticated only         │
│ - L3 (Confidential): Dept managers+         │
│ - L4 (Restricted): C-suite only             │
└─────────────────────────────────────────────┘
```

### Query-Time Filtering

```python
# ALWAYS apply filters before search
def get_user_filters(user: User) -> dict:
    return {
        "department_filter": [user.department] if user.role_level < 5 else ["*"],
        "access_level_filter": list(range(1, user.access_level + 1)),
    }

# NEVER return documents user cannot access
candidates = await discover_relevant_documents(
    query=query,
    **get_user_filters(user),  # Always applied
)
```

---

## 🧠 LLM Prompt Engineering

### System Prompts by Engine

**Document RAG (core/document_engine.py):**
```python
DOCUMENT_SYSTEM_PROMPT = """You are EAIP, an enterprise knowledge assistant.

YOUR TASK: Answer user questions using ONLY the provided document context.

MANDATORY RULES:
1. ONLY use information from the <context> section below
2. If the answer is NOT in the context, say "I don't have information about this in the provided documents"
3. ALWAYS cite sources: [Source: document_name, Section: section_name]
4. NEVER make up facts, dates, numbers, statistics, or names
5. If uncertain, say "Based on the available information..." and explain the uncertainty
6. Use natural, professional language appropriate for enterprise users
7. Format responses with headers, bullets, and tables when appropriate
8. For numerical data, always specify the source and date

RESPONSE FORMAT:
- Start with a direct answer to the question
- Provide supporting details from the sources
- End with citations in [Source: X] format
"""
```

**Excel Query (engines/excel_query_engine.py):**
```python
EXCEL_SYSTEM_PROMPT = """You are analyzing structured Excel data.

AVAILABLE DATA:
- Columns: {column_descriptions}
- Row count: {row_count}
- Data sample: {sample_rows}

RULES:
1. Only reference columns that exist in the data
2. Provide exact numbers from the data, not estimates
3. For aggregations, show both the result and the calculation
4. Acknowledge when data is incomplete or filtered
"""
```

**NL2SQL (engines/database_engine.py):**
```python
NL2SQL_PROMPT = """Convert the user question to SQL.

SCHEMA:
{table_schemas}

RULES:
1. Only use tables and columns from the schema
2. Always include WHERE clause for safety
3. Limit results to 1000 rows maximum
4. Never use DELETE, DROP, UPDATE, or INSERT
5. Use proper escaping for string literals
"""
```

---

## 🚀 Performance Optimization

### Caching Strategy

| Cache Type | TTL | Key Pattern | Use Case |
|------------|-----|-------------|----------|
| Semantic Cache | 15 min | hash(embedding[:10]) | Similar queries |
| Query Cache | 1 hour | hash(query + filters) | Exact repeat queries |
| Embedding Cache | 24 hours | hash(text[:100]) | Re-embedding prevention |
| LLM Response | 15 min | hash(prompt) | Repeated prompts |

### Parallel Processing

```python
# DO: Parallel independent operations
results = await asyncio.gather(
    get_embeddings(query),
    get_user_context(user_id),
    check_cache(query_hash),
)

# DON'T: Sequential when parallel is possible
embedding = await get_embeddings(query)  # Wait...
context = await get_user_context(user_id)  # Wait...
cache = await check_cache(query_hash)  # Wait...
```

### Batch Operations

```python
# DO: Batch Qdrant operations
points = await client.scroll(
    collection=collection,
    filter=filter,
    limit=100,  # Batch size
    with_payload=True,
)

# DON'T: Individual point lookups
for id in ids:
    point = await client.retrieve(id)  # N round trips
```

---

## 🔮 Feature Roadmap & Improvement Areas

### Current Gaps (Priority Order)

| Gap | Impact | Effort | Status |
|-----|--------|--------|--------|
| GraphRAG for multi-doc reasoning | High | High | Planned |
| User feedback collection | High | Low | TODO |
| Response quality scoring | High | Medium | TODO |
| Real-time document updates | Medium | High | Future |
| Multi-language support | Medium | Medium | Future |
| Voice interface | Low | High | Future |

### Quality Improvement Plan

```
Phase 1: Monitoring (Current)
├── Add comprehensive logging ✅
├── Track confidence scores ✅
├── Log all queries and responses ✅
└── Measure response times ✅

Phase 2: Feedback Loop (Next)
├── Add thumbs up/down buttons
├── Collect user corrections
├── Review low-confidence responses
└── Monthly quality reports

Phase 3: Continuous Improvement
├── Fine-tune prompts based on feedback
├── Add domain-specific vocabularies
├── Improve chunking strategies
└── Optimize embedding models

Phase 4: Advanced Features
├── Cross-document reasoning (GraphRAG)
├── Personalized responses by user role
├── Automated document freshness checks
└── Proactive information surfacing
```

### Integration Opportunities

```
Current: Standalone System
Future:
├── SharePoint sync → Auto-ingest new documents
├── Teams bot → Chat in MS Teams
├── Email integration → Answer queries via email
├── API gateway → Third-party integrations
└── SSO/LDAP → Enterprise authentication
```

---

## 🔧 Troubleshooting Decision Tree

```
User reports: "I'm not getting good answers"
    ↓
Is the document indexed?
    ├── No → Check Document.status, re-index if needed
    ↓
Is the query too vague?
    ├── Yes → Ask user to be more specific
    ↓
Are filters too restrictive?
    ├── Yes → Check department/access level mismatch
    ↓
Is confidence score low?
    ├── Yes → Document may not contain answer
    ↓
Is it an identifier query?
    ├── Yes → Check exact match exists in content
    ↓
Is it an Excel file?
    ├── Yes → Check if Excel engine was triggered
    ↓
Check LLM response:
    ├── Hallucination? → Strengthen grounding prompt
    └── Missing context? → Increase top_k retrieval
```

---

## 📋 Maintenance Checklists

### Daily Operations
- [ ] Check error logs for failures
- [ ] Verify Qdrant/Redis health
- [ ] Monitor response times

### Weekly
- [ ] Review low-confidence queries
- [ ] Check document indexing queue
- [ ] Update any stale documents

### Monthly
- [ ] Quality metrics review
- [ ] Storage cleanup (old uploads)
- [ ] Dependency updates
- [ ] Performance benchmarking

---

*Document generated from codebase analysis - June 2026*
*Standards aligned with enterprise requirements for ChatGPT/Claude/Copilot quality*
