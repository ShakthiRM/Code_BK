import logging
import os
import json
import re
from io import BytesIO
from datetime import datetime, timezone
from azure.storage.blob import BlobServiceClient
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
from utils.utils_image import json_to_structured_text


MULTIMODAL_CONTAINER="ama-blog-content"
DOCUMENTINTELLIGENCE_ENDPOINT="https://cap-dev-dms-di.cognitiveservices.azure.com/"
account_url = "https://capdevdmssecurestorage.blob.core.windows.net"
credential = DefaultAzureCredential(require_envvar=True)

# Create the BlobServiceClient object
blob_service_client = BlobServiceClient(account_url, credential=credential)
BlogContent= os.getenv("BlogContent", "BlogContent")

## Initialize Azure Tables
# def createAzTableClient(table_name):
#     table_client_curr = TableClient(endpoint="https://capdevdmssecurestorage.table.core.windows.net", 
#                                     table_name=table_name, credential=credential)

#     return table_client_curr

# def get_table_entities(table_name, odata_filter):
#     table_client = createAzTableClient(table_name=table_name)#"AISearchIndexColumns")
#     entities = table_client.query_entities(odata_filter)
#     return entities

def get_curr_time():
    return datetime.now(timezone.utc)

# ---------- Update SQL table ----------
def update_sql_table(partition_key, blog_id, status, account_url, container_name, user_email, file_name, file_type,file_content,file_link,error_message=None):
    """
    Insert or update a blog record in the SQL BlogContent table using MERGE (upsert).

    Args:
        partition_key (str): Partition key for the record.
        blog_id (str): Unique identifier for the blog.
        status (str): Current processing status of the blog.
        account_url (str): Azure storage account URL.
        container_name (str): Blob container name.
        user_email (str): Email of the user who uploaded the blog.
        file_name (str): Name of the uploaded file.
        file_type (str): Type/extension of the file.
        file_content (str): Content of the file.
        file_link (str): Link to the file in blob storage.
        error_message (str, optional): Error message if processing failed. Defaults to None.

    Returns:
        None
    """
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
    """
    Download a blob from Azure Blob Storage.

    Args:
        blob_service_client (BlobServiceClient): Azure Blob Service client instance.
        container_name (str): Name of the blob container.
        blob_path (str): Path to the blob within the container.

    Returns:
        bytes: The binary content of the downloaded blob.

    Raises:
        Exception: If the blob download fails.
    """
    try:
        blob_client = blob_service_client.get_blob_client(container=container_name, blob=blob_path)
        data = blob_client.download_blob().readall()
        logging.info(f"Downloaded blob: {container_name}/{blob_path} ({len(data)} bytes)")
        return data
    except Exception as e:
        logging.info(f"Error downloading blob {container_name}/{blob_path}: {e}")
        raise

def upload_blob_data(blob_service_client: BlobServiceClient, container_name: str, blob_name: str, data):
    """
    Upload data to Azure Blob Storage as a BlockBlob.

    Args:
        blob_service_client (BlobServiceClient): Azure Blob Service client instance.
        container_name (str): Name of the blob container.
        blob_name (str): Name/path for the blob to be created.
        data: The data to upload (bytes or string).

    Returns:
        None
    """
    blob_client = blob_service_client.get_blob_client(container=container_name, blob=blob_name)

    # Upload the blob data - default blob type is BlockBlob
    blob_client.upload_blob(data, overwrite=True, blob_type="BlockBlob")


def upload_to_blob_storage(raw_reply, formatted_reply, chat_key):
    """
    Upload chat responses to blob storage in plain text format with fixed filenames.

    Args:
        raw_reply: Raw unformatted reply text
        formatted_reply: Formatted reply text
        chat_key: Unique identifier for the chat session (used as folder name)

    Returns:
        bool: True if successful, False otherwise
    """
    try:
        from azure.core.exceptions import ResourceExistsError
        from azure.storage.blob import ContentSettings

        container_name = "chat-responses"

        # Create container if it doesn't exist
        try:
            container_client = blob_service_client.create_container(container_name)
            logging.info(f"Container {container_name} created successfully")
        except ResourceExistsError:
            container_client = blob_service_client.get_container_client(container_name)
            logging.info(f"Container {container_name} already exists")

        # Upload raw reply
        raw_blob_name = f"{chat_key}/reply_unformatted.txt"
        raw_blob_client = blob_service_client.get_blob_client(container=container_name, blob=raw_blob_name)
        raw_blob_client.upload_blob(
            raw_reply,
            overwrite=True,
            content_settings=ContentSettings(content_type="text/plain; charset=utf-8")
        )
        logging.info(f"Raw reply uploaded to {raw_blob_name}")

        # Upload formatted reply
        formatted_blob_name = f"{chat_key}/reply_formatted.txt"
        formatted_blob_client = blob_service_client.get_blob_client(container=container_name, blob=formatted_blob_name)
        formatted_blob_client.upload_blob(
            formatted_reply,
            overwrite=True,
            content_settings=ContentSettings(content_type="text/plain; charset=utf-8")
        )
        logging.info(f"Formatted reply uploaded to {formatted_blob_name}")

        return True

    except Exception as e:
        logging.error(f"Error uploading to blob storage: {str(e)}")
        return False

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
    """
    Save data to Azure Blob Storage in the specified format.

    Args:
        data: The data to save (dict for JSON, bytes for other formats).
        folder_name (str): Folder path within the blob container.
        file_name (str): Name of the file (without extension).
        file_format (str, optional): File format/extension. Defaults to "json".

    Returns:
        bool: True if upload successful, False otherwise.
    """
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

        logging.info(f"SQL table updated for {blog_id} - status: {status}")
        return True

    except Exception as e:
        logging.info(f"Failed to update SQL table_status: {e}")
        return False
    
