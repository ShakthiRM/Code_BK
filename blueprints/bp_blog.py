from azure.storage.blob import ( generate_blob_sas, BlobSasPermissions )
import azure.functions as func
import base64
from datetime import datetime, timedelta, timezone
import json
import logging
import os
import pyodbc

from utils.utils_blob import update_sql_table,blog_status_update,upload_blob_data,blob_service_client, BlobServiceClient
from utils.utils_connections import get_sql_connection
from utils.utils_secure_azure_credential import get_secure_credential
from utils.utils_creds import request_user_delegation_key

bp_blog = func.Blueprint()

#SQL TABLES
BlogContent= os.getenv("BlogContent", "BlogContent")

MULTIMODAL_CONTAINER="ama-blog-content"

@bp_blog.function_name(name="Blog")
@bp_blog.route(route="blog", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def blog(req: func.HttpRequest) -> func.HttpResponse:
    try:
        # 1. Parse multipart form data
        form_data = req.form
        files = req.files
        
        # Validate file upload
        if 'file' not in files:
            return func.HttpResponse("No file uploaded. Please select a file to upload.", status_code=400)
        
        uploaded_file = files['file']

        # Validate file name
        if not uploaded_file.filename or uploaded_file.filename == '':
            return func.HttpResponse("No file selected.", status_code=400)

        # Get form fields
        blog_id = form_data.get("blog_id")
        user_email = form_data.get("user_email")
        file_type = "document"
        
        # Configuration
        account_url = "https://capdevdmssecurestorage.blob.core.windows.net"
        container_name = "ama-blog-content"
        partition_key = "blg785-89ac-51d0-a16e-187530"
        storage_acct_name = "capdevdmssecurestorage"

        # Validate required fields
        if not all([blog_id, user_email]):
            return func.HttpResponse("Missing required fields: blog_id, user_email", status_code=400)

        # Get file content and metadata
        file_name = uploaded_file.filename
        file_content_bytes = uploaded_file.read()
        file_content = base64.b64encode(file_content_bytes).decode("utf-8")
        
        # Validate file content
        if len(file_content_bytes) == 0:
            return func.HttpResponse("Uploaded file is empty.", status_code=400)

        # 3. Upload to Blob Storage
        
        blob_name = f"{blog_id}/{file_name}"
        upload_blob_data(blob_service_client, container_name, blob_name, file_content_bytes)
        file_link=f"{blog_id}/{file_name}"

        

        # 4. Update SQL Table
        update_sql_table(
            partition_key=partition_key,
            blog_id=blog_id,
            status="Created",
            account_url=account_url,
            container_name=container_name,
            user_email=user_email,
            file_name=file_name,
            file_type=file_type,
            file_content=file_content,
            file_link = file_link,
            error_message=None
        )

        results = blog_status_update(file_type, file_name, blog_id, partition_key)
        status = results.get("status", "Failed")
        error_message = results.get("message", None)
        if status == "Success":
            status_code = 200
            error_message = None
        else:
            # Processing error
            status_code = 400
            error_message = results.get("message")

        update_sql_table(
            partition_key=partition_key,
            blog_id=blog_id,
            status=status,
            account_url=account_url,
            container_name=MULTIMODAL_CONTAINER,
            user_email=user_email,
            file_name=file_name,
            file_type=file_type,
            file_content=file_content_bytes,
            file_link=file_link,
            error_message=error_message
        )
        return func.HttpResponse(
            body=json.dumps(results),
            status_code=status_code,
            mimetype="application/json"
        )

    except Exception as e:
        logging.error(f"Error in Blog Function: {e}")

        # Update SQL with error
        try:
            update_sql_table(
                partition_key=partition_key,
                blog_id=blog_id,
                status="UploadFailed",
                account_url=blob_service_client.url,
                container_name=MULTIMODAL_CONTAINER,
                user_email=user_email,
                file_name=file_name,
                file_type=file_type,
                file_content=file_content_bytes,
                file_link = file_link,
                error_message=str(e)
            )
        except Exception as inner_e:
            logging.error(f"Error updating SQL after failure: {inner_e}")

        return func.HttpResponse(
            body=f"Error: {e}",
            status_code=500
        )
    

@bp_blog.function_name(name="BlogMyFiles")
@bp_blog.route(route="BlogMyFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def blogcontenthistory(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Python HTTP trigger function processed a request for Blog Content History.")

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
        columns_to_fetch = ["BlogId", "File_Name", "UpdatedTime"]
        columns_str = ", ".join(columns_to_fetch)
        sql_query = f"""
            SELECT {columns_str} 
            FROM {BlogContent}
            WHERE UserEmail = ? 
            ORDER BY UpdatedTime DESC
        """
        cursor.execute(sql_query, user_email)
        rows = cursor.fetchall()

        # Prepare output
        column_names = [col[0] for col in cursor.description]
        output_list = [
            {
                "blog_id": row_dict["BlogId"],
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

@bp_blog.function_name(name="BlogPreviewFiles")
@bp_blog.route(route="BlogPreviewFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def blogPreviewFiles(req: func.HttpRequest) -> func.HttpResponse:
    logging.info("Python HTTP trigger function processed a request for Blog Content History.")

    try:
        req_json = req.get_json()
        parameters = req_json.get("parameters", {})

        user_email = parameters.get("user_email")
        blog_id = parameters.get('blog_id')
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
        columns_to_fetch = ["BlogId", "File_Name","file_link" ,"UpdatedTime"]
        columns_str = ", ".join(columns_to_fetch)
        storage_acct_name = "capdevdmssecurestorage"
        container_name = "ama-blog-content"
        sql_query = f"""
            SELECT {columns_str} 
            FROM {BlogContent}
            WHERE UserEmail = ?  AND BlogId= ?
            ORDER BY UpdatedTime DESC
        """
        cursor.execute(sql_query, user_email,blog_id )
        rows = cursor.fetchall()

        # Prepare output
        column_names = [col[0] for col in cursor.description]
        output_list = []
        for row in rows:
            row_dict = dict(zip(column_names, row))
            blog_id_val = row_dict["BlogId"]
            file_name_val = row_dict["File_Name"]
            blob_name = row_dict["file_link"]  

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
                    container_name="ama-blog-content",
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
                "blog_id": blog_id_val,
                "file_name": file_name_val,
                "file_link": file_link,
                "expiry_time": expiry_time.isoformat() if expiry_time else None,
                "modified_time": row_dict["UpdatedTime"].isoformat() if row_dict["UpdatedTime"] else None
            })

        return func.HttpResponse(
            json.dumps(output_list, ensure_ascii=False),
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
        logging.info("SQL connection and cursor closed for Blog preview Files")