"""
SharePoint Graph API access using User-Assigned Managed Identity
"""

import os
import logging
import requests
from azure.identity import ManagedIdentityCredential, ClientAssertionCredential
from pprint import pprint
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)

# Environment variables
TENANT_ID = os.getenv('TENANT_ID')
SITE_ID = os.getenv('SITE_ID')
MANAGED_IDENTITY_CLIENT_ID = os.getenv('MANAGED_IDENTITY_CLIENT_ID')

# Workload Identity Federation configuration
SPN_CLIENT_ID = os.getenv('SPN_CLIENT_ID')

GRAPH_ENDPOINT = "https://graph.microsoft.com/v1.0"


def get_assertion() -> str:
    """
    Get a token from UAMI to use as assertion for the SPN.
    
    This token is used in Workload Identity Federation to authenticate
    as the SPN using the UAMI's federated credential.
    
    Returns:
        str: OIDC token from UAMI with api://AzureADTokenExchange audience
        
    Raises:
        RuntimeError: If token acquisition fails
    """
    try:
        logger.info("Acquiring UAMI assertion token for SPN authentication")
        
        if not MANAGED_IDENTITY_CLIENT_ID:
            raise ValueError("MANAGED_IDENTITY_CLIENT_ID environment variable must be set")
        
        # Create credential for UAMI
        credential = ManagedIdentityCredential(client_id=MANAGED_IDENTITY_CLIENT_ID)
        
        # The audience must match what's configured in the federated credential
        # on the SPN's app registration
        token = credential.get_token("api://AzureADTokenExchange")
        
        logger.info("[SUCCESS] UAMI assertion token acquired")
        return token.token
        
    except ValueError as e:
        logger.error(f"[ERROR] Configuration error: {str(e)}")
        raise
    except Exception as e:
        exception_type = type(e).__name__
        logger.error(f"[ERROR] Failed to acquire UAMI assertion token")
        logger.error(f"[ERROR] Exception type: {exception_type}")
        logger.error(f"[ERROR] Exception message: {str(e)}", exc_info=True)
        raise RuntimeError(f"Failed to acquire UAMI assertion token: {str(e)}")


def get_access_token_via_workload_identity_federation() -> str:
    """
    Acquire access token using Workload Identity Federation with UAMI and SPN.
    
    This implements the pattern where:
    1. UAMI provides an assertion token (get_assertion)
    2. SPN exchanges this assertion for a Graph API token
    3. Eliminates the need for storing client secrets
    
    Returns:
        str: Access token for Graph API (with SPN permissions)
        
    Raises:
        ValueError: If required environment variables are not set
        RuntimeError: If token acquisition fails
    """
    logger.info("Acquiring access token using Workload Identity Federation")
    
    try:
        # Validate required configuration
        if not SPN_CLIENT_ID:
            raise ValueError("SPN_CLIENT_ID environment variable must be set")
        if not TENANT_ID:
            raise ValueError("TENANT_ID environment variable must be set")
        if not MANAGED_IDENTITY_CLIENT_ID:
            raise ValueError("MANAGED_IDENTITY_CLIENT_ID environment variable must be set")
        
        logger.info(f"Using SPN: {SPN_CLIENT_ID} in tenant: {TENANT_ID}")
        
        # Step 1: Get assertion from UAMI
        logger.info("Step 1: Getting UAMI assertion...")
        assertion = get_assertion()
        
        # Step 2: Exchange assertion for SPN token
        logger.info("Step 2: Exchanging assertion for SPN token...")
        credential = ClientAssertionCredential(
            tenant_id=TENANT_ID,
            client_id=SPN_CLIENT_ID,
            func=lambda: assertion  # Provide the assertion
        )
        
        # Step 3: Get Graph token AS THE SPN
        logger.info("Step 3: Requesting Graph API token...")
        token = credential.get_token("https://graph.microsoft.com/.default")
        
        logger.info("[SUCCESS] Access token acquired successfully via Workload Identity Federation")
        return token.token
        
    except ValueError as e:
        logger.error(f"[ERROR] Configuration error: {str(e)}")
        raise
    except Exception as e:
        exception_type = type(e).__name__
        logger.error(f"[ERROR] Failed to acquire access token via Workload Identity Federation")
        logger.error(f"[ERROR] Exception type: {exception_type}")
        logger.error(f"[ERROR] Exception message: {str(e)}", exc_info=True)
        raise RuntimeError(f"Failed to acquire access token: {str(e)}")


