import azure.functions as func
import json
import logging
import os
import threading
import uuid

from utils.utils_db import insert_upload_record, update_upload_status, get_upload_record, mark_upload_deleted, load_prompt_schema_config, load_prompt_metadata
from utils.utils_sharepoint import (
    test_sharepoint_access, 
    get_access_token_managed_identity, 
    get_access_token_via_workload_identity_federation, 
    get_site_drive_info,  
    explore_folder_with_details, 
    extract_text_from_document, 
    get_folder_by_path, 
    upload_file,
    validate_and_extract_content,
    _get_content_type,
    async_upload_and_update,
    SPN_CLIENT_ID, 
    TENANT_ID, 
    SITE_ID,
    SHAREPOINT_MAIN_FOLDER,
    delete_document_from_sharepoint,
    ErrorDetail,
    ErrorResponse,
    UploadSuccessData,
    UploadSuccessResponse
)

bp_sharepoint = func.Blueprint()

# ----------------------------------------------------------------------------------------------------
        # Document Reading and Processing 
# ----------------------------------------------------------------------------------------------------

@bp_sharepoint.function_name(name="TestSharePointAccess")
@bp_sharepoint.route(route="test_sharepoint", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def test_sharepoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Test SharePoint Graph API access using Azure Managed Identity.
    """
    try:
        logging.info("SharePoint access test initiated")
        result = test_sharepoint_access()
        
        if result.get("status") == "success":
            logging.info("SharePoint access test completed successfully")
            return func.HttpResponse(
                body=json.dumps(result, indent=2),
                mimetype="application/json",
                status_code=200
            )
        else:
            logging.error(f"SharePoint access test failed: {result.get('error')}")
            return func.HttpResponse(
                body=json.dumps(result, indent=2),
                mimetype="application/json",
                status_code=500
            )
            
    except Exception as e:
        logging.error(f"Unexpected error in SharePoint access test: {str(e)}")
        return func.HttpResponse(
            body=json.dumps({
                "status": "error",
                "error": str(e)
            }, indent=2),
            mimetype="application/json",
            status_code=500
        )

@bp_sharepoint.function_name(name="ExploreSharePointFolder")
@bp_sharepoint.route(route="explore_folder", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def explore_folder(req: func.HttpRequest) -> func.HttpResponse:
    """
    Explore a SharePoint folder and list all files with details.
    """
    try:
        
        try:
            req_body = req.get_json()
            folder_path = req_body.get('folder_path', '')
            custom_drive_id = req_body.get('drive_id')
        except ValueError:
            folder_path = req.params.get('folder_path', '')
            custom_drive_id = req.params.get('drive_id')
        
        # Try Workload Identity Federation first if SPN is configured
        if SPN_CLIENT_ID and TENANT_ID:
            token = get_access_token_via_workload_identity_federation()
        else:
            token = get_access_token_managed_identity()
        
        if custom_drive_id:
            drive_id = custom_drive_id
        else:
            site_drive = get_site_drive_info(SITE_ID, token)
            drive_id = site_drive.get('id')
        
        if folder_path:
            folder_info = get_folder_by_path(drive_id, folder_path, token)
            if folder_info.get("status") != "success":
                return func.HttpResponse(
                    body=json.dumps(folder_info, indent=2),
                    mimetype="application/json",
                    status_code=404
                )
            folder_id = folder_info.get('id')
            folder_name = folder_info.get('name')
        else:
            folder_id = "root"
            folder_name = "root"
        
        result = explore_folder_with_details(drive_id, folder_id, token, folder_name)
        
        logging.info(f"Folder exploration completed: {result.get('file_count')} files found")
        return func.HttpResponse(
            body=json.dumps(result, indent=2),
            mimetype="application/json",
            status_code=200
        )
        
    except Exception as e:
        logging.error(f"Error in folder exploration: {str(e)}")
        return func.HttpResponse(
            body=json.dumps({
                "status": "error",
                "error": str(e)
            }, indent=2),
            mimetype="application/json",
            status_code=500
        )

@bp_sharepoint.function_name(name="UploadTextToSharePoint")
@bp_sharepoint.route(route="upload_text_to_sharepoint", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def upload_text_to_sharepoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Upload file to SharePoint and record metadata in SQL table.
    """
    try:
        # Parse multipart form data
        form_data = req.form
        files = req.files
        
        # Validate file upload
        if 'file' not in files:
            err = ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="File is required"))
            return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=400)
        
        uploaded_file = files['file']
        if not uploaded_file.filename:
            err = ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="No file selected"))
            return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=400)
        
        doc_id = str(uuid.uuid4())
        user_email = form_data.get("user_email")
        
        if not user_email:
            err = ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="user_email required"))
            return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=400)
        
        file_name = uploaded_file.filename
        file_content = uploaded_file.read()
        file_ext = os.path.splitext(file_name)[1].lstrip('.')
        
        # Create initial upload record
        insert_upload_record(doc_id=doc_id, user_email=user_email, file_name=file_name, file_type=file_ext)
        
        # Validate file (size, type, content, readability)
        # is_valid, error_msg = validate_file_has_content(file_content, file_name, max_pages=3)
        # if not is_valid:
        #     # Determine status code and error code based on error type
        #     status_code = 413 if "too large" in error_msg.lower() else 415
        #     error_code = "FILE_TOO_LARGE" if status_code == 413 else "VALIDATION_ERROR"
            
        #     update_upload_status(doc_id, file_name, user_email, status='failed', error_message=error_msg, status_code=status_code)
        #     err = ErrorResponse(success=False, error=ErrorDetail(code=error_code, message=error_msg))
        #     return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=status_code)
        
        # Get token and upload to SharePoint
        token = get_access_token_via_workload_identity_federation() if SPN_CLIENT_ID and TENANT_ID else get_access_token_managed_identity()
        site_drive = get_site_drive_info(SITE_ID, token)
        drive_id = site_drive.get('id')
        
        upload_result = upload_file(drive_id=drive_id, folder_path=SHAREPOINT_MAIN_FOLDER, file_name=file_name, 
                                   file_content=file_content, token=token, user_email=user_email, overwrite=True)
        
        if upload_result.get("status") != "success":
            update_upload_status(
                doc_id,
                user_email,
                status='failed',
                file_name=file_name,
                error_message=upload_result.get('error'),
                status_code=500
            )
            err = ErrorResponse(success=False, error=ErrorDetail(code="UPLOAD_FAILED", message=upload_result.get('error', 'Unknown error')))
            return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=500)
        
        # Update database with success
        try:
            update_upload_status(doc_id=doc_id, file_name=file_name, user_email=user_email, status='success',
                               sharepoint_item_id=upload_result.get('file_id'), sharepoint_folder_path=SHAREPOINT_MAIN_FOLDER,
                               sharepoint_drive_id=drive_id, sharepoint_web_url=upload_result.get('webUrl'),
                               file_size_bytes=upload_result.get('size'), status_code=200)
        except Exception as e:
            logging.error(f"DB update error: {e}")
            err = ErrorResponse(success=False, error=ErrorDetail(code="UPLOAD_FAILED", message="DB update failed"))
            return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=500)
        
        success = UploadSuccessResponse(success=True, data=UploadSuccessData(
            doc_id=doc_id, fileName=file_name, contentType=_get_content_type(file_name),
            sizeBytes=upload_result.get('size'), CreatedTime=upload_result.get('created')))
        return func.HttpResponse(json.dumps(success.model_dump(mode='json'), indent=2), mimetype="application/json", status_code=200)
    
    except Exception as e:
        logging.error(f"Upload error: {e}", exc_info=True)
        err = ErrorResponse(success=False, error=ErrorDetail(code="INTERNAL_SERVER_ERROR", message=str(e)))
        return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=500)



