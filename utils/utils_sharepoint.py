"""
SharePoint Graph API access using User-Assigned Managed Identity
Includes document management, upload/download/delete operations
"""

import os
import io
import logging
import re
from pydantic import Field,BaseModel,create_model
import requests
import time
import zipfile
from urllib.parse import quote
from jinja2 import Environment, FileSystemLoader
from azure.identity import ManagedIdentityCredential, ClientAssertionCredential
from typing import List, Dict, Optional
from io import BytesIO
from docx import Document
import pandas as pd
from markitdown import MarkItDown
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import DocumentContentFormat
from azure.core.exceptions import HttpResponseError
import markdown
from openai import AzureOpenAI
from utils.utils_db import load_prompt_schema_config, update_upload_status
from utils.utils_secure_azure_credential import get_secure_credential

logger = logging.getLogger(__name__)

TENANT_ID = os.getenv('TENANT_ID')
SITE_ID = os.getenv('SITE_ID')
MANAGED_IDENTITY_CLIENT_ID = os.getenv('MANAGED_IDENTITY_CLIENT_ID')
SPN_CLIENT_ID = os.getenv('SPN_CLIENT_ID')

DOCUMENTINTELLIGENCE_ENDPOINT = os.getenv('DOCUMENTINTELLIGENCE_ENDPOINT', 'https://cap-dev-dms-di.cognitiveservices.azure.com/')

GRAPH_ENDPOINT = "https://graph.microsoft.com/v1.0"
SHAREPOINT_MAIN_FOLDER = os.getenv("SHAREPOINT_MAIN_FOLDER", "User Uploaded Documents")
MAX_UPLOAD_RETRIES = int(os.getenv("MAX_UPLOAD_RETRIES", 3))
RETRY_DELAY_SECONDS = int(os.getenv("RETRY_DELAY_SECONDS", 2))
SUPPORTED_EXTENSIONS = ['.pdf', '.docx']
SUPPORTED_FORMATS = "PDF, DOCX"
CHARACTER_LIMIT = 30000


class ErrorDetail(BaseModel):
    code: str
    message: str

class ErrorResponse(BaseModel):
    success: bool = False
    error: ErrorDetail

class UploadSuccessData(BaseModel):
    doc_id: str
    fileName: str
    contentType: str
    sizeBytes: int
    CreatedTime: str

class UploadSuccessResponse(BaseModel):
    success: bool = True
    data: UploadSuccessData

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

# Explicit Model for Competitors ---
class CompetitorEntry(BaseModel):
    company: str = Field(default="")
    positioning: str = Field(default="")
    ms_wins: str = Field(default="")

# Helper to map JSON fields ---
def get_fields_by_section_id(sections, section_id, sub_key=None):
    for section in sections:
        if section.get("id") == section_id:
            if sub_key:
                return {f["id"]: f for f in section.get(sub_key, {}).get("fields", [])}
            return {f["id"]: f for f in section.get("fields", [])}
    return {}