def get_access_token_managed_identity() -> str:
    """
    Acquire access token using Azure User-Assigned Managed Identity (legacy fallback).
    
    This is a fallback method that uses direct UAMI authentication.
    Prefer get_access_token_via_workload_identity_federation for better security
    when using an SPN with federated credentials.
    
    Returns:
        str: Access token for Graph API
        
    Raises:
        ValueError: If MANAGED_IDENTITY_CLIENT_ID is not set
        RuntimeError: If token acquisition fails
    """
    logger.info("Acquiring access token using User-Assigned Managed Identity (direct)")
    
    try:
        # Get the managed identity client ID from environment
        client_id = MANAGED_IDENTITY_CLIENT_ID
        
        # Validate that we have the required configuration
        if not client_id:
            error_msg = "MANAGED_IDENTITY_CLIENT_ID environment variable must be set"
            logger.error(f"[ERROR] {error_msg}")
            raise ValueError(error_msg)
        
        logger.info(f"Creating ManagedIdentityCredential with client ID: {client_id}")
        credential = ManagedIdentityCredential(client_id=client_id)
        logger.info("[SUCCESS] Credential object created")
        
        # Get token for Microsoft Graph API
        logger.info("Requesting access token from Microsoft Graph API...")
        token = credential.get_token("https://graph.microsoft.com/.default")
        logger.info("[SUCCESS] Access token acquired successfully")
        return token.token
        
    except ValueError as e:
        logger.error(f"[ERROR] Configuration error: {str(e)}")
        raise
    except Exception as e:
        exception_type = type(e).__name__
        logger.error(f"[ERROR] Failed to acquire access token")
        logger.error(f"[ERROR] Exception type: {exception_type}")
        logger.error(f"[ERROR] Exception message: {str(e)}", exc_info=True)
        raise RuntimeError(f"Failed to acquire access token: {str(e)}")
    
    
def get_site_root_info(token: str) -> Dict:
    """
    Get information about the root site.
    
    Args:
        token: Access token
        
    Returns:
        Dict: Site root information
    """
    try:
        logger.info("Fetching site root information...")
        url = f"{GRAPH_ENDPOINT}/sites/{SITE_ID}"
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        logger.info("[SUCCESS] Retrieved site root info")
        return response.json()
        
    except Exception as e:
        logger.error(f"[ERROR] Error retrieving site root info: {str(e)}")
        raise

def get_auth_headers(token: str) -> Dict[str, str]:
    """
    Create authorization headers for Graph API requests.
    
    Args:
        token: Access token
        
    Returns:
        Dict: Headers with Bearer token
    """
    return {"Authorization": f"Bearer {token}"}


def get_site_drive_info(site_id: str, token: str) -> Dict:
    """
    Get drive information for a specific site.
    
    Args:
        site_id: SharePoint Site ID
        token: Access token
        
    Returns:
        Dict: Drive information
    """
    try:
        url = f"{GRAPH_ENDPOINT}/sites/{site_id}/drive"
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        logger.info(f"Successfully retrieved drive info for site {site_id}")
        return response.json()
        
    except Exception as e:
        # Extract exception details for better error tracking
        exception_type = type(e)
        exception_module = exception_type.__module__
        exception_class_name = exception_type.__qualname__
        
        # Format error message with exception type and module
        if exception_module == "builtins":
            # Built-in exceptions like ValueError, TypeError, etc.
            formatted_error = f"BUILTIN_ERROR : {exception_class_name}: {e}"
        else:
            # Custom/third-party exceptions like requests.RequestException
            formatted_error = f"EXTERNAL_ERROR : {exception_module}.{exception_class_name}: {e}"
        
        logging.error(formatted_error, exc_info=True)
        raise


