"""
Database Source Admin API

Endpoints for managing MSSQL connections and database view sources.

Connections:
  POST   /api/v1/db-sources/connections          - Create connection
  GET    /api/v1/db-sources/connections          - List connections
  GET    /api/v1/db-sources/connections/{id}     - Get connection details
  PUT    /api/v1/db-sources/connections/{id}     - Update connection
  DELETE /api/v1/db-sources/connections/{id}     - Deactivate connection
  POST   /api/v1/db-sources/connections/{id}/test - Test connection

Views:
  POST   /api/v1/db-sources/views                - Register view
  GET    /api/v1/db-sources/views                - List views
  GET    /api/v1/db-sources/views/{id}           - Get view details
  PUT    /api/v1/db-sources/views/{id}           - Update view
  DELETE /api/v1/db-sources/views/{id}           - Deactivate view
  GET    /api/v1/db-sources/views/{id}/preview   - Preview view data
  POST   /api/v1/db-sources/views/{id}/refresh   - Refresh column metadata

Schema Browser:
  GET    /api/v1/db-sources/connections/{id}/schemas      - List schemas
  GET    /api/v1/db-sources/connections/{id}/browse       - List views in schema

Audit:
  GET    /api/v1/db-sources/audit                - View query audit log
"""

from datetime import datetime
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import desc

from ...config import settings
from ...db.database import get_db
from ...db.db_source_models import MSSQLConnection, DBViewSource, SQLAuditLog
from ...db.mssql_client import (
    MSSQLClient,
    MSSQLConnectionError,
    get_credential_encryption,
    get_mssql_client,
    clear_client_cache,
)
from ...services.allowlist_registry import AllowlistRegistry, AllowlistError
from .auth import get_current_user, UserContext

router = APIRouter()


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS - CONNECTIONS
# ═══════════════════════════════════════════════════════════════════════════════


class ConnectionCreateRequest(BaseModel):
    """Request to create a new MSSQL connection."""
    name: str = Field(..., min_length=1, max_length=100)
    server: str = Field(..., min_length=1, max_length=255)
    port: int = Field(default=1433, ge=1, le=65535)
    database: str = Field(..., min_length=1, max_length=100)
    auth_type: str = Field(default="sql", pattern="^(sql|windows)$")
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1)
    encrypt_connection: bool = True
    trust_cert: bool = False
    connection_timeout: int = Field(default=30, ge=5, le=300)
    query_timeout: int = Field(default=60, ge=10, le=600)
    pool_size: int = Field(default=5, ge=1, le=20)
    allowed_departments: Optional[list[str]] = None


class ConnectionUpdateRequest(BaseModel):
    """Request to update a connection."""
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    password: Optional[str] = None  # Only update if provided
    encrypt_connection: Optional[bool] = None
    trust_cert: Optional[bool] = None
    connection_timeout: Optional[int] = Field(default=None, ge=5, le=300)
    query_timeout: Optional[int] = Field(default=None, ge=10, le=600)
    pool_size: Optional[int] = Field(default=None, ge=1, le=20)
    allowed_departments: Optional[list[str]] = None


class ConnectionResponse(BaseModel):
    """Connection response (password excluded)."""
    id: str
    name: str
    server: str
    port: int
    database: str
    auth_type: str
    username: str
    encrypt_connection: bool
    trust_cert: bool
    connection_timeout: int
    query_timeout: int
    pool_size: int
    allowed_departments: Optional[list[str]]
    is_active: bool
    view_count: int = 0
    created_by: str
    created_at: datetime
    updated_at: datetime


class ConnectionListResponse(BaseModel):
    """List of connections."""
    connections: list[ConnectionResponse]
    total: int


class ConnectionTestResponse(BaseModel):
    """Connection test result."""
    success: bool
    message: str
    latency_ms: Optional[int] = None


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS - VIEWS
# ═══════════════════════════════════════════════════════════════════════════════


