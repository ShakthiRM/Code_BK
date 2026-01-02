
import os
from azure.storage.blob import (
    BlobServiceClient,
    generate_blob_sas,
    BlobSasPermissions
)
from datetime import datetime, timedelta, timezone
from azure.identity import DefaultAzureCredential, get_bearer_token_provider

"""
Utils Credentials Module
========================

This module provides credential management utilities for Azure services.

Overview:
    - Manages Azure AD authentication credentials using DefaultAzureCredential
    - Provides token providers for Azure Cognitive Services
    - Handles user delegation key generation for blob storage SAS tokens

Functions:
    - request_user_delegation_key: Generate user delegation key for blob SAS tokens

Global Variables:
    - credential: DefaultAzureCredential instance for Azure authentication
    - token_provider: Bearer token provider for Cognitive Services API calls

Dependencies:
    - Azure Identity SDK for credential management
    - Azure Storage Blob SDK for blob operations
"""

token_provider = get_bearer_token_provider(  
    DefaultAzureCredential(require_envvar=True),  
    "https://cognitiveservices.azure.com/.default"  
)  


credential = DefaultAzureCredential(require_envvar=True)

# Initialize Azure OpenAI Service client with Entra ID authentication
token_provider = get_bearer_token_provider(  
    DefaultAzureCredential(require_envvar=True),  
    "https://cognitiveservices.azure.com/.default"  
)  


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