def list_all_drives(site_id: str, token: str) -> List[Dict]:
    """
    List all drives in a site.
    
    Args:
        site_id: SharePoint Site ID
        token: Access token
        
    Returns:
        List[Dict]: List of drives
    """
    try:
        url = f"{GRAPH_ENDPOINT}/sites/{site_id}/drives"
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        drives = response.json().get('value', [])
        logger.info(f"Retrieved {len(drives)} drives for site {site_id}")
        return drives
        
    except Exception as e:
        # Extract exception details for better error tracking
        exception_type = type(e)
        exception_module = exception_type.__module__
        exception_class_name = exception_type.__qualname__
        
        if exception_module == "builtins":
            formatted_error = f"BUILTIN_ERROR : {exception_class_name}: {e}"
        else:
            formatted_error = f"EXTERNAL_ERROR : {exception_module}.{exception_class_name}: {e}"
        
        logging.error(formatted_error, exc_info=True)
        raise


def list_root_children(site_id: str, token: str, drive_id: str) -> List[Dict]:
    """
    List items in the root folder of a drive.
    
    Args:
        site_id: SharePoint Site ID
        token: Access token
        drive_id: Drive ID
        
    Returns:
        List[Dict]: List of items in root folder
    """
    try:
        url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root/children"
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        items = response.json().get('value', [])
        logger.info(f"Retrieved {len(items)} items from root folder")
        return items
        
    except Exception as e:
        # Extract exception details for better error tracking
        exception_type = type(e)
        exception_module = exception_type.__module__
        exception_class_name = exception_type.__qualname__
        
        if exception_module == "builtins":
            formatted_error = f"BUILTIN_ERROR : {exception_class_name}: {e}"
        else:
            formatted_error = f"EXTERNAL_ERROR : {exception_module}.{exception_class_name}: {e}"
        
        logging.error(formatted_error, exc_info=True)
        raise


def get_folder_children(drive_id: str, item_id: str, token: str) -> List[Dict]:
    """
    Get children items of a specific folder.
    
    Args:
        drive_id: Drive ID
        item_id: Item/Folder ID
        token: Access token
        
    Returns:
        List[Dict]: List of child items
    """
    try:
        url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/items/{item_id}/children"
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        items = response.json().get('value', [])
        logger.info(f"Retrieved {len(items)} children from folder {item_id}")
        return items
        
    except Exception as e:
        # Extract exception details for better error tracking
        exception_type = type(e)
        exception_module = exception_type.__module__
        exception_class_name = exception_type.__qualname__
        
        if exception_module == "builtins":
            formatted_error = f"BUILTIN_ERROR : {exception_class_name}: {e}"
        else:
            formatted_error = f"EXTERNAL_ERROR : {exception_module}.{exception_class_name}: {e}"
        
        logging.error(formatted_error, exc_info=True)
        raise 


def get_item_metadata(drive_id: str, item_id: str, token: str) -> Dict:
    """
    Get metadata for a specific item.
    
    Args:
        drive_id: Drive ID
        item_id: Item ID
        token: Access token
        
    Returns:
        Dict: Item metadata
    """
    try:
        url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/items/{item_id}"
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        logger.info(f"Retrieved metadata for item {item_id}")
        return response.json()
        
    except Exception as e:
        # Extract exception details for better error tracking
        exception_type = type(e)
        exception_module = exception_type.__module__
        exception_class_name = exception_type.__qualname__
        
        if exception_module == "builtins":
            formatted_error = f"BUILTIN_ERROR : {exception_class_name}: {e}"
        else:
            formatted_error = f"EXTERNAL_ERROR : {exception_module}.{exception_class_name}: {e}"
        
        logging.error(formatted_error, exc_info=True)
        raise


def download_file(drive_id: str, item_id: str, token: str) -> bytes:
    """
    Download file content from SharePoint.
    
    Args:
        drive_id: Drive ID
        item_id: Item ID
        token: Access token
        
    Returns:
        bytes: File content
    """
    try:
        url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/items/{item_id}/content"
        response = requests.get(url, headers=get_auth_headers(token), stream=True)
        response.raise_for_status()
        
        # Read file in chunks
        file_content = b''
        for chunk in response.iter_content(chunk_size=1024 * 1024):
            if chunk:
                file_content += chunk
        
        logger.info(f"Downloaded file {item_id} ({len(file_content)} bytes)")
        return file_content
        
    except Exception as e:
        exc_type = type(e)
        module = exc_type.__module__
        qualname = exc_type.__qualname__
        if module == "builtins":
            error_details = f"BUILTIN_ERROR : {qualname}: {e}"
        else:
            error_details = f" : {module}.{qualname}: {e}"
        logging.error(error_details, exc_info=True)
        raise


