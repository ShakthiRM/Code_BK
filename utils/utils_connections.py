from utils.utils_secure_azure_credential import get_secure_credential
import os
import struct
import logging
import pyodbc
import time
import threading
from sqlalchemy import create_engine, event, text
from sqlalchemy.pool import QueuePool

"""
Utils Connections Module
========================

This module provides database connection utilities for Azure SQL/Fabric SQL Database
with SQLAlchemy-based connection pooling for improved performance.

Overview:
    - Establishes secure connections to Azure SQL Database using Azure AD authentication
    - Uses explicit Managed Identity / Azure CLI selection via `get_secure_credential()`
    - Implements token-based authentication with ODBC driver
    - **Connection pooling**: Maintains a pool of reusable connections to reduce latency
    - **Token caching**: Caches Azure AD tokens and refreshes before expiry

Functions:
    - get_sql_connection: Returns a pooled, authenticated SQL database connection
    - close_connection_pool: Gracefully shuts down the connection pool
    - get_pool_status: Returns current pool statistics

Dependencies:
    - Azure Identity SDK for credential management
    - PyODBC for database connectivity
    - SQLAlchemy for connection pooling
    - ODBC Driver 18 for SQL Server

Pool Configuration:
    - pool_size: 5 (base connections kept open)
    - max_overflow: 5 (additional connections when pool exhausted)
    - pool_pre_ping: True (validates connections before use)
    - pool_recycle: 1800 (recycle connections after 30 minutes)
"""

# Pool configuration constants
POOL_SIZE = 15
MAX_OVERFLOW = 15
POOL_RECYCLE_SECONDS = 1800  # 30 minutes
TOKEN_REFRESH_BUFFER_SECONDS = 300  # Refresh token 5 minutes before expiry
SQL_COPT_SS_ACCESS_TOKEN = 1256


