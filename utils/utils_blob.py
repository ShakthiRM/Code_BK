import logging
import os
import json
import re
from io import BytesIO
from datetime import datetime, timezone
from azure.storage.blob import BlobServiceClient
from azure.data.tables import TableClient
from azure.identity import DefaultAzureCredential
import pandas as pd
import numpy as np
from docx import Document
import base64
from utils.utils_connections import get_sql_connection
# Azure Document Intelligence
from azure.ai.documentintelligence import DocumentIntelligenceClient
from azure.ai.documentintelligence.models import DocumentContentFormat
from azure.ai.documentintelligence.models import AnalyzeDocumentRequest
MULTIMODAL_CONTAINER="ama-blog-content"
DOCUMENTINTELLIGENCE_ENDPOINT="https://cap-dev-dms-di.cognitiveservices.azure.com/"
account_url = "https://capdevdmssecurestorage.blob.core.windows.net"
credential = DefaultAzureCredential()
azure_credential_identifier = int(os.getenv("azure_credential_identifier"))

# Create the BlobServiceClient object
blob_service_client = BlobServiceClient(account_url, credential=credential)
BlogContent= os.getenv("BlogContent", "BlogContent")

def get_curr_time():
    # Return timezone-aware datetime in UTC
    return datetime.now(timezone.utc)

# ---------- Update SQL table ----------
def update_sql_table(partition_key, blog_id, status, account_url, container_name, user_email, file_name, file_type,file_content,file_link,error_message=None):
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        curr_time = get_curr_time()

        # Upsert logic (insert if not exists, update if exists)
        upsert_query = f"""
        MERGE INTO {BlogContent} AS target
        USING (SELECT ? AS PartitionKey, ? AS BlogId) AS source
        ON target.PartitionKey = source.PartitionKey AND target.BlogId = source.BlogId
        WHEN MATCHED THEN 
            UPDATE SET Status=?, UpdatedTime=?, AccountUrl=?, ContainerName=?, UserEmail=?, File_Name=?, File_Type=?,file_content=?,file_link=?,ErrorMessage=?
        WHEN NOT MATCHED THEN
            INSERT (PartitionKey, BlogId, CreatedTime, UpdatedTime, Status, AccountUrl, ContainerName, UserEmail, File_Name, File_Type,file_content,file_link,ErrorMessage)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,?,?);
        """

        values = (
            # For MATCHED
            partition_key, blog_id,
            
            status, curr_time, account_url, container_name, user_email, file_name, file_type,file_content,file_link,error_message,
            # For NOT MATCHED
            partition_key, blog_id, curr_time, curr_time, status, account_url, container_name, user_email, file_name, file_type,file_content,file_link,error_message
        )


        cursor.execute(upsert_query, values)
        conn.commit()
        cursor.close()
        logging.info(f"SQL table updated for {blog_id} - status: {status}")
    except Exception as e:
        logging.info(f" Failed to update SQL table: {e}")



def download_blob(blob_service_client: BlobServiceClient, container_name: str, blob_path: str) -> bytes:
    try:
        blob_client = blob_service_client.get_blob_client(container=container_name, blob=blob_path)
        data = blob_client.download_blob().readall()
        logging.info(f"Downloaded blob: {container_name}/{blob_path} ({len(data)} bytes)")
        return data
    except Exception as e:
        logging.info(f"Error downloading blob {container_name}/{blob_path}: {e}")
        raise

def upload_blob_data(blob_service_client: BlobServiceClient, container_name: str, blob_name: str, data):
    blob_client = blob_service_client.get_blob_client(container=container_name, blob=blob_name)
    
    # Upload the blob data - default blob type is BlockBlob
    blob_client.upload_blob(data, overwrite=True, blob_type="BlockBlob")

# def save_to_file(data, folder_name, file_name, file_format="json"):
#     """Save data to JSON file"""
#     try:
#         if file_format == "json":
#             data_output = bytes(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
#         elif file_format == "jpg":
#             data_output = data
#         upload_blob_data(blob_service_client=blob_service_client, container_name="ama-blog-content", blob_name=f"{folder_name}/{file_name}.{file_format}", data=data_output)
#         return True
#     except Exception as e:
#         logging.exception(f"Blob upload failed! - {folder_name}/{file_name} - {str(e)}")
#         return False
    
    
def save_to_file(data, folder_name, file_name, file_format="json"):
    """Save data to blob in correct format"""
    try:
        if file_format == "json":
            # serialize dict into JSON text
            data_output = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
        else:
            # assume raw bytes for everything else (docx, pdf, jpg, png, etc.)
            data_output = data  

        blob_name = f"{folder_name}/{file_name}.{file_format}"
        upload_blob_data(
            blob_service_client=blob_service_client,
            container_name="ama-blog-content",
            blob_name=blob_name,
            data=data_output
        )
        return True
    except Exception as e:
        logging.exception(f"Blob upload failed! - {folder_name}/{file_name} - {str(e)}")
        return False