@bp_sharepoint.function_name(name="ReadSharePointDocument")
@bp_sharepoint.route(route="read_document", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def read_document(req: func.HttpRequest) -> func.HttpResponse:
    """
    Read and extract structured content from SharePoint documents using MarkItDown with Azure Document Intelligence.
        
    """
    try:
        
        try:
            req_body = req.get_json()
            item_id = req_body.get('item_id')
            custom_drive_id = req_body.get('drive_id')
        except:
            item_id = req.params.get('item_id')
            custom_drive_id = req.params.get('drive_id')
        
        # Validate required parameters
        if not item_id:
            err = ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="item_id required"))
            return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=400)
        
        # Get token and document from SharePoint
        token = get_access_token_via_workload_identity_federation() if SPN_CLIENT_ID and TENANT_ID else get_access_token_managed_identity()
        drive_id = custom_drive_id or get_site_drive_info(SITE_ID, token).get('id')
        
        extraction_result = extract_text_from_document(drive_id, item_id, token)
        
        # Handle extraction errors
        if extraction_result.get("success") != "true":
            error_msg = extraction_result.get('error', 'Failed to extract')
            code = "DOCUMENT_NOT_FOUND" if "not found" in error_msg.lower() else "EXTRACTION_FAILED"
            status = 404 if code == "DOCUMENT_NOT_FOUND" else 422
            err = ErrorResponse(success=False, error=ErrorDetail(code=code, message=error_msg))
            return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=status)
        
        # Return the response directly from extract_text_from_document
        return func.HttpResponse(json.dumps(extraction_result, indent=2), mimetype="application/json", status_code=200)
    
    except Exception as e:
        logging.error(f"Read doc error: {e}", exc_info=True)
        err = ErrorResponse(success=False, error=ErrorDetail(code="INTERNAL_SERVER_ERROR", message=str(e)))
        return func.HttpResponse(json.dumps(err.model_dump()), mimetype="application/json", status_code=500)
    
    
