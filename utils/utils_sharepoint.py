"""
SharePoint Graph API access using User-Assigned Managed Identity
Includes document management, upload/download/delete operations
"""

import os
import io
import logging
import requests
import time
import zipfile
from datetime import datetime, timezone
from urllib.parse import quote
from azure.identity import ManagedIdentityCredential, ClientAssertionCredential, DefaultAzureCredential
from typing import List, Dict, Optional
from io import BytesIO
from docx import Document
from PIL import Image
import pypdf
import pandas as pd
from markitdown import MarkItDown
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import DocumentContentFormat
import markdown
from html.parser import HTMLParser

logger = logging.getLogger(__name__)

TENANT_ID = os.getenv('TENANT_ID')
SITE_ID = os.getenv('SITE_ID')
MANAGED_IDENTITY_CLIENT_ID = os.getenv('MANAGED_IDENTITY_CLIENT_ID')
SPN_CLIENT_ID = os.getenv('SPN_CLIENT_ID')

DOCUMENTINTELLIGENCE_ENDPOINT = os.getenv('DOCUMENTINTELLIGENCE_ENDPOINT', 'https://cap-dev-dms-di.cognitiveservices.azure.com/')

GRAPH_ENDPOINT = "https://graph.microsoft.com/v1.0"

from utils.utils_connections import get_sql_connection

SHAREPOINT_MAIN_FOLDER = os.getenv("SHAREPOINT_MAIN_FOLDER", "User Uploaded Documents")
MAX_UPLOAD_RETRIES = int(os.getenv("MAX_UPLOAD_RETRIES", 3))
RETRY_DELAY_SECONDS = int(os.getenv("RETRY_DELAY_SECONDS", 2))


def _format_exception_error(e: Exception) -> str:
    """
    Format exception details with type and module information.
    
    Standardizes exception formatting across the codebase to identify
    built-in vs external exceptions.
    
    Args:
        e: The exception to format
        
    Returns:
        str: Formatted error string with exception type and module info
    """
    exc_type = type(e)
    module = exc_type.__module__
    qualname = exc_type.__qualname__
    error_type = "BUILTIN_ERROR" if module == "builtins" else "EXTERNAL_ERROR"
    return f"{error_type}: {qualname}: {e}"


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

        if not MANAGED_IDENTITY_CLIENT_ID:
            raise ValueError("MANAGED_IDENTITY_CLIENT_ID environment variable must be set")
        credential = ManagedIdentityCredential(client_id=MANAGED_IDENTITY_CLIENT_ID)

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
        if not SPN_CLIENT_ID:
            raise ValueError("SPN_CLIENT_ID environment variable must be set")
        if not TENANT_ID:
            raise ValueError("TENANT_ID environment variable must be set")
        if not MANAGED_IDENTITY_CLIENT_ID:
            raise ValueError("MANAGED_IDENTITY_CLIENT_ID environment variable must be set")
        
        logger.info(f"Using SPN: {SPN_CLIENT_ID} in tenant: {TENANT_ID}")
        
        # Step 1: Get assertion from UAMI
        assertion = get_assertion()
        
        # Step 2: Exchange assertion for SPN token
        credential = ClientAssertionCredential(
            tenant_id=TENANT_ID,
            client_id=SPN_CLIENT_ID,
            func=lambda: assertion  # Provide the assertion
        )
        
        # Step 3: Get Graph token AS THE SPN
        token = credential.get_token("https://graph.microsoft.com/.default")
        
        logger.info("Access token acquired successfully via Workload Identity Federation")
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
        error_details = _format_exception_error(e)
        logging.error(error_details, exc_info=True)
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
        error_details = _format_exception_error(e)
        logging.error(error_details, exc_info=True)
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
        error_details = _format_exception_error(e)
        logging.error(error_details, exc_info=True)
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
        error_details = _format_exception_error(e)
        logging.error(error_details, exc_info=True)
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
        error_details = _format_exception_error(e)
        logging.error(error_details, exc_info=True)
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
        error_details = _format_exception_error(e)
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
        
        # Try Workload Identity Federation first if SPN is configured
        if SPN_CLIENT_ID and TENANT_ID:
            token = get_access_token_via_workload_identity_federation()
        else:
            token = get_access_token_managed_identity()
        
        logger.info("[SUCCESS] Access token acquired")
        
        # Step 2: Get site drive info
        site_drive = get_site_drive_info(SITE_ID, token)
        drive_id = site_drive.get('id')
     
        
        # Step 3: List root folder items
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


