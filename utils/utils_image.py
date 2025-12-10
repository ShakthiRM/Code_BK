import logging
import os
import json
import re
from io import BytesIO
from datetime import datetime, timezone
from azure.storage.blob import BlobServiceClient
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
import pandas as pd
import numpy as np
import base64
from utils.utils_connections import get_sql_connection
import asyncio

#------------------
account_url = "https://capdevdmssecurestorage.blob.core.windows.net"
credential = DefaultAzureCredential(require_envvar=True)
MULTIMODAL_CONTAINER = "ama-image-content"

#------------Keys------------------------------------
from openai import AzureOpenAI
AZURE_OPENAI_ENDPOINT_CNE = "https://cap-dev-dms-cne-openai.openai.azure.com/"
AZURE_OPENAI_DEPLOYMENT = "gpt-4.1"
AZURE_OPENAI_API_VERSION = '2025-01-01-preview'
ImageContent=os.getenv("ImageContent", "ImageContent")

token_provider =get_bearer_token_provider(
            DefaultAzureCredential(require_envvar=True), 
            "https://cognitiveservices.azure.com/.default")
client = AzureOpenAI(
        azure_endpoint="https://cap-dev-dms-cne-openai.openai.azure.com/",
        azure_ad_token_provider = token_provider,
        api_version=AZURE_OPENAI_API_VERSION
    )

#-------------------------------------------------------

"""
Image Processing Utilities Module
==================================
This module provides utilities for image processing and analysis using Azure GPT-4 Vision.

Key functionalities:
- Image analysis using Azure OpenAI GPT-4 Vision model
- Blob storage operations for images (download, upload)
- SQL database operations for tracking image processing status
- Structured extraction of image content (headings, CTAs, colors, themes)
- Asynchronous image processing pipeline

Dependencies:
- Azure Blob Storage for image storage
- Azure OpenAI for GPT-4 Vision analysis
- Azure SQL Database for status tracking
"""


# Create the BlobServiceClient object
blob_service_client = BlobServiceClient(account_url, credential=credential)

def get_curr_time():
    """
    Get the current UTC timestamp.

    Returns:
        datetime: Current datetime object in UTC timezone.
    """
    # Return timezone-aware datetime in UTC
    return datetime.now(timezone.utc)

# ---------- Update SQL table ----------
def update_sql_table_image(partition_key, image_id, status, account_url, container_name, user_email, file_name, file_type, file_content,file_link, error_message=None):
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        curr_time = get_curr_time()

        # Upsert logic (insert if not exists, update if exists)
        upsert_query = f"""
        MERGE INTO {ImageContent} AS target
        USING (SELECT ? AS PartitionKey, ? AS ImageId) AS source
        ON target.PartitionKey = source.PartitionKey AND target.ImageId = source.ImageId
        WHEN MATCHED THEN 
            UPDATE SET Status=?, UpdatedTime=?, AccountUrl=?, ContainerName=?, UserEmail=?, File_Name=?, File_Type=?,file_content=?,file_link=?, ErrorMessage=?
        WHEN NOT MATCHED THEN
            INSERT (PartitionKey, ImageId, CreatedTime, UpdatedTime, Status, AccountUrl, ContainerName, UserEmail, File_Name, File_Type,file_content,file_link, ErrorMessage)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """

        values = (
            # For MATCHED
            partition_key, image_id, status, curr_time, account_url, container_name, user_email, file_name, file_type,file_content,file_link, error_message,
            # For NOT MATCHED
            partition_key, image_id, curr_time, curr_time, status, account_url, container_name, user_email, file_name, file_type,file_content,file_link, error_message
        )

        cursor.execute(upsert_query, values)
        conn.commit()
        cursor.close()
        conn.close()
        logging.info(f"SQL table updated for {image_id} - status: {status}")
    except Exception as e:
        logging.info(f" Failed to update SQL table: {e}")


