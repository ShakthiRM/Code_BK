
import os
from azure.storage.blob import (
    BlobServiceClient,
    generate_blob_sas,
    BlobSasPermissions
)
from datetime import datetime, timedelta, timezone
from azure.identity import DefaultAzureCredential, get_bearer_token_provider

token_provider = get_bearer_token_provider(  
    DefaultAzureCredential(),  
    "https://cognitiveservices.azure.com/.default"  
)  


credential = DefaultAzureCredential()

AZURE_CREDENTIAL_IDENTIFIER = int(os.getenv("azure_credential_identifier", 1))

# Initialize Azure OpenAI Service client with Entra ID authentication
token_provider = get_bearer_token_provider(  
    DefaultAzureCredential().credentials[AZURE_CREDENTIAL_IDENTIFIER],  
    "https://cognitiveservices.azure.com/.default"  
)  


def request_user_delegation_key(blob_service_client: BlobServiceClient):
    start_time = datetime.now(timezone.utc)
    expiry_time = start_time + timedelta(days=1)
    return blob_service_client.get_user_delegation_key(
        key_start_time=start_time,
        key_expiry_time=expiry_time
    )
