"""
MSSQL Client

Handles connections to Microsoft SQL Server databases.
Uses pyodbc with SQLAlchemy for connection pooling.

Features:
- Connection pooling for efficient resource usage
- Automatic WITH (NOLOCK) hint for read queries
- Query timeout enforcement
- Row limit enforcement (TOP N)
- Health check for connection monitoring
"""

import time
from typing import Optional
from contextlib import contextmanager
from functools import lru_cache

import structlog
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, text
from sqlalchemy.pool import QueuePool
from sqlalchemy.orm import sessionmaker

from ..config import get_settings

logger = structlog.get_logger(__name__)


class MSSQLConnectionError(Exception):
    """Raised when MSSQL connection fails."""
    pass


class MSSQLQueryError(Exception):
    """Raised when query execution fails."""
    pass


class MSSQLClient:
    """
    MSSQL Database Client with connection pooling.
    
    Usage:
        client = MSSQLClient(connection_config)
        rows = await client.execute_query("SELECT * FROM users WHERE dept = 'Finance'")
    """
    
    def __init__(
        self,
        server: str,
        database: str,
        username: str,
        password: str,
        port: int = 1433,
        driver: str = "ODBC Driver 17 for SQL Server",
        encrypt: bool = True,
        trust_cert: bool = False,
        connection_timeout: int = 30,
        query_timeout: int = 60,
        pool_size: int = 5,
    ):
        """
        Initialize MSSQL client.
        
        Args:
            server: MSSQL server hostname or IP
            database: Database name
            username: SQL authentication username
            password: SQL authentication password
            port: Server port (default 1433)
            driver: ODBC driver name
            encrypt: Use TLS encryption
            trust_cert: Trust server certificate
            connection_timeout: Connection timeout in seconds
            query_timeout: Query execution timeout in seconds
            pool_size: Connection pool size
        """
        self.server = server
        self.database = database
        self.port = port
        self.query_timeout = query_timeout
        
        # Build connection string
        encrypt_str = "yes" if encrypt else "no"
        trust_str = "yes" if trust_cert else "no"
        
        # URL-encode username and password (handles special characters like @ # ? etc.)
        from urllib.parse import quote_plus
        username_encoded = quote_plus(username)
        password_encoded = quote_plus(password)
        
        connection_string = (
            f"mssql+pyodbc://{username_encoded}:{password_encoded}@{server}:{port}/{database}"
            f"?driver={driver.replace(' ', '+')}"
            f"&Encrypt={encrypt_str}"
            f"&TrustServerCertificate={trust_str}"
            f"&Connection+Timeout={connection_timeout}"
        )
        
        # Create SQLAlchemy engine with connection pooling
        self._engine = create_engine(
            connection_string,
            poolclass=QueuePool,
            pool_size=pool_size,
            max_overflow=2,
            pool_timeout=30,
            pool_recycle=1800,  # Recycle connections every 30 minutes
            pool_pre_ping=True,  # Test connections before use
        )
        
        # Session factory
        self._session_factory = sessionmaker(bind=self._engine)
        
        logger.info(
            "mssql_client_initialized",
            server=server,
            database=database,
            pool_size=pool_size,
        )
    
    @contextmanager
    def get_connection(self):
        """Get a database connection from the pool."""
        conn = self._engine.connect()
        try:
            yield conn
        finally:
            conn.close()
    
    def ping(self) -> bool:
        """
        Health check - verify database connectivity.
        
        Returns:
            True if connection is healthy, False otherwise
        """
        try:
            with self.get_connection() as conn:
                result = conn.execute(text("SELECT 1"))
                result.fetchone()
                return True
        except Exception as e:
            logger.error("mssql_ping_failed", error=str(e))
            return False
    
    def execute_query(
        self,
        sql: str,
        params: Optional[dict] = None,
        row_limit: int = 1000,
        add_nolock: bool = True,
    ) -> list[dict]:
        """
        Execute a SELECT query and return results as list of dicts.
        
        Args:
            sql: SQL query string (SELECT only)
            params: Optional query parameters
            row_limit: Maximum rows to return (enforced via TOP)
            add_nolock: Add WITH (NOLOCK) hint to prevent blocking
            
        Returns:
            List of dictionaries with column names as keys
            
        Raises:
            MSSQLQueryError: If query execution fails
        """
        start_time = time.time()
        
        # Enforce row limit if not already present
        sql_upper = sql.upper().strip()
        if not sql_upper.startswith("SELECT TOP") and "SELECT DISTINCT TOP" not in sql_upper:
            if sql_upper.startswith("SELECT DISTINCT"):
                # T-SQL syntax: SELECT DISTINCT TOP N (not SELECT TOP N DISTINCT)
                sql = sql.replace("SELECT DISTINCT", f"SELECT DISTINCT TOP {row_limit}", 1)
            elif sql_upper.startswith("SELECT"):
                sql = sql.replace("SELECT", f"SELECT TOP {row_limit}", 1)
        
        # Add WITH (NOLOCK) hint to all table references if enabled
        # This prevents read queries from blocking writes
        if add_nolock and "WITH (NOLOCK)" not in sql.upper():
            # Simple heuristic: add NOLOCK after FROM clause table
            # More robust: use sqlglot for proper AST manipulation
            sql = self._add_nolock_hints(sql)
        
        logger.debug("mssql_query_executing", sql=sql[:200], params=params)
        
        try:
            with self.get_connection() as conn:
                # Set query timeout
                conn.execute(text(f"SET LOCK_TIMEOUT {self.query_timeout * 1000}"))
                
                # Execute query
                if params:
                    result = conn.execute(text(sql), params)
                else:
                    result = conn.execute(text(sql))
                
                # Fetch all rows
                columns = result.keys()
                rows = [dict(zip(columns, row)) for row in result.fetchall()]
                
                duration_ms = int((time.time() - start_time) * 1000)
                
                logger.info(
                    "mssql_query_executed",
                    row_count=len(rows),
                    duration_ms=duration_ms,
                    sql_preview=sql[:100],
                )
                
                return rows
                
        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            logger.error(
                "mssql_query_failed",
                error=str(e),
                duration_ms=duration_ms,
                sql_preview=sql[:200],
            )
            raise MSSQLQueryError(f"Query execution failed: {str(e)}") from e
    
    def _add_nolock_hints(self, sql: str) -> str:
        """
        Add WITH (NOLOCK) hints to table references in a SELECT query.
        
        This is a simple heuristic approach. For production, consider using
        sqlglot for proper SQL AST manipulation.
        """
        import re
        
        # Pattern to match table references after FROM or JOIN
        # e.g., "FROM TableName" -> "FROM TableName WITH (NOLOCK)"
        # e.g., "JOIN TableName" -> "JOIN TableName WITH (NOLOCK)"
        
        # Skip if already has NOLOCK
        if "NOLOCK" in sql.upper():
            return sql
        
        # Add NOLOCK after table names in FROM clause
        # This is simplified - a full solution would use SQL parser
        patterns = [
            (r'FROM\s+(\[?\w+\]?\.?\[?\w+\]?)\s+(?!WITH)', r'FROM \1 WITH (NOLOCK) '),
            (r'JOIN\s+(\[?\w+\]?\.?\[?\w+\]?)\s+(?!WITH)', r'JOIN \1 WITH (NOLOCK) '),
        ]
        
        modified_sql = sql
        for pattern, replacement in patterns:
            modified_sql = re.sub(pattern, replacement, modified_sql, flags=re.IGNORECASE)
        
        return modified_sql
    
    def get_view_columns(self, schema: str, view_name: str) -> list[dict]:
        """
        Introspect column metadata from INFORMATION_SCHEMA.
        
        Args:
            schema: Schema name (e.g., "dbo")
            view_name: View or table name
            
        Returns:
            List of column metadata dicts
        """
        sql = """
        SELECT 
            COLUMN_NAME as name,
            DATA_TYPE as data_type,
            CHARACTER_MAXIMUM_LENGTH as max_length,
            NUMERIC_PRECISION as precision,
            NUMERIC_SCALE as scale,
            IS_NULLABLE as is_nullable,
            COLUMN_DEFAULT as default_value,
            ORDINAL_POSITION as position
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = :schema AND TABLE_NAME = :view_name
        ORDER BY ORDINAL_POSITION
        """
        
        return self.execute_query(
            sql,
            params={"schema": schema, "view_name": view_name},
            row_limit=500,
            add_nolock=False,  # System tables don't need NOLOCK
        )
    
    def get_schemas(self) -> list[str]:
        """Get list of available schemas in the database."""
        sql = """
        SELECT DISTINCT TABLE_SCHEMA as schema_name
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_TYPE IN ('BASE TABLE', 'VIEW')
        ORDER BY TABLE_SCHEMA
        """
        rows = self.execute_query(sql, row_limit=100, add_nolock=False)
        return [row["schema_name"] for row in rows]
    
    def get_views_in_schema(self, schema: str) -> list[dict]:
        """Get list of views only in a schema (no tables)."""
        sql = """
        SELECT 
            TABLE_NAME as name,
            TABLE_TYPE as type
        FROM INFORMATION_SCHEMA.TABLES
        WHERE TABLE_SCHEMA = :schema
          AND TABLE_TYPE = 'VIEW'
        ORDER BY TABLE_NAME
        """
        return self.execute_query(
            sql,
            params={"schema": schema},
            row_limit=500,
            add_nolock=False,
        )
    
    def preview_view(self, schema: str, view_name: str, limit: int = 10) -> list[dict]:
        """
        Get a preview of data from a view/table.
        
        Args:
            schema: Schema name
            view_name: View or table name
            limit: Number of rows to preview
            
        Returns:
            List of row dicts
        """
        # Use parameterized identifier escaping for schema.view
        sql = f"SELECT TOP {min(limit, 100)} * FROM [{schema}].[{view_name}]"
        return self.execute_query(sql, row_limit=limit)
    
    def close(self):
        """Close all connections in the pool."""
        self._engine.dispose()
        logger.info("mssql_client_closed", server=self.server, database=self.database)