class ColumnMetaRequest(BaseModel):
    """Column metadata for view registration."""
    name: str
    description: str = ""
    is_key: bool = False
    is_filterable: bool = True


class ExampleQueryRequest(BaseModel):
    """Example query for NL2SQL training."""
    question: str
    sql: str
    notes: Optional[str] = None


class ViewCreateRequest(BaseModel):
    """Request to register a new database view."""
    connection_id: str
    schema_name: str = Field(..., min_length=1, max_length=128)
    view_name: str = Field(..., min_length=1, max_length=128)
    display_name: Optional[str] = Field(default=None, max_length=255)  # Auto-generated from view_name if not provided
    description: Optional[str] = Field(default=None)  # Auto-generated if not provided
    business_domain: str = Field(default="General", max_length=50)
    data_freshness: str = Field(default="Daily", max_length=20)
    access_level: str = Field(default="L2", pattern="^L[1-4]$")
    allowed_departments: Optional[list[str]] = None
    department: Optional[str] = None  # Alternative to allowed_departments
    example_queries: Optional[list[ExampleQueryRequest]] = None  # Auto-generated if not provided
    keywords: Optional[list[str]] = None
    row_limit: int = Field(default=1000, ge=10, le=10000)
    enable_snapshot_sync: bool = False


class ViewUpdateRequest(BaseModel):
    """Request to update a view."""
    display_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, min_length=10)
    business_domain: Optional[str] = Field(default=None, max_length=50)
    data_freshness: Optional[str] = Field(default=None, max_length=20)
    access_level: Optional[str] = Field(default=None, pattern="^L[1-4]$")
    allowed_departments: Optional[list[str]] = None
    example_queries: Optional[list[ExampleQueryRequest]] = None
    keywords: Optional[list[str]] = None
    row_limit: Optional[int] = Field(default=None, ge=10, le=10000)
    enable_snapshot_sync: Optional[bool] = None
    columns: Optional[list[ColumnMetaRequest]] = None  # Update column descriptions


class ViewResponse(BaseModel):
    """View response."""
    id: str
    connection_id: str
    connection_name: str = ""
    schema_name: str
    view_name: str
    display_name: str
    description: str
    business_domain: str
    data_freshness: str
    columns: Optional[list[dict]] = None
    example_queries: Optional[list[dict]] = None
    keywords: Optional[list[str]] = None
    access_level: str
    allowed_departments: Optional[list[str]]
    row_limit: int
    enable_snapshot_sync: bool
    row_count: Optional[int] = None   # Populated after column refresh; None until then
    is_indexed: bool
    last_indexed_at: Optional[datetime]
    is_active: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class ViewListResponse(BaseModel):
    """List of views."""
    views: list[ViewResponse]
    total: int


class ViewPreviewResponse(BaseModel):
    """View data preview."""
    view_name: str
    columns: list[str]
    rows: list[dict]
    row_count: int


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS - SCHEMA BROWSER
# ═══════════════════════════════════════════════════════════════════════════════


class SchemaListResponse(BaseModel):
    """List of database schemas."""
    schemas: list[str]


class SchemaObjectResponse(BaseModel):
    """Object (view/table) in a schema."""
    name: str
    type: str  # "BASE TABLE" or "VIEW"


class SchemaBrowseResponse(BaseModel):
    """List of objects in a schema."""
    schema_name: str
    objects: list[SchemaObjectResponse]


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMAS - AUDIT
# ═══════════════════════════════════════════════════════════════════════════════


class AuditLogEntryResponse(BaseModel):
    """Single audit log entry."""
    id: str
    user_id: str
    view_name: str
    question: str
    generated_sql: str
    row_count: int
    output_type: str
    duration_ms: int
    success: bool
    error_message: Optional[str]
    executed_at: datetime


class AuditLogResponse(BaseModel):
    """Audit log response."""
    entries: list[AuditLogEntryResponse]
    total: int


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════


def require_admin(user: UserContext):
    """Require L3+ or admin access."""
    if user.access_level not in ["L3", "L4"] and not user.is_super_admin and not user.is_dept_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action requires L3+ access or admin privileges",
        )