#------------------ Validate and Extract Document Content ----------------------
@bp_sharepoint.function_name(name="ValidateAndExtract")
@bp_sharepoint.route(route="validate_and_extract", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def validate_and_extract_api(req: func.HttpRequest) -> func.HttpResponse:
    doc_id = None
    user_email = None
    file_name = None
    task_name = ""
    
    def _map_error_code(error_msg: str) -> tuple[int, str]:
        if any(w in error_msg.lower() for w in ["too large", "too long", "exceeds", "limit"]):
            return 413, "FILE_TOO_LARGE"
        if any(w in error_msg.lower() for w in ["unsupported", "format"]):
            return 415, "UNSUPPORTED_FILE_TYPE"
        return 400, "VALIDATION_ERROR"
    
    try:
        form_data = req.form
        files = req.files
        
        if 'file' not in files or not files['file'].filename:
            return func.HttpResponse(
                json.dumps(ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="File is required")).model_dump()),
                status_code=400, mimetype="application/json"
            )
        
        user_email = form_data.get("user_email")
        if not user_email:
            return func.HttpResponse(
                json.dumps(ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="user_email required")).model_dump()),
                status_code=400, mimetype="application/json"
            )
        
        tile_name= form_data.get("tile_name")
        if not tile_name:
            return func.HttpResponse(
                json.dumps(ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="TileName required")).model_dump()),
                status_code=400, mimetype="application/json"
            )
        
        prompt_id= form_data.get("prompt_id")
        if not prompt_id:
            return func.HttpResponse(
                json.dumps(ErrorResponse(success=False, error=ErrorDetail(code="VALIDATION_ERROR", message="prompt_id required")).model_dump()),
                status_code=400, mimetype="application/json"
            )
        
        metadata = load_prompt_metadata(tile_name=tile_name, prompt_id=prompt_id)
        schema_config = metadata.get("schema_config") or {}
        task_name = metadata.get("task") or ""

        if not schema_config:
            schema_config = load_prompt_schema_config(tile_name=tile_name, prompt_id=prompt_id)
        
        if not schema_config or schema_config == [{}]:
            return func.HttpResponse(
                json.dumps(ErrorResponse(success=False, error=ErrorDetail(code="SCHEMA_NOT_FOUND", message="Schema not found in DB")).model_dump()),
                status_code=404, mimetype="application/json"
            )

        uploaded_file = files['file']
        file_name = uploaded_file.filename
        file_content = uploaded_file.read()
        file_ext = os.path.splitext(file_name)[1].lstrip('.')
        doc_id = str(uuid.uuid4())
        
        logging.info(f"[VALIDATE_EXTRACT] Starting extraction for {file_name} (doc_id={doc_id}, user={user_email})")
        
        insert_upload_record(doc_id=doc_id, user_email=user_email, file_name=file_name, file_type=file_ext)
        
        extraction_result = validate_and_extract_content(
            file_content,
            file_name,
            schema_config=schema_config,
            max_pages=10,
            task_name=task_name
        )
        
        if not extraction_result.get("success"):
            error_msg = extraction_result.get("error", "Extraction failed")
            status_code, error_code = _map_error_code(error_msg)
            
            logging.warning(f"[VALIDATE_EXTRACT] Extraction failed: {error_code} - {error_msg}")
            
            try:
                update_upload_status(doc_id, user_email, status='failed', file_name=file_name, error_message=error_msg, status_code=status_code, extraction_status='failed', extraction_status_code=status_code)
            except Exception as e:
                logging.error(f"[VALIDATE_EXTRACT] DB update failed: {e}")
            
            return func.HttpResponse(
                json.dumps(ErrorResponse(success=False, error=ErrorDetail(code=error_code, message=error_msg)).model_dump()),
                status_code=status_code, mimetype="application/json"
            )
        
        logging.info(f"[VALIDATE_EXTRACT] Extraction completed")
        
        try:
            update_upload_status(doc_id=doc_id, file_name=file_name, user_email=user_email, status='pending_upload', status_code=200, extraction_status='success', extraction_status_code=200, upload_status='pending')
        except Exception as db_err:
            logging.error(f"[VALIDATE_EXTRACT] DB update to pending_upload failed: {db_err}")
        
        logging.info(f"[VALIDATE_EXTRACT] DB record updated (status=pending_upload)")
        
        thread = threading.Thread(
            target=async_upload_and_update,
            args=(doc_id, file_name, file_content, user_email),
            daemon=False 
        )
        thread.start()
        
        thread.join(timeout=30)
        
        if thread.is_alive():
            logging.warning(f"Upload thread still running after 30 seconds (doc_id={doc_id})")
        else:
            logging.info(f"Upload completed successfully (doc_id={doc_id})")
        
        return func.HttpResponse(
            json.dumps(extraction_result, ensure_ascii=False),
            status_code=200, mimetype="application/json"
        )
        
    except Exception as e:
        logging.error(f"[VALIDATE_EXTRACT] CRITICAL ERROR: {str(e)}", exc_info=True)
        
        if doc_id and user_email:
            try:
                update_upload_status(doc_id, user_email, status='failed', file_name=file_name, error_message=str(e), status_code=500, extraction_status='failed', extraction_status_code=500)
            except Exception as db_err:
                logging.error(f"[VALIDATE_EXTRACT] DB update also failed: {db_err}")
        
        return func.HttpResponse(
            json.dumps(ErrorResponse(success=False, error=ErrorDetail(code="INTERNAL_SERVER_ERROR", message=str(e))).model_dump()),
            status_code=500, mimetype="application/json"
        )


