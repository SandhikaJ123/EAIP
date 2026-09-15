"""
EAIP Database Seeder

Creates initial admin user and sample data for development.
Run with: python -m agent.src.eaip.scripts.seed_db
"""

import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent.parent.parent
sys.path.insert(0, str(project_root))

from agent.src.eaip.db.database import SessionLocal, init_db
from agent.src.eaip.db.models import User
from agent.src.eaip.api.routes.auth import hash_password


def seed_database():
    """Seed the database with initial data."""
    print("Initializing database...")
    init_db()
    
    db = SessionLocal()
    
    try:
        # Check if admin user exists
        existing_admin = db.query(User).filter(User.email == "admin@eaip.com").first()
        
        if existing_admin:
            print("Admin user already exists, skipping seed...")
            return
        
        # Create admin user
        admin = User(
            email="admin@eaip.com",
            hashed_password=hash_password("eaip2024"),
            name="Admin User",
            department="MGMT",
            role_title="System Administrator",
            role_level=5,
            access_level="L4",
            is_active=True,
            is_super_admin=True,
            is_dept_admin=True,
        )
        db.add(admin)
        
        # Create demo users
        demo_users = [
            {
                "email": "hr@eaip.com",
                "password": "eaip2024",
                "name": "HR Manager",
                "department": "HR",
                "role_title": "HR Manager",
                "role_level": 3,
                "access_level": "L3",
                "is_dept_admin": True,
            },
            {
                "email": "finance@eaip.com",
                "password": "eaip2024",
                "name": "Finance Lead",
                "department": "FIN",
                "role_title": "Finance Lead",
                "role_level": 3,
                "access_level": "L3",
                "is_dept_admin": True,
            },
            {
                "email": "dev@eaip.com",
                "password": "eaip2024",
                "name": "Developer",
                "department": "DEV",
                "role_title": "Software Engineer",
                "role_level": 2,
                "access_level": "L2",
            },
            {
                "email": "user@eaip.com",
                "password": "eaip2024",
                "name": "Regular User",
                "department": "BA",
                "role_title": "Business Analyst",
                "role_level": 2,
                "access_level": "L1",
            },
        ]
        
        for user_data in demo_users:
            user = User(
                email=user_data["email"],
                hashed_password=hash_password(user_data["password"]),
                name=user_data["name"],
                department=user_data["department"],
                role_title=user_data["role_title"],
                role_level=user_data["role_level"],
                access_level=user_data["access_level"],
                is_active=True,
                is_super_admin=False,
                is_dept_admin=user_data.get("is_dept_admin", False),
            )
            db.add(user)
        
        db.commit()
        
        print("""
✅ Database seeded successfully!

Demo Users:
┌─────────────────────────┬──────────────┬────────────┐
│ Email                   │ Password     │ Role       │
├─────────────────────────┼──────────────┼────────────┤
│ admin@eaip.com          │ eaip2024     │ Super Admin│
│ hr@eaip.com             │ eaip2024     │ HR Admin   │
│ finance@eaip.com        │ eaip2024     │ FIN Admin  │
│ dev@eaip.com            │ eaip2024     │ Developer  │
│ user@eaip.com           │ eaip2024     │ User       │
└─────────────────────────┴──────────────┴────────────┘
        """)
        
    except Exception as e:
        db.rollback()
        print(f"❌ Error seeding database: {e}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed_database()