def require_super_admin(user: UserContext):
    """Require L4 or super admin access."""
    if user.access_level != "L4" and not user.is_super_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action requires L4 access or super admin privileges",
        )


def _connection_to_response(conn: MSSQLConnection, db: Session) -> ConnectionResponse:
    """Convert MSSQLConnection to response model."""
    view_count = db.query(DBViewSource).filter(
        DBViewSource.connection_id == conn.id,
        DBViewSource.is_active == True,
    ).count()
    
    return ConnectionResponse(
        id=conn.id,
        name=conn.name,
        server=conn.server,
        port=conn.port,
        database=conn.database,
        auth_type=conn.auth_type,
        username=conn.username,
        encrypt_connection=conn.encrypt_connection,
        trust_cert=conn.trust_cert,
        connection_timeout=conn.connection_timeout,
        query_timeout=conn.query_timeout,
        pool_size=conn.pool_size,
        allowed_departments=conn.allowed_departments,
        is_active=conn.is_active,
        view_count=view_count,
        created_by=conn.created_by,
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )


def _default_example_queries(view: DBViewSource) -> list[dict]:
    """Return 5 universal sample queries when a view has none configured."""
    name = view.display_name or view.view_name
    domain = (view.business_domain or "").lower()
    return [
        {"question": f"Give me a management summary dashboard for {name}",
         "sql": "", "notes": "Management KPI dashboard"},
        {"question": f"Give me a brief overview of {name}",
         "sql": "", "notes": "High-level brief"},
        {"question": f"What is the current status and key metrics in {name}?",
         "sql": "", "notes": "Current status"},
        {"question": f"Show me the top 10 records by value from {name}",
         "sql": "", "notes": "Top records"},
        {"question": f"Run a quick analysis of {name} and highlight key insights",
         "sql": "", "notes": "Quick analysis"},
    ]


def _view_to_response(view: DBViewSource, db: Session) -> ViewResponse:
    """Convert DBViewSource to response model."""
    conn_name = ""
    if view.connection:
        conn_name = view.connection.name
    else:
        conn = db.query(MSSQLConnection).filter(MSSQLConnection.id == view.connection_id).first()
        if conn:
            conn_name = conn.name
    
    return ViewResponse(
        id=view.id,
        connection_id=view.connection_id,
        connection_name=conn_name,
        schema_name=view.schema_name,
        view_name=view.view_name,
        display_name=view.display_name,
        description=view.description,
        business_domain=view.business_domain,
        data_freshness=view.data_freshness,
        columns=view.columns,
        example_queries=view.example_queries if view.example_queries else _default_example_queries(view),
        keywords=view.keywords,
        access_level=view.access_level,
        allowed_departments=view.allowed_departments,
        row_limit=view.row_limit,
        enable_snapshot_sync=view.enable_snapshot_sync,
        row_count=None,   # DBViewSource has no row_count column; populated externally if needed
        is_indexed=view.is_indexed,
        last_indexed_at=view.last_indexed_at,
        is_active=view.is_active,
        created_by=view.created_by,
        created_at=view.created_at,
        updated_at=view.updated_at,
    )


# ═══════════════════════════════════════════════════════════════════════════════
# CONNECTION ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


class ConnectionTestRequest(BaseModel):
    """Request to test connection parameters (before saving)."""
    server: str = Field(..., min_length=1, max_length=255)
    port: int = Field(default=1433, ge=1, le=65535)
    database: str = Field(..., min_length=1, max_length=100)
    username: str = Field(..., min_length=1, max_length=100)
    password: str = Field(..., min_length=1)
    auth_type: str = Field(default="sql", pattern="^(sql|windows)$")
    encrypt_connection: bool = True
    trust_cert: bool = False