def update_table_status(partition_key, blog_id, status, **kwargs):
    f"""
    Updates or inserts a record in the Azure SQL {BlogContent} table.
    Equivalent to the old Azure Table Storage upsert.
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()

        curr_time = get_curr_time()  # datetime object
        created_time = kwargs.pop("CreatedTime", curr_time)

        # Prepare columns dynamically from kwargs
        columns = ["PartitionKey", "BlogId", "Status", "UpdatedTime", "CreatedTime"]
        values_matched = [partition_key, blog_id, status, curr_time, created_time]
        values_insert = [partition_key, blog_id, status, curr_time, created_time]

        for key, val in kwargs.items():
            columns.append(key)
            values_matched.append(val)
            values_insert.append(val)

        # Build column placeholders for insert
        col_placeholders = ", ".join("?" for _ in columns)
        col_names = ", ".join(columns)

        # Build SET clause for update (exclude PartitionKey, BlogId, CreatedTime)
        set_clause = ", ".join(f"{col} = ?" for col in columns if col not in ("PartitionKey", "BlogId", "CreatedTime"))
        update_values = [values_matched[columns.index(col)] for col in columns if col not in ("PartitionKey", "BlogId", "CreatedTime")]

        # Merge query for upsert
        merge_query = f"""
        MERGE INTO {BlogContent} AS target
        USING (SELECT ? AS PartitionKey, ? AS BlogId) AS source
        ON target.PartitionKey = source.PartitionKey AND target.BlogId = source.BlogId
        WHEN MATCHED THEN
            UPDATE SET {set_clause}
        WHEN NOT MATCHED THEN
            INSERT ({col_names}) VALUES ({col_placeholders});
        """

        # Execute merge
        cursor.execute(merge_query, (partition_key, blog_id, *update_values, *values_insert))
        conn.commit()

        cursor.close()
        conn.close()

        logging.info(f"✅ SQL table updated for {blog_id} - status: {status}")
        return True

    except Exception as e:
        logging.info(f"❌ Failed to update SQL table_status: {e}")
        return False
    
# Azure Document Intelligence
#def analyze_document_to_markdown(downloaded_content: bytes) -> str:
def analyze_document_to_markdown(document: bytes) -> str:
    try:
        credential = DefaultAzureCredential()
        client = DocumentIntelligenceClient(endpoint=DOCUMENTINTELLIGENCE_ENDPOINT, credential=credential)
        logging.info("entered document intelligence")

        poller = client.begin_analyze_document(
           "prebuilt-layout",
            body=BytesIO(document),
            output_content_format=DocumentContentFormat.MARKDOWN
        )
        logging.info(f"poller result:{poller}")

        result = poller.result()
        logging.info("document intelligence result successful")
        # markdown_output = result.content or ""
        # markdown_cleaned = re.sub(r'<!--.*?-->', '', markdown_output, flags=re.DOTALL)
        # logging.info("Extracted content to Markdown.")
        # return markdown_cleaned
        if result and result.content:
            return result.content
        else:
            return ""

    except Exception as e:
        logging.info(f"Document Intelligence error: {e}")
        raise

# Document Processing
def process_document(downloaded_content: bytes, extension: str, folder_name: str):
    try:
        logging.info("Processing document...")
        extension = extension.lower()
        logging.info("Processing document...")
        extension = extension.lower()

        # If the content is base64 (like your JSON input)
        if isinstance(downloaded_content, str):
            try:
                downloaded_content = base64.b64decode(downloaded_content)
            except Exception as e:
                return {"status": "Error", "message": f"Base64 decode failed: {str(e)}"}

        if extension == ".csv":
            try:
                df = pd.read_csv(BytesIO(downloaded_content))
                count_rows, count_cols = df.shape
                df.index = np.arange(1, len(df) + 1)
                df.index = df.index.set_names(['ID'])
                content = df.to_csv(index=True) if count_cols == 1 else df.to_markdown()
                result = {"status": "Success", "type": "csv", "content": content, "count_rows": int(count_rows)}
            except Exception as e:
                logging.info(f"CSV processing error: {e}")
                return {"status": "Error", "message": str(e)}

        elif extension in [".md", ".txt", ".html"]:
            try:
                text = BytesIO(downloaded_content).read().decode("utf-8", errors="replace")
                content = f"<Start_Content>\n\n{text}\n\n<End_Content>"
                result = {"status": "Success", "type": extension.lstrip("."), "content": content}
            except Exception as e:
                logging.info(f"Text/MD processing error: {e}")
                return {"status": "Error", "message": str(e)}

        elif extension in [".pdf",".docx",".doc", ".pptx", ".ppt"]:
            try:
                content_raw = analyze_document_to_markdown(downloaded_content)
                logging.info("processing step")
                content = f"<Start_Content>\n\n{content_raw}\n\n<End_Content>"
                result = {"status": "Success", "type": extension.lstrip("."), "content": content}
            except Exception as e:
                logging.info(f"Document processing error: {e}")
                return {"status": "Error", "message": str(e)}

        else:
            logging.warning(f"Unsupported file extension: {extension}")
            return {"status": "Error", "message": f"Unsupported file type: {extension}"}

        if result["status"] == "Success":
            save_to_file({"context": result["content"]}, folder_name, "final_context")
        return result

    except Exception as e:
        logging.info(f"Error in process_document: {e}")
        return {"status": "Error", "message": str(e)}
    

def blog_status_update( file_type, file_name, blog_id, partition_key):
    update_table_status(partition_key, blog_id, "Processing")

    if file_type == "document":
        downloaded_content = download_blob(blob_service_client, MULTIMODAL_CONTAINER, f"{blog_id}/{file_name}")
        _, extension = os.path.splitext(file_name)
        results = process_document(downloaded_content, extension, blog_id)
    else:
        results = {"status": "Error", "message": "Invalid content type"}

    if results["status"] == "Success":
        update_table_status(partition_key, blog_id, "Completed")
    else:
        update_table_status(partition_key, blog_id, "Failed")

    return results