def test_sharepoint_access() -> Dict:
    """
    Test function to verify SharePoint access via managed identity.
    
    Attempts Workload Identity Federation first, falls back to direct UAMI if needed.
    
    Returns:
        Dict: Test results with site drive info and root items
    """
    logger.info("Starting SharePoint access test")
    
    try:
        # Step 1: Get access token using appropriate method
        logger.info("Step 1: Acquiring access token...")
        
        # Try Workload Identity Federation first if SPN is configured
        if SPN_CLIENT_ID and TENANT_ID:
            logger.info("Using Workload Identity Federation approach")
            token = get_access_token_via_workload_identity_federation()
        else:
            logger.info("Using direct UAMI approach")
            token = get_access_token_managed_identity()
        
        logger.info("[SUCCESS] Access token acquired")
        
        # Step 2: Get site drive info
        logger.info(f"Step 2: Getting site drive info for {SITE_ID}...")
        site_drive = get_site_drive_info(SITE_ID, token)
        drive_id = site_drive.get('id')
        logger.info(f"[SUCCESS] Drive retrieved: {site_drive.get('name')} (ID: {drive_id})")
        
        # Step 3: List root folder items
        logger.info("Step 3: Listing root folder items...")
        root_items = list_root_children(SITE_ID, token, drive_id)
        logger.info(f"[SUCCESS] Root folder contains {len(root_items)} items")
        
        # Prepare response
        result = {
            "status": "success",
            "site_id": SITE_ID,
            "drive": {
                "id": drive_id,
                "name": site_drive.get('name'),
                "owner": site_drive.get('owner', {}).get('user', {}).get('displayName')
            },
            "root_items_count": len(root_items),
            "root_items": [
                {
                    "id": item.get('id'),
                    "name": item.get('name'),
                    "type": "folder" if "folder" in item else "file",
                    "size": item.get('size'),
                    "created": item.get('createdDateTime'),
                    "modified": item.get('lastModifiedDateTime')
                }
                for item in root_items[:10]  # Limit to first 10
            ]
        }
        
        logger.info("[SUCCESS] SharePoint access test completed successfully")
        return result
        
    except Exception as e:
        error_msg = f"SharePoint access test failed: {str(e)}"
        logger.error(f"[ERROR] {error_msg}", exc_info=True)
        raise RuntimeError(error_msg)


def explore_folder_with_details(drive_id: str, item_id: str, token: str, folder_name: str = "root") -> Dict:
    """
    Explore a folder and return detailed information about all files.
    
    Args:
        drive_id: Drive ID
        item_id: Folder Item ID
        token: Access token
        folder_name: Name of the folder (for logging)
        
    Returns:
        Dict: Folder details with file count and file list
    """
    try:
        # Get folder children
        if item_id == "root":
            url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root/children"
        else:
            url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/items/{item_id}/children"
        
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        items = response.json().get('value', [])
        
        # Separate files and folders
        files = []
        folders = []
        
        for item in items:
            item_info = {
                "id": item.get('id'),
                "name": item.get('name'),
                "size": item.get('size', 0),
                "created": item.get('createdDateTime'),
                "modified": item.get('lastModifiedDateTime'),
                "webUrl": item.get('webUrl')
            }
            
            if "folder" in item:
                folders.append(item_info)
            else:
                files.append(item_info)
        
        result = {
            "status": "success",
            "folder_name": folder_name,
            "total_items": len(items),
            "file_count": len(files),
            "folder_count": len(folders),
            "files": files,
            "folders": folders
        }
        
        logger.info(f"Folder '{folder_name}': {len(files)} files, {len(folders)} folders")
        return result
        
    except Exception as e:
        logger.error(f"Error exploring folder: {str(e)}")
        return {
            "status": "error",
            "error": str(e)
        }


