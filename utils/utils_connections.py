import os
import struct
import logging
import pyodbc
import threading
from typing import Optional
from queue import Queue, Empty
from contextlib import contextmanager

from utils.utils_credential_cache import get_cached_credential

"""
Utils Connections Module
========================

This module provides database connection utilities for Azure SQL/Fabric SQL Database.

Overview:
    - Establishes secure connections to Azure SQL Database using Azure AD authentication
    - Uses DefaultAzureCredential for managed identity or environment-based authentication
    - Implements token-based authentication with ODBC driver
    - Connection pooling for improved performance and resource management

Functions:
    - get_sql_connection: Creates and returns an authenticated SQL database connection
    - get_pooled_sql_connection: Context manager for pooled connections (recommended)
    - clear_connection_pool: Clear and close all pooled connections
    - get_connection_pool_stats: Get statistics about the connection pool

Dependencies:
    - Azure Identity SDK for credential management
    - PyODBC for database connectivity
    - ODBC Driver 18 for SQL Server

Performance optimizations:
    - Thread-safe connection pooling to reduce connection overhead
    - Automatic connection validation and refresh
    - Configurable pool size via SQL_CONNECTION_POOL_SIZE environment variable
"""

# Connection pool infrastructure
_connection_pool: Optional[Queue] = None
_pool_lock = threading.Lock()
_pool_config = {
    "max_size": int(os.environ.get("SQL_CONNECTION_POOL_SIZE", "10")),
    "server": None,
    "database": None,
}
_pool_stats = {
    "created": 0,
    "reused": 0,
    "closed": 0,
    "active": 0,
}


def _create_new_connection():
    """
    Internal function to create a new SQL connection.
    
    Returns:
        pyodbc.Connection: New database connection object.
        
    Raises:
        ValueError: If SQL_SERVER or SQL_DATABASE environment variables are missing.
        Exception: If connection fails after trying all token scopes.
    """
    try:
        # Connection details - no hardcoded fallbacks for security
        server = os.environ.get("SQL_SERVER")
        database = os.environ.get("SQL_DATABASE")

        if not server:
            raise ValueError("SQL_SERVER environment variable is required")
        if not database:
            raise ValueError("SQL_DATABASE environment variable is required")

        # Get Azure credentials and token
        credential = get_cached_credential()

        # Try both token scopes (Fabric-specific first, then standard Azure SQL)
        token_scopes = [
            "https://database.windows.net/.default",  # Standard Azure SQL scope
            # "https://api.fabric.microsoft.com/.default",  # Fabric-specific scope
        ]

        last_error = None

        for scope in token_scopes:
            try:
                logging.info(f"Getting token with scope: {scope}")
                token = credential.get_token(scope)

                # Build token struct for ODBC driver
                token_bytes = token.token.encode("utf-16-le")
                token_struct = struct.pack(
                    f"<I{len(token_bytes)}s", len(token_bytes), token_bytes
                )
                SQL_COPT_SS_ACCESS_TOKEN = 1256

                # Build connection string (NO Authentication parameter)
                conn_str = (
                    f"DRIVER={{ODBC Driver 18 for SQL Server}};"
                    f"SERVER={server},1433;"
                    f"DATABASE={database};"
                    f"Encrypt=yes;TrustServerCertificate=no;"
                )

                logging.info(f"Attempting connection to {server} with {scope} token...")

                # Connect using attrs_before to inject the access token
                conn = pyodbc.connect(
                    conn_str,
                    attrs_before={SQL_COPT_SS_ACCESS_TOKEN: token_struct},
                    timeout=60,
                )

                logging.info(f"Successfully connected using token scope: {scope}")
                
                with _pool_lock:
                    _pool_stats["created"] += 1
                
                return conn

            except Exception as e:
                last_error = str(e)
                logging.warning(f"Connection failed with scope {scope}: {last_error}")
                continue

        # If both scopes fail, raise the last error
        raise Exception(f"All token scopes failed. Last error: {last_error}")

    except Exception as e:
        logging.error(f"Failed to create SQL connection: {str(e)}")
        raise Exception(f"Unable to connect to Fabric SQL Database: {str(e)}")


def _validate_connection(conn):
    """
    Validate that a connection is still alive and usable.
    
    Args:
        conn (pyodbc.Connection): Connection to validate
        
    Returns:
        bool: True if connection is valid, False otherwise
    """
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT 1")
        cursor.close()
        return True
    except Exception as e:
        logging.warning(f"Connection validation failed: {str(e)}")
        return False


def _initialize_pool():
    """
    Initialize the connection pool if not already initialized.
    Thread-safe initialization using double-check locking pattern.
    """
    global _connection_pool
    
    if _connection_pool is None:
        with _pool_lock:
            if _connection_pool is None:
                _connection_pool = Queue(maxsize=_pool_config["max_size"])
                _pool_config["server"] = os.environ.get("SQL_SERVER")
                _pool_config["database"] = os.environ.get("SQL_DATABASE")
                logging.info(f"Initialized SQL connection pool with max size {_pool_config['max_size']}")


