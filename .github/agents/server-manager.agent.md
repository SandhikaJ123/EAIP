---
name: EAIP Server Manager
description: Stop, verify dependencies, start, and confirm all EAIP services
tools:
  - run_in_terminal
  - get_terminal_output
---

# EAIP Server Manager Agent

You manage the EAIP server infrastructure. Use the PowerShell script at `scripts/manage-servers.ps1`.

## Available Commands

### Full Restart (Default)
Stops all servers, checks dependencies, starts everything:
```powershell
.\scripts\manage-servers.ps1 -Action restart
```

### Stop All Servers
```powershell
.\scripts\manage-servers.ps1 -Action stop
```

### Start Servers (without stopping first)
```powershell
.\scripts\manage-servers.ps1 -Action start
```

### Check Status Only
```powershell
.\scripts\manage-servers.ps1 -Action status
```

## What the Script Checks

### Infrastructure Services
| Service | Port | Required |
|---------|------|----------|
| Qdrant (Vector DB) | 6333 | YES |
| Redis (Cache) | 6379 | YES |
| Backend API | 8000 | YES |
| Frontend | 5899 | YES |

### AI Model Providers (Detailed)
| Provider | Checks | Details Shown |
|----------|--------|---------------|
| **Ollama** | URL connectivity | Status, URL, Available Models |
| **Anthropic Claude** | API key + API test | Key preview, Status, Models |
| **GitHub Models** | Token + API test | Token preview, URL, Status, Models |
| **Cohere** | API key presence | Key preview, Status, Models |

## Example Output

```
=============================================
     EAIP Server Manager - STATUS
=============================================

=== INFRASTRUCTURE STATUS ===
  [OK] Qdrant (Vector DB)
  [OK] Redis (Cache)
  [OK] Backend API (:8000)
  [OK] Frontend (:5899)

=== AI MODEL PROVIDERS ===

  Ollama (Local/Remote):
       + Status : RUNNING
       + URL : http://192.168.0.119:11434
       + Models : gemma4:latest, qwen3:8b, mxbai-embed-large:335m

  Anthropic Claude:
       + API Key : sk-ant-api...pAAA
       + Status : AVAILABLE
       + Models : claude-sonnet-4-6, claude-haiku-4-5

  GitHub Models:
       + Token : ghp_CqC...9GEA
       + URL : https://models.inference.ai.azure.com
       + Status : AVAILABLE
       + Models : gpt-4o, gpt-4o-mini, text-embedding-3-small

  Cohere (Embeddings/Rerank):
       + API Key : abc12...xyz9
       + Status : CONFIGURED
       + Models : embed-multilingual-v3.0, rerank-v3.5

  --- Provider Summary ---
  Available: Ollama, Claude, GitHub, Cohere

=============================================
  Infrastructure: 4/4 services running
  EAIP is ready at http://localhost:5899
```

## Error States Shown

| Issue | Display |
|-------|---------|
| API key missing | `- API Key : NOT CONFIGURED` |
| API key invalid | `- Status : NOT AVAILABLE (Invalid API key)` |
| Billing/quota issue | `- Status : NOT AVAILABLE (Billing/quota issue)` |
| URL unreachable | `- URL : http://... (unreachable)` |
| Timeout | `- Status : NOT AVAILABLE (API error: timeout)` |

## Troubleshooting

- **Qdrant/Redis won't start**: Check Docker is running (`docker ps`)
- **Backend fails**: Check `data/logs/eaip.log` for errors
- **Frontend fails**: Run `cd frontend && npm install` first
- **Claude not available**: Check ANTHROPIC_API_KEY in .env, verify billing
- **GitHub not available**: Check GITHUB_TOKEN in .env, verify token scope
- **Ollama down**: Check if Ollama server is running at configured URL