@router.post("/connections/test", response_model=ConnectionTestResponse)
async def test_new_connection(
    request: ConnectionTestRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
) -> ConnectionTestResponse:
    """Test connection parameters before saving."""
    require_admin(user)
    
    import time
    import pyodbc
    
    start_time = time.time()
    
    try:
        # Build connection string
        conn_str = (
            f"DRIVER={{ODBC Driver 17 for SQL Server}};"
            f"SERVER={request.server},{request.port};"
            f"DATABASE={request.database};"
            f"UID={request.username};"
            f"PWD={request.password};"
            f"Encrypt={'yes' if request.encrypt_connection else 'no'};"
            f"TrustServerCertificate={'yes' if request.trust_cert else 'no'};"
            f"Connection Timeout=10;"
        )
        
        # Try to connect
        conn = pyodbc.connect(conn_str, timeout=10)
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.close()
        conn.close()
        
        latency_ms = int((time.time() - start_time) * 1000)
        
        return ConnectionTestResponse(
            success=True,
            message="Connection successful",
            latency_ms=latency_ms,
        )
        
    except pyodbc.Error as e:
        return ConnectionTestResponse(
            success=False,
            message=f"Connection failed: {str(e)}",
        )
    except Exception as e:
        return ConnectionTestResponse(
            success=False,
            message=f"Connection failed: {str(e)}",
        )


@router.post("/connections", response_model=ConnectionResponse, status_code=status.HTTP_201_CREATED)
async def create_connection(
    request: ConnectionCreateRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConnectionResponse:
    """Create a new MSSQL database connection."""
    require_super_admin(user)
    
    # Check for duplicate name
    existing = db.query(MSSQLConnection).filter(
        MSSQLConnection.name == request.name,
        MSSQLConnection.is_active == True,
    ).first()
    
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Connection with name '{request.name}' already exists",
        )
    
    # Encrypt password
    encryption = get_credential_encryption()
    encrypted_password = encryption.encrypt(request.password)
    
    # Create connection record
    connection = MSSQLConnection(
        name=request.name,
        server=request.server,
        port=request.port,
        database=request.database,
        auth_type=request.auth_type,
        username=request.username,
        encrypted_password=encrypted_password,
        encrypt_connection=request.encrypt_connection,
        trust_cert=request.trust_cert,
        connection_timeout=request.connection_timeout,
        query_timeout=request.query_timeout,
        pool_size=request.pool_size,
        allowed_departments=request.allowed_departments,
        is_active=True,
        created_by=user.user_id,
    )
    
    db.add(connection)
    db.commit()
    db.refresh(connection)
    
    return _connection_to_response(connection, db)


@router.get("/connections", response_model=ConnectionListResponse)
async def list_connections(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    active_only: bool = True,
) -> ConnectionListResponse:
    """List all database connections."""
    require_admin(user)
    
    query = db.query(MSSQLConnection)
    
    if active_only:
        query = query.filter(MSSQLConnection.is_active == True)
    
    # Filter by department access if not super admin
    if not user.is_super_admin and user.access_level != "L4":
        # Show only connections user's department can access
        query = query.filter(
            (MSSQLConnection.allowed_departments == None) |
            (MSSQLConnection.allowed_departments.contains([user.department]))
        )
    
    connections = query.order_by(MSSQLConnection.name).all()
    
    return ConnectionListResponse(
        connections=[_connection_to_response(c, db) for c in connections],
        total=len(connections),
    )


@router.get("/connections/{connection_id}", response_model=ConnectionResponse)
async def get_connection(
    connection_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConnectionResponse:
    """Get a specific connection."""
    require_admin(user)
    
    connection = db.query(MSSQLConnection).filter(
        MSSQLConnection.id == connection_id,
    ).first()
    
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Connection not found",
        )
    
    return _connection_to_response(connection, db)