def get_sql_connection():
    """
    Create an authenticated connection to Azure SQL/Fabric SQL Database.

    Uses Azure AD token-based authentication with DefaultAzureCredential
    and ODBC Driver 18 for secure database connectivity.
    
    Note: This function creates a new connection each time. For better performance,
    consider using get_pooled_sql_connection() context manager instead.

    Args:
        None

    Returns:
        pyodbc.Connection: Active database connection object.

    Raises:
        ValueError: If SQL_SERVER or SQL_DATABASE environment variables are missing.
        Exception: If connection fails after trying all token scopes.

    Environment Variables:
        SQL_SERVER: Azure SQL server hostname.
        SQL_DATABASE: Target database name.
    """
    return _create_new_connection()


@contextmanager
def get_pooled_sql_connection():
    """
    Context manager to get a connection from the pool.
    
    Automatically returns the connection to the pool when done.
    Validates connections before returning them and creates new ones if invalid.
    
    Usage:
        with get_pooled_sql_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM table")
            results = cursor.fetchall()
    
    Yields:
        pyodbc.Connection: Active database connection from the pool
        
    Raises:
        Exception: If unable to create a valid connection
    """
    _initialize_pool()
    
    conn = None
    from_pool = False
    
    try:
        # Try to get a connection from the pool (non-blocking)
        try:
            conn = _connection_pool.get_nowait()
            from_pool = True
            
            # Validate the connection
            if not _validate_connection(conn):
                logging.warning("Retrieved invalid connection from pool, creating new one")
                try:
                    conn.close()
                except Exception as e:
                    logging.warning(f"Error closing invalid connection: {str(e)}")
                with _pool_lock:
                    _pool_stats["closed"] += 1
                conn = _create_new_connection()
                from_pool = False
            else:
                with _pool_lock:
                    _pool_stats["reused"] += 1
                logging.debug("Reused connection from pool")
                
        except Empty:
            # Pool is empty, create a new connection
            conn = _create_new_connection()
            logging.debug("Created new connection (pool empty)")
        
        with _pool_lock:
            _pool_stats["active"] += 1
        
        yield conn
        
    finally:
        with _pool_lock:
            _pool_stats["active"] -= 1
        
        # Return connection to pool if it's still valid
        if conn is not None:
            try:
                if _validate_connection(conn):
                    try:
                        _connection_pool.put_nowait(conn)
                        logging.debug("Returned connection to pool")
                    except Exception as e:
                        logging.warning(f"Connection pool full: {str(e)}")
                        # Pool is full, close the connection
                        conn.close()
                        with _pool_lock:
                            _pool_stats["closed"] += 1
                        logging.debug("Pool full, closed connection")
                else:
                    # Connection is invalid, close it
                    try:
                        conn.close()
                    except Exception as e:
                        logging.warning(f"Error closing invalid connection: {str(e)}")
                    with _pool_lock:
                        _pool_stats["closed"] += 1
                    logging.debug("Closed invalid connection")
            except Exception as e:
                logging.error(f"Error returning connection to pool: {str(e)}")


def clear_connection_pool():
    """
    Clear and close all connections in the pool.
    
    Useful for testing, credential rotation, or when connections need to be refreshed.
    """
    global _connection_pool
    
    if _connection_pool is None:
        return
    
    with _pool_lock:
        closed_count = 0
        while not _connection_pool.empty():
            try:
                conn = _connection_pool.get_nowait()
                conn.close()
                closed_count += 1
            except Empty:
                break
            except Exception as e:
                logging.error(f"Error closing pooled connection: {str(e)}")
        
        _connection_pool = None
        _pool_stats["closed"] += closed_count
        logging.info(f"Cleared connection pool, closed {closed_count} connections")


def get_connection_pool_stats():
    """
    Get statistics about the connection pool.
    
    Returns:
        dict: Dictionary with pool statistics:
            - max_size: Maximum pool size
            - current_size: Current number of connections in pool
            - active_connections: Number of connections currently in use
            - total_created: Total connections created since start
            - total_reused: Total connections reused from pool
            - total_closed: Total connections closed
            - server: SQL server hostname
            - database: Database name
    """
    _initialize_pool()
    
    with _pool_lock:
        return {
            "max_size": _pool_config["max_size"],
            "current_size": _connection_pool.qsize() if _connection_pool else 0,
            "active_connections": _pool_stats["active"],
            "total_created": _pool_stats["created"],
            "total_reused": _pool_stats["reused"],
            "total_closed": _pool_stats["closed"],
            "server": _pool_config["server"],
            "database": _pool_config["database"],
        }