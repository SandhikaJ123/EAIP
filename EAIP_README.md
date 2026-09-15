# EAIP - Enterprise AI Intelligence Platform

> One chat window. Four engines. Every output format. All departments.

## Overview

EAIP is a multi-engine enterprise AI intelligence platform integrated into this project. Any employee asks any question in plain language and receives the right answer in the right format — text, chart, Excel, PDF, or Word — automatically determined by what they asked.

## Four Intelligence Engines

1. **Document Intelligence (RAG)** — Hybrid search with embeddings + BM25, reranked for accuracy
2. **Data Analytics** — SQL queries + pandas + Prophet forecasting + charts
3. **Content Generation** — Test cases, test plans, offer letters, checklists, summaries
4. **File Generation** — Excel, PDF, Word, CSV exports

## Quick Start

### 1. Setup Environment

```bash
# Copy environment example
cp .env.eaip.example .env

# Edit with your API keys (optional for local development)
```

### 2. Install Dependencies

```bash
# Backend
pip install jose passlib bcrypt pydantic-settings structlog

# Frontend (already installed)
cd frontend && npm install
```

### 3. Initialize Database

```bash
# Seed database with demo users
python -m agent.src.eaip.scripts.seed_db
```

### 4. Start the Servers

**EAIP Backend (Port 8000):**
```bash
python run_eaip.py
# or
uvicorn agent.src.eaip.api.main:app --reload --port 8000
```

**Frontend (Port 5899):**
```bash
cd frontend && npm run dev
```

### 5. Access the Application

- **EAIP UI**: http://localhost:5899
- **API Docs**: http://localhost:8000/api/docs

## Demo Credentials

| Email | Password | Role |
|-------|----------|------|
| admin@eaip.com | eaip2024 | Super Admin |
| hr@eaip.com | eaip2024 | HR Admin |
| finance@eaip.com | eaip2024 | Finance Admin |
| dev@eaip.com | eaip2024 | Developer |
| user@eaip.com | eaip2024 | Regular User |

## Project Structure

```
agent/src/eaip/
├── __init__.py
├── config.py              # Settings from environment
├── api/
│   ├── main.py            # FastAPI app
│   └── routes/
│       ├── auth.py        # Authentication (login, logout, refresh)
│       ├── conversations.py # Chat sessions with SSE streaming
│       ├── query.py       # Stateless query endpoint
│       ├── documents.py   # Document management
│       ├── admin.py       # User management, analytics
│       └── health.py      # Health checks
├── db/
│   ├── database.py        # SQLAlchemy setup
│   └── models.py          # ORM models
├── engines/
│   ├── __init__.py        # Query processor
│   ├── intent_classifier.py # Two-pass intent classification
│   ├── document_engine.py # RAG with hybrid search
│   ├── analytics_engine.py # Data analysis and charts
│   ├── generation_engine.py # Content generation
│   └── file_engine.py     # File exports
└── scripts/
    └── seed_db.py         # Database seeder

frontend/src/
├── pages/
│   ├── Login.tsx          # AI-themed login page
│   ├── Chat.tsx           # Main chatbot interface
│   ├── Documents.tsx      # Document management
│   └── Admin.tsx          # Admin dashboard
├── stores/
│   ├── authStore.ts       # Authentication state
│   └── chatStore.ts       # Chat state
└── lib/
    └── eaipApi.ts         # EAIP API client
```

## Features

### Authentication & Access Control
- JWT-based authentication
- Role-based access (L1-L4 levels)
- Department-based document filtering
- Cross-department read access rules

### Chat Interface
- Real-time SSE streaming
- Conversation history (30 days)
- Pin and archive conversations
- Thumbs up/down feedback
- Follow-up suggestions

### Document Management
- Upload PDF, Word, Excel, PowerPoint
- Automatic chunking and indexing
- Access level control
- Search and filtering

### Admin Dashboard
- User management
- Usage analytics
- Audit log
- Department statistics

## API Endpoints

### Authentication
- `POST /api/v1/auth/login` - Login
- `POST /api/v1/auth/refresh` - Refresh token
- `POST /api/v1/auth/logout` - Logout
- `GET /api/v1/auth/me` - Current user

### Conversations
- `GET /api/v1/conversations` - List conversations
- `POST /api/v1/conversations` - Create conversation
- `GET /api/v1/conversations/{id}` - Get conversation
- `POST /api/v1/conversations/{id}/messages` - Send message (SSE)
- `DELETE /api/v1/conversations/{id}` - Delete conversation

### Query (Stateless)
- `POST /api/v1/query` - Process one-off query

### Documents
- `GET /api/v1/documents` - List documents
- `POST /api/v1/documents/upload` - Upload document
- `GET /api/v1/documents/{id}` - Get document
- `DELETE /api/v1/documents/{id}` - Delete document

### Admin
- `GET /api/v1/admin/users` - List users
- `POST /api/v1/admin/users` - Create user
- `GET /api/v1/admin/analytics` - Usage analytics
- `GET /api/v1/admin/audit-log` - Audit trail

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| ENVIRONMENT | local | Environment (local/staging/production) |
| DATABASE_URL | sqlite:///./data/eaip.db | Database connection |
| JWT_SECRET_KEY | (required) | JWT signing key |
| ANTHROPIC_API_KEY | | Anthropic API key |
| COHERE_API_KEY | | Cohere API key |
| GITHUB_TOKEN | | GitHub Models token |
| QDRANT_URL | http://localhost:6333 | Vector database |
| REDIS_URL | redis://localhost:6379/0 | Cache |

## License

MIT
