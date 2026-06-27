import asyncio
from azure.storage.blob import ( generate_blob_sas, BlobSasPermissions )
import azure.functions as func
import base64
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import pyodbc
import threading
import uuid

from utils.utils_blob import upload_blob_data, BlobServiceClient
from utils.utils_connections import get_sql_connection
from utils.utils_creds import request_user_delegation_key
from utils.utils_db import insert_upload_record, update_upload_status
from utils.utils_image import  process_single_image_async,update_sql_table_image
from utils.utils_Image_extraction import (
    MAX_IMAGES,
    async_upload_image_and_update,
    validate_and_extract_image_content,
)
from utils.utils_secure_azure_credential import get_secure_credential
from utils.utils_sharepoint import ErrorDetail, ErrorResponse

bp_image = func.Blueprint()

#SQL TABLES
ImageContent=os.getenv("ImageContent", "ImageContent")

#--------------------------------Image Concept-------------------------------------

#------------------ Validate and Extract Images ----------------------
@bp_image.function_name(name="ValidateAndExtractImages")
@bp_image.route(route="validate_and_extract_images", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def validate_and_extract_images_api(req: func.HttpRequest) -> func.HttpResponse:
    """
    Validate a single uploaded image (size, extension, blank check), extract
    structured metadata via a vision LLM call, log to the DocUpload table, and
    asynchronously push the original to the `User Uploaded Images` SharePoint
    folder.

    Single-image endpoint: only the first image is processed; extra files are
    ignored.

    Form fields:
      - images     : 1 file part (first one used)
      - user_email : str (required)
    """
    def _map_error_code(error_msg: str) -> tuple[int, str]:
        msg = (error_msg or "").lower()
        if any(w in msg for w in ["too large", "exceeds", "limit"]):
            return 413, "FILE_TOO_LARGE"
        if any(w in msg for w in ["unsupported", "format"]):
            return 415, "UNSUPPORTED_FILE_TYPE"
        if any(w in msg for w in ["blank", "empty", "corrupted", "unreadable"]):
            return 422, "INVALID_IMAGE_CONTENT"
        return 400, "VALIDATION_ERROR"

    try:
        form_data = req.form
        files = req.files

        uploaded_images = files.getlist("images") if "images" in files else []
        uploaded_images = [f for f in uploaded_images if f and f.filename]

        if not uploaded_images:
            return func.HttpResponse(
                json.dumps({
                    "success": False, "data": None,
                    "error": {
                        "code": "VALIDATION_ERROR",
                        "message": "At least one image is required (field 'images').",
                        "docId": None,
                    },
                }),
                status_code=400, mimetype="application/json",
            )

        user_email = form_data.get("user_email")
        if not user_email:
            return func.HttpResponse(
                json.dumps({
                    "success": False, "data": None,
                    "error": {
                        "code": "VALIDATION_ERROR",
                        "message": "user_email required",
                        "docId": None,
                    },
                }),
                status_code=400, mimetype="application/json",
            )

        # Single-image endpoint: process only the first image; ignore any extras.
        image = uploaded_images[0]
        file_name = image.filename
        file_content = image.read()
        file_ext = os.path.splitext(file_name)[1].lstrip(".").lower()
        doc_id = str(uuid.uuid4())
        try:
            insert_upload_record(
                doc_id=doc_id, user_email=user_email,
                file_name=file_name, file_type=file_ext,
            )
        except Exception as ins_err:
            # If the upload record can't be created, fail the request rather than
            # returning a docId with no backing DocUpload row (which would orphan
            # the reference and break downstream status updates).
            logging.error(
                f"[IMG_VALIDATE_EXTRACT] insert_upload_record failed (doc_id={doc_id}): {ins_err}",
                exc_info=True,
            )
            return func.HttpResponse(
                json.dumps({
                    "success": False, "data": None,
                    "error": {
                        "code": "DOCUPLOAD_CREATE_FAILED",
                        "message": "Failed to create upload record. Please retry later.",
                        "docId": doc_id,
                    },
                }, ensure_ascii=False),
                status_code=500, mimetype="application/json",
            )

        logging.info(
            f"[IMG_VALIDATE_EXTRACT] Processing image '{file_name}' (user={user_email})"
        )

        # Single-image vision call.
        extraction = validate_and_extract_image_content(
            images=[{"file_name": file_name, "file_content": file_content}],
        )

        # --- Validation failure (single image)
        validation_errors = extraction.get("validation_errors") or []
        if validation_errors:
            err_msg = validation_errors[0].get("error") or "Image validation failed."
            sc, ec = _map_error_code(err_msg)
            try:
                update_upload_status(
                    doc_id=doc_id, user_email=user_email, status="failed", file_name=file_name,
                    error_message=err_msg, status_code=sc,
                    extraction_status="failed", extraction_status_code=sc,
                )
            except Exception as db_err:
                logging.error(f"[IMG_VALIDATE_EXTRACT] DB update (failed) error: {db_err}")
            return func.HttpResponse(
                json.dumps({
                    "success": False, "data": None,
                    "error": {"code": ec, "message": err_msg, "docId": doc_id},
                }, ensure_ascii=False),
                status_code=sc if sc >= 400 else 422, mimetype="application/json",
            )

        # --- Extraction / LLM failure (no usable option returned)
        options = extraction.get("options") or []
        if not extraction.get("success") or not options:
            raw_err_msg = extraction.get("error")
            client_msg = "Unable to analyze the image. Please try again later."
            # Use raw error detail for internal logging and status mapping only.
            msg_for_mapping = raw_err_msg or client_msg
            sc, ec = _map_error_code(msg_for_mapping)
            if ec == "VALIDATION_ERROR":
                ec = "IMAGE_ANALYSIS_FAILED"
            if raw_err_msg:
                logging.error(
                    f"[IMG_VALIDATE_EXTRACT] Extraction failure (doc_id={doc_id}, file={file_name}): {raw_err_msg}"
                )
            try:
                update_upload_status(
                    doc_id=doc_id, user_email=user_email, status="failed", file_name=file_name,
                    error_message=client_msg, status_code=sc,
                    extraction_status="failed", extraction_status_code=sc,
                )
            except Exception as db_err:
                logging.error(f"[IMG_VALIDATE_EXTRACT] DB update (failed) error: {db_err}")
            return func.HttpResponse(
                json.dumps({
                    "success": False, "data": None,
                    "error": {"code": ec, "message": client_msg, "docId": doc_id},
                }, ensure_ascii=False),
                status_code=sc if sc >= 400 else 422, mimetype="application/json",
            )

        # --- Success: mark pending_upload, fire background upload, build response
        opt = options[0]
        meta = opt.get("fileMetadata") or {}
        try:
            update_upload_status(
                doc_id=doc_id, file_name=file_name, user_email=user_email,
                status="pending_upload", status_code=200,
                extraction_status="success", extraction_status_code=200,
                upload_status="pending",
            )
        except Exception as db_err:
            logging.error(f"[IMG_VALIDATE_EXTRACT] DB update (pending_upload) error: {db_err}")

        threading.Thread(
            target=async_upload_image_and_update,
            args=(doc_id, file_name, file_content, user_email),
            daemon=True,
        ).start()

        data = {
            "fileMetadata": {
                "docId": doc_id,
                "fileName": meta.get("fileName", file_name),
                "contentType": meta.get("contentType"),
                "sizeBytes": meta.get("sizeBytes"),
                "width": meta.get("width"),
                "height": meta.get("height"),
            },
            "optionLabel": opt.get("option_label", "Option 1"),
            "copyText": opt.get("copy_text", ""),
            "imageVisualPosition": opt.get("image_visual_position", ""),
            "uiElements": opt.get("ui_elements", ""),
            "layoutStructure": opt.get("layout_structure", ""),
        }

        return func.HttpResponse(
            json.dumps({"success": True, "data": data, "error": None}, ensure_ascii=False),
            status_code=200, mimetype="application/json",
        )

    except Exception as e:
        # Log full detail server-side, but return a generic message to the client
        # so internal implementation details are not exposed.
        logging.error("[IMG_VALIDATE_EXTRACT] CRITICAL ERROR", exc_info=True)
        return func.HttpResponse(
            json.dumps({
                "success": False, "data": None,
                "error": {
                    "code": "INTERNAL_SERVER_ERROR",
                    "message": "An unexpected error occurred. Please try again later.",
                    "docId": None,
                },
            }),
            status_code=500, mimetype="application/json",
        )


#------------------ Upload Images----------------------
@bp_image.function_name(name="UploadImages")
@bp_image.route(route="upload", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def upload_images(req: func.HttpRequest) -> func.HttpResponse:
    try:
        form_data = req.form
        files = req.files

        uploaded_images = []
        if "images" in files:
            logging.info("Getting Images......")
            uploaded_images = files.getlist("images")
            logging.info(f"Images Recieved......{uploaded_images}")

        if not uploaded_images:
            return func.HttpResponse("No images uploaded.", status_code=400)

        user_email = form_data.get("user_email")
        image_ids = form_data.getlist("image_id")

        if not user_email or not image_ids or len(image_ids) != len(uploaded_images):
            return func.HttpResponse("Missing or mismatched required fields: user_email, image_id", status_code=400)

        # Azure config
        account_url = "https://capdevdmssecurestorage.blob.core.windows.net"
        container_name = "ama-image-content"
        partition_key = "img785-89ac-51d0-a16e-187530"


        blob_service_client = BlobServiceClient(account_url, credential=get_secure_credential())
        results = []

        for idx, uploaded_image in enumerate(uploaded_images):
            if not uploaded_image.filename:
                continue

            file_name = uploaded_image.filename
            _, file_extension = os.path.splitext(file_name)
            logging.info(f"Uploading file: {file_name}, File Extension: {file_extension}")
            file_content_bytes = uploaded_image.read()
            if not file_content_bytes:
                continue

            image_id = image_ids[idx]
            blob_name = f"{image_id}/{file_name}"
            file_content = base64.b64encode(file_content_bytes).decode()

            # Upload to blob storage
            upload_blob_data(blob_service_client, container_name, blob_name, file_content_bytes)

            update_sql_table_image(
            partition_key=partition_key,
            image_id=image_id,
            status="Created",
            account_url=account_url,
            container_name=container_name,
            user_email=user_email,
            file_name=file_name,
            file_type='image',
            file_content=file_content,
            file_link = blob_name
        )

            results.append({
                "image_id": image_id,
                "file_type": file_extension,
                "status": "Success"
            })

        return func.HttpResponse(
            body=json.dumps(results),
            status_code=200,
            mimetype="application/json"
        )

    except Exception as e:
        logging.error(f"Error in UploadImages API: {e}")
        return func.HttpResponse(body=f"Error: {e}", status_code=500)
    

#---------------------Image Processing -------------------------

@bp_image.function_name(name="ProcessImages")
@bp_image.route(route="process", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
async def process_images(req: func.HttpRequest) -> func.HttpResponse:
    try:
        # Enhanced request body parsing with error handling
        try:
            body = req.get_json()
            if body is None:
                return func.HttpResponse(
                    json.dumps({"error": "Request body is empty or invalid JSON"}),
                    status_code=400,
                    mimetype="application/json"
                )
        except ValueError as e:
            return func.HttpResponse(
                json.dumps({"error": f"Invalid JSON in request body: {str(e)}"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Configuration
        account_url = "https://capdevdmssecurestorage.blob.core.windows.net"
        container_name = "ama-image-content"
        partition_key = "img785-89ac-51d0-a16e-187530"
        file_type = "image"
        
        # Validate body is dictionary
        if not isinstance(body, dict):
            return func.HttpResponse(
                json.dumps({"error": f"Request body must be a JSON object, got {type(body).__name__}"}),
                status_code=400,
                mimetype="application/json"
            )
            
        # Extract parameters from request
        parameters = body.get("parameters")
        if not parameters:
            return func.HttpResponse(
                json.dumps({"error": "No parameters provided"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Validate parameters is a dictionary
        if not isinstance(parameters, dict):
            return func.HttpResponse(
                json.dumps({"error": f"Parameters must be an object, got {type(parameters).__name__}"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Extract user_email (required)
        user_email = parameters.get("user_email")
        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "Missing required field: user_email"}),
                status_code=400,
                mimetype="application/json"
            )
        
        if not isinstance(user_email, str):
            return func.HttpResponse(
                json.dumps({"error": f"user_email must be a string, got {type(user_email).__name__}"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Extract image_id (can be string or list)
        image_id_data = parameters.get("image_id")
        if not image_id_data:
            return func.HttpResponse(
                json.dumps({"error": "Missing required field: image_id"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Collect all individual image processing tasks
        all_tasks = []
        
        # Handle image_id as list or single string
        if isinstance(image_id_data, list):
            # If image_id is a list, create a task for each image_id
            if not image_id_data:  # Empty list
                return func.HttpResponse(
                    json.dumps({"error": "image_id list cannot be empty"}),
                    status_code=400,
                    mimetype="application/json"
                )
            
            for i, img_id in enumerate(image_id_data):
                if not isinstance(img_id, str) or not img_id.strip():
                    return func.HttpResponse(
                        json.dumps({"error": f"image_id at index {i} must be a non-empty string, got: {img_id}"}),
                        status_code=400,
                        mimetype="application/json"
                    )
                
                logging.info(f"Scheduling processing for image: {img_id}")
                task = process_single_image_async(
                    img_id, user_email, container_name, partition_key, file_type
                )
                all_tasks.append(task)
                
        elif isinstance(image_id_data, str):
            # If image_id is a single string
            if not image_id_data.strip():
                return func.HttpResponse(
                    json.dumps({"error": "image_id cannot be empty"}),
                    status_code=400,
                    mimetype="application/json"
                )
            
            logging.info(f"Scheduling processing for image: {image_id_data}")
            task = process_single_image_async(
                image_id_data, user_email, account_url, container_name, partition_key, file_type
            )
            all_tasks.append(task)
        else:
            return func.HttpResponse(
                json.dumps({"error": f"image_id must be a string or list of strings, got {type(image_id_data).__name__}"}),
                status_code=400,
                mimetype="application/json"
            )
        
        if not all_tasks:
            return func.HttpResponse(
                json.dumps({"error": "No valid images to process"}),
                status_code=400,
                mimetype="application/json"
            )
        
        logging.info(f"Processing {len(all_tasks)} images concurrently")
        
        # Wait for all tasks to complete with timeout
        try:
            results = await asyncio.wait_for(
                asyncio.gather(*all_tasks, return_exceptions=True),
                timeout=300  # 5 minute timeout
            )
    
        except asyncio.TimeoutError:
            logging.error("Processing timed out after 5 minutes")
            return func.HttpResponse(
                json.dumps({"error": "Processing timed out"}),
                status_code=408,
                mimetype="application/json"
            )
        
        # Process results - SIMPLE ARRAY RESPONSE AS REQUESTED
        response_array = []
        
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                # Add error result to array
                response_array.append({
                    "status": "Error",
                    "image_id": "unknown"
                })
                logging.error(f"Error processing task {i}: {result}")
            else:
                # Add successful result to array
                if isinstance(result, dict) and "image_id" in result:
                    response_array.append({
                        "status": "Success",
                        "image_id": result["image_id"]
                    })
                else:
                    response_array.append({
                        "status": "Success",
                        "image_id": "unknown"
                    })

        # Return simple array response - exactly as requested
        return func.HttpResponse(
            body=json.dumps(response_array),
            status_code=200,
            mimetype="application/json"
        )
        
    except Exception as e:
        logging.error(f"Error in ProcessImages API: {e}", exc_info=True)
        return func.HttpResponse(
            body=json.dumps([{"status": "Error", "image_id": "system"}]),
            status_code=500,
            mimetype="application/json"
        )



#--------Image Content History and Preview Files-----------------
@bp_image.function_name(name="ImageMyFiles")
@bp_image.route(route="ImageMyFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def imageMyFiles(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Python HTTP trigger function processed a request for Image Content History.")

    try:
        req_json = req.get_json()
        parameters = req_json.get("parameters", {})

        user_email = parameters.get("user_email")
        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email is required"}),
                mimetype="application/json",
                status_code=400
            )

        # Connect to SQL
        conn = get_sql_connection()
        cursor = conn.cursor()

        # Fetch columns
        columns_to_fetch = ["ImageId", "File_Name", "UpdatedTime"]
        columns_str = ", ".join(columns_to_fetch)
        sql_query = f"""
            SELECT {columns_str} 
            FROM {ImageContent}
            WHERE UserEmail = ? 
            ORDER BY UpdatedTime DESC
        """
        cursor.execute(sql_query, user_email)
        rows = cursor.fetchall()

        # Prepare output
        column_names = [col[0] for col in cursor.description]
        output_list = [
            {
                "image_id": row_dict["ImageId"],
                "file_name": row_dict["File_Name"],
                "modified_time": row_dict["UpdatedTime"].isoformat() if row_dict["UpdatedTime"] else None
            }
            for row in rows
            for row_dict in [dict(zip(column_names, row))]
        ]

        output_str = json.dumps(output_list, ensure_ascii=False)

        return func.HttpResponse(
            output_str,
            mimetype="application/json",
            status_code=200
        )

    except json.JSONDecodeError as e:
        logging.error(f"Invalid JSON in request body: {e}")
        return func.HttpResponse(
            json.dumps({"error": "Invalid JSON format in request body."}),
            mimetype="application/json",
            status_code=400
        )
    except pyodbc.Error as db_err:
        logging.exception(f"Database error occurred: {db_err}")
        return func.HttpResponse(
            json.dumps({"error": "Database query failed.", "details": str(db_err)}),
            mimetype="application/json",
            status_code=500
        )
    except Exception as e:
        logging.exception("An unexpected error occurred in Blog Content History function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        logging.info("SQL connection and cursor closed for Blog Content History function.")


@bp_image.function_name(name="ImagePreviewFiles")
@bp_image.route(route="ImagePreviewFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def imagePreviewFiles(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Python HTTP trigger function processed a request for Blog Content History.")

    try:
        req_json = req.get_json()
        parameters = req_json.get("parameters", {})

        user_email = parameters.get("user_email")
        image_id = parameters.get('image_id')
        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email is required"}),
                mimetype="application/json",
                status_code=400
            )
        logging.info(f"User Email : {user_email} and Image Id : {image_id}")
        # Connect to SQL
        conn = get_sql_connection()
        cursor = conn.cursor()

        # Fetch columns
        columns_to_fetch = ["ImageId", "File_Name","file_link" ,"UpdatedTime"]
        columns_str = ", ".join(columns_to_fetch)
        storage_acct_name = "capdevdmssecurestorage"
        container_name = "ama-image-content"
        sql_query = f"""
            SELECT {columns_str} 
            FROM {ImageContent}
            WHERE UserEmail = ?  AND ImageId= ?
            ORDER BY UpdatedTime DESC
        """
        cursor.execute(sql_query, user_email,image_id )
        rows = cursor.fetchall()

        logging.info(f"Rows fetched from DB: {rows}")
        # Prepare output
        column_names = [col[0] for col in cursor.description]
        output_list = []
        for row in rows:
            row_dict = dict(zip(column_names, row))
            image_id_val = row_dict["ImageId"]
            file_name_val = row_dict["File_Name"]
            blob_name = row_dict["file_link"]  
            logging.info(f"Processing row - ImageId: {image_id_val}, File_Name: {file_name_val}, Blob_Name: {blob_name}")    

            # Generate new SAS token for this file
            try:
                blob_service_client = BlobServiceClient(
                    account_url=f"https://{storage_acct_name}.blob.core.windows.net",
                    credential=get_secure_credential()
                )
                user_delegation_key = request_user_delegation_key(blob_service_client)
                expiry_time = datetime.now(timezone.utc) + timedelta(hours=2)
                sas_token = generate_blob_sas(
                    account_name=storage_acct_name,
                    container_name="ama-image-content",
                    blob_name=blob_name,
                    user_delegation_key=user_delegation_key,
                    permission=BlobSasPermissions(read=True),
                    start=datetime.now(timezone.utc) - timedelta(minutes=15),
                    expiry=expiry_time
                )
                file_link = f"https://{storage_acct_name}.blob.core.windows.net/{container_name}/{blob_name}?{sas_token}"

            except Exception as e:
                logging.error(f"SAS generation failed for {blob_name}: {e}")
                file_link = None

            output_list.append({
                "image_id": image_id_val,
                "file_name": file_name_val,
                "file_link": file_link,
                "expiry_time": expiry_time.isoformat() if expiry_time else None,
                "modified_time": row_dict["UpdatedTime"].isoformat() if row_dict["UpdatedTime"] else None
            })
        final_output = output_list[0] if output_list else {}
        return func.HttpResponse(
            json.dumps(final_output, ensure_ascii=False),
            mimetype="application/json",
            status_code=200
        )

    except json.JSONDecodeError as e:
        logging.error(f"Invalid JSON in request body: {e}")
        return func.HttpResponse(
            json.dumps({"error": "Invalid JSON format in request body."}),
            mimetype="application/json",
            status_code=400
        )
    except pyodbc.Error as db_err:
        logging.exception(f"Database error occurred: {db_err}")
        return func.HttpResponse(
            json.dumps({"error": "Database query failed.", "details": str(db_err)}),
            mimetype="application/json",
            status_code=500
        )
    except Exception as e:
        logging.exception("An unexpected error occurred in Image Content History function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        logging.info("SQL connection and cursor closed for Image preview Files")