@router.put("/connections/{connection_id}", response_model=ConnectionResponse)
async def update_connection(
    connection_id: str,
    request: ConnectionUpdateRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConnectionResponse:
    """Update a connection."""
    require_super_admin(user)
    
    connection = db.query(MSSQLConnection).filter(
        MSSQLConnection.id == connection_id,
    ).first()
    
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Connection not found",
        )
    
    # Update fields
    if request.name is not None:
        connection.name = request.name
    if request.password is not None:
        encryption = get_credential_encryption()
        connection.encrypted_password = encryption.encrypt(request.password)
    if request.encrypt_connection is not None:
        connection.encrypt_connection = request.encrypt_connection
    if request.trust_cert is not None:
        connection.trust_cert = request.trust_cert
    if request.connection_timeout is not None:
        connection.connection_timeout = request.connection_timeout
    if request.query_timeout is not None:
        connection.query_timeout = request.query_timeout
    if request.pool_size is not None:
        connection.pool_size = request.pool_size
    if request.allowed_departments is not None:
        connection.allowed_departments = request.allowed_departments
    
    connection.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(connection)
    
    # Clear client cache so new settings take effect
    clear_client_cache()
    
    return _connection_to_response(connection, db)


@router.delete("/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_connection(
    connection_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Deactivate a connection (soft delete)."""
    require_super_admin(user)
    
    connection = db.query(MSSQLConnection).filter(
        MSSQLConnection.id == connection_id,
    ).first()
    
    if not connection:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Connection not found",
        )
    
    # Deactivate connection and all its views
    connection.is_active = False
    connection.updated_at = datetime.utcnow()
    
    # Deactivate all views using this connection
    db.query(DBViewSource).filter(
        DBViewSource.connection_id == connection_id,
    ).update({"is_active": False, "updated_at": datetime.utcnow()})
    
    db.commit()
    
    # Clear client cache
    clear_client_cache()


@router.post("/connections/{connection_id}/test", response_model=ConnectionTestResponse)
async def test_connection(
    connection_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ConnectionTestResponse:
    """Test a database connection."""
    require_admin(user)
    
    import time
    start_time = time.time()
    
    try:
        client = get_mssql_client(connection_id, db)
        success = client.ping()
        latency_ms = int((time.time() - start_time) * 1000)
        
        if success:
            return ConnectionTestResponse(
                success=True,
                message="Connection successful",
                latency_ms=latency_ms,
            )
        else:
            return ConnectionTestResponse(
                success=False,
                message="Connection ping failed",
                latency_ms=latency_ms,
            )
            
    except MSSQLConnectionError as e:
        return ConnectionTestResponse(
            success=False,
            message=str(e),
        )
    except Exception as e:
        return ConnectionTestResponse(
            success=False,
            message=f"Connection failed: {str(e)}",
        )


# ═══════════════════════════════════════════════════════════════════════════════
# SCHEMA BROWSER ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/connections/{connection_id}/schemas", response_model=SchemaListResponse)
async def list_schemas(
    connection_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> SchemaListResponse:
    """List available schemas in a database."""
    require_admin(user)
    
    try:
        client = get_mssql_client(connection_id, db)
        schemas = client.get_schemas()
        return SchemaListResponse(schemas=schemas)
        
    except MSSQLConnectionError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        )


@router.get("/connections/{connection_id}/browse", response_model=SchemaBrowseResponse)
async def browse_schema(
    connection_id: str,
    schema_name: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> SchemaBrowseResponse:
    """List views and tables in a schema."""
    require_admin(user)
    
    try:
        client = get_mssql_client(connection_id, db)
        objects = client.get_views_in_schema(schema_name)
        
        return SchemaBrowseResponse(
            schema_name=schema_name,
            objects=[SchemaObjectResponse(name=o["name"], type=o["type"]) for o in objects],
        )
        
    except MSSQLConnectionError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(e),
        )


# ═══════════════════════════════════════════════════════════════════════════════
# VIEW ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.post("/views", response_model=ViewResponse, status_code=status.HTTP_201_CREATED)
async def create_view(
    request: ViewCreateRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ViewResponse:
    """Register a new database view."""
    require_super_admin(user)
    
    registry = AllowlistRegistry(db)
    
    # Generate defaults for optional fields
    display_name = request.display_name or request.view_name.replace('_', ' ').title()
    description = request.description or f"Database view: {request.schema_name}.{request.view_name}"
    
    # Generate default example queries if not provided
    example_queries = []
    if request.example_queries:
        example_queries = [eq.model_dump() for eq in request.example_queries]
    else:
        # Auto-generate basic example queries
        example_queries = [
            {"question": f"Show me data from {display_name}", "sql": f"SELECT * FROM [{request.schema_name}].[{request.view_name}]"},
            {"question": f"What is the total count in {display_name}?", "sql": f"SELECT COUNT(*) as total FROM [{request.schema_name}].[{request.view_name}]"},
        ]
    
    # Handle department -> allowed_departments
    allowed_departments = request.allowed_departments
    if not allowed_departments and request.department:
        allowed_departments = [request.department]
    
    try:
        view = registry.register_view(
            connection_id=request.connection_id,
            schema_name=request.schema_name,
            view_name=request.view_name,
            display_name=display_name,
            description=description,
            business_domain=request.business_domain,
            data_freshness=request.data_freshness,
            access_level=request.access_level,
            allowed_departments=allowed_departments,
            example_queries=example_queries,
            keywords=request.keywords,
            row_limit=request.row_limit,
            created_by=user.user_id,
        )
        
        # Update snapshot sync setting
        view.enable_snapshot_sync = request.enable_snapshot_sync
        db.commit()
        db.refresh(view)

        # Auto-introspect columns immediately so NL2SQL works without manual refresh
        try:
            view = registry.refresh_columns(view.id)
        except Exception as col_err:
            # Non-fatal: view is registered, columns just won't be populated yet
            import structlog as _sl
            _sl.get_logger().warning(
                "auto_column_refresh_failed",
                view_id=view.id,
                error=str(col_err),
            )

        return _view_to_response(view, db)

    except AllowlistError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.get("/views", response_model=ViewListResponse)
async def list_views(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    connection_id: Optional[str] = None,
    department: Optional[str] = None,
    active_only: bool = True,
) -> ViewListResponse:
    """List registered database views."""
    registry = AllowlistRegistry(db)
    
    # Use user's department if not specified and not admin
    if not department and not user.is_super_admin:
        department = user.department
    
    views = registry.get_active_views(
        connection_id=connection_id,
        department=department if not user.is_super_admin else None,
        access_level=user.access_level if not user.is_super_admin else None,
    )
    
    if not active_only:
        # Include inactive views for admins
        if user.is_super_admin or user.access_level == "L4":
            inactive = db.query(DBViewSource).filter(
                DBViewSource.is_active == False,
            ).all()
            views = list(views) + list(inactive)
    
    return ViewListResponse(
        views=[_view_to_response(v, db) for v in views],
        total=len(views),
    )


@router.get("/views/{view_id}", response_model=ViewResponse)
async def get_view(
    view_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ViewResponse:
    """Get a specific view."""
    registry = AllowlistRegistry(db)
    view = registry.get_view(view_id)
    
    if not view:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="View not found",
        )
    
    # Check access
    if not user.is_super_admin:
        if view.allowed_departments and user.department not in view.allowed_departments:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have access to this view",
            )
    
    return _view_to_response(view, db)


@router.put("/views/{view_id}", response_model=ViewResponse)
async def update_view(
    view_id: str,
    request: ViewUpdateRequest,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ViewResponse:
    """Update a view's metadata."""
    require_super_admin(user)
    
    registry = AllowlistRegistry(db)
    
    # Build updates dict
    updates = {}
    if request.display_name is not None:
        updates["display_name"] = request.display_name
    if request.description is not None:
        updates["description"] = request.description
    if request.business_domain is not None:
        updates["business_domain"] = request.business_domain
    if request.data_freshness is not None:
        updates["data_freshness"] = request.data_freshness
    if request.access_level is not None:
        updates["access_level"] = request.access_level
    if request.allowed_departments is not None:
        updates["allowed_departments"] = request.allowed_departments
    if request.example_queries is not None:
        updates["example_queries"] = [eq.model_dump() for eq in request.example_queries]
    if request.keywords is not None:
        updates["keywords"] = request.keywords
    if request.row_limit is not None:
        updates["row_limit"] = request.row_limit
    if request.enable_snapshot_sync is not None:
        updates["enable_snapshot_sync"] = request.enable_snapshot_sync
    if request.columns is not None:
        # Merge column descriptions with existing columns
        view = registry.get_view(view_id)
        if view and view.columns:
            col_updates = {c.name: c.model_dump() for c in request.columns}
            for col in view.columns:
                if col["name"] in col_updates:
                    col.update(col_updates[col["name"]])
            updates["columns"] = view.columns
    
    try:
        view = registry.update_view(view_id, **updates)
        return _view_to_response(view, db)
        
    except AllowlistError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.delete("/views/{view_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_view(
    view_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Deactivate a view (soft delete)."""
    require_super_admin(user)
    
    registry = AllowlistRegistry(db)
    
    try:
        registry.deactivate_view(view_id)
    except AllowlistError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


@router.get("/views/{view_id}/preview", response_model=ViewPreviewResponse)
async def preview_view(
    view_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(default=10, ge=1, le=100),
) -> ViewPreviewResponse:
    """Preview data from a view."""
    require_admin(user)
    
    registry = AllowlistRegistry(db)
    view = registry.get_view(view_id)
    
    if not view:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="View not found",
        )
    
    try:
        client = get_mssql_client(view.connection_id, db)
        rows = client.preview_view(view.schema_name, view.view_name, limit=limit)
        
        columns = list(rows[0].keys()) if rows else []
        
        return ViewPreviewResponse(
            view_name=view.display_name,
            columns=columns,
            rows=rows,
            row_count=len(rows),
        )
        
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Failed to preview data: {str(e)}",
        )


@router.post("/views/{view_id}/refresh", response_model=ViewResponse)
async def refresh_view_columns(
    view_id: str,
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ViewResponse:
    """Refresh column metadata from the database."""
    require_admin(user)
    
    registry = AllowlistRegistry(db)
    
    try:
        view = registry.refresh_columns(view_id)
        return _view_to_response(view, db)
        
    except AllowlistError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )


# ═══════════════════════════════════════════════════════════════════════════════
# AUDIT ENDPOINTS
# ═══════════════════════════════════════════════════════════════════════════════


@router.get("/audit", response_model=AuditLogResponse)
async def get_audit_log(
    user: Annotated[UserContext, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
    view_id: Optional[str] = None,
    user_id: Optional[str] = None,
    success_only: Optional[bool] = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> AuditLogResponse:
    """Get database query audit log."""
    require_super_admin(user)
    
    query = db.query(SQLAuditLog)
    
    if view_id:
        query = query.filter(SQLAuditLog.view_id == view_id)
    if user_id:
        query = query.filter(SQLAuditLog.user_id == user_id)
    if success_only is not None:
        query = query.filter(SQLAuditLog.success == success_only)
    
    # Get total count
    total = query.count()
    
    # Get paginated results
    entries = query.order_by(desc(SQLAuditLog.executed_at)).offset(offset).limit(limit).all()
    
    # Get view names for display
    view_names = {}
    view_ids = {e.view_id for e in entries}
    if view_ids:
        views = db.query(DBViewSource).filter(DBViewSource.id.in_(view_ids)).all()
        view_names = {v.id: v.display_name for v in v.id}
    
    return AuditLogResponse(
        entries=[
            AuditLogEntryResponse(
                id=e.id,
                user_id=e.user_id,
                view_name=view_names.get(e.view_id, "Unknown"),
                question=e.question,
                generated_sql=e.generated_sql,
                row_count=e.row_count,
                output_type=e.output_type,
                duration_ms=e.duration_ms,
                success=e.success,
                error_message=e.error_message,
                executed_at=e.executed_at,
            )
            for e in entries
        ],
        total=total,
    )