class _ConnectionPoolManager:
    """
    Thread-safe singleton manager for SQLAlchemy connection pool with Azure AD token caching.
    
    This class handles:
    - Lazy initialization of the connection pool
    - Azure AD token caching with automatic refresh before expiry
    - Thread-safe access to shared resources
    - Connection health validation via pool_pre_ping
    """
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._engine = None
        self._token_cache = None
        self._token_expiry = 0
        self._token_lock = threading.Lock()
        self._engine_lock = threading.Lock()
        self._credential = None
        self._conn_str = None
        self._initialized = True
    
    def _get_cached_token(self):
        """
        Get a cached Azure AD token, refreshing if expired or near expiry.
        
        Returns:
            bytes: Token struct ready for ODBC driver injection.
        """
        current_time = time.time()
        
        # Check if token needs refresh (with buffer before actual expiry)
        if self._token_cache is None or current_time >= (self._token_expiry - TOKEN_REFRESH_BUFFER_SECONDS):
            with self._token_lock:
                # Double-check after acquiring lock
                if self._token_cache is None or current_time >= (self._token_expiry - TOKEN_REFRESH_BUFFER_SECONDS):
                    logging.info("Refreshing Azure AD token for connection pool...")
                    
                    if self._credential is None:
                        self._credential = get_secure_credential()
                    
                    token = self._credential.get_token("https://database.windows.net/.default")
                    
                    # Build token struct for ODBC driver
                    token_bytes = token.token.encode("utf-16-le")
                    self._token_cache = struct.pack(
                        f"<I{len(token_bytes)}s", len(token_bytes), token_bytes
                    )
                    self._token_expiry = token.expires_on
                    
                    logging.info(f"Token refreshed, expires at {self._token_expiry} (in {self._token_expiry - current_time:.0f}s)")
        
        return self._token_cache
    
    def _create_pyodbc_connection(self):
        """
        Factory function to create a new pyodbc connection with current token.
        Used by SQLAlchemy pool when it needs a new connection.
        
        Returns:
            pyodbc.Connection: New authenticated database connection.
        """
        token_struct = self._get_cached_token()
        
        conn = pyodbc.connect(
            self._conn_str,
            attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct},
            timeout=60,
        )
        
        logging.debug("Created new pooled connection")
        return conn
    
    def _initialize_engine(self):
        """
        Initialize the SQLAlchemy engine with connection pool.
        Called lazily on first connection request.
        """
        if self._engine is not None:
            return
        
        with self._engine_lock:
            if self._engine is not None:
                return
            
            # Get connection details from environment
            server = os.environ.get("SQL_SERVER")
            database = os.environ.get("SQL_DATABASE")
            
            if not server:
                raise ValueError("SQL_SERVER environment variable is required")
            if not database:
                raise ValueError("SQL_DATABASE environment variable is required")
            
            # Build connection string for pyodbc
            self._conn_str = (
                f"DRIVER={{ODBC Driver 18 for SQL Server}};"
                f"SERVER={server},1433;"
                f"DATABASE={database};"
                f"Encrypt=yes;TrustServerCertificate=no;"
            )
            
            logging.info(f"Initializing connection pool for {server}/{database}")
            logging.info(f"Pool config: size={POOL_SIZE}, max_overflow={MAX_OVERFLOW}, recycle={POOL_RECYCLE_SECONDS}s")
            
            # Create SQLAlchemy engine with custom creator function
            # Using a dummy URL since we provide our own connection creator
            self._engine = create_engine(
                "mssql+pyodbc://",
                creator=self._create_pyodbc_connection,
                poolclass=QueuePool,
                pool_size=POOL_SIZE,
                max_overflow=MAX_OVERFLOW,
                pool_pre_ping=True,  # Validate connections before use
                pool_recycle=POOL_RECYCLE_SECONDS,  # Recycle connections periodically
                echo_pool=False,  # Set to True for pool debugging
            )
            
            logging.info("Connection pool initialized successfully")
    
    def get_connection(self):
        """
        Get a connection from the pool.
        
        The connection is managed by SQLAlchemy's pool. When the caller
        calls .close() on the returned connection, it returns to the pool
        rather than being destroyed.
        
        Returns:
            pyodbc.Connection: Pooled database connection.
        """
        self._initialize_engine()
        
        # Get raw DBAPI connection from pool
        # This returns the underlying pyodbc connection
        conn = self._engine.raw_connection()
        
        return conn
    
    def close_pool(self):
        """
        Dispose of the connection pool and close all connections.
        Use during graceful shutdown.
        """
        with self._engine_lock:
            if self._engine is not None:
                logging.info("Closing connection pool...")
                self._engine.dispose()
                self._engine = None
                logging.info("Connection pool closed")
        
        with self._token_lock:
            self._token_cache = None
            self._token_expiry = 0
    
    def get_pool_status(self):
        """
        Get current pool statistics.
        
        Returns:
            dict: Pool status including checked out/in counts, or None if pool not initialized.
        """
        if self._engine is None:
            return {"status": "not_initialized"}
        
        pool = self._engine.pool
        return {
            "status": "active",
            "pool_size": pool.size(),
            "checked_in": pool.checkedin(),
            "checked_out": pool.checkedout(),
            "overflow": pool.overflow(),
            "invalid": pool.invalidated_count if hasattr(pool, 'invalidated_count') else 0,
        }


# Global pool manager instance
_pool_manager = _ConnectionPoolManager()


def get_sql_connection():
    """
    Get an authenticated connection to Azure SQL/Fabric SQL Database from the pool.

    Uses SQLAlchemy connection pooling with Azure AD token-based authentication.
    Connections are reused from the pool, significantly reducing connection overhead.
    
    When finished, call .close() on the connection to return it to the pool
    (the connection is not actually closed, just returned for reuse).

    Args:
        None

    Returns:
        pyodbc.Connection: Pooled database connection object.

    Raises:
        ValueError: If SQL_SERVER or SQL_DATABASE environment variables are missing.
        Exception: If connection fails.

    Environment Variables:
        SQL_SERVER: Azure SQL server hostname.
        SQL_DATABASE: Target database name.
    
    Example:
        conn = get_sql_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users")
        results = cursor.fetchall()
        cursor.close()
        conn.close()  # Returns connection to pool, does not close it
    """
    try:
        return _pool_manager.get_connection()
    except Exception as e:
        logging.error(f"Failed to get pooled SQL connection: {str(e)}")
        raise Exception(f"Unable to connect to Fabric SQL Database: {str(e)}")


def close_connection_pool():
    """
    Gracefully close the connection pool and release all connections.
    
    Call this during application shutdown or when connection pool needs to be reset.
    After calling this, the next call to get_sql_connection() will reinitialize the pool.
    """
    _pool_manager.close_pool()


def get_pool_status():
    """
    Get current connection pool statistics.
    
    Returns:
        dict: Pool status with keys:
            - status: 'active' or 'not_initialized'
            - pool_size: Configured pool size
            - checked_in: Connections available in pool
            - checked_out: Connections currently in use
            - overflow: Overflow connections created
    """
    return _pool_manager.get_pool_status()
