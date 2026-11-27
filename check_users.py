"""
Quick script to check users in the database
Run with: python check_users.py
"""

import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from agent.src.eaip.db.database import SessionLocal
from agent.src.eaip.db.models import User

def check_users():
    """Check users in the database."""
    db = SessionLocal()

    try:
        users = db.query(User).all()

        if not users:
            print("❌ No users found in database!")
            print("Run: python -m agent.src.eaip.scripts.seed_db")
            return

        print(f"\n✅ Found {len(users)} users:\n")
        print("┌─────────────────────────┬────────────┬──────────┬────────┐")
        print("│ Email                   │ Department │ Active   │ Admin  │")
        print("├─────────────────────────┼────────────┼──────────┼────────┤")

        for u in users:
            admin_flag = "✓" if u.is_super_admin else ""
            active_flag = "✓" if u.is_active else "✗"
            print(f"│ {u.email:23} │ {u.department:10} │ {active_flag:8} │ {admin_flag:6} │")

        print("└─────────────────────────┴────────────┴──────────┴────────┘\n")

    except Exception as e:
        print(f"❌ Error checking users: {e}")
    finally:
        db.close()


if __name__ == "__main__":
    check_users()