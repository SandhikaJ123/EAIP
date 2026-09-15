"""
Database Migration: Add context_doc_id to conversations table

Run with: python -m agent.src.eaip.scripts.migrate_add_context_doc_id
"""

import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent.parent.parent
sys.path.insert(0, str(project_root))

from sqlalchemy import text
from agent.src.eaip.db.database import engine


def migrate():
    """Add context_doc_id column to conversations table if it doesn't exist."""
    
    with engine.connect() as conn:
        # Check if column exists
        result = conn.execute(text(
            "SELECT COUNT(*) FROM pragma_table_info('conversations') WHERE name='context_doc_id'"
        ))
        exists = result.scalar() > 0
        
        if exists:
            print("Column 'context_doc_id' already exists in 'conversations' table.")
            return
        
        # Add the column
        print("Adding 'context_doc_id' column to 'conversations' table...")
        conn.execute(text(
            "ALTER TABLE conversations ADD COLUMN context_doc_id VARCHAR(36) REFERENCES documents(doc_id)"
        ))
        conn.commit()
        print("Migration complete!")


if __name__ == "__main__":
    migrate()
