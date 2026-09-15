# EAIP Contributing Guide

> Enterprise AI Intelligence Platform - Developer Documentation

This guide is derived from actual codebase analysis. All information is verified against the source code.

---

## ⚠️ CRITICAL: Enterprise Standards

**READ THIS FIRST** - All contributions MUST adhere to these non-negotiable standards:

### Mission
Build an enterprise-grade chat interface delivering **ChatGPT/Claude/Copilot quality responses** using **actual data with zero hallucination**.

### Mandatory Requirements

| Requirement | Description | Enforced How |
|-------------|-------------|--------------|
| **Zero Hallucination** | Responses ONLY from document content | Grounding checks, citations required |
| **Backward Compatible** | Changes NEVER break existing features | All tests must pass, no breaking changes |
| **Enhancement Focus** | Every change IMPROVES existing functionality | Code review requirement |
| **Enterprise Scale** | Support 10,000+ documents, 100+ users | Performance tests, pagination |

### Before ANY Code Change

```
□ Understand existing behavior first (read code, run tests)
□ Design as ENHANCEMENT of existing functionality
□ Ensure backward compatibility (defaults preserve old behavior)
□ Add tests for new AND existing functionality
□ Verify response quality matches ChatGPT/Claude standard
□ Check that NO hallucination is possible
```

**Full standards:** [.github/PROJECT_UNDERSTANDING.md](.github/PROJECT_UNDERSTANDING.md)

---

## Table of Contents

