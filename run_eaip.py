#!/usr/bin/env python3
"""
EAIP Server Entry Point

Run with: python run_eaip.py
Or: uvicorn agent.src.eaip.api.main:app --reload --host 0.0.0.0 --port 8000
"""

import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

if __name__ == "__main__":
    import uvicorn
    
    # Default settings
    host = os.getenv("EAIP_HOST", "0.0.0.0")
    port = int(os.getenv("EAIP_PORT", "8000"))
    reload = os.getenv("EAIP_RELOAD", "true").lower() == "true"
    
    print(f"""
╔═══════════════════════════════════════════════════════════════╗
║                                                               ║
║   ███████╗ █████╗ ██╗██████╗                                  ║
║   ██╔════╝██╔══██╗██║██╔══██╗                                 ║
║   █████╗  ███████║██║██████╔╝                                 ║
║   ██╔══╝  ██╔══██║██║██╔═══╝                                  ║
║   ███████╗██║  ██║██║██║                                      ║
║   ╚══════╝╚═╝  ╚═╝╚═╝╚═╝                                      ║
║                                                               ║
║   Enterprise AI Intelligence Platform                         ║
║   Version 1.0.0                                               ║
║                                                               ║
║   API Server: http://{host}:{port}                            ║
║   API Docs:   http://{host}:{port}/api/docs                   ║
║                                                               ║
╚═══════════════════════════════════════════════════════════════╝
    """)
    
    uvicorn.run(
        "agent.src.eaip.api.main:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )
