# EAIP Developer Quick Start

> Get productive in 5 minutes

## ⚠️ Before You Code

**This is an enterprise system.** Read the standards:
- **Zero Hallucination**: Responses ONLY from actual documents
- **Backward Compatible**: NEVER break existing features
- **ChatGPT Quality**: Responses must match ChatGPT/Claude standard

📖 Full standards: [PROJECT_UNDERSTANDING.md](PROJECT_UNDERSTANDING.md)

---

## 1. Setup (One-time)

```bash
# Clone and enter
cd EAIP_V2

# Create virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1  # Windows
source .venv/bin/activate      # Linux/macOS

# Install dependencies
pip install -r agent/requirements.txt
cd frontend && npm install && cd ..

# Configure
cp .env.eaip.example .env
# Edit .env with your API keys

# Start infrastructure
docker run -d -p 6333:6333 qdrant/qdrant
docker run -d -p 6379:6379 redis:alpine

# Initialize database
python -m agent.src.eaip.scripts.seed_db
```

## 2. Run

**Terminal 1 - Backend:**
```bash
python run_eaip.py
```

**Terminal 2 - Frontend:**
```bash
cd frontend && npm run dev
```

**Access:**
- UI: http://localhost:5899
- API: http://localhost:8000/api/docs
- Login: `admin@eaip.com` / `eaip2024`

## 3. Key Code Paths

```
agent/src/eaip/
├── api/routes/query.py      ← API endpoint
├── engines/__init__.py      ← Query processor (start here!)
├── core/
│   ├── query_understanding.py ← Intent extraction
│   ├── hybrid_search.py       ← Document search
│   └── llm_client.py          ← LLM calls
├── engines/
│   ├── document_engine.py     ← RAG
│   ├── excel_query_engine.py  ← Excel queries
│   └── database_engine.py     ← NL2SQL
└── db/models.py               ← Data models
```

## 4. Make Changes

### Edit Search Logic
```
agent/src/eaip/core/hybrid_search.py
```

### Add New Intent
```
agent/src/eaip/core/query_understanding.py
```

### Add API Endpoint
```
1. Create agent/src/eaip/api/routes/your_route.py
2. Register in agent/src/eaip/api/main.py
```

## 5. Test

```bash
# Run tests
pytest

# Test specific function
python -c "
from agent.src.eaip.core.hybrid_search import _extract_identifiers
print(_extract_identifiers('CRDC1402960 issue'))
"
```

## 6. Debug

**Enable debug logging:**
```python
import structlog
logger = structlog.get_logger(__name__)
logger.info("debug_message", variable=value)
```

**Check server logs:**
Backend prints to terminal with hot reload.

## 7. Common Issues

| Issue | Solution |
|-------|----------|
| No search results | Check doc status = "indexed" |
| Excel not found | Excel files aren't in Qdrant - use Excel engine |
| LLM errors | Check API keys in .env |
| Port in use | Kill process: `Stop-Process -Id (Get-NetTCPConnection -LocalPort 8000).OwningProcess` |

## 8. Architecture Overview

```
Query → Understanding → Router → Engine → Response
                          ↓
            ┌─────────────┼─────────────┐
            ↓             ↓             ↓
        Document       Excel       Database
         (RAG)        (Pandas)     (NL2SQL)
```

---

**Full docs:** [PROJECT_UNDERSTANDING.md](.github/PROJECT_UNDERSTANDING.md) | [CONTRIBUTING.md](CONTRIBUTING.md)