1. [Project Overview](#project-overview)
2. [Architecture](#architecture)
3. [Directory Structure](#directory-structure)
4. [Development Setup](#development-setup)
5. [Core Modules](#core-modules)
6. [Engine Pipeline](#engine-pipeline)
7. [API Reference](#api-reference)
8. [Database Schema](#database-schema)
9. [Configuration](#configuration)
10. [Testing](#testing)
11. [Deployment](#deployment)
12. [Code Standards](#code-standards)

---

## Project Overview

EAIP (Enterprise AI Intelligence Platform) is a multi-engine AI system that routes natural language queries to specialized engines:

| Engine | Purpose | Location |
|--------|---------|----------|
| **Document Intelligence** | RAG with hybrid search (vector + BM25) | `engines/document_engine.py` |
| **Excel Query Engine** | Structured data queries on Excel files | `engines/excel_query_engine.py` |
| **Database Query Engine** | NL2SQL for MSSQL databases | `engines/database_engine.py` |
| **Analytics Engine** | Charts, KPIs, forecasting | `engines/analytics_engine.py` |
| **Generation Engine** | Content generation (test cases, letters) | `engines/generation_engine.py` |

**Tech Stack:**
- **Backend:** Python 3.11+, FastAPI, SQLAlchemy 2.0
- **Vector Store:** Qdrant
- **Cache:** Redis
- **LLM:** Anthropic Claude (primary), GitHub Models (fallback), Ollama (local)
- **Frontend:** React 19, Vite, TypeScript, Tailwind CSS

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────┐
│                           User Query                                  │
└──────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌──────────────────────────────────────────────────────────────────────┐
│                    Query Understanding (LLM)                          │
│  agent/src/eaip/core/query_understanding.py                           │
│  - Intent extraction                                                  │
│  - Entity recognition                                                 │
│  - Output format detection                                            │
└──────────────────────────────────────────────────────────────────────┘
                                    │
                                    ▼
┌──────────────────────────────────────────────────────────────────────┐
│                      Engine Router                                    │
│  agent/src/eaip/core/engine_router.py                                │
│  - Routes to appropriate engine based on intent                       │
└──────────────────────────────────────────────────────────────────────┘
                                    │
          ┌─────────────┬───────────┼───────────┬─────────────┐
          ▼             ▼           ▼           ▼             ▼
    ┌──────────┐  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐
    │ Document │  │  Excel   │ │ Database │ │Analytics │ │Generation│
    │  Engine  │  │  Engine  │ │  Engine  │ │  Engine  │ │  Engine  │
    └──────────┘  └──────────┘ └──────────┘ └──────────┘ └──────────┘
          │             │           │           │             │
          └─────────────┴───────────┼───────────┴─────────────┘
                                    ▼
┌──────────────────────────────────────────────────────────────────────┐
│                    Response Synthesis                                 │
│  - Citation generation                                                │
│  - Confidence scoring                                                 │
│  - Hallucination detection                                            │
└──────────────────────────────────────────────────────────────────────┘
```

---

## Directory Structure

```
EAIP_V2/
├── agent/
│   ├── src/
│   │   └── eaip/
│   │       ├── api/                    # FastAPI application
│   │       │   ├── main.py             # App entry point, middleware, CORS
│   │       │   └── routes/
│   │       │       ├── auth.py         # JWT login/logout/refresh
│   │       │       ├── conversations.py # Chat with SSE streaming
│   │       │       ├── query.py        # Stateless query endpoint
│   │       │       ├── documents.py    # Upload, list, delete documents
│   │       │       ├── db_sources.py   # Database connection management
│   │       │       ├── admin.py        # User management, analytics
│   │       │       └── health.py       # Health check endpoints
│   │       │
│   │       ├── core/                   # Core business logic (72 modules)
│   │       │   ├── query_understanding.py  # LLM intent extraction
│   │       │   ├── hybrid_search.py        # Vector + BM25 fusion
│   │       │   ├── engine_router.py        # Intent-based routing
│   │       │   ├── llm_client.py           # LLM abstraction layer
│   │       │   ├── nl2sql_engine.py        # NL2SQL translator
│   │       │   ├── hallucination_detection.py
│   │       │   ├── embeddings.py           # Embedding providers
│   │       │   └── ...                     # 60+ specialized modules
│   │       │
│   │       ├── engines/                # Query engines
│   │       │   ├── __init__.py         # Main query processor
│   │       │   ├── document_engine.py  # RAG engine
│   │       │   ├── excel_query_engine.py
│   │       │   ├── database_engine.py
│   │       │   ├── analytics_engine.py
│   │       │   └── generation_engine.py
│   │       │
│   │       ├── db/                     # Database layer
│   │       │   ├── database.py         # SQLAlchemy session
│   │       │   └── models.py           # ORM models
│   │       │
│   │       ├── services/               # Business services
│   │       │   ├── document_service.py # Document CRUD
│   │       │   ├── ingestion_service.py # Document processing
│   │       │   ├── excel_context_builder.py
│   │       │   └── indexing_service.py # Qdrant indexing
│   │       │
│   │       └── config.py               # Pydantic settings
│   │
│   └── requirements.txt
│
├── frontend/                           # React frontend
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   └── services/
│   ├── package.json
│   └── vite.config.ts
│
├── data/
│   └── uploads/                        # Document storage by department
│
├── scripts/
│   ├── seed_db.py                      # Database seeder
│   └── migrate_settings.py
│
├── run_eaip.py                         # Backend entry point
├── docker-compose.yml
├── Dockerfile
└── .env.eaip.example                   # Environment template
```

---

## Development Setup

### Prerequisites

- Python 3.11+
- Node.js 18+ (for frontend)
- Docker (optional, for Qdrant/Redis)

### 1. Clone and Setup Virtual Environment

```bash
cd EAIP_V2
python -m venv .venv

# Windows
.\.venv\Scripts\Activate.ps1

# Linux/macOS
source .venv/bin/activate
```

### 2. Install Dependencies

```bash
# Backend
pip install -r agent/requirements.txt

# Frontend
cd frontend && npm install
```

### 3. Configure Environment

```bash
cp .env.eaip.example .env
```

**Required variables:**
```env
# Database (SQLite default, PostgreSQL for production)
EAIP_DATABASE_URL=sqlite:///./eaip.db

# Vector Store
QDRANT_URL=http://localhost:6333
QDRANT_COLLECTION_NAME=eaip_documents

# LLM (at least one required)
ANTHROPIC_API_KEY=sk-ant-...          # Primary
GITHUB_TOKEN=ghp_...                   # Fallback
OLLAMA_HOST=http://localhost:11434    # Local fallback

# Security
JWT_SECRET_KEY=your-secret-key-change-in-production
```

### 4. Start Infrastructure Services

```bash
# Qdrant Vector Store
docker run -d -p 6333:6333 qdrant/qdrant

# Redis (optional, for caching)
docker run -d -p 6379:6379 redis:alpine
```

### 5. Initialize Database

```bash
python -m agent.src.eaip.scripts.seed_db
```

### 6. Start Development Servers

**Terminal 1 - Backend:**
```bash
python run_eaip.py
# or with hot reload:
python -m uvicorn agent.src.eaip.api.main:app --reload --port 8000
```

**Terminal 2 - Frontend:**
```bash
cd frontend && npm run dev
```

### 7. Access Application

- **Frontend:** http://localhost:5899
- **API Docs:** http://localhost:8000/api/docs
- **Health Check:** http://localhost:8000/health

---

## Core Modules

### Query Understanding (`core/query_understanding.py`)

LLM-powered intent extraction replacing hardcoded regex patterns.

```python
from agent.src.eaip.core.query_understanding import analyze_query

understanding = await analyze_query(
    query="Show me all critical defects from last month",
    conversation_context=[],
    user_departments=["IT"],
)

# Returns QueryUnderstanding dataclass:
# - primary_intent: "document" | "analytics" | "generate" | "database"
# - sub_intent: "filter" | "aggregate" | "trend" | "lookup" | etc.
# - output_format: "text" | "excel" | "chart" | "pdf"
# - entities: {"date_range": "last month", "severity": "critical"}
# - is_followup: bool
```

### Hybrid Search (`core/hybrid_search.py`)

Combines vector similarity with BM25 keyword matching.

```python
from agent.src.eaip.core.hybrid_search import (
    discover_relevant_documents,
    hybrid_search_with_fusion,
)

# Document discovery (metadata + embedding)
candidates = await discover_relevant_documents(
    query="CRDC1402960 solution",
    query_embedding=embedding_vector,
    db=session,
    department_filter=["IT"],
    access_level_filter=[1, 2],
    top_n=15,
)

# Chunk-level search with RRF fusion
chunks = await hybrid_search_with_fusion(
    query="defect resolution steps",
    query_embedding=embedding_vector,
    doc_ids=["doc-123", "doc-456"],
    top_k=10,
)
```

### LLM Client (`core/llm_client.py`)

Abstraction layer for multiple LLM providers.

```python
from agent.src.eaip.core.llm_client import (
    call_sonnet,      # Claude 3.5 Sonnet (complex reasoning)
    call_haiku,       # Claude 3 Haiku (fast, simple tasks)
    LLMMessage,
)

messages = [
    LLMMessage(role="system", content="You are a helpful assistant."),
    LLMMessage(role="user", content="Summarize this document..."),
]

response, usage = await call_sonnet(messages, max_tokens=1000)
```

### Engine Router (`core/engine_router.py`)

Routes queries to appropriate engine based on intent.

```python
from agent.src.eaip.core.engine_router import route_query

result = await route_query(
    understanding=query_understanding,
    context_doc_ids=["doc-123"],
    db=session,
    user=current_user,
)
```

---

## Engine Pipeline

### Document Engine Flow

```
Query → Hybrid Search → Chunk Retrieval → Reranking → LLM Synthesis → Citations
```

**Key file:** `engines/document_engine.py`

```python
async def process_document_query(
    query: str,
    understanding: QueryUnderstanding,
    doc_ids: list[str],
    db: Session,
) -> dict:
    # 1. Discovery Gate - find relevant documents
    candidates = await discover_relevant_documents(...)
    
    # 2. Chunk Retrieval - get relevant text chunks
    chunks = await hybrid_search_with_fusion(...)
    
    # 3. Rerank chunks by relevance
    reranked = rerank_chunks(chunks, query)
    
    # 4. Generate answer with citations
    answer = await synthesize_answer(query, reranked)
    
    return {
        "answer": answer,
        "sources": citations,
        "confidence": confidence_score,
    }
```

### Excel Engine Flow

```
Query → Intent Classification → Column Mapping → Data Operation → Structured Response
```

**Key file:** `engines/excel_query_engine.py`

**Intents:**
- `AGGREGATE` - Count, sum, average
- `FILTER` - Show rows matching criteria
- `TREND` - Time-based patterns
- `COMPARISON` - Category comparisons
- `LOOKUP` - Specific record by ID
- `GENERAL` - Fallback RAG on Excel chunks

### Database Engine Flow

```
Query → Schema Discovery → NL2SQL Translation → Validation → Execution → Formatting
```

**Key file:** `engines/database_engine.py`

```python
# NL2SQL supports:
# - Intent classification (OVERVIEW, AGGREGATE, TREND, etc.)
# - Entity extraction with semantic mapping
# - SQL generation with safety validation
# - 60-second query timeout
```

---

## API Reference

### Authentication

```
POST /api/auth/login
POST /api/auth/logout
POST /api/auth/refresh
```

**Login request:**
```json
{
  "email": "admin@eaip.com",
  "password": "eaip2024"
}
```

**Response:**
```json
{
  "access_token": "eyJ...",
  "refresh_token": "eyJ...",
  "token_type": "bearer",
  "user": {
    "id": 1,
    "email": "admin@eaip.com",
    "role_level": 5,
    "department": "IT"
  }
}
```

### Query Endpoint

```
POST /api/query
Authorization: Bearer <token>
```

**Request:**
```json
{
  "query": "How many critical defects were logged last month?",
  "context_doc_ids": ["doc-123"],
  "department_filter": ["IT"]
}
```

**Response:**
```json
{
  "answer": "There were 47 critical defects logged last month...",
  "engine": "document",
  "confidence": 0.85,
  "sources": [
    {
      "doc_id": "doc-123",
      "doc_name": "Defect_Report.xlsx",
      "section": "Sheet1",
      "confidence": 0.92
    }
  ]
}
```

### Document Management

```
GET    /api/documents                    # List documents
POST   /api/documents/upload             # Upload document (50MB limit)
DELETE /api/documents/{doc_id}           # Delete document
GET    /api/documents/{doc_id}/download  # Download document
```

### Conversations (Streaming)

```
POST /api/conversations/{id}/messages
Content-Type: application/json
Accept: text/event-stream
```

**SSE Events:**
```
event: thinking
data: {"status": "Analyzing query..."}

event: chunk
data: {"content": "Based on the document..."}

event: sources
data: {"sources": [...]}

event: done
data: {"message_id": "msg-456"}
```

---

## Database Schema

### Core Models (from `db/models.py`)

```python
class User(Base):
    id: int
    email: str (unique)
    hashed_password: str
    display_name: str
    department: str
    role_level: int       # 1=User, 2=Developer, 3=Manager, 4=Admin, 5=SuperAdmin
    access_level: int     # 1=Public, 2=Internal, 3=Confidential, 4=Restricted
    is_active: bool

class Document(Base):
    doc_id: str (UUID, primary key)
    name: str
    file_path: str
    file_type: str        # pdf, docx, xlsx, csv
    department: str
    access_level: int
    status: str           # pending, indexed, failed
    chunk_count: int
    cached_summary: str   # LLM-generated summary
    created_by: int (FK → User)

class Conversation(Base):
    id: str (UUID)
    user_id: int (FK → User)
    title: str
    context_doc_ids: list[str]  # JSON array
    created_at: datetime

class ConversationTurn(Base):
    id: str (UUID)
    conversation_id: str (FK → Conversation)
    role: str             # user, assistant
    content: str
    metadata: dict        # engine, confidence, sources
    created_at: datetime

class MSSQLConnection(Base):
    id: str (UUID)
    name: str
    host: str
    port: int
    database: str
    username: str
    encrypted_password: str
    department: str
    created_by: int (FK → User)
```

---

## Configuration

### Settings Class (`config.py`)

```python
class Settings(BaseSettings):
    # Server
    environment: str = "development"
    eaip_reload: bool = True
    
    # Database
    eaip_database_url: str = "sqlite:///./eaip.db"
    
    # Qdrant
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection_name: str = "eaip_documents"
    
    # Redis
    redis_url: str = "redis://localhost:6379"
    
    # LLM Providers
    anthropic_api_key: str = ""
    github_token: str = ""
    ollama_host: str = "http://localhost:11434"
    
    # Embeddings
    embedding_provider: str = "ollama"  # ollama, cohere, openai
    embedding_model: str = "nomic-embed-text"
    
    # Search
    chunk_size: int = 512
    chunk_overlap: int = 50
    top_k: int = 10
    
    # Security
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 480
    
    class Config:
        env_file = ".env"
```

---

## Testing

### Run Tests

```bash
# All tests
pytest

# Specific module
pytest tests/test_hybrid_search.py

# With coverage
pytest --cov=agent/src/eaip
```

### Test Structure

```
tests/
├── test_auth_query.py        # Authentication tests
├── test_cache_flow.py        # Caching behavior
├── test_confidence_cache.py  # Semantic cache
├── test_embedding.py         # Embedding providers
├── test_hybrid_search.py     # Search functionality
├── test_improvements.py      # Regression tests
└── test_vector_search.py     # Qdrant integration
```

### Manual Testing

```python
# Test identifier extraction
python -c "
from agent.src.eaip.core.hybrid_search import _extract_identifiers
print(_extract_identifiers('CRDC1402960- solution for this issue'))
"
# Output: ['CRDC1402960']
```

---

## Deployment

### Docker

```bash
# Build image
docker build -t eaip:latest .

# Run with environment file
docker run -d -p 8000:8000 --env-file .env eaip:latest
```

### Docker Compose

```bash
docker-compose up -d
```

**Services included:**
- `eaip-api` - FastAPI backend
- `qdrant` - Vector store
- `redis` - Cache

### Production Checklist

- [ ] Set `ENVIRONMENT=production`
- [ ] Set `EAIP_RELOAD=false`
- [ ] Change `JWT_SECRET_KEY` to strong random value
- [ ] Use PostgreSQL instead of SQLite
- [ ] Configure production Qdrant cluster
- [ ] Set up Redis cluster
- [ ] Configure SSL/TLS
- [ ] Set up monitoring (logs, metrics)
- [ ] Configure rate limiting
- [ ] Set up backup strategy

---

## Code Standards

### Python Style

- Follow PEP 8
- Use type hints for all function signatures
- Use `structlog` for logging
- Use `async/await` for I/O operations

```python
import structlog

logger = structlog.get_logger(__name__)

async def process_query(
    query: str,
    user_id: int,
    *,
    timeout: int = 60,
) -> dict[str, Any]:
    """
    Process a user query and return results.
    
    Args:
        query: The user's natural language query
        user_id: Authenticated user ID
        timeout: Query timeout in seconds
        
    Returns:
        Dictionary with answer, sources, and confidence
    """
    logger.info("processing_query", query=query[:50], user_id=user_id)
    # Implementation...
```

### Commit Messages

```
feat: Add Excel identifier search fallback
fix: Prevent generic semantic matches for specific IDs
docs: Update API reference for new endpoints
refactor: Extract common search logic to utility
test: Add coverage for NL2SQL edge cases
```

### Pull Request Process

1. Create feature branch from `main`
2. Write tests for new functionality
3. Ensure all tests pass
4. Update documentation if needed
5. Request review from maintainers

---

## Troubleshooting

### Common Issues

**1. Qdrant connection failed**
```bash
# Check if Qdrant is running
curl http://localhost:6333/dashboard
```

**2. LLM API errors**
```bash
# Verify API key
curl -H "x-api-key: $ANTHROPIC_API_KEY" \
  https://api.anthropic.com/v1/messages
```

**3. Document indexing failed**
```bash
# Check logs
tail -f logs/eaip.log | grep "indexing"
```

**4. Search returns irrelevant results**
- Check if document is indexed: `status == "indexed"`
- Verify department filter matches user's department
- Check access_level permissions

---

## Support

- **Issues:** GitHub Issues
- **Documentation:** `/wiki` folder
- **API Docs:** http://localhost:8000/api/docs

---

*Last updated: June 2026 - Generated from codebase analysis*