def extract_text_from_document(drive_id: str, item_id: str, token: str, file_name: str = "") -> Dict:
    """
    Extract text content from Word documents, PDFs, or text files.
    
    Args:
        drive_id: Drive ID
        item_id: File Item ID
        token: Access token
        file_name: Name of the file (for logging)
        
    Returns:
        Dict: File metadata and extracted text content
    """
    try:
        import io
        
        # Get file metadata
        metadata = get_item_metadata(drive_id, item_id, token)
        file_name = metadata.get('name', file_name)
        file_size = metadata.get('size', 0)
        
        logger.info(f"Reading file: {file_name} ({file_size} bytes)")
        
        # Download file content
        file_content = download_file(drive_id, item_id, token)
        
        # Try to extract text based on file type
        text = ""
        extraction_method = "unknown"
        
        try:
            lower_name = file_name.lower()
            
            # Try Word document
            if lower_name.endswith('.docx'):
                try:
                    from docx import Document
                    bio = io.BytesIO(file_content)
                    doc = Document(bio)
                    text = "\n".join([p.text for p in doc.paragraphs])
                    extraction_method = "python-docx"
                except ImportError:
                    logger.warning("python-docx not installed, returning raw content")
                    extraction_method = "raw_binary"
                    text = f"[Binary content: {len(file_content)} bytes]"
            
            # Try PDF
            elif lower_name.endswith('.pdf'):
                try:
                    from PyPDF2 import PdfReader
                    bio = io.BytesIO(file_content)
                    reader = PdfReader(bio)
                    pages = []
                    for page in reader.pages:
                        pages.append(page.extract_text() or "")
                    text = "\n".join(pages)
                    extraction_method = "PyPDF2"
                except ImportError:
                    logger.warning("PyPDF2 not installed, returning raw content")
                    extraction_method = "raw_binary"
                    text = f"[Binary content: {len(file_content)} bytes]"
            
            # Try text file
            elif lower_name.endswith(('.txt', '.md', '.json', '.csv', '.xml')):
                try:
                    text = file_content.decode('utf-8')
                    extraction_method = "text_decode"
                except:
                    text = file_content.decode('utf-8', errors='ignore')
                    extraction_method = "text_decode_with_errors"
            
            else:
                # Try to decode as text
                try:
                    text = file_content.decode('utf-8')
                    extraction_method = "text_decode"
                except:
                    extraction_method = "binary_file"
                    text = f"[Binary file: {len(file_content)} bytes - not text extractable]"
        
        except Exception as extract_error:
            logger.warning(f"Error extracting text: {str(extract_error)}")
            extraction_method = "error"
            text = f"[Error reading file: {str(extract_error)}]"
        
        result = {
            "status": "success",
            "file_name": file_name,
            "file_size": file_size,
            "extraction_method": extraction_method,
            "content_length": len(text),
            "content": text[:5000] if len(text) > 5000 else text,  # Limit to first 5000 chars
            "content_truncated": len(text) > 5000,
            "full_content_available": len(text) <= 5000
        }
        
        logger.info(f"Successfully extracted text from {file_name} ({len(text)} chars)")
        return result
        
    except Exception as e:
        logger.error(f"Error reading document: {str(e)}")
        return {
            "status": "error",
            "error": str(e),
            "file_name": file_name
        }


def get_folder_by_path(drive_id: str, folder_path: str, token: str) -> Dict:
    """
    Get folder ID by path (e.g., "/Documents/Reports").
    
    Args:
        drive_id: Drive ID
        folder_path: Path to folder
        token: Access token
        
    Returns:
        Dict: Folder details including ID
    """
    try:
        # Clean path
        folder_path = folder_path.strip('/')
        
        if not folder_path:
            # Root folder
            url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root"
        else:
            url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root:/{folder_path}"
        
        response = requests.get(url, headers=get_auth_headers(token))
        response.raise_for_status()
        folder_info = response.json()
        
        logger.info(f"Found folder at path: {folder_path}")
        return {
            "status": "success",
            "path": folder_path,
            "id": folder_info.get('id'),
            "name": folder_info.get('name'),
            "webUrl": folder_info.get('webUrl')
        }
        
    except Exception as e:
        logger.error(f"Error getting folder by path: {str(e)}")
        return {
            "status": "error",
            "error": str(e),
            "path": folder_path
        }


