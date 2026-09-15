"""
HR System API Connector

From AGENT.md §19 P6:
- Darwinbox or Keka integration
- Employee sync to employees table

Keeps employee data in sync for access control and analytics.
"""

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

import httpx
import structlog
from pydantic import BaseModel, Field

from core.config import settings

logger = structlog.get_logger()


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════


class DarwinboxConfig(BaseModel):
    """Darwinbox API configuration."""
    
    api_url: str = Field(..., description="Darwinbox API base URL")
    api_key: str = Field(..., description="API key")
    client_id: str = Field(..., description="Client ID")


class KekaConfig(BaseModel):
    """Keka API configuration."""
    
    company_domain: str = Field(..., description="Keka company domain (xxx.keka.com)")
    api_key: str = Field(..., description="API key")
    scope: str = Field(default="employees.read", description="API scope")


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class Employee(BaseModel):
    """Normalized employee record."""
    
    source_id: str
    source_system: str  # darwinbox, keka
    employee_code: str
    name: str
    email: str
    department: str
    role_title: str
    role_level: int  # 1-5 per AGENT.md §10
    join_date: datetime
    status: str  # active, inactive, on_leave
    manager_id: Optional[str] = None
    location: Optional[str] = None


class SyncResult(BaseModel):
    """Result of HR sync."""
    
    employees_synced: int
    employees_added: int
    employees_updated: int
    employees_deactivated: int
    errors: list[str]
    duration_seconds: float


# ═══════════════════════════════════════════════════════════════════════════════
# DEPARTMENT MAPPING
# ═══════════════════════════════════════════════════════════════════════════════


# Map HR system department names to EAIP department codes
DEPARTMENT_MAP = {
    # Common variations
    "management": "MGMT",
    "executive": "MGMT",
    "leadership": "MGMT",
    "c-suite": "MGMT",
    
    "human resources": "HR",
    "hr": "HR",
    "people ops": "HR",
    "people operations": "HR",
    "talent": "HR",
    
    "finance": "FIN",
    "accounting": "FIN",
    "accounts": "FIN",
    
    "business analysis": "BA",
    "business analyst": "BA",
    "product": "BA",
    "product management": "BA",
    
    "engineering": "DEV",
    "development": "DEV",
    "technology": "DEV",
    "it": "DEV",
    "software": "DEV",
    
    "support": "SUP",
    "customer support": "SUP",
    "customer success": "SUP",
    "operations": "SUP",
}


def map_department(hr_department: str) -> str:
    """Map HR system department to EAIP department code."""
    normalized = hr_department.lower().strip()
    return DEPARTMENT_MAP.get(normalized, "SUP")  # Default to SUP


# ═══════════════════════════════════════════════════════════════════════════════
# ROLE LEVEL MAPPING
# ═══════════════════════════════════════════════════════════════════════════════


# Map HR system job titles/levels to EAIP role levels (1-5)
ROLE_LEVEL_KEYWORDS = {
    5: ["ceo", "cto", "cfo", "coo", "chief", "president", "head", "vp", "vice president", "director"],
    4: ["manager", "lead", "principal", "senior manager"],
    3: ["senior", "sr.", "specialist", "team lead"],
    2: ["associate", "analyst", "engineer", "executive"],
    1: ["intern", "trainee", "junior", "fresher"],
}


def map_role_level(job_title: str, hr_level: Optional[str] = None) -> int:
    """Map HR system job title/level to EAIP role level (1-5)."""
    title_lower = job_title.lower()
    
    for level, keywords in ROLE_LEVEL_KEYWORDS.items():
        if any(kw in title_lower for kw in keywords):
            return level
    
    # Default to level 2 (Member)
    return 2


# ═══════════════════════════════════════════════════════════════════════════════
# DARWINBOX CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


class DarwinboxClient:
    """
    Darwinbox API client.
    
    Fetches employee data from Darwinbox HRMS.
    """
    
    def __init__(self, config: DarwinboxConfig):
        self.config = config
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            headers={
                "Authorization": f"Bearer {self.config.api_key}",
                "x-client-id": self.config.client_id,
                "Accept": "application/json",
            },
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    async def get_employees(
        self,
        page: int = 1,
        per_page: int = 100,
        status: str = "all",
    ) -> list[dict]:
        """Get employees from Darwinbox."""
        response = await self._client.get(
            f"{self.config.api_url}/employees",
            params={
                "page": page,
                "per_page": per_page,
                "status": status,
            },
        )
        response.raise_for_status()
        data = response.json()
        
        return data.get("employees", [])
    
    async def get_all_employees(self) -> list[dict]:
        """Get all employees with pagination."""
        all_employees = []
        page = 1
        
        while True:
            employees = await self.get_employees(page=page)
            if not employees:
                break
            all_employees.extend(employees)
            page += 1
        
        return all_employees


