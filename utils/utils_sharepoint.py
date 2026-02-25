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

# Azure Document Intelligence imports
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import DocumentContentFormat

logger = logging.getLogger(__name__)

# Environment variables
TENANT_ID = os.getenv('TENANT_ID')
SITE_ID = os.getenv('SITE_ID')
MANAGED_IDENTITY_CLIENT_ID = os.getenv('MANAGED_IDENTITY_CLIENT_ID')

# Workload Identity Federation configuration
SPN_CLIENT_ID = os.getenv('SPN_CLIENT_ID')

# Azure Document Intelligence configuration
DOCUMENTINTELLIGENCE_ENDPOINT = os.getenv('DOCUMENTINTELLIGENCE_ENDPOINT', 'https://cap-dev-dms-di.cognitiveservices.azure.com/')

GRAPH_ENDPOINT = "https://graph.microsoft.com/v1.0"

# ============================================================================
# DOCUMENT MANAGER CONFIGURATION
# ============================================================================

from utils.utils_connections import get_sql_connection

# Configuration
SHAREPOINT_MAIN_FOLDER = os.getenv("SHAREPOINT_MAIN_FOLDER", "User Uploaded Documents")
MAX_UPLOAD_RETRIES = int(os.getenv("MAX_UPLOAD_RETRIES", 3))
RETRY_DELAY_SECONDS = int(os.getenv("RETRY_DELAY_SECONDS", 2))

# SQL Table Names
DOC_UPLOAD_TABLE = os.getenv("DOC_UPLOAD_TABLE", "DocUpload")
DOC_DELETE_TABLE = os.getenv("DOC_DELETE_TABLE", "DocDelete")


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
                
                # Check if PDF has pages
                if len(reader.pages) == 0:
                    return False, "PDF has no pages"
                
                # Extract text from all pages
                text = ''
                for page in reader.pages:
                    text += page.extract_text() or ""
                
                if len(text.strip()) == 0:
                    return False, "PDF contains no readable text content"
                
                # Check estimated page count
                text_length = len(text)
                estimated_pages = _estimate_page_count(text_length)
                if text_length > MAX_CHARS:
                    return False, f"PDF exceeds {max_pages}-page limit (estimated {estimated_pages} pages)"
                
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
                
                # Check estimated page count
                text_length = len(text)
                estimated_pages = _estimate_page_count(text_length)
                if text_length > MAX_CHARS:
                    return False, f"DOCX exceeds {max_pages}-page limit (estimated {estimated_pages} pages)"
                
                return True, None
            except Exception as e:
                return False, f"Failed to read DOCX: {str(e)}"
        
        # ===== Image Files =====
        elif file_ext in ['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp', 'tiff']:
            try:
                img = Image.open(io.BytesIO(file_content_bytes))
                
                # Check if image has valid dimensions
                width, height = img.size
                if width == 0 or height == 0:
                    return False, "Image has invalid dimensions (0x0)"
                
                # Images don't have "pages" so just validate dimensions
                return True, None
            except Exception as e:
                return False, f"Invalid image file: {str(e)}"
        
        # ===== Text Files =====
        elif file_ext in ['txt', 'log', 'csv', 'json', 'xml', 'md']:
            try:
                # Try UTF-8 first, fall back to other encodings
                try:
                    text = file_content_bytes.decode('utf-8')
                except UnicodeDecodeError:
                    text = file_content_bytes.decode('latin-1', errors='ignore')
                
                if len(text.strip()) == 0:
                    return False, "Uploaded file is empty."
                
                # Check estimated page count
                text_length = len(text)
                estimated_pages = _estimate_page_count(text_length)
                if text_length > MAX_CHARS:
                    return False, f"Text exceeds {max_pages}-page limit (estimated {estimated_pages} pages)"
                
                return True, None
            except Exception as e:
                return False, f"Failed to read text file: {str(e)}"
        
        # ===== Unknown file type =====
        else:
            # For unknown types, just check if file has some bytes
            if len(file_content_bytes) == 0:
                return False, "File is empty"
            if len(file_content_bytes) < 10:
                return False, "File is too small to contain meaningful content"
            
            return True, None
    
    except Exception as e:
        logger.error(f"Error validating file content: {str(e)}")
        return False, f"Error validating file: {str(e)}"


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




