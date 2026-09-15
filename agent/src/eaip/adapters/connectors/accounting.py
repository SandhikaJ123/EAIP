"""
Accounting API Connector

From AGENT.md §19 P6:
- Zoho Books or QuickBooks integration
- Webhook → Celery → SQLite for real-time sync

Syncs accounting data (invoices, expenses, income) to SQLite
for the analytics engine.
"""

import hashlib
import hmac
from datetime import datetime, timezone
from decimal import Decimal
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


class ZohoBooksConfig(BaseModel):
    """Zoho Books API configuration."""
    
    client_id: str
    client_secret: str
    refresh_token: str
    organization_id: str
    api_domain: str = Field(default="https://www.zohoapis.com")
    webhook_secret: Optional[str] = None


class QuickBooksConfig(BaseModel):
    """QuickBooks Online API configuration."""
    
    client_id: str
    client_secret: str
    refresh_token: str
    realm_id: str  # Company ID
    api_domain: str = Field(default="https://quickbooks.api.intuit.com")
    webhook_secret: Optional[str] = None


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS
# ═══════════════════════════════════════════════════════════════════════════════


class AccountingInvoice(BaseModel):
    """Normalized invoice from accounting system."""
    
    source_id: str
    source_system: str  # zoho_books, quickbooks
    invoice_number: str
    client_name: str
    invoice_date: datetime
    due_date: datetime
    amount: Decimal
    currency: str
    status: str  # draft, sent, paid, overdue
    line_items: list[dict]
    department: Optional[str] = None


class AccountingExpense(BaseModel):
    """Normalized expense from accounting system."""
    
    source_id: str
    source_system: str
    expense_date: datetime
    amount: Decimal
    currency: str
    category: str
    vendor: Optional[str] = None
    description: Optional[str] = None
    department: Optional[str] = None


class AccountingIncome(BaseModel):
    """Normalized income record from accounting system."""
    
    source_id: str
    source_system: str
    income_date: datetime
    amount: Decimal
    currency: str
    category: str
    source: Optional[str] = None
    description: Optional[str] = None
    department: Optional[str] = None


class SyncResult(BaseModel):
    """Result of accounting sync."""
    
    invoices_synced: int
    expenses_synced: int
    income_synced: int
    errors: list[str]
    duration_seconds: float


# ═══════════════════════════════════════════════════════════════════════════════
# ZOHO BOOKS CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


class ZohoBooksClient:
    """
    Zoho Books API client.
    
    Handles OAuth refresh and API calls.
    """
    
    def __init__(self, config: ZohoBooksConfig):
        self.config = config
        self._access_token: Optional[str] = None
        self._token_expires: Optional[datetime] = None
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        await self._refresh_token()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    async def _refresh_token(self) -> None:
        """Refresh OAuth access token."""
        response = await self._client.post(
            f"{self.config.api_domain}/oauth/v2/token",
            data={
                "refresh_token": self.config.refresh_token,
                "client_id": self.config.client_id,
                "client_secret": self.config.client_secret,
                "grant_type": "refresh_token",
            },
        )
        response.raise_for_status()
        data = response.json()
        
        self._access_token = data["access_token"]
        expires_in = data.get("expires_in", 3600)
        self._token_expires = datetime.now(timezone.utc) + \
            __import__("datetime").timedelta(seconds=expires_in - 60)
    
    async def _request(self, method: str, endpoint: str, **kwargs) -> dict:
        """Make authenticated API request."""
        if self._token_expires and datetime.now(timezone.utc) >= self._token_expires:
            await self._refresh_token()
        
        url = f"{self.config.api_domain}/books/v3{endpoint}"
        params = kwargs.pop("params", {})
        params["organization_id"] = self.config.organization_id
        
        response = await self._client.request(
            method,
            url,
            params=params,
            headers={"Authorization": f"Zoho-oauthtoken {self._access_token}"},
            **kwargs,
        )
        response.raise_for_status()
        return response.json()
    
    async def get_invoices(
        self,
        page: int = 1,
        per_page: int = 100,
    ) -> list[dict]:
        """Get invoices."""
        data = await self._request(
            "GET",
            "/invoices",
            params={"page": page, "per_page": per_page},
        )
        return data.get("invoices", [])
    
    async def get_expenses(
        self,
        page: int = 1,
        per_page: int = 100,
    ) -> list[dict]:
        """Get expenses."""
        data = await self._request(
            "GET",
            "/expenses",
            params={"page": page, "per_page": per_page},
        )
        return data.get("expenses", [])
    
    async def get_bank_transactions(
        self,
        page: int = 1,
        per_page: int = 100,
    ) -> list[dict]:
        """Get bank transactions (for income)."""
        data = await self._request(
            "GET",
            "/banktransactions",
            params={"page": page, "per_page": per_page},
        )
        return data.get("banktransactions", [])