def normalize_darwinbox_employee(raw: dict) -> Employee:
    """Convert Darwinbox employee to normalized format."""
    return Employee(
        source_id=raw.get("employee_id", ""),
        source_system="darwinbox",
        employee_code=raw.get("employee_code", ""),
        name=f"{raw.get('first_name', '')} {raw.get('last_name', '')}".strip(),
        email=raw.get("official_email", ""),
        department=map_department(raw.get("department", {}).get("name", "")),
        role_title=raw.get("designation", {}).get("name", ""),
        role_level=map_role_level(
            raw.get("designation", {}).get("name", ""),
            raw.get("grade", {}).get("name"),
        ),
        join_date=datetime.fromisoformat(
            raw.get("date_of_joining", "").replace("Z", "+00:00")
        ) if raw.get("date_of_joining") else datetime.now(timezone.utc),
        status="active" if raw.get("status", "").lower() == "active" else "inactive",
        manager_id=raw.get("reporting_manager", {}).get("employee_id"),
        location=raw.get("location", {}).get("name"),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# KEKA CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


class KekaClient:
    """
    Keka API client.
    
    Fetches employee data from Keka HRMS.
    """
    
    def __init__(self, config: KekaConfig):
        self.config = config
        self._access_token: Optional[str] = None
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        await self._authenticate()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    async def _authenticate(self) -> None:
        """Get OAuth access token."""
        response = await self._client.post(
            f"https://{self.config.company_domain}/connect/token",
            data={
                "grant_type": "kekaapi",
                "scope": self.config.scope,
                "api_key": self.config.api_key,
            },
        )
        response.raise_for_status()
        data = response.json()
        self._access_token = data["access_token"]
    
    async def get_employees(
        self,
        page: int = 1,
        per_page: int = 100,
    ) -> list[dict]:
        """Get employees from Keka."""
        response = await self._client.get(
            f"https://{self.config.company_domain}/api/v1/hris/employees",
            params={
                "pageNumber": page,
                "pageSize": per_page,
            },
            headers={"Authorization": f"Bearer {self._access_token}"},
        )
        response.raise_for_status()
        data = response.json()
        
        return data.get("data", [])
    
    async def get_all_employees(self) -> list[dict]:
        """Get all employees with pagination."""
        all_employees = []
        page = 1
        
        while True:
            employees = await self.get_employees(page=page)
            if not employees:
                break
            all_employees.extend(employees)
            page += 1
        
        return all_employees


def normalize_keka_employee(raw: dict) -> Employee:
    """Convert Keka employee to normalized format."""
    return Employee(
        source_id=raw.get("id", ""),
        source_system="keka",
        employee_code=raw.get("employeeNumber", ""),
        name=raw.get("displayName", ""),
        email=raw.get("email", ""),
        department=map_department(raw.get("department", {}).get("name", "")),
        role_title=raw.get("jobTitle", {}).get("name", ""),
        role_level=map_role_level(
            raw.get("jobTitle", {}).get("name", ""),
        ),
        join_date=datetime.fromisoformat(
            raw.get("dateOfJoining", "").replace("Z", "+00:00")
        ) if raw.get("dateOfJoining") else datetime.now(timezone.utc),
        status="active" if raw.get("status") == "Active" else "inactive",
        manager_id=raw.get("reportingManager", {}).get("id"),
        location=raw.get("location", {}).get("name"),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# SYNC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class HRSyncService:
    """
    Service for syncing HR data to SQLite.
    
    Keeps employees table in sync with HR system.
    """
    
    def __init__(self, db_session):
        self.db = db_session
    
    async def sync_from_darwinbox(self, config: DarwinboxConfig) -> SyncResult:
        """Full sync from Darwinbox."""
        import time
        start = time.time()
        
        stats = {"total": 0, "added": 0, "updated": 0, "deactivated": 0}
        errors = []
        synced_ids = set()
        
        try:
            async with DarwinboxClient(config) as client:
                raw_employees = await client.get_all_employees()
                
                for raw in raw_employees:
                    try:
                        emp = normalize_darwinbox_employee(raw)
                        was_added = self._upsert_employee(emp)
                        
                        stats["total"] += 1
                        if was_added:
                            stats["added"] += 1
                        else:
                            stats["updated"] += 1
                        
                        synced_ids.add(emp.source_id)
                    
                    except Exception as e:
                        errors.append(f"Employee {raw.get('employee_id')}: {str(e)}")
                
                # Deactivate employees not in sync
                deactivated = self._deactivate_missing("darwinbox", synced_ids)
                stats["deactivated"] = deactivated
        
        except Exception as e:
            errors.append(f"Darwinbox sync error: {str(e)}")
        
        duration = time.time() - start
        
        logger.info(
            "darwinbox_sync_completed",
            employees_synced=stats["total"],
            added=stats["added"],
            updated=stats["updated"],
            deactivated=stats["deactivated"],
            duration_seconds=round(duration, 2),
        )
        
        return SyncResult(
            employees_synced=stats["total"],
            employees_added=stats["added"],
            employees_updated=stats["updated"],
            employees_deactivated=stats["deactivated"],
            errors=errors,
            duration_seconds=round(duration, 2),
        )
    
    async def sync_from_keka(self, config: KekaConfig) -> SyncResult:
        """Full sync from Keka."""
        import time
        start = time.time()
        
        stats = {"total": 0, "added": 0, "updated": 0, "deactivated": 0}
        errors = []
        synced_ids = set()
        
        try:
            async with KekaClient(config) as client:
                raw_employees = await client.get_all_employees()
                
                for raw in raw_employees:
                    try:
                        emp = normalize_keka_employee(raw)
                        was_added = self._upsert_employee(emp)
                        
                        stats["total"] += 1
                        if was_added:
                            stats["added"] += 1
                        else:
                            stats["updated"] += 1
                        
                        synced_ids.add(emp.source_id)
                    
                    except Exception as e:
                        errors.append(f"Employee {raw.get('id')}: {str(e)}")
                
                # Deactivate employees not in sync
                deactivated = self._deactivate_missing("keka", synced_ids)
                stats["deactivated"] = deactivated
        
        except Exception as e:
            errors.append(f"Keka sync error: {str(e)}")
        
        duration = time.time() - start
        
        logger.info(
            "keka_sync_completed",
            employees_synced=stats["total"],
            added=stats["added"],
            updated=stats["updated"],
            deactivated=stats["deactivated"],
            duration_seconds=round(duration, 2),
        )
        
        return SyncResult(
            employees_synced=stats["total"],
            employees_added=stats["added"],
            employees_updated=stats["updated"],
            employees_deactivated=stats["deactivated"],
            errors=errors,
            duration_seconds=round(duration, 2),
        )
    
    def _upsert_employee(self, emp: Employee) -> bool:
        """
        Insert or update employee in SQLite.
        
        Returns True if new employee was added, False if updated.
        """
        from db.models import Employee as EmployeeModel
        from sqlalchemy import select
        
        # Use source_system_source_id as primary key
        emp_id = f"{emp.source_system}_{emp.source_id}"
        
        existing = self.db.execute(
            select(EmployeeModel).where(EmployeeModel.id == emp_id)
        ).scalar_one_or_none()
        
        if existing:
            # Update
            existing.name = emp.name
            existing.department = emp.department
            existing.role_title = emp.role_title
            existing.role_level = emp.role_level
            existing.status = emp.status
            self.db.commit()
            return False
        else:
            # Insert
            new_emp = EmployeeModel(
                id=emp_id,
                name=emp.name,
                department=emp.department,
                role_title=emp.role_title,
                role_level=emp.role_level,
                join_date=emp.join_date.date(),
                status=emp.status,
            )
            self.db.add(new_emp)
            self.db.commit()
            return True
    
    def _deactivate_missing(
        self,
        source_system: str,
        synced_ids: set[str],
    ) -> int:
        """
        Deactivate employees from source system that weren't in sync.
        
        Returns count of deactivated employees.
        """
        from db.models import Employee as EmployeeModel
        from sqlalchemy import update
        
        # Find employees from this source not in synced_ids
        prefix = f"{source_system}_"
        
        result = self.db.execute(
            update(EmployeeModel)
            .where(
                EmployeeModel.id.like(f"{prefix}%"),
                EmployeeModel.status == "active",
                ~EmployeeModel.id.in_([f"{prefix}{sid}" for sid in synced_ids]),
            )
            .values(status="inactive")
        )
        
        self.db.commit()
        return result.rowcount