# ============================================================================
# AZURE DOCUMENT INTELLIGENCE HELPER
# ============================================================================

def format_to_json_response(file_name: str, structured_data: Dict, page_count: int = 0) -> Dict:
    """
    Convert structured data to JSON format with Headlines (HTML) and Content.
    
    Handles special formatting for:
    - "Unnamed Section" for leading text before first heading
    - Hierarchical section nesting with proper heading levels
    - Tables and their associated content
    
    Args:
        file_name: Name of the document
        structured_data: Structured sections and tables
        page_count: Number of pages
        
    Returns:
        Dict: Formatted JSON response with Headlines (HTML) and content
    """
    try:
        # Build JSON response with proper structure
        json_response = {
            "file_name": file_name,
            "page_count": page_count,
            "sections": []
        }
        
        # Helper function to convert section to JSON with HTML headings
        def process_section(section: Dict, heading_level: int = 1) -> Dict:
            heading = section.get('heading', '')
            heading_role = section.get('heading_role', 'heading')
            
            # Map heading levels (0, 1, 2) to HTML heading tags (h1, h2, h3)
            # All sections including "Unnamed Section" use the same heading tag logic
            h_tag = f"h{min(heading_level + 1, 6)}"  # h1-h6, cap at h6
            
            section_json = {
                "headline": f"<{h_tag}>{heading}</{h_tag}>",
                "content": [],
                "subsections": [],
                "tables": []
            }
            
            # Add paragraphs as simple text content (combine all paragraphs)
            paragraph_texts = []
            for para in section.get('paragraphs', []):
                text = para.get('content', '')
                if text.strip():
                    paragraph_texts.append(text)
            
            # Join all paragraphs as content array
            section_json["content"] = paragraph_texts
            
            # Log if this is an unnamed section with content
            if heading_role == 'unnamed' and paragraph_texts:
                logger.info(f"[FORMAT] Unnamed section contains {len(paragraph_texts)} paragraph(s)")
            
            # Add tables
            for table in section.get('tables', []):
                table_json = {
                    "table_number": table.get('table_number', 0),
                    "rows": table.get('rows', {})
                }
                section_json["tables"].append(table_json)
            
            # Recursively process subsections
            for subsection in section.get('subsections', []):
                subsection_json = process_section(subsection, heading_level + 1)
                section_json["subsections"].append(subsection_json)
            
            return section_json
        
        # Process all sections
        for section in structured_data.get('sections', []):
            section_json = process_section(section, heading_level=1)
            json_response["sections"].append(section_json)
        
        # Add summary metadata
        json_response["metadata"] = {
            "total_sections": structured_data.get('section_count', 0),
            "total_paragraphs": structured_data.get('total_paragraphs', 0),
            "total_tables": structured_data.get('total_tables', 0)
        }
        
        return json_response
        
    except Exception as e:
        logger.error(f"Error formatting JSON response: {str(e)}", exc_info=True)
        return {
            "error": f"Failed to format response: {str(e)}",
            "sections": []
        }