#--------Download contect from blob-----------------
def download_blob(blob_service_client: BlobServiceClient, container_name: str, image_path: str):
    """
    Download an image blob from Azure Blob Storage.

    Args:
        blob_service_client (BlobServiceClient): Azure Blob Service client instance.
        container_name (str): Name of the container holding the blob.
        image_path (str): Path to the image blob within the container.

    Returns:
        bytes: Raw binary data of the downloaded image.

    Raises:
        Exception: If download fails due to network or access issues.
    """
    try:
        blob_client = blob_service_client.get_blob_client(container=container_name, blob=image_path)
        data = blob_client.download_blob().readall()
        logging.info(f"Downloaded blob: {container_name}/{image_path} ({len(data)} bytes)")
        return data
    except Exception as e:
        logging.info(f"Error downloading blob {container_name}/{image_path}: {e}")
        raise


def upload_blob_data_image(blob_service_client: BlobServiceClient, container_name: str, blob_name: str, data):
    """
    Upload image data to Azure Blob Storage.

    Args:
        blob_service_client (BlobServiceClient): Azure Blob Service client instance.
        container_name (str): Name of the target container.
        blob_name (str): Name/path for the blob in the container.
        data: Binary data to upload (bytes or file-like object).

    Returns:
        None: Blob is uploaded with overwrite enabled.
    """
    blob_client = blob_service_client.get_blob_client(container=container_name, blob=blob_name)
    
    # Upload the blob data - default blob type is BlockBlob
    blob_client.upload_blob(data, overwrite=True, blob_type="BlockBlob")