def validate_and_extract_content(
    file_content: bytes,
    file_name: str,
    schema_config: dict,
    template_path: str = "templates",
    max_pages: int = 10,
    task_name: Optional[str] = None,
) -> Dict:
    try:
        def _normalize_extracted_text(raw_text: str) -> str:
            """
            Normalize OCR text before prompt extraction.

            Fixes known encoding artifacts and converts tab-separated row blocks
            into markdown tables so the downstream parser can understand them.
            """
            if not raw_text:
                return raw_text

            text = raw_text

            text = text.replace("\\t6", "—")
            text = text.replace("\t6", "—")
            text = text.replace("\u00096", "—")
            text = text.replace("\x19", "'")
            text = text.replace("\u0019", "'")
            text = text.replace("\u2019", "'")
            text = text.replace("\u2018", "'")
            text = text.replace("\u2014", "—")
            text = text.replace("\u2013", "-")
            text = text.replace("\t6", "—")
            text = text.replace("\u00096", "—")
            text = text.replace("\u00147", "“")
            text = text.replace("\u00148", "”")
            text = text.replace("7", "“")
            text = text.replace("8", "”")
            text = text.replace("\u2019", "'")
            text = text.replace("\u2018", "'")
            text = text.replace("\u2014", "—")
            text = text.replace("\u2013", "-")
            text = re.sub(r"(?<![A-Za-z0-9])A9(?![A-Za-z0-9])", "©", text)
            text = re.sub(r"(?<![A-Za-z0-9])A9(?![A-Za-z0-9])", "©", text)

            def _convert_tab_block_to_markdown_table(lines: List[str]) -> List[str]:
                rows: List[List[str]] = []
                for line in lines:
                    cols = [col.strip() for col in line.split("\t")]
                    while cols and cols[-1] == "":
                        cols.pop()
                    if len(cols) < 2:
                        return lines
                    rows.append(cols)

                if not rows:
                    return lines

                width = max(len(r) for r in rows)
                normalized_rows = [r + [""] * (width - len(r)) for r in rows]
                header = normalized_rows[0]
                separator = ["---"] * width

                table_lines = [
                    "| " + " | ".join(header) + " |",
                    "| " + " | ".join(separator) + " |",
                ]
                for row in normalized_rows[1:]:
                    table_lines.append("| " + " | ".join(row) + " |")

                return table_lines

            output_lines: List[str] = []
            pending_tab_block: List[str] = []

            for line in text.splitlines():
                if "\t" in line and len([c for c in line.split("\t") if c.strip() != ""]) >= 2:
                    pending_tab_block.append(line)
                    continue

                if pending_tab_block:
                    output_lines.extend(_convert_tab_block_to_markdown_table(pending_tab_block))
                    pending_tab_block = []

                output_lines.append(line)

            if pending_tab_block:
                output_lines.extend(_convert_tab_block_to_markdown_table(pending_tab_block))

            normalized_text = "\n".join(output_lines)

            normalized_text = re.sub(r"\\t\s*6", "—", normalized_text)
            normalized_text = re.sub(r"\t\s*6", "—", normalized_text)
            normalized_text = normalized_text.replace("\u0019", "'")
            normalized_text = re.sub(r"\\t\s*6", "—", normalized_text)
            normalized_text = re.sub(r"\t\s*6", "—", normalized_text)
            normalized_text = normalized_text.replace("\u0019", "'")
            
            normalized_text = normalized_text.replace("\u00147", "“")
            normalized_text = normalized_text.replace("\u00148", "”")
            
            normalized_text = re.sub(r"(?<![A-Za-z0-9])A9(?![A-Za-z0-9])", "©", normalized_text)
            normalized_text = re.sub(r"(?<![A-Za-z0-9])A9(?![A-Za-z0-9])", "©", normalized_text)

            return normalized_text

        def _sanitize_value_payload(value):
            """Recursively normalize string artifacts in final extracted output."""
            if isinstance(value, str):
                return _normalize_extracted_text(value)
            if isinstance(value, list):
                return [_sanitize_value_payload(item) for item in value]
            if isinstance(value, dict):
                return {k: _sanitize_value_payload(v) for k, v in value.items()}
            return value

        # 1. File Size Validation
        if len(file_content) > 30 * 1024 * 1024:
            return {"success": False, "error": "File size exceeds 30MB limit."}
        
        # 2. File Extension Validation
        file_ext = os.path.splitext(file_name)[1].lower()
        if file_ext not in SUPPORTED_EXTENSIONS:
            return {"success": False, "error": f"File format'{file_ext}'is not supported. Supported formats:{SUPPORTED_FORMATS}"}

        # --- DYNAMIC SCHEMA BUILDING ---
        config_dict = schema_config[0] if isinstance(schema_config, list) else schema_config
        sections_list = config_dict.get("sections", [])

        def _is_mpf_schema() -> bool:
            normalized_task = (task_name or "").strip().lower()
            if normalized_task:
                normalized_compact = "".join(ch for ch in normalized_task if ch.isalnum())

                known_mpf_tasks = {
                    "messagingpositioningframeworkmpfrefinement",
                }
                if normalized_compact in known_mpf_tasks:
                    return True

                if any(x in normalized_task for x in ["whitepaper", "white paper", "white card", "whitecard"]):
                    return False

                if "mpf" in normalized_task or "messaging" in normalized_task:
                    return True

            section_ids = {section.get("id", "") for section in sections_list}
            if "pillars" in section_ids:
                return True

            field_ids = set()
            for section in sections_list:
                for field in section.get("fields", []):
                    if field.get("id"):
                        field_ids.add(str(field.get("id", "")).upper())

            # Legacy MPF contracts expect this full set and custom flattening behavior.
            required_mpf_ids = {"MPF001", "MPF002", "MPF003", "MPF004", "MPF005", "MPF006"}
            return required_mpf_ids.issubset(field_ids)

        is_mpf_schema = _is_mpf_schema()

        def _field_spec(field: Dict):
            field_type = field.get("type")
            description = field.get("placeholder", "")
            if field_type == "competitor_table":
                return (List[CompetitorEntry], Field(default_factory=list, description=description))
            if field_type == "bullet_list":
                return (List[str], Field(default_factory=list, description=description))
            return (str, Field(default="", description=description))

        base_field_map = {}
        ordered_field_ids = []
        pillar_field_map = {}
        repeatable_section_specs = {}
        repeatable_section_ids = []

        for index, section in enumerate(sections_list):
            if section.get("id") == "pillars":
                pillar_field_map = {f["id"]: f for f in section.get("repeatableGroup", {}).get("fields", [])}
                continue

            for field in section.get("fields", []):
                field_id = field.get("id")
                if not field_id:
                    continue
                ordered_field_ids.append(field_id)
                base_field_map[field_id] = _field_spec(field)

            # Generic repeatable sections (used by non-MPF tasks)
            if not is_mpf_schema:
                repeatable_fields = section.get("repeatableGroup", {}).get("fields", [])
                if repeatable_fields:
                    section_key = section.get("id") or f"repeatable_{index}"
                    repeatable_model_fields = {
                        f["id"]: _field_spec(f)
                        for f in repeatable_fields
                        if f.get("id")
                    }
                    RepeatableModel = create_model(f"{section_key.title()}Entry", **repeatable_model_fields)
                    repeatable_section_specs[section_key] = (List[RepeatableModel], Field(default_factory=list))
                    repeatable_section_ids.append(section_key)

        if is_mpf_schema:
            pillar_fields_spec = {}
            for k, v in pillar_field_map.items():
                if v.get("type") == "bullet_list":
                    pillar_fields_spec[k] = (List[str], Field(default_factory=list, description=v.get("placeholder", "")))
                else:
                    pillar_fields_spec[k] = (str, Field(default="", description=v.get("placeholder", "")))
            MessagingPillar = create_model("MessagingPillar", **pillar_fields_spec)

            class ExtractionSchema(create_model("BaseMPF", **base_field_map)):  # type: ignore
                messaging_pillars: List[MessagingPillar] = Field(default_factory=list)  # type: ignore

                def to_flattened_dict(self) -> Dict:
                    ordered_result = {}
                    data = self.model_dump(mode='json')

                    # 1. Add UVP Fields first (MPF001 - MPF004)
                    for k in ["MPF001", "MPF002", "MPF003", "MPF004"]:
                        ordered_result[k] = data.get(k, "")

                    # 2. Add Flattened Pillars in the middle
                    for i, pillar in enumerate(self.messaging_pillars):
                        p_dict = pillar.model_dump()
                        for key, val in p_dict.items():
                            if isinstance(val, list):
                                ordered_result[f"pillar_{i}_{key}"] = val
                            else:
                                ordered_result[f"pillar_{i}_{key}"] = val or ""

                    # 3. Add Competitors (MPF005)
                    competitors = data.get("MPF005", [])
                    if not competitors:
                        ordered_result["MPF005"] = [{"company": "", "positioning": "", "ms_wins": ""}]
                    else:
                        ordered_result["MPF005"] = competitors

                    # 4. Add Additional Context (MPF006)
                    ordered_result["MPF006"] = data.get("MPF006", "")

                    return ordered_result

            template_name = config_dict.get("extractionTemplate", "mpf_extraction.jinja")
            system_message = "You are a strategic analyst specializing in industry frameworks."
        else:
            GenericBase = create_model("BaseDocumentExtraction", **base_field_map, **repeatable_section_specs)

            class ExtractionSchema(GenericBase):  # type: ignore
                def to_flattened_dict(self) -> Dict:
                    data = self.model_dump(mode='json')
                    ordered_result = {}

                    for field_id in ordered_field_ids:
                        ordered_result[field_id] = data.get(field_id, "")

                    for section_id in repeatable_section_ids:
                        ordered_result[section_id] = data.get(section_id, [])

                    for key, value in data.items():
                        if key not in ordered_result:
                            ordered_result[key] = value

                    return ordered_result

            def _looks_like_html(text: str) -> bool:
                t = (text or "").strip().lower()
                html_markers = ("<p", "<h1", "<h2", "<h3", "<ul", "<ol", "<li", "<table", "<div", "<br")
                return any(marker in t for marker in html_markers)

            def _to_html_value(value):
                if isinstance(value, str):
                    cleaned = value.strip()
                    if not cleaned or _looks_like_html(cleaned):
                        return value
                    return markdown.markdown(cleaned, extensions=['tables', 'fenced_code', 'nl2br'])
                if isinstance(value, list):
                    return [_to_html_value(item) for item in value]
                if isinstance(value, dict):
                    return {k: _to_html_value(v) for k, v in value.items()}
                return value

            template_name = config_dict.get("extractionTemplate", "whitepaper_extraction.jinja")
            system_message = (
                "You are a strict verbatim extraction assistant. "
                # "For whitepaper extraction, return all text fields as clean HTML (headings, paragraphs, lists, tables where applicable). "
                "Do not add commentary outside structured output."
            )

        # 3. Azure OCR Extraction
        credential = get_secure_credential()
        di_client = DocumentIntelligenceClient(endpoint=os.getenv("DOCUMENTINTELLIGENCE_ENDPOINT"), credential=credential)
        
        try:
            poller = di_client.begin_analyze_document("prebuilt-layout", body=BytesIO(file_content), output_content_format=DocumentContentFormat.MARKDOWN)
            result = poller.result()
        except HttpResponseError as di_err:
            error_str = str(di_err)
            logger.warning(f"[VALIDATE_EXTRACT] Document Intelligence error: {error_str}")
            if di_err.status_code == 400 and any(code in error_str for code in ["InvalidContent", "UnsupportedFormat"]):
                return {
                    "success": False,
                    "error": "This file's sensitivity level restricts upload. Please change the sensitivity to 'Confidential - Any User (No Protection)' or lower, then try again"
                }
            raise

        page_count = len(getattr(result, 'pages', None) or [])
        markdown_text = (getattr(result, 'content', "") or "").strip()
        markdown_text = _normalize_extracted_text(markdown_text)
        
        # Debug logging
        logger.info(f"[VALIDATE_EXTRACT] DI result - pages: {page_count}, content length: {len(markdown_text)}, max_pages: {max_pages}")

        if not markdown_text:
            return {"success": False, "error": "Document contains no readable text."}
        
        if page_count > max_pages:
            logger.warning(f"[VALIDATE_EXTRACT] Page limit exceeded: {page_count} > {max_pages}")
            return {"success": False, "error": f"Document too long ({page_count}pages), Max allowed({max_pages}pages)."}
        if len(markdown_text) > CHARACTER_LIMIT:
            logger.warning(f"[VALIDATE_EXTRACT] Character limit exceeded: {len(markdown_text)} > {CHARACTER_LIMIT}")
            return {"success": False, "error": f"Document exceeds {CHARACTER_LIMIT} character limit."}

        # Load the template from a file
        template_loader = FileSystemLoader(searchpath=template_path)
        template_env = Environment(loader=template_loader)
        template = template_env.get_template(template_name)
        
        # Pass the extracted markdown into the template
        final_prompt = template.render(markdown_content=markdown_text)

        # 4. GPT-4.1 Mini Extraction
        oai_client = AzureOpenAI(
            azure_endpoint=os.getenv("AzOAIConn_API_BASE_3", ""),
            api_version="2024-08-01-preview",
            azure_ad_token_provider=lambda: credential.get_token("https://cognitiveservices.azure.com/.default").token
        )

        completion = oai_client.beta.chat.completions.parse(
            model="gpt-4.1-mini_ama_app_dz",
            temperature=0,
            top_p=1,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": final_prompt}
            ],
            response_format=ExtractionSchema,
        )
        
        parsed_data = completion.choices[0].message.parsed

        if is_mpf_schema:
            instance_counts = {
                "pillar": len(getattr(parsed_data, "messaging_pillars", []))
            }
        else:
            parsed_json = parsed_data.model_dump(mode='json')
            instance_counts = {
                key: len(parsed_json.get(key, []))
                for key in repeatable_section_ids
                if isinstance(parsed_json.get(key, []), list)
            }

        final_values = parsed_data.to_flattened_dict()
        final_values = _sanitize_value_payload(final_values)
        # if not is_mpf_schema:
        #     final_values = _to_html_value(final_values)

        return {
            "success": True,
            "values": final_values,
            "instanceCounts": instance_counts
        }

    except Exception as e:
        logger.error(f"[EXTRACT_ERROR] {str(e)}", exc_info=True)
        return {"success": False, "error": str(e)} 
       