@bp_sharepoint.function_name(name="DeleteDocument")
@bp_sharepoint.route(route="delete", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def delete_document_from_sharepoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Delete document
    
    Request (JSON):
        {
            "parameters": {
                "user_email": "john@company.com",
                "file_name": "document.pdf"
            }
        }
    """
    try:
        req_json = req.get_json()
        params = req_json.get("parameters", {})
        user_email = params.get("user_email")
        file_name = params.get("file_name")
        
        if not user_email or not file_name:
            return func.HttpResponse(json.dumps({"error": "Missing parameters: user_email, file_name"}), status_code=400, mimetype="application/json")
        
        # QUERY: SELECT FROM DocumentUpload (get one record)
        upload_record = get_upload_record(file_name, user_email)
        
        if not upload_record:
            return func.HttpResponse(json.dumps({"error": "Document not found"}), status_code=404, mimetype="application/json")
        
        if upload_record.get('UserEmail') != user_email:
            return func.HttpResponse(json.dumps({"error": "Unauthorized"}), status_code=403, mimetype="application/json")
        
        token = get_access_token_via_workload_identity_federation()
        drive_info = get_site_drive_info(SITE_ID, token)
        drive_id = drive_info.get('id')
        
        # Delete from SharePoint
        delete_document_from_sharepoint(
            sharepoint_item_id=upload_record.get('SharepointItemId'),
            drive_id=drive_id,
            token=token
        )
        
        # UPDATE: Mark as deleted in DocumentUpload table + INSERT into DocumentDelete table
        mark_upload_deleted(
            file_name=file_name,
            user_email=user_email
        )
        
        return func.HttpResponse(
            json.dumps({"status": "success", "message": "Document deleted"}),
            status_code=200,
            mimetype="application/json"
        )
    except Exception as e:
        logging.error(f"Error in delete_document_from_sharepoint: {str(e)}", exc_info=True)
        return func.HttpResponse(json.dumps({"error": str(e)}), status_code=500, mimetype="application/json")
