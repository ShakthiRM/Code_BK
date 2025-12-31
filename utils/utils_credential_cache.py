"""
Credential Caching Module
==========================

This module provides cached Azure credentials to reduce token acquisition calls.

Key features:
- Singleton pattern for DefaultAzureCredential instances
- Thread-safe credential caching
- Token provider caching for Cognitive Services
- Automatic token refresh handled by Azure SDK

Performance benefits:
- Reduces redundant token acquisition calls
- Credentials are reused across requests
- Tokens are cached until expiry by Azure SDK internally

Usage:
    from utils.utils_credential_cache import get_cached_credential, get_cached_token_provider
    
    credential = get_cached_credential()
    token_provider = get_cached_token_provider()
"""

import threading
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from azure.storage.blob import (
    BlobServiceClient,
)
from datetime import datetime, timedelta, timezone

# Thread lock for thread-safe singleton initialization
_credential_lock = threading.Lock()
_token_provider_lock = threading.Lock()

# Cached instances
_cached_credential = None
_cached_token_provider = None


def get_cached_credential():
    """
    Get or create a cached DefaultAzureCredential instance.
    
    Uses singleton pattern to ensure only one credential instance exists,
    reducing token acquisition overhead. Thread-safe implementation.
    
    Returns:
        DefaultAzureCredential: Cached credential instance
    """
    global _cached_credential
    
    if _cached_credential is None:
        with _credential_lock:
            # Double-check locking pattern
            if _cached_credential is None:
                _cached_credential = DefaultAzureCredential(require_envvar=True)
    
    return _cached_credential


def get_cached_token_provider(scope="https://cognitiveservices.azure.com/.default"):
    """
    Get or create a cached bearer token provider for Azure Cognitive Services.
    
    Uses singleton pattern to cache the token provider, which internally
    handles token refresh. Thread-safe implementation.
    
    Args:
        scope (str): OAuth2 scope for the token. Default is Cognitive Services.
    
    Returns:
        Callable: Bearer token provider function
    """
    global _cached_token_provider
    
    if _cached_token_provider is None:
        with _token_provider_lock:
            # Double-check locking pattern
            if _cached_token_provider is None:
                credential = get_cached_credential()
                _cached_token_provider = get_bearer_token_provider(credential, scope)
    
    return _cached_token_provider


def invalidate_cache():
    """
    Invalidate cached credentials. Useful for testing or credential rotation.
    
    Note: Should rarely be needed in production as Azure SDK handles token refresh.
    """
    global _cached_credential, _cached_token_provider
    
    with _credential_lock:
        _cached_credential = None
    
    with _token_provider_lock:
        _cached_token_provider = None

def request_user_delegation_key(blob_service_client: BlobServiceClient):
    """
    Request a user delegation key for generating SAS tokens.

    Creates a user delegation key valid for 1 day, used to generate
    secure SAS tokens for blob storage access without account keys.

    Args:
        blob_service_client (BlobServiceClient): Azure Blob Service client instance.

    Returns:
        UserDelegationKey: Delegation key for generating SAS tokens.
    """
    start_time = datetime.now(timezone.utc)
    expiry_time = start_time + timedelta(days=1)
    return blob_service_client.get_user_delegation_key(
        key_start_time=start_time,
        key_expiry_time=expiry_time
    )