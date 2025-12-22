from azure.storage.blob import (
    BlobServiceClient,
    generate_blob_sas,
    BlobSasPermissions
)
from datetime import datetime, timedelta, timezone

"""
SAS Token Utilities Module
===========================
This module provides utilities for generating Shared Access Signature (SAS) tokens
for Azure Blob Storage.

Key functionalities:
- User delegation key generation for SAS token creation
- Secure, time-limited access to blob resources

Dependencies:
- Azure Blob Storage SDK for SAS operations
- Azure Identity for user delegation authentication
"""


def request_user_delegation_key(blob_service_client: BlobServiceClient):
    """
    Request a user delegation key for generating SAS tokens.

    Creates a user delegation key valid for 1 day, which can be used
    to generate SAS tokens for blob access without account keys.

    Args:
        blob_service_client (BlobServiceClient): Azure Blob Service client
            instance authenticated with Azure AD credentials.

    Returns:
        UserDelegationKey: Delegation key object for SAS token generation.
            Valid from current UTC time for 1 day.
    """
    start_time = datetime.now(timezone.utc)
    expiry_time = start_time + timedelta(days=1)
    return blob_service_client.get_user_delegation_key(
        key_start_time=start_time,
        key_expiry_time=expiry_time
    )