def validate_page_count(file_content: bytes, file_name: str, max_pages: int = 10) -> Dict:
    """
    Validates page count for files using Azure Document Intelligence.
    
    Uses Document Intelligence API for ALL file types (PDF, DOCX, XLSX, TXT, Images, etc.)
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
        logger.info(f"[PAGE_VALIDATION] Validating page count for: {file_name}")
        
        # Detect file format
        file_extension = file_name.lower().split('.')[-1]
        supported_formats = {'pdf', 'docx', 'xlsx', 'jpg', 'jpeg', 'png'}
        unsupported_formats = {'txt', 'csv'}
        
        # For unsupported formats (TXT, CSV), use file size validation
        if file_extension in unsupported_formats:
            logger.info(f"[PAGE_VALIDATION] Detected {file_extension.upper()} file (not supported by Document Intelligence)")
            
            max_file_size_bytes = max_pages * 4096  # ~4KB per page equivalent
            file_size = len(file_content)
            
            if file_size > max_file_size_bytes:
                estimated_pages = file_size // 4096
                error_msg = f"File size is {file_size} bytes (approx {estimated_pages} pages equivalent), exceeds limit of {max_pages}. Please reduce the file size and try again."
                logger.warning(f"[PAGE_VALIDATION] {error_msg}")
                return {
                    "status": "invalid",
                    "error_type": "file_size_exceeded",
                    "error": error_msg,
                    "file_size": file_size,
                    "max_file_size": max_file_size_bytes,
                    "file_name": file_name
                }
            
            logger.info(f"[PAGE_VALIDATION] {file_extension.upper()} file is valid: {file_size} bytes")
            return {
                "status": "valid",
                "page_count": 1,  # TXT/CSV treated as single unit
                "max_pages": max_pages,
                "file_name": file_name,
                "note": f"File size validation used for {file_extension.upper()} (will be extracted via fallback method)"
            }
        
        # For supported formats, use Document Intelligence page validation
        logger.info(f"[PAGE_VALIDATION] Sending {len(file_content)} bytes to Document Intelligence for page count check...")
        
        credential = DefaultAzureCredential(require_envvar=True)
        client = DocumentIntelligenceClient(endpoint=DOCUMENTINTELLIGENCE_ENDPOINT, credential=credential)
        
        # Analyze document with prebuilt-layout (supports all supported file types)
        poller = client.begin_analyze_document(
            "prebuilt-layout",
            body=BytesIO(file_content),
            output_content_format=DocumentContentFormat.MARKDOWN
        )
        
        logger.info("[PAGE_VALIDATION] Waiting for page count analysis...")
        result = poller.result()
        
        # Get actual page count from Document Intelligence
        page_count = 0
        if hasattr(result, 'pages') and result.pages:
            page_count = len(result.pages)
        
        logger.info(f"[PAGE_VALIDATION] Document page count: {page_count}")
        
        # Return immediately if page limit exceeded
        if page_count > max_pages:
            error_msg = f"Document has {page_count} pages, exceeds limit of {max_pages}. Please reduce the document size and try again."
            logger.warning(f"[PAGE_VALIDATION] {error_msg}")
            return {
                "status": "invalid",
                "error_type": "page_limit_exceeded",
                "error": error_msg,
                "page_count": page_count,
                "max_pages": max_pages,
                "file_name": file_name
            }
        
        # Page count is valid
        logger.info(f"[PAGE_VALIDATION] Document is valid: {page_count} pages (max: {max_pages})")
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
    Extract structured content from documents using Azure Document Intelligence.
    
    Supports: PDF, DOCX, Images (JPG, PNG).
    Uses prebuilt-layout model for structured content extraction with OCR support for images.
    
    PAGE LIMIT: Maximum 10 pages per document
    Documents exceeding 10 pages will be rejected and not processed.
    
    Organizes paragraphs into hierarchical sections and subsections:
    - Sections created from headings (sectionHeading, heading)
    - Subsections nested under parent sections based on heading level hierarchy
    - Paragraphs grouped under their respective sections/subsections
    - Leading text (before first heading) placed in "Unnamed section"
    - Text from images extracted via OCR
    - Tables assigned to their containing sections
    
    Heading levels:
    - 0 (sectionHeading): Main sections
    - 1 (heading): Subsections (can nest under sections)
    
    Args:
        file_content: File content as bytes
        file_name: File name (for logging)
        
    Returns:
        Dict: Structured extraction result with hierarchical sections
            
            On success:
            {
                "status": "success",
                "extraction_method": "azure-document-intelligence",
                "page_count": <pages>,
                "file_name": "<name>",
                "json_data": {...hierarchical JSON with sections and tables...}
            }
            
            On page limit exceeded:
            {
                "status": "error",
                "error_type": "page_limit_exceeded",
                "error": f"Document has {page_count} pages, exceeds limit of {max_pages}. Please reduce the document size and try again.",
                "page_count": page_count,
                "max_pages": max_pages,
                "file_name": file_name
            }
    """
    try:
        logger.info(f"[DOC_INTELLIGENCE] Extracting from {file_name} using Document Intelligence...")
        logger.info(f"[DOC_INTELLIGENCE] File size: {len(file_content)} bytes, Format: {file_name.split('.')[-1].upper()}")
        
        credential = DefaultAzureCredential(require_envvar=True)
        client = DocumentIntelligenceClient(endpoint=DOCUMENTINTELLIGENCE_ENDPOINT, credential=credential)
        
        # Use prebuilt-layout model for comprehensive document analysis
        # This model supports text extraction from images (OCR), tables, and document structure
        logger.info(f"[DOC_INTELLIGENCE] Sending {len(file_content)} bytes to Document Intelligence (prebuilt-layout model)...")
        
        poller = client.begin_analyze_document(
            "prebuilt-layout",
            body=BytesIO(file_content),
            output_content_format=DocumentContentFormat.TEXT  # Explicitly request text output to ensure OCR is performed
        )
        
        result = poller.result()
        
        logger.info("[DOC_INTELLIGENCE] Analysis completed successfully")
        
        # Get page count for metadata
        page_count = 0
        if hasattr(result, 'pages') and result.pages:
            page_count = len(result.pages)
        logger.info(f"[DOC_INTELLIGENCE] Document page count: {page_count}")
        
        # Extract structured data organized by sections with proper nesting
        sections = []
        section_stack = []
        all_tables = []
        leading_paragraphs = []  # Capture paragraphs before first heading
        unnamed_section_created = False
        
        # Heading roles that indicate section boundaries
        heading_roles = {'sectionHeading', 'heading'}
        
        # Parse analyze result - organize paragraphs into hierarchical sections
        if hasattr(result, 'paragraphs') and result.paragraphs:
            for para in result.paragraphs:
                role = para.role if hasattr(para, 'role') else "paragraph"
                content = para.content if hasattr(para, 'content') else ""
                
                # Skip empty paragraphs
                if not content or not content.strip():
                    continue
                
                # Check if this paragraph is a heading (section marker)
                if role in heading_roles:
                    # If we have leading paragraphs and haven't created unnamed section yet, create it
                    if leading_paragraphs and not unnamed_section_created:
                        unnamed_section = {
                            "heading": "Unnamed Section",
                            "heading_role": "unnamed",
                            "heading_level": -1,  # Special level for unnamed sections
                            "paragraphs": leading_paragraphs,
                            "subsections": []
                        }
                        sections.append(unnamed_section)
                        section_stack = [unnamed_section]
                        leading_paragraphs = []
                        unnamed_section_created = True
                        logger.info("[DOC_INTELLIGENCE] Created 'Unnamed section' for leading paragraph(s)")
                    
                    # Determine heading level for hierarchy
                    if role == 'sectionHeading':
                        heading_level = 0
                    else:  # 'heading'
                        heading_level = 1
                    
                    # Create new section
                    new_section = {
                        "heading": content,
                        "heading_role": role,
                        "heading_level": heading_level,
                        "paragraphs": [],
                        "subsections": []
                    }
                    
                    # Pop stack until we find the parent level
                    while section_stack and section_stack[-1]["heading_level"] >= heading_level:
                        section_stack.pop()
                    
                    # Add to appropriate parent
                    if section_stack:
                        section_stack[-1]["subsections"].append(new_section)
                    else:
                        sections.append(new_section)
                    section_stack.append(new_section)
                    logger.info(f"[DOC_INTELLIGENCE] Created section: '{content[:50]}...' (level {heading_level})")
                else:
                    # Regular paragraph (including text from images via OCR)
                    if section_stack:
                        # Add to current section
                        section_stack[-1]["paragraphs"].append({
                            "content": content,
                            "role": role
                        })
                    else:
                        # No section created yet - capture as leading paragraph
                        leading_paragraphs.append({
                            "content": content,
                            "role": role
                        })
                        logger.info(f"[DOC_INTELLIGENCE] Captured leading paragraph: '{content[:50]}...'")
        
        # If we have remaining leading paragraphs at the end, create unnamed section
        if leading_paragraphs and not unnamed_section_created:
            unnamed_section = {
                "heading": "Unnamed Section",
                "heading_role": "unnamed",
                "heading_level": -1,
                "paragraphs": leading_paragraphs,
                "subsections": []
            }
            sections.insert(0, unnamed_section)  # Insert at beginning
            logger.info(f"[DOC_INTELLIGENCE] Created 'Unnamed section' with {len(leading_paragraphs)} paragraph(s)")
        
        # Parse tables and assign to the current deepest section
        if hasattr(result, 'tables') and result.tables:
            for table_idx, table in enumerate(result.tables):
                cells = table.cells if hasattr(table, 'cells') else []
                rows_data = {}
                for cell in cells:
                    row_idx = cell.row_index if hasattr(cell, 'row_index') else 0
                    col_idx = cell.column_index if hasattr(cell, 'column_index') else 0
                    content = cell.content if hasattr(cell, 'content') else ""
                    if row_idx not in rows_data:
                        rows_data[row_idx] = {}
                    rows_data[row_idx][col_idx] = content
                
                table_info = {
                    "table_number": table_idx + 1,
                    "rows": rows_data
                }
                
                # Add to current section if exists (from stack)
                if section_stack:
                    current_section = section_stack[-1]
                    if "tables" not in current_section:
                        current_section["tables"] = []
                    current_section["tables"].append(table_info)
                    logger.info(f"[DOC_INTELLIGENCE] Added table {table_idx + 1} to section '{current_section.get('heading', 'Unnamed')}'")
                
                # Also keep in all_tables list for reference
                all_tables.append(table_info)
        
        # Helper function to count all paragraphs recursively
        def count_all_paragraphs(section_list):
            count = 0
            for section in section_list:
                count += len(section.get("paragraphs", []))
                if section.get("subsections"):
                    count += count_all_paragraphs(section["subsections"])
            return count
        
        # Helper function to count all tables recursively
        def count_all_tables_in_sections(section_list):
            count = 0
            for section in section_list:
                count += len(section.get("tables", []))
                if section.get("subsections"):
                    count += count_all_tables_in_sections(section["subsections"])
            return count
        
        total_paragraphs = count_all_paragraphs(sections)
        total_tables = count_all_tables_in_sections(sections)
        
        structured_data = {
            "sections": sections,
            "tables": all_tables,
            "section_count": len(sections),
            "total_paragraphs": total_paragraphs,
            "total_tables": total_tables
        }
        
        logger.info(f"[DOC_INTELLIGENCE] Extraction complete: {len(sections)} sections, {total_paragraphs} paragraphs, {total_tables} tables")
        
        # Format response as JSON with HTML headings
        json_formatted = format_to_json_response(file_name, structured_data, page_count)
        
        response = {
            "status": "success",
            "extraction_method": "azure-document-intelligence",
            "page_count": page_count,
            "file_name": file_name,
            "json_data": json_formatted
        }
        
        return response
        
    except Exception as e:
        error_msg = str(e)
        error_type = type(e).__name__
        logger.error(f"[DOC_INTELLIGENCE] Error ({error_type}): {error_msg}", exc_info=True)
        logger.warning(f"[DOC_INTELLIGENCE] Document Intelligence failed - will use fallback extraction for {file_name}")
        return {
            "status": "error",
            "error": error_msg,
            "error_type": error_type,
            "file_name": file_name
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
        
        # Validate file content is not empty
        if len(file_content) == 0:
            logger.error(f"File content is empty for: {file_name}")
            return {
                "status": "error",
                "error": "Uploaded file is empty",
                "file_name": file_name
            }
        
        # ===== USE DOCUMENT INTELLIGENCE =====
        if use_doc_intelligence:
            logger.info(f"[EXTRACT] Using Azure Document Intelligence for {file_name}")
            result = extract_content_with_document_intelligence(file_content, file_name)
            
            if result.get("status") == "success":
                json_formatted = result.get("json_data", {})
                page_count = result.get("page_count", 0)
                
                return {
                    "status": "success",
                    "file_name": file_name,
                    "file_size": file_size,
                    "page_count": page_count,
                    "extraction_method": "azure-document-intelligence",
                    "json_data": json_formatted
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
                    logger.info(f"Successfully extracted DOCX using python-docx: {len(text)} chars")
                except ImportError:
                    logger.warning("python-docx not installed, returning raw content")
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
                        "xlsx_tables": xlsx_tables,
                        "xlsx_extraction_successful": True,
                        "file_size": file_size,
                        "page_count": len(xlsx_tables),  # Each sheet = 1 page unit
                        "json_data": {
                            "file_name": file_name,
                            "page_count": len(xlsx_tables),
                            "sections": [
                                {
                                    "headline": "<h1>Excel Spreadsheet</h1>",
                                    "content": [f"File contains {len(xlsx_tables)} sheet(s)"],
                                    "subsections": [],
                                    "tables": xlsx_tables
                                }
                            ],
                            "metadata": {
                                "total_sections": 1,
                                "total_paragraphs": 0,
                                "total_tables": len(xlsx_tables),
                                "extraction_method": "pandas-xlsx"
                            }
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
        json_formatted = {
            "file_name": file_name,
            "page_count": 0,
            "sections": [
                {
                    "headline": "<h1>Content</h1>",
                    "content": [text[:max_chars] if len(text) > max_chars else text],
                    "subsections": [],
                    "tables": []
                }
            ],
            "metadata": {
                "total_sections": 1,
                "total_paragraphs": 1,
                "total_tables": 0,
                "extraction_method": extraction_method
            }
        }
        
        result = {
            "status": "success",
            "file_name": file_name,
            "extraction_method": extraction_method,
            "content_length": len(text),
            "json_data": json_formatted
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
    
    When user_email is provided, the file is uploaded to: {folder_path}/{user_email_prefix}/{file_name}
    SharePoint automatically creates intermediate folders for nested paths.
    
    Pure file upload function - database recording is handled separately via CRUD helpers:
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
                    logger.info(f"[DOC_UPLOAD] User-specific folder upload for: {user_email}")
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


# ============================================================================
# DOCUMENT MANAGER FUNCTIONS
# ============================================================================

def get_curr_time():
    """Get current UTC datetime"""
    return datetime.now(timezone.utc)



def insert_upload_record(
    doc_id: str,
    user_email: str,
    file_name: str,
    file_type: str,
    status_code: Optional[int] = None,
    extraction_method: Optional[str] = None
) -> bool:
    """
    Insert new upload record in DocumentUpload table with Status='pending'
    
    Args:
        doc_id: Document ID (from form input)
        user_email: User email address
        file_name: Original file name
        file_type: File type/extension
        status_code: HTTP status code (optional, defaults to None)
        extraction_method: Extraction method used (optional, defaults to None)
        
    Returns:
        bool: True if insertion successful
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        curr_time = get_curr_time()
        
        if status_code or extraction_method:
            query = f"""
            INSERT INTO staging.{DOC_UPLOAD_TABLE} (
                DocId, FileName, FileType, UserEmail, Status, StatusCode, ExtractionMethod,
                Timestamp, CreatedTime, UpdatedTime
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
            cursor.execute(query, (
                doc_id, file_name, file_type, user_email,
                'pending', status_code, extraction_method, curr_time, curr_time, curr_time
            ))
        else:
            query = f"""
            INSERT INTO staging.{DOC_UPLOAD_TABLE} (
                DocId, FileName, FileType, UserEmail, Status,
                Timestamp, CreatedTime, UpdatedTime
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """
            cursor.execute(query, (
                doc_id, file_name, file_type, user_email,
                'pending', curr_time, curr_time, curr_time
            ))
        
        rows_inserted = cursor.rowcount
        conn.commit()
        
        logger.info(f"[SUCCESS] Inserted upload record: file_name={file_name}, user_email={user_email}, rows_inserted={rows_inserted}")
        
        cursor.close()
        conn.close()
        
        return True
        
    except Exception as e:
        logger.error(f"[ERROR] Failed to insert upload record: {str(e)}", exc_info=True)
        raise


def update_upload_status(
    doc_id: str,
    file_name: str,
    user_email: str,
    status: str,
    sharepoint_item_id: Optional[str] = None,
    sharepoint_folder_path: Optional[str] = None,
    sharepoint_drive_id: Optional[str] = None,
    sharepoint_web_url: Optional[str] = None,
    file_size_bytes: Optional[int] = None,
    error_message: Optional[str] = None,
    status_code: Optional[int] = None,
    extraction_method: Optional[str] = None
) -> bool:
    """
    Update upload status in DocumentUpload table
    
    Args:
        doc_id: Document ID from input form (maps to DocId column in database)
        file_name: File name
        user_email: User email address
        status: New status (pending, uploading, success, failed)
        sharepoint_item_id: SharePoint file ID
        sharepoint_folder_path: SharePoint folder path
        sharepoint_drive_id: SharePoint drive ID
        sharepoint_web_url: SharePoint web URL
        file_size_bytes: File size in bytes
        error_message: Error details if status='failed'
        status_code: HTTP status code (200, 400, 413, 422, 500, etc.)
        extraction_method: Extraction method used (azure-document-intelligence, pypdf, python-docx, etc.)
        
    Returns:
        bool: True if successful
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        curr_time = get_curr_time()
        
        # Build dynamic update query
        updates = ["Status = ?", "UpdatedTime = ?"]
        params = [status, curr_time]
        
        if sharepoint_item_id:
            updates.append("SharepointItemId = ?")
            params.append(sharepoint_item_id)
            
        if sharepoint_folder_path:
            updates.append("SharepointFolderPath = ?")
            params.append(sharepoint_folder_path)
            
        if sharepoint_drive_id:
            updates.append("SharepointDriveId = ?")
            params.append(sharepoint_drive_id)
            
        if sharepoint_web_url:
            updates.append("SharepointWebUrl = ?")
            params.append(sharepoint_web_url)
            
        if file_size_bytes:
            updates.append("FileSizeBytes = ?")
            params.append(file_size_bytes)
            
        if error_message:
            updates.append("ErrorMessage = ?")
            params.append(error_message)
        
        if status_code:
            updates.append("StatusCode = ?")
            params.append(status_code)
        
        if extraction_method:
            updates.append("ExtractionMethod = ?")
            params.append(extraction_method)
        
        # Add where clause - map doc_id parameter to DocId column
        params.append(doc_id)
        params.append(user_email)
        
        update_clause = ", ".join(updates)
        query = f"UPDATE staging.{DOC_UPLOAD_TABLE} SET {update_clause} WHERE DocId = ? AND UserEmail = ?"
        
        cursor.execute(query, params)
        rows_affected = cursor.rowcount
        
        if rows_affected == 0:
            logger.warning(f"[WARNING] No rows updated for doc_id={doc_id}, user_email={user_email}. Record may not exist.")
        
        conn.commit()
        
        logger.info(f"[SUCCESS] Updated upload status: doc_id={doc_id}, status={status}, rows_affected={rows_affected}")
        
        cursor.close()
        conn.close()
        
        return True
        
    except Exception as e:
        logger.error(f"[ERROR] Failed to update upload status: {str(e)}", exc_info=True)
        raise


def get_upload_record(doc_id: str = None, file_name: str = None, user_email: str = None) -> Optional[Dict]:
    """
    Get upload record by doc_id and user_email, or by file_name and user_email
    
    Args:
        doc_id: Document ID (primary key for lookup)
        file_name: File name (alternative lookup key if doc_id not provided)
        user_email: User email address
        
    Returns:
        Dict: Upload record or None if not found
    """
    try:
        # Must have user_email
        if not user_email:
            logger.error("Missing required parameter: user_email")
            return None
        
        # Use doc_id if provided, otherwise use file_name
        if not doc_id and not file_name:
            logger.error("Missing lookup key: either doc_id or file_name required")
            return None
        
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        # Build query based on what lookup key is provided
        if doc_id:
            query = f"""
            SELECT 
                DocId, FileName, FileType, UserEmail,
                SharepointFolderPath, SharepointItemId, SharepointDriveId,
                SharepointWebUrl, FileSizeBytes, Status, ErrorMessage,
                Timestamp, CreatedTime, UpdatedTime
            FROM staging.{DOC_UPLOAD_TABLE}
            WHERE DocId = ? AND UserEmail = ?
            """
            cursor.execute(query, (doc_id, user_email))
        else:
            # Look up by file_name if doc_id not provided
            query = f"""
            SELECT 
                DocId, FileName, FileType, UserEmail,
                SharepointFolderPath, SharepointItemId, SharepointDriveId,
                SharepointWebUrl, FileSizeBytes, Status, ErrorMessage,
                Timestamp, CreatedTime, UpdatedTime
            FROM staging.{DOC_UPLOAD_TABLE}
            WHERE FileName = ? AND UserEmail = ?
            """
            cursor.execute(query, (file_name, user_email))
        
        row = cursor.fetchone()
        
        if not row:
            return None
        
        # Map to dictionary
        columns = [desc[0] for desc in cursor.description]
        record = dict(zip(columns, row))
        
        cursor.close()
        conn.close()
        
        return record
        
    except Exception as e:
        logger.error(f"[ERROR] Failed to get upload record: {str(e)}", exc_info=True)
        return None


def get_user_uploads(
    user_email: str,
    limit: int = 100
) -> List[Dict]:
    """
    Get all uploads for a specific user
    
    Args:
        user_email: User email address
        limit: Maximum records to return (default: 100)
        
    Returns:
        List[Dict]: List of upload records sorted by UpdatedTime DESC
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        # Ensure limit is a positive integer
        limit = max(1, min(int(limit), 10000))
        
        query = f"""
        SELECT TOP {limit}
            DocId, FileName, FileType, UserEmail,
            SharepointFolderPath, SharepointItemId, SharepointDriveId,
            SharepointWebUrl, FileSizeBytes, Status, ErrorMessage,
            Timestamp, CreatedTime, UpdatedTime
        FROM staging.{DOC_UPLOAD_TABLE}
        WHERE UserEmail = ? AND Status != 'deleted'
        ORDER BY UpdatedTime DESC
        """
        
        cursor.execute(query, (user_email,))
        rows = cursor.fetchall()
        
        # Map to list of dictionaries
        columns = [desc[0] for desc in cursor.description]
        records = [dict(zip(columns, row)) for row in rows]
        
        cursor.close()
        conn.close()
        
        logger.info(f"Retrieved {len(records)} uploads for {user_email}")
        return records
        
    except Exception as e:
        logger.error(f"[ERROR] Failed to get user uploads: {str(e)}", exc_info=True)
        return []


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


def mark_upload_deleted(
    doc_id: str = None,
    file_name: str = None,
    user_email: str = None
) -> bool:
    """
    Mark upload as deleted and create audit trail record
    
    Args:
        doc_id: Document ID (primary key) - OR file_name if doc_id not provided
        file_name: File name - OR user_email if using positional args
        user_email: User email address
        
    Returns:
        bool: True if successful
    """
    try:
        # Must have user_email
        if not user_email:
            raise ValueError("Missing required parameter: user_email")
        
        # Need either doc_id or file_name for lookup
        if not doc_id and not file_name:
            raise ValueError("Missing lookup key: either doc_id or file_name required")
        
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        curr_time = get_curr_time()
        
        # Get original upload record
        upload_record = get_upload_record(doc_id=doc_id, file_name=file_name, user_email=user_email)
        if not upload_record:
            raise ValueError(f"Upload record not found")
        
        # Get the actual doc_id from the record
        actual_doc_id = upload_record.get('DocId')
        
        # Insert into DocumentDelete (audit table)
        delete_query = f"""
        INSERT INTO staging.{DOC_DELETE_TABLE} (
            File_Name, UserEmail, SharepointItemId,
            OriginalCreatedTime, DeletedTime, Status
        ) VALUES (?, ?, ?, ?, ?, ?)
        """
        
        cursor.execute(delete_query, (
            upload_record.get('FileName'),
            user_email,
            upload_record.get('SharepointItemId'),
            upload_record.get('CreatedTime'),
            curr_time,
            'deleted'
        ))
        
        # Mark upload as deleted in DocumentUpload table using DocId
        update_query = f"""
        UPDATE staging.{DOC_UPLOAD_TABLE}
        SET Status = ?, UpdatedTime = ?
        WHERE DocId = ? AND UserEmail = ?
        """
        
        cursor.execute(update_query, ('deleted', curr_time, actual_doc_id, user_email))
        
        conn.commit()
        cursor.close()
        conn.close()
        
        logger.info(f"[SUCCESS] Marked upload as deleted: doc_id={actual_doc_id}, user_email={user_email}")
        return True
        
    except Exception as e:
        logger.error(f"[ERROR] Failed to mark upload deleted: {str(e)}", exc_info=True)
        raise
