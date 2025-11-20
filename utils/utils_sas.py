from azure.storage.blob import (
    BlobServiceClient,
    generate_blob_sas,
    BlobSasPermissions
)
from datetime import datetime, timedelta, timezone

def request_user_delegation_key(blob_service_client: BlobServiceClient):
    start_time = datetime.now(timezone.utc)
    expiry_time = start_time + timedelta(days=1)
    return blob_service_client.get_user_delegation_key(
        key_start_time=start_time,
        key_expiry_time=expiry_time
    )