def async_upload_and_update(doc_id, file_name, file_content, user_email):
    try:
        logging.info(f"[ASYNC_UPLOAD] Starting background upload (doc_id={doc_id}, file={file_name})")
        
        token = get_access_token_via_workload_identity_federation() 
        site_drive = get_site_drive_info(SITE_ID, token)
        drive_id = site_drive.get('id')
        
        upload_result = upload_file(
            drive_id=drive_id,
            folder_path=SHAREPOINT_MAIN_FOLDER,
            file_name=file_name,
            file_content=file_content,
            token=token,
            user_email=user_email
        )
        
        if upload_result.get("status") != "success":
            error_msg = upload_result.get('error', 'SharePoint upload failed')
            logging.error(f"[ASYNC_UPLOAD] Upload failed: {error_msg}")
            update_upload_status(
                doc_id,
                user_email,
                status='failed',
                file_name=file_name,
                error_message=error_msg,
                status_code=502,
                upload_status='failed',
                upload_status_code=502
            )
            return
        
        update_upload_status(
            doc_id=doc_id,
            file_name=file_name,
            user_email=user_email,
            status='success',
            created_time=upload_result.get('created'),
            sharepoint_item_id=upload_result.get('file_id'),
            sharepoint_folder_path=SHAREPOINT_MAIN_FOLDER,
            sharepoint_drive_id=drive_id,
            sharepoint_web_url=upload_result.get('webUrl'),
            file_size_bytes=upload_result.get('size'),
            status_code=200,
            upload_status='success',
            upload_status_code=200
        )
        
        logging.info(f"[ASYNC_UPLOAD] Upload completed successfully (doc_id={doc_id}, url={upload_result.get('webUrl')})")
        
    except Exception as e:
        logging.error(f"[ASYNC_UPLOAD] CRITICAL ERROR (doc_id={doc_id}): {str(e)}", exc_info=True)
        try:
            update_upload_status(
                doc_id,
                user_email,
                status='failed',
                file_name=file_name,
                error_message=str(e),
                status_code=500,
                upload_status='failed',
                upload_status_code=500
            )
        except:
            logging.error(f"[ASYNC_UPLOAD] Failed to update DB for doc_id={doc_id}")
    

