# Unused Files Backup

Files moved here on **2026-06-01** as they were identified as unused in the EAIP application.

## Files Moved

| File | Original Location | Reason |
|------|-------------------|--------|
| `fix_emails.py` | Root | One-time DB migration script - already executed |
| `eaip_core/ai_intelligence.py` | `agent/src/eaip/core/` | All imports commented out - completely unused (~400 lines) |
| `streamlit_app/main_backup.py` | `EAIP_KB/eaip/streamlit_app/` | Backup file - not imported anywhere |
| `streamlit_app/main_backup2.py` | `EAIP_KB/eaip/streamlit_app/` | Backup file - not imported anywhere |
| `streamlit_app/main_v2.py` | `EAIP_KB/eaip/streamlit_app/` | Version file - not imported anywhere |
| `streamlit_app/main_fresh.py` | `EAIP_KB/eaip/streamlit_app/` | Version file - not imported anywhere |

## Restoration

To restore any file, move it back to its original location:

```powershell
# Example: Restore ai_intelligence.py
Move-Item -Path "_unused_backup\eaip_core\ai_intelligence.py" -Destination "agent\src\eaip\core\ai_intelligence.py"
```

## Note

These files were verified to have NO active imports or references in the codebase before moving.
