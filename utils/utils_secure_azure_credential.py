import os
import typing
import logging

from azure.core.credentials import TokenCredential
from azure.core.exceptions import ClientAuthenticationError
from azure.identity import AzureCliCredential, ManagedIdentityCredential, CredentialUnavailableError

# Singleton instance to store the credential after it is built
_credential_singleton: typing.Optional[TokenCredential] = None

def _build_credential() -> TokenCredential:
    """
    Construct an explicit Azure credential based on environment configuration.

    Evaluates environment variables to determine whether to use Managed Identity
    (for Azure hosted environments) or Azure CLI (for local development).

    Returns:
        TokenCredential: An initialized instance of ManagedIdentityCredential 
            or AzureCliCredential.

    Raises:
        ValueError: If AZURE_CREDENTIAL_TYPE is set to an unsupported value.
    """
    credential_type_env = os.getenv("AZURE_CREDENTIAL_TYPE", "").strip().lower()
    managed_identity_client_id = (
        os.getenv("MANAGED_IDENTITY_CLIENT_ID_SLOT")
        or os.getenv("MANAGED_IDENTITY_CLIENT_ID")
        or os.getenv("AZURE_CLIENT_ID")
    )

    # If the env var isn't set, infer based on the presence of MSI endpoints
    if not credential_type_env:
        is_msi = bool(
            os.getenv("IDENTITY_ENDPOINT")
            or os.getenv("MSI_ENDPOINT")
        )
        credential_type_env = "managed_identity" if is_msi else "azure_cli"

    if credential_type_env in {"managed_identity", "managedidentity", "mi", "managed"}:
        # For user-assigned MI, use the client_id; otherwise system-assigned
        if managed_identity_client_id:
            return ManagedIdentityCredential(client_id=managed_identity_client_id)
        return ManagedIdentityCredential()

    if credential_type_env in {"azure_cli", "cli"}:
        return AzureCliCredential()

    raise ValueError(
        f"Unsupported AZURE_CREDENTIAL_TYPE: '{credential_type_env}'. "
        "Expected 'managed_identity' or 'azure_cli'."
    )


def get_secure_credential() -> TokenCredential:
    """
    Return a cached explicit credential instance (Managed Identity or Azure CLI).

    Checks for a cached singleton instance of the credential. If none exists, 
    it builds the credential using environment configuration and caches it.

    Returns:
        TokenCredential: The active cached credential instance.

    Raises:
        RuntimeError: If credential initialization fails due to environment 
            misconfiguration or authentication errors.
    """
    global _credential_singleton
    
    if _credential_singleton is not None:
        return _credential_singleton

    try:
        logging.info("Initializing secure Azure credential...")
        
        credential = _build_credential()
        
        # Log which type was selected for debugging purposes
        cred_class = type(credential).__name__
        logging.info(f"Azure credential initialized successfully using: {cred_class}")
        
        _credential_singleton = credential
        return credential

    except (ValueError, CredentialUnavailableError, ClientAuthenticationError) as e:
        # Capture environment state for detailed error reporting
        cred_type = (os.getenv("AZURE_CREDENTIAL_TYPE") or "").strip() or "<auto>"
        mi_client_id = (os.getenv("MANAGED_IDENTITY_CLIENT_ID_SLOT") or os.getenv("MANAGED_IDENTITY_CLIENT_ID") or os.getenv("AZURE_CLIENT_ID") or "").strip() or "<none>"
        identity_endpoint = "set" if os.getenv("IDENTITY_ENDPOINT") else "unset"
        msi_endpoint = "set" if os.getenv("MSI_ENDPOINT") else "unset"

        error_summary = (
            "Azure credential initialization failed.\n"
            f"- AZURE_CREDENTIAL_TYPE: {cred_type}\n"
            f"- MANAGED_IDENTITY_CLIENT_ID/AZURE_CLIENT_ID: {mi_client_id}\n"
            f"- IDENTITY_ENDPOINT: {identity_endpoint}\n"
            f"- MSI_ENDPOINT: {msi_endpoint}\n"
            f"- error: {type(e).__name__}: {e}"
        )
        
        logging.error(error_summary)
        logging.exception(e)
        
        raise RuntimeError(
            f"{error_summary}\n\n"
            "Fix:\n"
            "- In Azure: ensure Managed Identity is enabled and permissions are granted.\n"
            "- Locally: set AZURE_CREDENTIAL_TYPE=azure_cli and run `az login`."
        ) from e

    except Exception as e:
        error_msg = f"Unexpected error while building Azure credential: {type(e).__name__}: {e}"
        logging.error(error_msg)
        logging.exception(e)
        raise RuntimeError(error_msg) from e