def save_to_file_image(data, folder_name, file_name, file_format="json"):
    """
    Save image analysis data to blob storage as a JSON file.

    Args:
        data: Data to save (typically dict with image analysis results).
        folder_name (str): Folder/prefix path in blob storage.
        file_name (str): Name of the file (without extension).
        file_format (str, optional): Output format. Defaults to "json".

    Returns:
        bool: True if save succeeded, False otherwise.
    """
    try:
        if file_format == "json":
            data_output = bytes(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

        upload_blob_data_image(blob_service_client=blob_service_client, container_name="ama-image-content", blob_name=f"{folder_name}/{file_name}.{file_format}", data=data_output)
        return True
    except Exception as e:
        logging.exception(f"Blob upload failed! - {folder_name}/{file_name} - {str(e)}")
        return False
    

def update_table_status_image(partition_key, image_id, status, **kwargs):
    """
    Update or insert an image processing status record in the ImageContent SQL table.

    Uses MERGE (upsert) to either update existing record or insert new one.

    Args:
        partition_key (str): Partition key for the record (typically user/tenant identifier).
        image_id (str): Unique identifier for the image.
        status (str): Current processing status (e.g., 'Processing', 'Completed', 'Failed').
        **kwargs: Additional columns to update/insert (e.g., file_content, error_message).

    Returns:
        bool: True if upsert succeeded, False otherwise.
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()

        curr_time = get_curr_time()  # datetime object
        created_time = kwargs.pop("CreatedTime", curr_time)

        # Prepare columns dynamically from kwargs
        columns = ["PartitionKey", "ImageId", "Status", "UpdatedTime", "CreatedTime"]
        values_matched = [partition_key,image_id, status, curr_time, created_time]
        values_insert = [partition_key, image_id, status, curr_time, created_time]

        for key, val in kwargs.items():
            columns.append(key)
            values_matched.append(val)
            values_insert.append(val)

        # Build column placeholders for insert
        col_placeholders = ", ".join("?" for _ in columns)
        col_names = ", ".join(columns)

        # Build SET clause for update (exclude PartitionKey, ImageId, CreatedTime)
        set_clause = ", ".join(f"{col} = ?" for col in columns if col not in ("PartitionKey", "ImageId", "CreatedTime"))
        update_values = [values_matched[columns.index(col)] for col in columns if col not in ("PartitionKey", "ImageId", "CreatedTime")]

        # Merge query for upsert
        merge_query = f"""
        MERGE INTO {ImageContent} AS target
        USING (SELECT ? AS PartitionKey, ? AS ImageId) AS source
        ON target.PartitionKey = source.PartitionKey AND target.ImageId = source.ImageId
        WHEN MATCHED THEN
            UPDATE SET {set_clause}
        WHEN NOT MATCHED THEN
            INSERT ({col_names}) VALUES ({col_placeholders});
        """

        # Execute merge
        cursor.execute(merge_query, (partition_key, image_id, *update_values, *values_insert))
        conn.commit()

        cursor.close()
        conn.close()

        logging.info(f"SQL table updated for {image_id} - status: {status}")
        return True

    except Exception as e:
        logging.info(f"Failed to update SQL table_status: {e}")
        return False
    
#------------------------------------------------------------------------





# def json_to_free_text(data, indent=0):
#     if isinstance(data, str):
#         try:
#             data = json.loads(data)
#         except json.JSONDecodeError:
#             return data  # Return raw string if not valid JSON

#     text_lines = []
#     if isinstance(data, dict):
#         for key, value in data.items():
#             if isinstance(value, (dict, list)):
#                 text_lines.append(" " * indent + f"{key.capitalize()}:")
#                 text_lines.append(json_to_free_text(value, indent + 4))
#             else:
#                 text_lines.append(" " * indent + f"{key.capitalize()}: {value}")

#     elif isinstance(data, list):
#         for i, item in enumerate(data, start=1):
#             if isinstance(item, dict):
#                 flat_parts = [f"{k.capitalize()}: {v}" for k, v in item.items()]
#                 text_lines.append(" " * indent + f"- " + ", ".join(flat_parts))
#             elif isinstance(item, list):
#                 text_lines.append(json_to_free_text(item, indent))
#             else:
#                 text_lines.append(" " * indent + f"- {item}")

#     else:
#         text_lines.append(" " * indent + str(data))

#     return "\n".join(text_lines)

def json_to_structured_text(data: bytes) -> str:
    """
    Convert JSON image analysis data to human-readable structured text.

    Parses the JSON response from image analysis and formats it into
    a readable text format with sections for heading, sub-headings,
    CTA buttons, colors, theme, style, and summary.

    Args:
        data (bytes): Raw JSON data as bytes containing image analysis results.

    Returns:
        str: Formatted text representation of the image analysis.
    """
    text = data.decode("utf-8")

    parsed = json.loads(text)

    # Get inner context (which is itself a JSON string)
    ctx = parsed.get("context")
    if isinstance(ctx, str):
        context = json.loads(ctx)
    elif isinstance(ctx, dict):
        context = ctx
    else:
        return str(parsed)  # fallback

    parts = []

    # Heading
    heading = context.get("heading", "")
    parts.append(f"Heading: {heading}\n")

    # Sub-headings
    sub_headings = context.get("sub_heading", [])
    if sub_headings:
        parts.append("Sub-headings:")
        for sh in sub_headings:
            parts.append(f"  - {sh}")
        parts.append("")

    # CTA Buttons
    ctas = context.get("cta_buttons", [])
    if ctas:
        parts.append("CTA Buttons:")
        for c in ctas:
            parts.append(f"  - {c}")
        parts.append("")

    # Product placement
    if context.get("product_placement"):
        parts.append(f"Product Placement: {context['product_placement']}\n")

    # Theme
    if context.get("theme"):
        parts.append(f"Theme: {context['theme']}\n")

    # Colors (group all under one section)
    colors = context.get("colors", [])
    if colors:
        parts.append("Colors:")
        for c in colors:
            parts.append(f"  - {c.get('color')} ({c.get('hex')}): {c.get('role')}")
        parts.append("")

    # Style
    if context.get("style_and_nature"):
        parts.append(f"Style: {context['style_and_nature']}\n")

    # Summary
    if context.get("overall_summary"):
        parts.append(f"Summary: {context['overall_summary']}")

    return "\n".join(parts)

def analyze_image(data_url: str, extension: str, folder_name: str):
    """
    Analyze an image using Azure OpenAI GPT-4 Vision model.

    Extracts structured information including headings, sub-headings,
    CTA buttons, product placement, theme, colors, style, and overall summary.

    Args:
        data_url (str): Base64 data URL of the image (format: data:image/[ext];base64,...).
        extension (str): File extension of the image (.jpg, .jpeg, .png).
        folder_name (str): Folder name used as image_id for saving results.

    Returns:
        dict: Result dictionary containing:
            - status (str): 'Success' or 'Error'
            - image_id (str): The folder_name/image identifier
            - message (str, optional): Error message if status is 'Error'
    """
    try:
        logging.info("Analysing image...")

        # Validate extension
        if extension.lower() not in [".jpg", ".jpeg", ".png"]:
            return {"status": "Error", "message": f"Unsupported image type: {extension}"}

        # Define system and user prompts

        system_prompt = (
        """
        You are an AI image analysis assistant. Your job is to examine an input image and return a detailed, 
        structured analysis. Always be precise, descriptive, and avoid speculation. If any requested information 
        is missing, return 'none' for that field. Do not include any information from previous prompts or examples.
        """
        )

        user_prompt = (
        """
        Analyze the provided image and extract the following information:
        1. Heading
        - Extract the main headline visible in the image.
        - Transcribe it exactly as shown.
        2. Sub-Heading
        - Extract any sub-headlines, taglines, or supporting text visible in the image.
        - Transcribe them exactly as shown.
        - If none are present, return "NA".
        3. Call-to-Action (CTA) Buttons
        - Identify any visible call-to-action buttons (e.g., "Buy Now", "Learn More", "Get Started").
        - Extract their text exactly as shown.
        - If no CTA buttons are present, return "NA".
        4. Product Placement
        - Describe where the product appears in the image (e.g., center foreground, top right corner) and how it is shown (e.g., close-up, in use, alongside other items).
        5. Theme of the Image
        - Identify the main theme or concept conveyed (e.g., luxury, nature, technology, minimalism).
        6. Colors
        - Identify the dominant colors in the image and explain their role in the ad’s mood, branding, or visual emphasis.
        - Include hex codes if possible.
        7. Style & Nature of the Image
        - Describe the visual style (e.g., realistic photography, digital illustration, vintage poster, minimalistic) and the overall nature or tone (e.g., bold, elegant, playful, dramatic).
        8. Overall Image Summary
        - Provide a concise, high-level overview of the image’s overall context, purpose, and emotional impact.
        - Describe the scene as a whole.
            
        Return the results in this structured JSON format:

        {
        "heading": "",
        "sub_heading": [],
        "cta_buttons": [],
        "product_placement": "",
        "theme": "",
        "colors": [
        {
        "color": "",
        "hex": "",
        "role": ""
        }
        ],
        "style_and_nature": "",
        "overall_summary": ""
        }

        Rules:
        - If any information is not present in the image, return "NA" for that field.
        - For sub_heading and cta_buttons, if multiple entries exist, return them as a list.
        """
        )



        response = client.chat.completions.create(
            model=AZURE_OPENAI_DEPLOYMENT,
            messages=[
                {"role": "system", "content": [{"type": "text", "text": system_prompt}]},
                {"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                    {"type": "text", "text": user_prompt}
                ]}
            ],
            max_tokens=2000
        )

        result_json = response.choices[0].message.content

        # # Convert to free text
        # free_text = json_to_free_text(result_json)


        result = {"status": "Success", "type": extension, "content": result_json,"image_id": folder_name}

        # Save analysis result to a file
        if result["status"] == "Success":
            logging.info("Saving the file to blob")
            save_to_file_image({"context": result["content"]}, folder_name, "final_content")

        return_res =  {"status": "Success", "image_id": folder_name}

        return return_res

    except Exception as e:
        logging.error(f"Error in analyze_image: {e}", exc_info=True)
        return {"status": "Error", "message": str(e)}


def find_image_files(container_name, image_id):
    """
    Find all image files in blob storage for a given image_id prefix.

    Searches for .jpg, .jpeg, and .png files within the specified
    image_id folder/prefix in the container.

    Args:
        container_name (str): Name of the blob container to search.
        image_id (str): Image identifier used as folder prefix.

    Returns:
        list: List of image filenames found (without path prefix).
              Returns empty list if no images found or on error.
    """
    try:
        container_client = blob_service_client.get_container_client(container_name)
        blobs = container_client.list_blobs(name_starts_with=f"{image_id}/")
        logging.info(f"Listing blobs for {image_id} in {container_name}")  
        
        image_files = []
        for blob in blobs:
            file_name = blob.name.split('/')[-1]
            if file_name.lower().endswith(('.jpg', '.jpeg', '.png')):
                image_files.append(file_name)
                logging.info(f"Found image file: {file_name}")
        
        return image_files
    except Exception as e:
        logging.error(f"Error finding files for {image_id}: {e}")
        return []

async def process_single_image_async(image_id, user_email, container_name, partition_key, file_type):
    """
    Process a single image asynchronously through the analysis pipeline.

    Downloads the image, analyzes it using GPT-4 Vision, and updates
    the SQL database with processing status throughout the workflow.

    Args:
        image_id (str): Unique identifier for the image to process.
        user_email (str): Email of the user who uploaded the image.
        container_name (str): Blob container where the image is stored.
        partition_key (str): Partition key for SQL table operations.
        file_type (str): Type of file being processed (e.g., 'image').

    Returns:
        dict: Processing result with status and image_id.

    Raises:
        ValueError: If image_id or user_email are invalid or no image files found.
        Exception: If processing fails (status updated to 'Failed' in DB).
    """
    try:
        # Validate inputs
        if not image_id or not isinstance(image_id, str):
            raise ValueError(f"image_id must be a non-empty string, got {type(image_id).__name__}: {image_id}")
        if not user_email or not isinstance(user_email, str):
            raise ValueError(f"user_email must be a non-empty string, got {type(user_email).__name__}: {user_email}")
        
        # Find image files for this specific image_id
        image_files = find_image_files(container_name, image_id)
        if not image_files:
            raise ValueError(f"No image files found for image_id: {image_id}")
        
        file_name = image_files[0]
        
        # Get event loop
        loop = asyncio.get_event_loop()
        
        # Update SQL table to show processing status
        await loop.run_in_executor(
            None,
            update_table_status_image,
            partition_key, image_id, "Processing"
        )
        
        # Process the image (download, analyze, save results)
        logging.info(f"Processing image: {image_id}")
        result = await loop.run_in_executor(
            None,
            image_status_update,
            file_type, file_name, image_id, partition_key
        )
        logging.info(f"Image processed: {image_id}")
        
        # Return simple structure for response array
        return result
        
    except Exception as e:
        logging.error(f"Error processing image {image_id}: {e}")
        # Update status to failed
        try:
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                update_table_status_image,
                partition_key, image_id, "Failed"
            )
        except:
            pass
        raise

def image_status_update(file_type, file_name, image_id, partition_key):
    """
    Process an image file and update its status in the database.

    Downloads the image, converts to base64, analyzes with GPT-4 Vision,
    and updates SQL table with final status (Completed/Failed).

    Args:
        file_type (str): Type of content ('image' for image processing).
        file_name (str): Name of the image file in blob storage.
        image_id (str): Unique identifier for the image.
        partition_key (str): Partition key for SQL table operations.

    Returns:
        dict: Result dictionary with 'status' ('Success' or 'Error')
              and 'image_id' or 'message' for errors.
    """
    try:
        update_table_status_image(partition_key, image_id, "Processing")
        logging.info(f"Processing image: {file_name}")

        if file_type == "image":
            downloaded_content = download_blob(blob_service_client, MULTIMODAL_CONTAINER, f"{image_id}/{file_name}")
            _, extension = os.path.splitext(file_name)
            base64_str = base64.b64encode(downloaded_content).decode()
            data_url = f"data:image/{extension.lstrip('.')};base64,{base64_str}"

            results = analyze_image(data_url, extension, image_id)
        else:
            results = {"status": "Error", "message": "Invalid content type"}

        if results["status"] == "Success":
            update_table_status_image(partition_key, image_id, "Completed")
        else:
            update_table_status_image(partition_key, image_id, "Failed", file_content=results.get("message", "Unknown error"))

        return results

    except Exception as e:
        logging.error(f"Error in image_status_update: {e}", exc_info=True)
        update_table_status_image(partition_key, image_id, "Failed")
        return {"status": "Error", "message": str(e)}


