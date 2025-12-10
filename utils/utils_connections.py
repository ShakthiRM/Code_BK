from azure.identity import DefaultAzureCredential
import os
import struct
import logging
import pyodbc

"""
Utils Connections Module
========================

This module provides database connection utilities for Azure SQL/Fabric SQL Database.

Overview:
    - Establishes secure connections to Azure SQL Database using Azure AD authentication
    - Uses DefaultAzureCredential for managed identity or environment-based authentication
    - Implements token-based authentication with ODBC driver

Functions:
    - get_sql_connection: Creates and returns an authenticated SQL database connection

Dependencies:
    - Azure Identity SDK for credential management
    - PyODBC for database connectivity
    - ODBC Driver 18 for SQL Server
"""


def get_sql_connection():
    """
    Create an authenticated connection to Azure SQL/Fabric SQL Database.

    Uses Azure AD token-based authentication with DefaultAzureCredential
    and ODBC Driver 18 for secure database connectivity.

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
    try:
        # Connection details - no hardcoded fallbacks for security
        server = os.environ.get("SQL_SERVER")
        database = os.environ.get("SQL_DATABASE")

        if not server:
            raise ValueError("SQL_SERVER environment variable is required")
        if not database:
            raise ValueError("SQL_DATABASE environment variable is required")

        # Get Azure credentials and token
        credential = DefaultAzureCredential(require_envvar=True)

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