def _get_content_type(filename: str) -> str:
    """
    Get the appropriate Content-Type header for a file based on its extension.
    
    This is a module-level helper function to avoid recreating it on every
    upload attempt. Supports common file types including office documents,
    images, and text formats.
    
    Args:
        filename: File name with extension
        
    Returns:
        str: MIME type for the file, defaults to 'application/octet-stream'
    """
    ext = filename.lower().split('.')[-1] if '.' in filename else ''
    content_types = {
        'txt': 'text/plain',
        'csv': 'text/csv',
        'pdf': 'application/pdf',
        'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg',
        'png': 'image/png'
    }
    return content_types.get(ext, 'application/octet-stream')

def _estimate_page_count(text_length):
    """
    Estimate page count based on text character length.
    
    Estimation: ~1300 characters ≈ 1 page
    - Average: 250-300 words per page
    - Average word length: 5 characters
    - Total: 1250-1500 chars/page (using 1300 as baseline)
    
    Args:
        text_length: Length of extracted text in characters
        
    Returns:
        int: Estimated page count
    """
    CHARS_PER_PAGE = 1300
    return max(1, text_length // CHARS_PER_PAGE)


def validate_file_has_content(file_content_bytes, file_name, max_pages=10):
    """
    Comprehensive validation to check if a file has actual content (not just metadata).
    Works with: PDF, DOCX, Images (JPG, PNG, GIF, BMP), and Text files.
    
    Validates:
    1. File has readable content (not empty/corrupted)
    2. Content doesn't exceed approximate page limit based on character count
    
    Args:
        file_content_bytes: Raw file bytes
        file_name: File name with extension
        max_pages: Maximum allowed pages (default: 10)
    
    Returns: (is_valid, error_message)
        - is_valid (bool): True if file has content and within limits, False otherwise
        - error_message (str): Description of the issue if invalid
    """
    try:
        file_ext = file_name.lower().split('.')[-1] if '.' in file_name else ''
        MAX_CHARS = max_pages * 1300  # ~13,000 chars for 10 pages
        
        # ===== PDF Files =====
        if file_ext == 'pdf':
            try:
                reader = pypdf.PdfReader(io.BytesIO(file_content_bytes))

                text = ''
                for page in reader.pages:
                    text += page.extract_text() or ""
                
                if len(text.strip()) == 0:
                    return False, "PDF contains no readable text content"
                
                return True, None
            except Exception as e:
                return False, f"Failed to read PDF: {str(e)}"
        
        # ===== DOCX Files =====
        elif file_ext == 'docx':
            try:
                doc = Document(io.BytesIO(file_content_bytes))
                
                # Extract text from paragraphs
                text = '\n'.join([p.text for p in doc.paragraphs])
                
                # Also check tables for content
                for table in doc.tables:
                    for row in table.rows:
                        for cell in row.cells:
                            text += cell.text
                
                if len(text.strip()) == 0:
                    return False, "DOCX document contains no readable text content"
                
                return True, None
            except Exception as e:
                return False, f"Failed to read DOCX: {str(e)}"
        
        # ===== Image Files =====
        elif file_ext in ['jpg', 'jpeg', 'png']:
            try:
                img = Image.open(io.BytesIO(file_content_bytes))
                
                width, height = img.size
                if width == 0 or height == 0:
                    return False, "Image has invalid dimensions (0x0)"
                
                return True, None
            except Exception as e:
                return False, f"Invalid image file: {str(e)}"
        
        # ===== Text Files =====
        elif file_ext in ['txt', 'csv']:
            try:
                try:
                    text = file_content_bytes.decode('utf-8')
                except UnicodeDecodeError:
                    text = file_content_bytes.decode('latin-1', errors='ignore')
                
                if len(text.strip()) == 0:
                    return False, "Uploaded file is empty."
                
                text_length = len(text)
                estimated_pages = _estimate_page_count(text_length)
                if text_length > MAX_CHARS:
                    return False, f"Text exceeds {max_pages}-page limit (estimated {estimated_pages} pages)"
                
                return True, None
            except Exception as e:
                return False, f"Failed to read text file: {str(e)}"
        
        else:
            if len(file_content_bytes) == 0:
                return False, "File is empty"
            if len(file_content_bytes) < 10:
                return False, "File is too small to contain meaningful content"
            
            return True, None
    
    except Exception as e:
        logger.error(f"Error validating file content: {str(e)}")
        return False, f"Error validating file: {str(e)}"


def validate_page_count(file_content: bytes, file_name: str, max_pages: int = 10) -> Dict:
    """
    Validates page count for files using Azure Document Intelligence.
    
    Uses Document Intelligence API for ALL file types (PDF, DOCX, XLSX)
    for consistent and accurate page count validation.
    
    Args:
        file_content: File content as bytes
        file_name: File name (for logging)
        max_pages: Maximum allowed pages (default: 10)
        
    Returns:
        Dict: Validation result
            On valid page count:
            {
                "status": "valid",
                "page_count": <pages>,
                "max_pages": 10,
                "file_name": "<name>"
            }
            
            On page limit exceeded:
            {
                "status": "invalid",
                "error_type": "page_limit_exceeded",
                "error": "Document exceeds maximum page limit...",
                "page_count": <actual_pages>,
                "max_pages": 10,
                "file_name": "<name>"
            }
            
            On error:
            {
                "status": "error",
                "error": "<error_message>",
                "file_name": "<name>"
            }
    """
    try:
        file_extension = file_name.lower().split('.')[-1]
        supported_formats = {'pdf', 'docx', 'xlsx', 'jpg', 'jpeg', 'png'}
        unsupported_formats = {'txt', 'csv'}
        if file_extension in unsupported_formats:
            logger.info(f"[PAGE_VALIDATION] Detected {file_extension.upper()} file (not supported by Document Intelligence)")
        
        credential = DefaultAzureCredential(require_envvar=True)
        client = DocumentIntelligenceClient(endpoint=DOCUMENTINTELLIGENCE_ENDPOINT, credential=credential)
        poller = client.begin_analyze_document(
            "prebuilt-layout",
            body=BytesIO(file_content),
            output_content_format=DocumentContentFormat.MARKDOWN
        )
        result = poller.result()

        page_count = 0
        if hasattr(result, 'pages') and result.pages:
            page_count = len(result.pages)
        
        if page_count > max_pages:
            error_msg = f"Document has {page_count} pages, exceeds limit of {max_pages}. Please reduce the document size and try again."
            return {
                "status": "invalid",
                "error_type": "page_limit_exceeded",
                "error": error_msg,
                "page_count": page_count,
                "max_pages": max_pages,
                "file_name": file_name
            }
        
        return {
            "status": "valid",
            "page_count": page_count,
            "max_pages": max_pages,
            "file_name": file_name
        }
        
    except Exception as e:
        error_msg = str(e)
        error_type = type(e).__name__
        logger.error(f"[PAGE_VALIDATION] Error during validation ({error_type}): {error_msg}", exc_info=True)
        return {
            "status": "error",
            "error": error_msg,
            "error_type": error_type,
            "file_name": file_name
        }

def extract_content_with_document_intelligence(file_content: bytes, file_name: str) -> Dict:
    """
    Extract structured content from documents using MarkItDown with Document Intelligence support.
    
    Conversion flow:
    1. Use MarkItDown to convert documents to markdown
    2. Convert markdown to HTML using markdown library with tables extension
    3. Parse HTML into section-wise content maintaining full formatting
    4. Return JSON format with proper structure
    
    Supports: PDF, DOCX, PPTX, Images (JPG, PNG), TXT, CSV.
    
    Args:
        file_content: File content as bytes
        file_name: File name (for logging)
        
    Returns:
        Dict: Structured extraction result with formatted sections
            
            On success:
            {
                "status": "success",
                "file_name": "<name>",
                "Response": {
                    "sections": [
                        {
                            "headline": "<h1>Section Title</h1>",
                            "content": [
                                "<p>Paragraph with <b>bold</b> text</p>",
                                "<ol><li>Item 1</li><li>Item 2</li></ol>",
                                "<table>...</table>"
                            ],
                            "subsections": [...]
                        }
                    ]
                }
            }
            
            On error:
            {
                "status": "error",
                "error": "<error_message>",
                "error_type": "<exception_type>",
                "file_name": file_name
            }
    """
    try:
        
        # Step 1: Initialize MarkItDown with Document Intelligence endpoint
        md_kwargs = {}
        if DOCUMENTINTELLIGENCE_ENDPOINT:
            logger.info(f"[DOC_INTELLIGENCE] Using Document Intelligence endpoint: {DOCUMENTINTELLIGENCE_ENDPOINT}")
            md_kwargs['docintel_endpoint'] = DOCUMENTINTELLIGENCE_ENDPOINT
        
        md = MarkItDown(**md_kwargs)
        
        # Extract file extension for StreamInfo
        file_ext = file_name.split('.')[-1].lower() if '.' in file_name else ''
        
        # Create StreamInfo with filename and extension
        from markitdown._stream_info import StreamInfo
        stream_info = StreamInfo(filename=file_name, extension=file_ext)
        
        # Step 2: Convert file to markdown using MarkItDown
        file_bytes_io = BytesIO(file_content)
        result = md.convert(file_bytes_io, stream_info=stream_info)
        
        logger.info("[DOC_INTELLIGENCE] Conversion to markdown completed")
        
        # Extract text content
        text_content = result.text_content if hasattr(result, 'text_content') else ""
        
        # Step 3: Convert markdown to HTML and extract sections
        logger.info("[DOC_INTELLIGENCE] Converting markdown to HTML with section-wise extraction...")
        conversion_result = _convert_markdown_to_html_with_sections(text_content)
        
        html_content = conversion_result.get("html", "")
        sections = conversion_result.get("sections", [])
        
        logger.info(f"[DOC_INTELLIGENCE] HTML conversion complete with {len(sections)} sections")
        
        # Step 4: Format sections for JSON response
        def format_section(section: Dict) -> Dict:
            """Format a section object for JSON response."""
            formatted = {
                "headline": section.get("headline", "<h1>Unnamed</h1>"),
                "content": section.get("content", []),
                "subsections": []
            }
            
            # Process subsections
            for subsection in section.get("subsections", []):
                formatted["subsections"].append(format_section(subsection))
            
            return formatted
        
        formatted_sections = [format_section(section) for section in sections]
        
        response_data = {"sections": formatted_sections}
        
        logger.info(f"[DOC_INTELLIGENCE] Extraction complete: {len(formatted_sections)} sections formatted for JSON")
        
        response = {
            "status": "success",
            "file_name": file_name,
            "Response": response_data
        }
        
        return response
        
    except Exception as e:
        error_msg = str(e)
        error_type = type(e).__name__
        logger.error(f"[DOC_INTELLIGENCE] Error ({error_type}): {error_msg}", exc_info=True)
        logger.warning(f"[DOC_INTELLIGENCE] MarkItDown extraction failed for {file_name}")
        return {
            "status": "error",
            "error": error_msg,
            "error_type": error_type,
            "file_name": file_name
        }

def _convert_markdown_to_html_with_sections(markdown_content: str) -> Dict:
    """
    Convert markdown to HTML using markdown library and extract sections.
    
    This function:
    1. Converts markdown to HTML using markdown.markdown() with tables extension
    2. Parses HTML to extract sections maintaining structure
    3. Preserves all formatting: bold, lists, tables, nested content
    4. Returns JSON-ready format with sections
    
    Args:
        markdown_content: Raw markdown text from document extraction
        
    Returns:
        Dict: Section-wise content in JSON format
            {
                "html": "<full HTML>",
                "sections": [
                    {
                        "headline": "<h1>Section Title</h1>",
                        "content": [
                            "<p>Paragraph with <b>bold</b> text</p>",
                            "<ul><li>Item 1</li><li>Item 2</li></ul>",
                            "<table>...</table>"
                        ],
                        "subsections": [...]
                    }
                ]
            }
    """
    try:
        # Step 1: Convert markdown to HTML with table support
        html_content = markdown.markdown(
            markdown_content,
            extensions=['tables', 'fenced_code', 'nl2br']
        )
        
        # Step 2: Parse HTML into sections using BeautifulSoup
        try:
            from bs4 import BeautifulSoup
            soup = BeautifulSoup(html_content, 'html.parser')
        except ImportError:
            soup = None
        
        sections = []
        
        if soup:
            current_section = None
            section_stack = []
            
            for element in soup.children:
                # Skip text nodes and comments
                if isinstance(element, str):
                    text = element.strip()
                    if text and current_section is not None:
                        current_section["content"].append(f"<p>{text}</p>")
                    continue
                
                tag_name = element.name if hasattr(element, 'name') else None
                
                # Handle heading tags (h1-h6)
                if tag_name in ['h1', 'h2', 'h3', 'h4', 'h5', 'h6']:
                    level = int(tag_name[1])
                    heading_html = str(element)
                    heading_text = element.get_text(strip=True)
                    
                    logger.info(f"[MARKDOWN_TO_HTML] Found heading level {level}: {heading_text[:50]}")
                    
                    # Save previous section if it has content
                    if current_section and current_section["content"]:
                        if level > current_section["heading_level"]:
                            # Subsection
                            if "subsections" not in current_section:
                                current_section["subsections"] = []
                            new_subsection = {
                                "headline": heading_html,
                                "heading_level": level,
                                "content": [],
                                "subsections": [],
                                "tables": []
                            }
                            current_section["subsections"].append(new_subsection)
                            section_stack.append(current_section)
                            current_section = new_subsection
                        else:
                            # Same or higher level heading - save current and start new
                            sections.append(current_section)
                            current_section = {
                                "headline": heading_html,
                                "heading_level": level,
                                "content": [],
                                "subsections": [],
                                "tables": []
                            }
                            section_stack = []
                    else:
                        # First heading
                        current_section = {
                            "headline": heading_html,
                            "heading_level": level,
                            "content": [],
                            "subsections": [],
                            "tables": []
                        }
                        section_stack = []
                
                # Handle content elements (preserve all formatting)
                elif tag_name in ['p', 'ul', 'ol', 'blockquote', 'pre', 'div']:
                    if current_section is None:
                        current_section = {
                            "headline": "<h1>Unnamed Section</h1>",
                            "heading_level": 1,
                            "content": [],
                            "subsections": [],
                            "tables": []
                        }
                    current_section["content"].append(str(element))
                    logger.debug(f"[MARKDOWN_TO_HTML] Added {tag_name} element to section")
                
                # Handle tables
                elif tag_name == 'table':
                    if current_section is None:
                        current_section = {
                            "headline": "<h1>Unnamed Section</h1>",
                            "heading_level": 1,
                            "content": [],
                            "subsections": [],
                            "tables": []
                        }
                    # Add table to content as well as tables list
                    table_html = str(element)
                    current_section["content"].append(table_html)
                    current_section["tables"].append(table_html)
                    logger.info("[MARKDOWN_TO_HTML] Added table element")
            
            # Add final section
            if current_section and (current_section["content"] or "Unnamed" not in current_section.get("headline", "")):
                sections.append(current_section)
                logger.info(f"[MARKDOWN_TO_HTML] Added final section with {len(current_section['content'])} content items")
        else:
            # Fallback: simple regex-based parsing
            logger.warning("[MARKDOWN_TO_HTML] Using fallback parsing without BeautifulSoup")
            sections = [{"headline": "<h1>Content</h1>", "content": [html_content], "subsections": [], "tables": []}]
        
        if not sections:
            sections = [{
                "headline": "<h1>Content</h1>",
                "content": [html_content] if html_content.strip() else [],
                "subsections": [],
                "tables": []
            }]
        
        logger.info(f"[MARKDOWN_TO_HTML] Extraction complete: {len(sections)} sections")
        
        return {
            "html": html_content,
            "sections": sections
        }
        
    except Exception as e:
        error_msg = str(e)
        logger.error(f"[MARKDOWN_TO_HTML] Error during conversion: {error_msg}", exc_info=True)
        return {
            "html": "",
            "sections": [{
                "headline": "<h1>Content</h1>",
                "content": [markdown_content],
                "subsections": [],
                "tables": []
            }],
            "error": error_msg
        }



def extract_text_from_document(
    drive_id: str, 
    item_id: str, 
    token: str, 
    file_name: str = "", 
    max_chars: int = 5000,
    use_doc_intelligence: bool = True
) -> Dict:
    """
    Extract content from a file in SharePoint using Document Intelligence (with fallback).
    
    Workflow:
    1. Download file from SharePoint
    2. Try Azure Document Intelligence extraction (see extract_content_with_document_intelligence for details)
    3. Fallback to basic text extraction if Document Intelligence fails
    
    Args:
        drive_id: SharePoint Drive ID
        item_id: File Item ID
        token: Access token
        file_name: File name (for logging)
        max_chars: Max chars for fallback extraction (default: 5000)
        use_doc_intelligence: Use Document Intelligence (default: True)
        
    Returns:
        Dict: Extracted content with file metadata and extraction method
    """
    try:
        
        # Get file metadata
        metadata = get_item_metadata(drive_id, item_id, token)
        file_name = metadata.get('name', file_name)
        file_size = metadata.get('size', 0)
        
        logger.info(f"Reading file: {file_name} ({file_size} bytes)")
        
        # Download file content
        file_content = download_file(drive_id, item_id, token)
        
        # ===== USE DOCUMENT INTELLIGENCE =====
        if use_doc_intelligence:
            result = extract_content_with_document_intelligence(file_content, file_name)
            
            if result.get("status") == "success":
                response_data = result.get("Response", {})
                page_count = result.get("page_count", 0)
                extraction_method = result.get("extraction_method", "markitdown")
                
                return {
                    "status": "success",
                    "file_name": file_name,
                    "file_size": file_size,
                    "page_count": page_count,
                    "extraction_method": extraction_method,
                    "Response": response_data
                }
            else:
                logger.warning(f"Document Intelligence failed: {result.get('error')}, falling back to basic extraction")
                # Fall through to basic extraction
        
        # ===== FALLBACK: BASIC EXTRACTION =====
        logger.info(f"[EXTRACT] Using basic extraction for {file_name}")
        
        text = ""
        extraction_method = "unknown"
        
        try:
            lower_name = file_name.lower()
            
            # Try Word document
            if lower_name.endswith('.docx'):
                try:
                    bio = io.BytesIO(file_content)
                    doc = Document(bio)
                    text = "\n".join([p.text for p in doc.paragraphs])
                    extraction_method = "python-docx"
                except ImportError:
                    extraction_method = "raw_binary"
                    text = f"[python-docx library not installed. Binary content: {len(file_content)} bytes]"
                except (zipfile.BadZipFile, OSError) as ze:
                    logger.warning(f"DOCX file appears corrupted or not a valid ZIP: {str(ze)}")
                    logger.warning(f"File size: {len(file_content)} bytes. First 100 bytes: {file_content[:100]}")
                    extraction_method = "docx_error_corrupted"
                    text = f"[DOCX file appears corrupted - File is not a valid ZIP archive. Size: {len(file_content)} bytes. Document Intelligence also failed to process this file. Please try re-uploading the file.]"
                except Exception as de:
                    logger.warning(f"Error reading DOCX with python-docx: {str(de)}")
                    extraction_method = "docx_error"
                    text = f"[Error reading DOCX file: {str(de)}]"
            
            # Try PDF
            elif lower_name.endswith('.pdf'):
                try:
                    from pypdf import PdfReader
                    bio = io.BytesIO(file_content)
                    reader = pypdf.PdfReader(bio)
                    pages = []
                    for page in reader.pages:
                        pages.append(page.extract_text() or "")
                    text = "\n".join(pages)
                    extraction_method = "pypdf"
                except ImportError:
                    logger.warning("pypdf not installed, returning raw content")
                    extraction_method = "raw_binary"
                    text = f"[Binary content: {len(file_content)} bytes]"
            
            # Try Excel file
            elif lower_name.endswith(('.xlsx', '.xls')):
                try:
                    logger.info("[PANDAS_XLSX] Extracting Excel file with pandas...")
                    bio = io.BytesIO(file_content)
                    excel_sheets = pd.read_excel(bio, sheet_name=None)  # Read all sheets
                    
                    xlsx_tables = []
                    for sheet_name, df in excel_sheets.items():
                        # Convert DataFrame to HTML table
                        html_table = df.to_html(border=0, index=False, escape=False)
                        
                        xlsx_tables.append({
                            "sheet_name": sheet_name,
                            "sheet_index": len(xlsx_tables),
                            "row_count": len(df),
                            "column_count": len(df.columns),
                            "columns": list(df.columns),
                            "html_table": html_table,
                            "source": "pandas-xlsx-extraction"
                        })
                        logger.info(f"[PANDAS_XLSX] Extracted sheet '{sheet_name}': {len(df)} rows × {len(df.columns)} columns")
                    
                    # Return structured XLSX response
                    xlsx_result = {
                        "status": "success",
                        "file_name": file_name,
                        "extraction_method": "pandas-xlsx",
                        "file_size": file_size,
                        "page_count": len(xlsx_tables),  # Each sheet = 1 page unit
                        "Response": {
                            "sections": [
                                {
                                    "headline": "<h1>Excel Spreadsheet</h1>",
                                    "content": [f"File contains {len(xlsx_tables)} sheet(s)"],
                                    "subsections": [],
                                    "tables": xlsx_tables
                                }
                            ]
                        }
                    }
                    logger.info(f"[PANDAS_XLSX] Successfully extracted {len(xlsx_tables)} sheet(s) from {file_name}")
                    return xlsx_result
                    
                except Exception as e:
                    logger.warning(f"[PANDAS_XLSX] Excel extraction failed: {e}")
                    extraction_method = "text_decode_with_errors"
                    text = file_content.decode('utf-8', errors='ignore')
            
            # Try text file
            elif lower_name.endswith(('.txt', '.md', '.json', '.csv')):
                try:
                    text = file_content.decode('utf-8')
                    extraction_method = "text_decode"
                except UnicodeDecodeError:
                    text = file_content.decode('utf-8', errors='ignore')
                    extraction_method = "text_decode_with_errors"
            
            else:
                # Try to decode as text
                try:
                    text = file_content.decode('utf-8')
                    extraction_method = "text_decode"
                except UnicodeDecodeError:
                    extraction_method = "binary_file"
                    text = f"[Binary file: {len(file_content)} bytes - not text extractable]"
        
        except Exception as extract_error:
            logger.warning(f"Error extracting text: {str(extract_error)}")
            extraction_method = "error"
            text = f"[Error reading file: {str(extract_error)}]"
        
        # Convert fallback extraction to JSON format (simplified)
        response_data = {
            "sections": [
                {
                    "headline": "<h1>Content</h1>",
                    "content": [text[:max_chars] if len(text) > max_chars else text],
                    "subsections": [],
                    "tables": []
                }
            ]
        }
        
        result = {
            "status": "success",
            "file_name": file_name,
            "file_size": file_size,
            "page_count": 0,
            "extraction_method": extraction_method,
            "Response": response_data
        }
        
        if extraction_method == "error":
            logger.warning(f"EXTRACTION FAILED: {file_name} - Fallback extraction also failed. Reason: {text}")
        elif extraction_method.startswith("docx_error"):
            logger.warning(f"DOCX ISSUE: {file_name} - {extraction_method}. Try: 1) Re-download file 2) Convert DOCX to PDF 3) Update DOCX in Office and re-upload")
        else:
            logger.info(f"Successfully extracted {len(text)} chars from {file_name} using {extraction_method}")
        
        return result
        
    except Exception as e:
        logger.error(f"Error reading document: {str(e)}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
            "file_name": file_name
        }


def upload_file(
    drive_id: str, 
    folder_path: str, 
    file_name: str, 
    file_content: bytes, 
    token: str, 
    user_email: str = None,
    overwrite: bool = True,
    max_retries: int = MAX_UPLOAD_RETRIES
) -> Dict:
    """
    Upload a file to SharePoint with automatic user folder creation (implicit via SharePoint).
    - insert_upload_record() for creating initial pending record
    - update_upload_status() for updating after successful upload
    - get_upload_record() for retrieving record details
    
    Args:
        drive_id: SharePoint drive ID
        folder_path: Path to folder (e.g., "/User Uploaded Documents")
        file_name: File name with extension (e.g., "document.docx")
        file_content: File content as bytes (must not be empty)
        token: SharePoint access token
        user_email: User email - creates subfolder like {folder_path}/{user_prefix}/ (optional)
        overwrite: Whether to overwrite existing file (default: True)
        max_retries: Maximum retry attempts on failure (default: 3)
        
    Returns:
        Dict: Upload result with file metadata and status
    """
    try:
        # Validate file content (must not be empty)
        if not file_content:
            logger.error("File content is empty")
            return {
                "status": "error",
                "error": "File content is empty",
                "file_name": file_name if file_name else "unknown"
            }
        
        last_error = None
        
        # Retry loop
        for attempt in range(1, max_retries + 1):
            try:
                if attempt > 1:
                    logger.info(f"Retry attempt {attempt}/{max_retries} for {file_name}")
                    time.sleep(RETRY_DELAY_SECONDS)
                
                # ===== Build folder path with user folder if provided =====
                final_folder_path = folder_path
                if user_email:
                    # Extract user email prefix (before @) and create nested path
                    user_folder = user_email.split('@')[0] if '@' in user_email else user_email
                    final_folder_path = f"{folder_path.strip('/')}/{user_folder}".strip('/')
                
                # ===== Prepare file upload URL =====
                folder_path_clean = final_folder_path.strip('/')
                encoded_file_name = quote(file_name, safe='')
                
                # Build URL with nested path (SharePoint will create folders implicitly)
                if folder_path_clean:
                    encoded_folder = '/'.join([quote(part, safe='') for part in folder_path_clean.split('/')])
                    base_url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root:/{encoded_folder}/{encoded_file_name}:/content"
                else:
                    base_url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/root:/{encoded_file_name}:/content"
                
                conflict = "replace" if overwrite else "fail"
                upload_url = f"{base_url}?@microsoft.graph.conflictBehavior={conflict}"
                
                # ===== Upload file =====
                headers = get_auth_headers(token)
                headers["Content-Type"] = _get_content_type(file_name)
                
                logger.info(f"[UPLOAD] Uploading {file_name} ({len(file_content)} bytes) to {folder_path_clean}")
                response = requests.put(upload_url, data=file_content, headers=headers)
                response.raise_for_status()
                
                file_metadata = response.json()
                result = {
                    "status": "success",
                    "file_name": file_metadata.get('name'),
                    "file_id": file_metadata.get('id'),
                    "size": file_metadata.get('size'),
                    "webUrl": file_metadata.get('webUrl'),
                    "sharepoint_item_id": file_metadata.get('id'),
                    "sharepoint_folder_path": folder_path_clean,
                    "sharepoint_drive_id": drive_id,
                    "created": file_metadata.get('createdDateTime'),
                    "modified": file_metadata.get('lastModifiedDateTime'),
                    "upload_timestamp": datetime.now(timezone.utc).isoformat(),
                    "attempts": attempt
                }
                
                logger.info(f"[SUCCESS] File uploaded: {file_name}")
                return result
                    
            except Exception as e:
                last_error = str(e)
                logger.warning(f"[ATTEMPT {attempt}/{max_retries}] Upload failed: {last_error}")
                
                if attempt < max_retries:
                    continue
                else:
                    raise
        
        raise Exception(f"Upload failed after {max_retries} attempts: {last_error}")
        
    except Exception as e:
        error_details = _format_exception_error(e)
        logger.error(f"[ERROR] {error_details}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
            "file_name": file_name if file_name else "unknown"
        }


def delete_file(drive_id: str, item_id: str, token: str) -> Dict:
    """
    Delete a file from SharePoint.
    
    Args:
        drive_id: Drive ID
        item_id: Item ID to delete
        token: Access token
        
    Returns:
        Dict: Deletion result
    """
    try:
        url = f"{GRAPH_ENDPOINT}/drives/{drive_id}/items/{item_id}"
        response = requests.delete(url, headers=get_auth_headers(token))
        response.raise_for_status()
        
        logger.info(f"[SUCCESS] File deleted: {item_id}")
        return {
            "status": "success",
            "deleted": True,
            "item_id": item_id
        }
        
    except Exception as e:
        logger.error(f"[ERROR] Failed to delete file: {str(e)}", exc_info=True)
        return {
            "status": "error",
            "error": str(e),
            "item_id": item_id
        }

def delete_document_from_sharepoint(
    sharepoint_item_id: str,
    drive_id: str,
    token: str
) -> bool:
    """
    Delete document from SharePoint
    
    Args:
        sharepoint_item_id: SharePoint file item ID
        drive_id: SharePoint drive ID
        token: Access token
        
    Returns:
        bool: True if successful
    """
    try:
        logger.info(f"Deleting document from SharePoint: item_id={sharepoint_item_id}")
        
        result = delete_file(drive_id, sharepoint_item_id, token)
        
        if result.get('status') == 'success' or result.get('deleted'):
            logger.info(f"[SUCCESS] Document deleted from SharePoint")
            return True
        else:
            raise Exception(f"Deletion failed: {result.get('error')}")
            
    except Exception as e:
        logger.error(f"[ERROR] Failed to delete document: {str(e)}", exc_info=True)
        raise