# Azure Document Intelligence
#def analyze_document_to_markdown(downloaded_content: bytes) -> str:
def analyze_document_to_markdown(document: bytes) -> str:
    """
    Extract text content from a document and convert it to Markdown using Azure Document Intelligence.

    Args:
        document (bytes): Binary content of the document (PDF, DOCX, etc.).

    Returns:
        str: Extracted content in Markdown format, or empty string if extraction fails.

    Raises:
        Exception: If Document Intelligence processing fails.
    """
    try:
        credential = DefaultAzureCredential(require_envvar=True)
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
    """
    Process a document based on its file extension and extract content.

    Args:
        downloaded_content (bytes): Binary content of the downloaded file.
        extension (str): File extension (e.g., ".csv", ".pdf", ".docx").
        folder_name (str): Folder name for saving the processed output.

    Returns:
        dict: Result dictionary with keys:
            - "status": "Success" or "Error"
            - "type": File type processed (on success)
            - "content": Extracted content (on success)
            - "message": Error message (on failure)
    """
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
    """
    Process a blog document and update its status in the database.

    Args:
        file_type (str): Type of content ("document" for supported files).
        file_name (str): Name of the file to process.
        blog_id (str): Unique identifier for the blog.
        partition_key (str): Partition key for the database record.

    Returns:
        dict: Processing result with "status" ("Success" or "Error") and related details.
    """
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

# def get_blog_storage_details_from_sql(blog_id):
#     try:
#         conn = get_sql_connection()
#         cursor = conn.cursor()

#         # Assuming your table has these columns: AccountURL, FolderName, FileName
#         cursor.execute(
#             "SELECT AccountUrl FROM BlogContent WHERE BlogID = ?",
#             (blog_id,)
#         )
#         row = cursor.fetchone()
#         conn.close()

#         if row:
#             container_name="ama-blog-content"
#             account_url = row[0].strip() if row[0] else None
#             file_name ="final_context.json"

#             return container_name, file_name

#         return None, None, None

#     except Exception as e:
#         logging.error(f"Error fetching blog storage details from SQL: {str(e)}")
#         return None, None, None

def download_blob(blob_service_client: BlobServiceClient, container_name, file_name):
    """
    Download a blob from Azure Blob Storage (simplified version).

    Args:
        blob_service_client (BlobServiceClient): Azure Blob Service client instance.
        container_name (str): Name of the blob container.
        file_name (str): Path/name of the blob to download.

    Returns:
        bytes: The binary content of the downloaded blob.
    """
    blob_client = blob_service_client.get_blob_client(container=container_name, blob=file_name)
    blob_content = blob_client.download_blob().readall()
    return blob_content


def append_blog_content_to_query(query, blog_id):
    """
    Append blog content from blob storage to a query string.

    Args:
        query (str): Original query string to append content to.
        blog_id (str): Unique identifier for the blog (used as folder name).

    Returns:
        str: Query string with blog content appended, or original query if content not found.
    """
    container_name = "ama-blog-content"
    folder_name=blog_id
    file_name_final="final_context.json"
    file_name=f"{folder_name}/{file_name_final}"
    if not container_name :
        logging.warning(f"No storage details found for BlogID {folder_name}")
        return query

    blog_content = download_blob(blob_service_client, container_name,file_name)
    if not blog_content:
        logging.warning(f"Could not download blog content for BlogID {folder_name}")
        return query
    
    logging.info(f"Blog content successfully appended for BlogID {folder_name}")
    return f"{query}\n\n{blog_content}"

def append_image_content_to_query(query, image_ids):
    """
    Append image content from blob storage to a query string for multiple images.

    Args:
        query (str): Original query string to append content to.
        image_ids (list): List of image IDs to fetch and append content from.

    Returns:
        str: Query string with all image contents appended.
    """
    logging.info("Appending image contents to the query...")
    container_name = "ama-image-content"

    if not container_name:
        logging.warning("No storage details found for image IDs")
        return query

    for image_id in image_ids:
        folder_name = str(image_id)
        file_name_final = "final_content.json"
        file_name = f"{folder_name}/{file_name_final}"

        try:
            blob_content = download_blob(blob_service_client, container_name, file_name)
        except Exception as e:
            logging.error(f"Failed to download blob for ImageId {folder_name}: {e}")
            continue

        if not blob_content:
            logging.warning(f"Could not download blob content for ImageId {folder_name}")
            continue

        img_content = json_to_structured_text(blob_content)
        logging.info(f"Image content successfully appended for ImageId: {folder_name}")
        query += f"\n Content:\n{img_content}"

    return query