def upload_file(drive_id: str, folder_path: str, file_name: str, file_content: bytes, token: str, overwrite: bool = True) -> Dict:
    """
    Upload a file to SharePoint.
    
    Args:
        drive_id: Drive ID
        folder_path: Path to folder (e.g., "/Documents/Reports" or "root" for root folder)
        file_name: Name of the file to create/upload
        file_content: File content as bytes
        token: Access token
        overwrite: Whether to overwrite if file exists (default: True)
        
    Returns:
        Dict: Upload result with file metadata
    """
    try:
        from urllib.parse import quote
        
        # Clean folder path
        folder_path = folder_path.strip('/')
        
        # URL encode file name to handle special characters
        encoded_file_name = quote(file_name, safe='')
        
        # Determine Content-Type dynamically based on file extension
        def get_content_type(filename: str) -> str:
            """Get appropriate Content-Type based on file extension"""
            ext = filename.lower().split('.')[-1] if '.' in filename else ''
            
            content_types = {
                'txt': 'text/plain',
                'json': 'application/json',
                'csv': 'text/csv',
                'xml': 'application/xml',
                'pdf': 'application/pdf',
                'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
                'jpg': 'image/jpeg',
                'jpeg': 'image/jpeg',
                'png': 'image/png',
                'gif': 'image/gif',
                'html': 'text/html',
                'md': 'text/markdown',
                'zip': 'application/zip'
            }
            return content_types.get(ext, 'application/octet-stream')
        
        # Construct upload URL with folder path
        if folder_path == "root" or not folder_path:
            # Upload to root
            base_url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root:/{encoded_file_name}:/content"
        else:
            # URL encode folder path as well
            encoded_folder_path = '/'.join([quote(part, safe='') for part in folder_path.split('/')])
            # Upload to specific folder
            base_url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root:/{encoded_folder_path}/{encoded_file_name}:/content"
        
        # Add conflict behavior as URL parameter (cleaner approach)
        conflict_param = "replace" if overwrite else "fail"
        url = f"{base_url}?@microsoft.graph.conflictBehavior={conflict_param}"
        
        # Prepare headers with dynamic Content-Type
        headers = get_auth_headers(token)
        content_type = get_content_type(file_name)
        headers["Content-Type"] = content_type
        
        logger.info(f"Uploading file: {file_name} to folder: {folder_path} ({len(file_content)} bytes)")
        logger.info(f"Content-Type: {content_type}")
        logger.info(f"Upload URL: {url}")
        
        # Upload file
        response = requests.put(url, data=file_content, headers=headers)
        response.raise_for_status()
        
        file_metadata = response.json()
        
        result = {
            "status": "success",
            "file_name": file_metadata.get('name'),
            "file_id": file_metadata.get('id'),
            "size": file_metadata.get('size'),
            "webUrl": file_metadata.get('webUrl'),
            "created": file_metadata.get('createdDateTime'),
            "modified": file_metadata.get('lastModifiedDateTime')
        }
        
        logger.info(f"[SUCCESS] File uploaded: {file_name} (ID: {file_metadata.get('id')})")
        return result
        
    except Exception as e:
        exc_type = type(e)
        module = exc_type.__module__
        qualname = exc_type.__qualname__
        if module == "builtins":
            error_details = f"BUILTIN_ERROR : {qualname}: {e}"
        else:
            error_details = f"EXTERNAL_ERROR : {module}.{qualname}: {e}"
        
        logger.error(f"Error uploading file: {error_details}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
            "file_name": file_name
        }


def upload_file_from_path(drive_id: str, folder_path: str, local_file_path: str, token: str, remote_file_name: str = None, overwrite: bool = True) -> Dict:
    """
    Upload a file to SharePoint from a local file path.
    
    Args:
        drive_id: Drive ID
        folder_path: Path to folder in SharePoint
        local_file_path: Path to local file to upload
        token: Access token
        remote_file_name: Name for the file in SharePoint (defaults to local file name)
        overwrite: Whether to overwrite if file exists (default: True)
        
    Returns:
        Dict: Upload result with file metadata
    """
    try:
        import os
        
        # Get file name if not provided
        if remote_file_name is None:
            remote_file_name = os.path.basename(local_file_path)
        
        # Read file content
        with open(local_file_path, 'rb') as f:
            file_content = f.read()
        
        logger.info(f"Reading local file: {local_file_path} ({len(file_content)} bytes)")
        
        # Upload using upload_file function
        return upload_file(drive_id, folder_path, remote_file_name, file_content, token, overwrite)
        
    except FileNotFoundError as e:
        logger.error(f"Local file not found: {local_file_path}")
        return {
            "status": "error",
            "error": f"File not found: {local_file_path}",
            "local_file_path": local_file_path
        }
    except Exception as e:
        logger.error(f"Error uploading file from path: {str(e)}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
            "local_file_path": local_file_path
        }
