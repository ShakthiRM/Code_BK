import os
import typing

from azure.core.credentials import TokenCredential
from azure.core.exceptions import ClientAuthenticationError
from azure.identity import AzureCliCredential, ManagedIdentityCredential
from azure.identity import CredentialUnavailableError


_credential_singleton: typing.Optional[TokenCredential] = None


def _build_credential() -> TokenCredential:
    credential_type_env = os.getenv("AZURE_CREDENTIAL_TYPE", "").strip().lower()
    managed_identity_client_id = os.getenv("MANAGED_IDENTITY_CLIENT_ID") or os.getenv("AZURE_CLIENT_ID")

    if not credential_type_env:
        is_msi = bool(
            os.getenv("IDENTITY_ENDPOINT")
            or os.getenv("MSI_ENDPOINT")
        )
        credential_type_env = "managed_identity" if is_msi else "azure_cli"

    if credential_type_env in {"managed_identity", "managedidentity", "mi", "managed"}:
        if managed_identity_client_id:
            return ManagedIdentityCredential(client_id=managed_identity_client_id)
        return ManagedIdentityCredential()

    if credential_type_env in {"azure_cli", "cli"}:
        return AzureCliCredential()

    raise ValueError(
        "Unsupported AZURE_CREDENTIAL_TYPE. Expected one of: "
        "'managed_identity' or 'azure_cli'."
    )


def get_secure_credential() -> TokenCredential:
    """Return a cached explicit credential instance (Managed Identity or Azure CLI)."""
    global _credential_singleton
    if _credential_singleton is not None:
        return _credential_singleton

    try:
        credential = _build_credential()
        _credential_singleton = credential
        return credential
    except (ValueError, CredentialUnavailableError, ClientAuthenticationError) as e:
        cred_type = (os.getenv("AZURE_CREDENTIAL_TYPE") or "").strip() or "<auto>"
        mi_client_id = (os.getenv("MANAGED_IDENTITY_CLIENT_ID") or os.getenv("AZURE_CLIENT_ID") or "").strip() or "<none>"
        identity_endpoint = "<set>" if os.getenv("IDENTITY_ENDPOINT") else "<unset>"
        msi_endpoint = "<set>" if os.getenv("MSI_ENDPOINT") else "<unset>"
        validate_scope = (os.getenv("AZURE_CREDENTIAL_VALIDATE_SCOPE") or "").strip() or "<disabled>"

        raise RuntimeError(
            "Azure credential initialization failed.\n"
            f"- AZURE_CREDENTIAL_TYPE: {cred_type}\n"
            f"- MANAGED_IDENTITY_CLIENT_ID/AZURE_CLIENT_ID: {mi_client_id}\n"
            f"- IDENTITY_ENDPOINT: {identity_endpoint}\n"
            f"- MSI_ENDPOINT: {msi_endpoint}\n"
            f"- AZURE_CREDENTIAL_VALIDATE_SCOPE: {validate_scope}\n"
            f"- error: {type(e).__name__}: {e}\n"
            "\nFix:\n"
            "- In Azure: ensure Managed Identity is enabled and permissions are granted; set MANAGED_IDENTITY_CLIENT_ID for UAMI.\n"
            "- Locally: set AZURE_CREDENTIAL_TYPE=azure_cli and run `az login`.\n"
        ) from e
    except Exception as e:
        raise RuntimeError(
            f"Unexpected error while building Azure credential: {type(e).__name__}: {e}"
        ) from e