def extract_content_with_document_intelligence(file_content: bytes, file_name: str) -> Dict:
    
    try:
        
        # Step 1: Initialize MarkItDown with Document Intelligence endpoint
        md_kwargs = {}
        if DOCUMENTINTELLIGENCE_ENDPOINT:
            logger.info(f"[DOC_INTELLIGENCE] Using Document Intelligence endpoint: {DOCUMENTINTELLIGENCE_ENDPOINT}")
            md_kwargs['docintel_endpoint'] = DOCUMENTINTELLIGENCE_ENDPOINT
        
        md = MarkItDown(**md_kwargs)
        
        # Step 2: Convert file to markdown using MarkItDown
        file_bytes_io = BytesIO(file_content)
        result = md.convert(file_bytes_io)
        
        logger.info("[DOC_INTELLIGENCE] Conversion to markdown completed")
        
        # Extract markdown content (preserves formatting)
        markdown_content = result.markdown if hasattr(result, 'markdown') else (result.text_content if hasattr(result, 'text_content') else "")
        
        # Step 3: Convert markdown to HTML and extract sections
        logger.info("[DOC_INTELLIGENCE] Converting markdown to HTML with section-wise extraction...")
        conversion_result = _convert_markdown_to_html_with_sections(markdown_content)
        
        html_content = conversion_result.get("html", "")
        sections = conversion_result.get("sections", [])
        
        logger.info(f"[DOC_INTELLIGENCE] HTML conversion complete with {len(sections)} sections")
        
        # Step 4: Format sections for JSON response
        def _format_section(section: Dict) -> Dict:
            """Format a section object for JSON response."""
            formatted = {
                "headline": section.get("headline", "<h1>Unnamed</h1>"),
                "content": section.get("content", ""),
                "subsections": []
            }
            
            # Process subsections recursively
            for subsection in section.get("subsections", []):
                formatted["subsections"].append(_format_section(subsection))
            
            return formatted
        
        formatted_sections = [_format_section(section) for section in sections]
        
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
    2. Parses HTML to extract sections maintaining proper hierarchy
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
                        "content": "<paragraph HTML with formatting>",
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
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_content, "html.parser")
        elements = soup.body.children if soup.body else soup.children
        
        heading_tags = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
        
        logger.info(f"[MARKDOWN_TO_HTML] Found {len(heading_tags)} headings in HTML")
        
        # --------------------------------------------------
        # CASE 1: No headings at all → Unnamed Section
        # --------------------------------------------------
        if not heading_tags:
            full_content = "".join(
                str(e) for e in elements if getattr(e, "name", None)
            ).strip()
            
            logger.info("[MARKDOWN_TO_HTML] No headings found, creating Unnamed Section")
            
            return {
                "html": html_content,
                "sections": [{
                    "headline": "<h1>Unnamed Section</h1>",
                    "content": full_content
                }]
            }
        
        # --------------------------------------------------
        # CASE 2: Headings exist → Use heading-based structure
        # --------------------------------------------------
        sections = []
        stack = []
        
        for element in elements:
            if not getattr(element, "name", None):
                continue
            
            tag = element.name.lower()
            
            # -----------------------
            # Heading handling
            # -----------------------
            if tag in ["h1", "h2", "h3", "h4", "h5", "h6"]:
                level = int(tag[1])
                heading_html = str(element)
                heading_text = element.get_text(strip=True)
                
                logger.debug(f"[MARKDOWN_TO_HTML] Found heading level {level}: {heading_text[:50]}")
                
                new_section = {
                    "headline": heading_html,
                    "level": level,
                    "content": "",
                    "subsections": [],
                    "tables": []
                }
                
                # Proper hierarchy unwind using stack
                while stack and stack[-1]["level"] >= level:
                    stack.pop()
                
                if stack:
                    stack[-1]["subsections"].append(new_section)
                else:
                    sections.append(new_section)
                
                stack.append(new_section)
            
            # -----------------------
            # Content handling
            # -----------------------
            else:
                if stack:  # Only attach content if inside a heading
                    html_fragment = str(element)
                    stack[-1]["content"] += html_fragment
                    
                    if tag == "table":
                        stack[-1]["tables"].append(html_fragment)
                        logger.debug("[MARKDOWN_TO_HTML] Added table element")
        
        # --------------------------------------------------
        # Clean empty keys
        # --------------------------------------------------
        def clean(section):
            section.pop("level", None)
            
            if not section["content"].strip():
                section.pop("content")
            
            if not section["subsections"]:
                section.pop("subsections")
            else:
                section["subsections"] = [clean(s) for s in section["subsections"]]
            
            if not section["tables"]:
                section.pop("tables")
            
            return section
        
        cleaned_sections = [clean(s) for s in sections]
        
        logger.info(f"[MARKDOWN_TO_HTML] Extraction complete: {len(cleaned_sections)} sections")
        
        return {
            "html": html_content,
            "sections": cleaned_sections
        }
        
    except Exception as e:
        error_msg = str(e)
        logger.error(f"[MARKDOWN_TO_HTML] Error during conversion: {error_msg}", exc_info=True)
        return {
            "html": "",
            "sections": [{
                "headline": "<h1>Content</h1>",
                "content": markdown_content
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
                    "success": "true",
                    "Response": response_data,
                    "extraction_method": extraction_method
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
            
            # # Try PDF
            # elif lower_name.endswith('.pdf'):
            #     try:
            #         from pypdf import PdfReader
            #         bio = io.BytesIO(file_content)
            #         reader = pypdf.PdfReader(bio)
            #         pages = []
            #         for page in reader.pages:
            #             pages.append(page.extract_text() or "")
            #         text = "\n".join(pages)
            #         extraction_method = "pypdf"
            #     except ImportError:
            #         logger.warning("pypdf not installed, returning raw content")
            #         extraction_method = "raw_binary"
            #         text = f"[Binary content: {len(file_content)} bytes]"
            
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
            "success": "true",
            "Response": response_data,
            "extraction_method": extraction_method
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