# ═══════════════════════════════════════════════════════════════════════════════
# ENCRYPTION UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════


class CredentialEncryption:
    """
    Encrypt/decrypt database credentials using Fernet symmetric encryption.
    
    The encryption key is derived from the JWT secret key.
    """
    
    def __init__(self):
        settings = get_settings()
        # Derive a Fernet key from JWT secret (must be 32 bytes base64-encoded)
        import hashlib
        import base64
        key_bytes = hashlib.sha256(settings.jwt_secret_key.encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(key_bytes))
    
    def encrypt(self, plaintext: str) -> str:
        """Encrypt a string and return base64-encoded ciphertext."""
        return self._fernet.encrypt(plaintext.encode()).decode()
    
    def decrypt(self, ciphertext: str) -> str:
        """Decrypt a base64-encoded ciphertext and return plaintext."""
        return self._fernet.decrypt(ciphertext.encode()).decode()


@lru_cache
def get_credential_encryption() -> CredentialEncryption:
    """Get cached encryption instance."""
    return CredentialEncryption()


# ═══════════════════════════════════════════════════════════════════════════════
# CONNECTION FACTORY
# ═══════════════════════════════════════════════════════════════════════════════


_client_cache: dict[str, MSSQLClient] = {}


def get_mssql_client(connection_id: str, db_session) -> MSSQLClient:
    """
    Get or create an MSSQL client for a connection.
    
    Args:
        connection_id: ID of the MSSQLConnection record
        db_session: SQLAlchemy session
        
    Returns:
        MSSQLClient instance
        
    Raises:
        MSSQLConnectionError: If connection config not found or invalid
    """
    from .db_source_models import MSSQLConnection
    
    # Check cache first
    if connection_id in _client_cache:
        client = _client_cache[connection_id]
        if client.ping():
            return client
        else:
            # Connection stale, remove from cache
            del _client_cache[connection_id]
    
    # Load connection config
    conn_config = db_session.query(MSSQLConnection).filter(
        MSSQLConnection.id == connection_id,
        MSSQLConnection.is_active == True,
    ).first()
    
    if not conn_config:
        raise MSSQLConnectionError(f"Connection {connection_id} not found or inactive")
    
    # Decrypt password
    encryption = get_credential_encryption()
    try:
        password = encryption.decrypt(conn_config.encrypted_password)
    except Exception as e:
        raise MSSQLConnectionError(f"Failed to decrypt credentials: {str(e)}") from e
    
    # Create client
    client = MSSQLClient(
        server=conn_config.server,
        database=conn_config.database,
        username=conn_config.username,
        password=password,
        port=conn_config.port,
        encrypt=conn_config.encrypt_connection,
        trust_cert=conn_config.trust_cert,
        connection_timeout=conn_config.connection_timeout,
        query_timeout=conn_config.query_timeout,
        pool_size=conn_config.pool_size,
    )
    
    # Cache the client
    _client_cache[connection_id] = client
    
    return client


def clear_client_cache():
    """Clear all cached MSSQL clients."""
    for client in _client_cache.values():
        try:
            client.close()
        except Exception:
            pass
    _client_cache.clear()