# ═══════════════════════════════════════════════════════════════════════════════
# QUICKBOOKS CLIENT
# ═══════════════════════════════════════════════════════════════════════════════


class QuickBooksClient:
    """
    QuickBooks Online API client.
    
    Handles OAuth refresh and API calls.
    """
    
    TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
    
    def __init__(self, config: QuickBooksConfig):
        self.config = config
        self._access_token: Optional[str] = None
        self._token_expires: Optional[datetime] = None
        self._client: Optional[httpx.AsyncClient] = None
    
    async def __aenter__(self):
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        await self._refresh_token()
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self._client:
            await self._client.aclose()
    
    async def _refresh_token(self) -> None:
        """Refresh OAuth access token."""
        import base64
        
        auth = base64.b64encode(
            f"{self.config.client_id}:{self.config.client_secret}".encode()
        ).decode()
        
        response = await self._client.post(
            self.TOKEN_URL,
            data={
                "refresh_token": self.config.refresh_token,
                "grant_type": "refresh_token",
            },
            headers={
                "Authorization": f"Basic {auth}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
        )
        response.raise_for_status()
        data = response.json()
        
        self._access_token = data["access_token"]
        expires_in = data.get("expires_in", 3600)
        self._token_expires = datetime.now(timezone.utc) + \
            __import__("datetime").timedelta(seconds=expires_in - 60)
    
    async def _query(self, entity: str, select: str = "*") -> list[dict]:
        """Execute a QuickBooks query."""
        if self._token_expires and datetime.now(timezone.utc) >= self._token_expires:
            await self._refresh_token()
        
        url = f"{self.config.api_domain}/v3/company/{self.config.realm_id}/query"
        
        response = await self._client.get(
            url,
            params={"query": f"SELECT {select} FROM {entity}"},
            headers={
                "Authorization": f"Bearer {self._access_token}",
                "Accept": "application/json",
            },
        )
        response.raise_for_status()
        data = response.json()
        
        return data.get("QueryResponse", {}).get(entity, [])
    
    async def get_invoices(self) -> list[dict]:
        """Get all invoices."""
        return await self._query("Invoice")
    
    async def get_purchases(self) -> list[dict]:
        """Get all purchases (expenses)."""
        return await self._query("Purchase")
    
    async def get_payments(self) -> list[dict]:
        """Get all payments received (income)."""
        return await self._query("Payment")


# ═══════════════════════════════════════════════════════════════════════════════
# DATA NORMALIZATION
# ═══════════════════════════════════════════════════════════════════════════════


def normalize_zoho_invoice(raw: dict) -> AccountingInvoice:
    """Convert Zoho Books invoice to normalized format."""
    return AccountingInvoice(
        source_id=raw.get("invoice_id", ""),
        source_system="zoho_books",
        invoice_number=raw.get("invoice_number", ""),
        client_name=raw.get("customer_name", ""),
        invoice_date=datetime.fromisoformat(raw.get("date", "").replace("Z", "+00:00")),
        due_date=datetime.fromisoformat(raw.get("due_date", "").replace("Z", "+00:00")),
        amount=Decimal(str(raw.get("total", 0))),
        currency=raw.get("currency_code", "USD"),
        status=raw.get("status", "draft").lower(),
        line_items=raw.get("line_items", []),
        department=raw.get("department_name"),
    )


def normalize_qb_invoice(raw: dict) -> AccountingInvoice:
    """Convert QuickBooks invoice to normalized format."""
    return AccountingInvoice(
        source_id=raw.get("Id", ""),
        source_system="quickbooks",
        invoice_number=raw.get("DocNumber", ""),
        client_name=raw.get("CustomerRef", {}).get("name", ""),
        invoice_date=datetime.fromisoformat(raw.get("TxnDate", "") + "T00:00:00+00:00"),
        due_date=datetime.fromisoformat(raw.get("DueDate", "") + "T00:00:00+00:00"),
        amount=Decimal(str(raw.get("TotalAmt", 0))),
        currency=raw.get("CurrencyRef", {}).get("value", "USD"),
        status="paid" if raw.get("Balance", 0) == 0 else "sent",
        line_items=raw.get("Line", []),
        department=raw.get("DepartmentRef", {}).get("name"),
    )


def normalize_zoho_expense(raw: dict) -> AccountingExpense:
    """Convert Zoho Books expense to normalized format."""
    return AccountingExpense(
        source_id=raw.get("expense_id", ""),
        source_system="zoho_books",
        expense_date=datetime.fromisoformat(raw.get("date", "").replace("Z", "+00:00")),
        amount=Decimal(str(raw.get("total", 0))),
        currency=raw.get("currency_code", "USD"),
        category=raw.get("category_name", "Uncategorized"),
        vendor=raw.get("vendor_name"),
        description=raw.get("description"),
        department=raw.get("department_name"),
    )


def normalize_qb_expense(raw: dict) -> AccountingExpense:
    """Convert QuickBooks purchase to normalized format."""
    return AccountingExpense(
        source_id=raw.get("Id", ""),
        source_system="quickbooks",
        expense_date=datetime.fromisoformat(raw.get("TxnDate", "") + "T00:00:00+00:00"),
        amount=Decimal(str(raw.get("TotalAmt", 0))),
        currency=raw.get("CurrencyRef", {}).get("value", "USD"),
        category=raw.get("AccountRef", {}).get("name", "Uncategorized"),
        vendor=raw.get("EntityRef", {}).get("name"),
        description=raw.get("PrivateNote"),
        department=raw.get("DepartmentRef", {}).get("name"),
    )


# ═══════════════════════════════════════════════════════════════════════════════
# WEBHOOK HANDLING
# ═══════════════════════════════════════════════════════════════════════════════


def verify_zoho_webhook(payload: bytes, signature: str, secret: str) -> bool:
    """Verify Zoho Books webhook signature."""
    expected = hmac.new(
        secret.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_quickbooks_webhook(payload: bytes, signature: str, secret: str) -> bool:
    """Verify QuickBooks webhook signature."""
    expected = hmac.new(
        secret.encode(),
        payload,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


class WebhookEvent(BaseModel):
    """Parsed webhook event."""
    
    source_system: str
    event_type: str  # invoice.created, expense.updated, etc.
    entity_id: str
    entity_type: str
    timestamp: datetime
    raw_data: dict


def parse_zoho_webhook(payload: dict) -> WebhookEvent:
    """Parse Zoho Books webhook payload."""
    return WebhookEvent(
        source_system="zoho_books",
        event_type=payload.get("event_type", ""),
        entity_id=payload.get("resource_id", ""),
        entity_type=payload.get("resource_name", ""),
        timestamp=datetime.now(timezone.utc),
        raw_data=payload,
    )


def parse_quickbooks_webhook(payload: dict) -> list[WebhookEvent]:
    """Parse QuickBooks webhook payload (can contain multiple events)."""
    events = []
    
    for notification in payload.get("eventNotifications", []):
        realm_id = notification.get("realmId")
        
        for entity in notification.get("dataChangeEvent", {}).get("entities", []):
            events.append(WebhookEvent(
                source_system="quickbooks",
                event_type=entity.get("operation", "").lower(),
                entity_id=entity.get("id", ""),
                entity_type=entity.get("name", ""),
                timestamp=datetime.fromisoformat(
                    entity.get("lastUpdated", "").replace("Z", "+00:00")
                ) if entity.get("lastUpdated") else datetime.now(timezone.utc),
                raw_data={**entity, "realm_id": realm_id},
            ))
    
    return events


# ═══════════════════════════════════════════════════════════════════════════════
# SYNC SERVICE
# ═══════════════════════════════════════════════════════════════════════════════


class AccountingSyncService:
    """
    Service for syncing accounting data to SQLite.
    
    Handles both polling and webhook-triggered syncs.
    """
    
    def __init__(self, db_session):
        self.db = db_session
    
    async def sync_from_zoho(self, config: ZohoBooksConfig) -> SyncResult:
        """Full sync from Zoho Books."""
        import time
        start = time.time()
        
        stats = {"invoices": 0, "expenses": 0, "income": 0}
        errors = []
        
        try:
            async with ZohoBooksClient(config) as client:
                # Sync invoices
                invoices = await client.get_invoices()
                for inv in invoices:
                    try:
                        normalized = normalize_zoho_invoice(inv)
                        self._upsert_invoice(normalized)
                        stats["invoices"] += 1
                    except Exception as e:
                        errors.append(f"Invoice {inv.get('invoice_id')}: {str(e)}")
                
                # Sync expenses
                expenses = await client.get_expenses()
                for exp in expenses:
                    try:
                        normalized = normalize_zoho_expense(exp)
                        self._upsert_expense(normalized)
                        stats["expenses"] += 1
                    except Exception as e:
                        errors.append(f"Expense {exp.get('expense_id')}: {str(e)}")
        
        except Exception as e:
            errors.append(f"Zoho sync error: {str(e)}")
        
        duration = time.time() - start
        
        logger.info(
            "zoho_sync_completed",
            invoices=stats["invoices"],
            expenses=stats["expenses"],
            duration_seconds=round(duration, 2),
        )
        
        return SyncResult(
            invoices_synced=stats["invoices"],
            expenses_synced=stats["expenses"],
            income_synced=stats["income"],
            errors=errors,
            duration_seconds=round(duration, 2),
        )
    
    async def sync_from_quickbooks(self, config: QuickBooksConfig) -> SyncResult:
        """Full sync from QuickBooks."""
        import time
        start = time.time()
        
        stats = {"invoices": 0, "expenses": 0, "income": 0}
        errors = []
        
        try:
            async with QuickBooksClient(config) as client:
                # Sync invoices
                invoices = await client.get_invoices()
                for inv in invoices:
                    try:
                        normalized = normalize_qb_invoice(inv)
                        self._upsert_invoice(normalized)
                        stats["invoices"] += 1
                    except Exception as e:
                        errors.append(f"Invoice {inv.get('Id')}: {str(e)}")
                
                # Sync expenses
                purchases = await client.get_purchases()
                for purchase in purchases:
                    try:
                        normalized = normalize_qb_expense(purchase)
                        self._upsert_expense(normalized)
                        stats["expenses"] += 1
                    except Exception as e:
                        errors.append(f"Purchase {purchase.get('Id')}: {str(e)}")
        
        except Exception as e:
            errors.append(f"QuickBooks sync error: {str(e)}")
        
        duration = time.time() - start
        
        logger.info(
            "quickbooks_sync_completed",
            invoices=stats["invoices"],
            expenses=stats["expenses"],
            duration_seconds=round(duration, 2),
        )
        
        return SyncResult(
            invoices_synced=stats["invoices"],
            expenses_synced=stats["expenses"],
            income_synced=stats["income"],
            errors=errors,
            duration_seconds=round(duration, 2),
        )
    
    def _upsert_invoice(self, invoice: AccountingInvoice) -> None:
        """Insert or update invoice in SQLite."""
        from db.models import Invoice
        from sqlalchemy import select
        
        # Check if exists by source_id
        existing = self.db.execute(
            select(Invoice).where(Invoice.id == f"{invoice.source_system}_{invoice.source_id}")
        ).scalar_one_or_none()
        
        if existing:
            # Update
            existing.client_name = invoice.client_name
            existing.invoice_date = invoice.invoice_date.date()
            existing.due_date = invoice.due_date.date()
            existing.amount = float(invoice.amount)
            existing.currency = invoice.currency
            existing.status = invoice.status
            existing.department = invoice.department or "FIN"
        else:
            # Insert
            new_invoice = Invoice(
                id=f"{invoice.source_system}_{invoice.source_id}",
                client_name=invoice.client_name,
                invoice_date=invoice.invoice_date.date(),
                due_date=invoice.due_date.date(),
                amount=float(invoice.amount),
                currency=invoice.currency,
                status=invoice.status,
                category="Sales",
                department=invoice.department or "FIN",
                period=invoice.invoice_date.strftime("%Y-%m"),
            )
            self.db.add(new_invoice)
        
        self.db.commit()
    
    def _upsert_expense(self, expense: AccountingExpense) -> None:
        """Insert or update expense in SQLite."""
        from db.models import Expense
        from sqlalchemy import select
        
        existing = self.db.execute(
            select(Expense).where(Expense.id == f"{expense.source_system}_{expense.source_id}")
        ).scalar_one_or_none()
        
        if existing:
            existing.date = expense.expense_date.date()
            existing.amount = float(expense.amount)
            existing.category = expense.category
            existing.description = expense.description
            existing.department = expense.department or "FIN"
        else:
            new_expense = Expense(
                id=f"{expense.source_system}_{expense.source_id}",
                date=expense.expense_date.date(),
                amount=float(expense.amount),
                category=expense.category,
                description=expense.description or "",
                department=expense.department or "FIN",
                period=expense.expense_date.strftime("%Y-%m"),
            )
            self.db.add(new_expense)
        
        self.db.commit()
