"""
Allowlist Registry Service

Manages the registry of allowed database views/tables that can be queried via NL2SQL.
Provides schema introspection, view registration, and access control checks.
"""

from typing import Optional
from datetime import datetime

import structlog
from sqlalchemy.orm import Session

from ..db.db_source_models import DBViewSource, MSSQLConnection
from ..db.mssql_client import get_mssql_client, MSSQLConnectionError

logger = structlog.get_logger(__name__)


class AllowlistError(Exception):
    """Raised when allowlist operation fails."""
    pass


class ViewNotAllowedError(Exception):
    """Raised when a query references a non-allowlisted view."""
    pass


class AllowlistRegistry:
    """
    Manages the allowlist of database views that can be queried.
    
    Key responsibilities:
    - Register new views with schema introspection
    - Check if a view is allowed before query execution
    - Enforce access control (department + level)
    - Provide view metadata for NL2SQL prompts
    """
    
    def __init__(self, db: Session):
        """
        Initialize registry with database session.
        
        Args:
            db: SQLAlchemy session
        """
        self.db = db
    
    def register_view(
        self,
        connection_id: str,
        schema_name: str,
        view_name: str,
        display_name: str,
        description: str,
        business_domain: str = "General",
        data_freshness: str = "Daily",
        access_level: str = "L2",
        allowed_departments: Optional[list[str]] = None,
        example_queries: Optional[list[dict]] = None,
        keywords: Optional[list[str]] = None,
        row_limit: int = 1000,
        created_by: str = None,
    ) -> DBViewSource:
        """
        Register a new database view in the allowlist.
        
        Auto-introspects column metadata from INFORMATION_SCHEMA.
        
        Args:
            connection_id: ID of the MSSQL connection
            schema_name: Database schema (e.g., "dbo")
            view_name: View or table name
            display_name: Human-readable name
            description: Rich business context description
            business_domain: Domain category (Finance, HR, etc.)
            data_freshness: How often data updates
            access_level: Minimum access level required (L1-L4)
            allowed_departments: List of departments that can access (None = all)
            example_queries: List of example NL->SQL pairs
            keywords: Synonyms/keywords for RAG matching
            row_limit: Maximum rows to return
            created_by: User ID who registered the view
            
        Returns:
            Created DBViewSource record
            
        Raises:
            AllowlistError: If registration fails
        """
        # Validate connection exists
        connection = self.db.query(MSSQLConnection).filter(
            MSSQLConnection.id == connection_id,
            MSSQLConnection.is_active == True,
        ).first()
        
        if not connection:
            raise AllowlistError(f"Connection {connection_id} not found or inactive")
        
        # Check for duplicate
        existing = self.db.query(DBViewSource).filter(
            DBViewSource.connection_id == connection_id,
            DBViewSource.schema_name == schema_name,
            DBViewSource.view_name == view_name,
            DBViewSource.is_active == True,
        ).first()
        
        if existing:
            raise AllowlistError(
                f"View {schema_name}.{view_name} is already registered "
                f"(ID: {existing.id})"
            )
        
        # Introspect columns from database
        try:
            client = get_mssql_client(connection_id, self.db)
            columns = client.get_view_columns(schema_name, view_name)
            
            if not columns:
                raise AllowlistError(
                    f"View {schema_name}.{view_name} not found in database "
                    "or has no columns"
                )
            
            # Format column metadata
            column_metadata = []
            for col in columns:
                col_meta = {
                    "name": col["name"],
                    "data_type": self._format_data_type(col),
                    "description": "",  # To be filled by admin
                    "is_key": False,
                    "is_filterable": True,
                    "is_nullable": col.get("is_nullable", "YES") == "YES",
                }
                column_metadata.append(col_meta)
            
            logger.info(
                "view_columns_introspected",
                schema=schema_name,
                view=view_name,
                column_count=len(column_metadata),
            )
            
        except MSSQLConnectionError as e:
            raise AllowlistError(f"Failed to connect to database: {str(e)}") from e
        except Exception as e:
            raise AllowlistError(f"Failed to introspect columns: {str(e)}") from e
        
        # Validate example queries (minimum 2 required)
        if not example_queries or len(example_queries) < 2:
            raise AllowlistError(
                "At least 2 example queries are required for accurate NL2SQL generation"
            )
        
        # Create view record
        view = DBViewSource(
            connection_id=connection_id,
            schema_name=schema_name,
            view_name=view_name,
            display_name=display_name,
            description=description,
            business_domain=business_domain,
            data_freshness=data_freshness,
            columns=column_metadata,
            example_queries=example_queries,
            keywords=keywords or [],
            access_level=access_level,
            allowed_departments=allowed_departments,
            row_limit=row_limit,
            is_active=True,
            is_indexed=False,
            created_by=created_by,
        )
        
        self.db.add(view)
        self.db.commit()
        self.db.refresh(view)
        
        logger.info(
            "view_registered",
            view_id=view.id,
            schema=schema_name,
            view=view_name,
            display_name=display_name,
            column_count=len(column_metadata),
        )
        
        return view
    
    def _format_data_type(self, column: dict) -> str:
        """Format column data type with precision/scale if applicable."""
        data_type = column.get("data_type", "unknown")
        
        # Add precision for numeric types
        if data_type in ("decimal", "numeric"):
            precision = column.get("precision", 18)
            scale = column.get("scale", 2)
            return f"{data_type}({precision},{scale})"
        
        # Add length for string types
        if data_type in ("varchar", "nvarchar", "char", "nchar"):
            max_length = column.get("max_length")
            if max_length == -1:
                return f"{data_type}(max)"
            elif max_length:
                return f"{data_type}({max_length})"
        
        return data_type
    
    def get_view(self, view_id: str) -> Optional[DBViewSource]:
        """Get a view by ID."""
        return self.db.query(DBViewSource).filter(
            DBViewSource.id == view_id,
            DBViewSource.is_active == True,
        ).first()
    
    def get_view_by_name(
        self,
        connection_id: str,
        schema_name: str,
        view_name: str,
    ) -> Optional[DBViewSource]:
        """Get a view by schema.name."""
        return self.db.query(DBViewSource).filter(
            DBViewSource.connection_id == connection_id,
            DBViewSource.schema_name == schema_name,
            DBViewSource.view_name == view_name,
            DBViewSource.is_active == True,
        ).first()
    
    def get_active_views(
        self,
        connection_id: Optional[str] = None,
        department: Optional[str] = None,
        access_level: Optional[str] = None,
    ) -> list[DBViewSource]:
        """
        Get all active views, optionally filtered.
        
        Args:
            connection_id: Filter by connection
            department: Filter by department access
            access_level: Filter by minimum access level
            
        Returns:
            List of DBViewSource records
        """
        query = self.db.query(DBViewSource).filter(DBViewSource.is_active == True)
        
        if connection_id:
            query = query.filter(DBViewSource.connection_id == connection_id)
        
        # Join with connection to check connection is also active
        query = query.join(MSSQLConnection).filter(MSSQLConnection.is_active == True)
        
        views = query.all()
        
        # Filter by department access (Python-side since it's JSON)
        if department:
            views = [
                v for v in views
                if v.allowed_departments is None or department in v.allowed_departments
            ]
        
        # Filter by access level
        if access_level:
            level_order = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}
            user_level = level_order.get(access_level, 1)
            views = [
                v for v in views
                if level_order.get(v.access_level, 4) <= user_level
            ]
        
        return views
    
    def is_allowed(
        self,
        view_name: str,
        schema_name: Optional[str] = None,
        connection_id: Optional[str] = None,
        department: Optional[str] = None,
        access_level: Optional[str] = None,
    ) -> bool:
        """
        Check if a view is in the allowlist and accessible.
        
        Args:
            view_name: View name to check
            schema_name: Optional schema name
            connection_id: Optional connection ID
            department: User's department
            access_level: User's access level
            
        Returns:
            True if view is allowed and accessible
        """
        query = self.db.query(DBViewSource).filter(
            DBViewSource.view_name == view_name,
            DBViewSource.is_active == True,
        )
        
        if schema_name:
            query = query.filter(DBViewSource.schema_name == schema_name)
        
        if connection_id:
            query = query.filter(DBViewSource.connection_id == connection_id)
        
        view = query.first()
        
        if not view:
            return False
        
        # Check department access
        if department and view.allowed_departments:
            if department not in view.allowed_departments:
                return False
        
        # Check access level
        if access_level:
            level_order = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}
            user_level = level_order.get(access_level, 1)
            view_level = level_order.get(view.access_level, 4)
            if view_level > user_level:
                return False
        
        return True
    
    def get_allowed_view_names(
        self,
        connection_id: Optional[str] = None,
        department: Optional[str] = None,
        access_level: Optional[str] = None,
    ) -> list[str]:
        """
        Get list of allowed view names for SQL validation.
        
        Returns both schema.view and just view names for flexible matching.
        """
        views = self.get_active_views(connection_id, department, access_level)
        
        names = []
        for v in views:
            names.append(v.view_name)
            names.append(f"{v.schema_name}.{v.view_name}")
            names.append(f"[{v.schema_name}].[{v.view_name}]")
        
        return names
    
    def update_view(
        self,
        view_id: str,
        **updates,
    ) -> DBViewSource:
        """
        Update a view's metadata.
        
        Args:
            view_id: ID of the view to update
            **updates: Fields to update
            
        Returns:
            Updated DBViewSource record
        """
        view = self.get_view(view_id)
        if not view:
            raise AllowlistError(f"View {view_id} not found")
        
        allowed_fields = {
            "display_name", "description", "business_domain", "data_freshness",
            "columns", "example_queries", "keywords", "access_level",
            "allowed_departments", "row_limit", "enable_snapshot_sync",
        }
        
        for key, value in updates.items():
            if key in allowed_fields:
                setattr(view, key, value)
        
        view.updated_at = datetime.utcnow()
        self.db.commit()
        self.db.refresh(view)
        
        logger.info("view_updated", view_id=view_id, updates=list(updates.keys()))
        
        return view
    
    def deactivate_view(self, view_id: str) -> bool:
        """
        Soft-delete a view from the allowlist.
        
        Args:
            view_id: ID of the view to deactivate
            
        Returns:
            True if deactivated successfully
        """
        view = self.get_view(view_id)
        if not view:
            raise AllowlistError(f"View {view_id} not found")
        
        view.is_active = False
        view.updated_at = datetime.utcnow()
        self.db.commit()
        
        logger.info("view_deactivated", view_id=view_id, view_name=view.view_name)
        
        return True
    
    def refresh_columns(self, view_id: str) -> DBViewSource:
        """
        Re-introspect column metadata from the database.
        
        Useful when the underlying view structure changes.
        
        Args:
            view_id: ID of the view to refresh
            
        Returns:
            Updated DBViewSource record
        """
        view = self.get_view(view_id)
        if not view:
            raise AllowlistError(f"View {view_id} not found")
        
        try:
            client = get_mssql_client(view.connection_id, self.db)
            columns = client.get_view_columns(view.schema_name, view.view_name)
            
            # Preserve existing descriptions
            existing_descriptions = {
                col["name"]: col.get("description", "")
                for col in (view.columns or [])
            }
            
            # Format new column metadata
            column_metadata = []
            for col in columns:
                col_meta = {
                    "name": col["name"],
                    "data_type": self._format_data_type(col),
                    "description": existing_descriptions.get(col["name"], ""),
                    "is_key": False,
                    "is_filterable": True,
                    "is_nullable": col.get("is_nullable", "YES") == "YES",
                }
                column_metadata.append(col_meta)
            
            view.columns = column_metadata
            view.updated_at = datetime.utcnow()
            self.db.commit()
            self.db.refresh(view)
            
            logger.info(
                "view_columns_refreshed",
                view_id=view_id,
                column_count=len(column_metadata),
            )
            
            return view
            
        except Exception as e:
            raise AllowlistError(f"Failed to refresh columns: {str(e)}") from e
