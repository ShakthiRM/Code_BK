 #sudo docker build --rm -t docker-causal .
#sudo docker compose --profile all up

import azure.functions as func
import azure.durable_functions as df
import logging
import uuid
import pyodbc
import pandas as pd
import json
import os
import io
from datetime import datetime, timedelta, timezone
import asyncio
import base64
import time
import concurrent.futures
from pprint import pformat
import uuid
import json
import requests
from docx import Document
from PIL import Image
from pydantic import BaseModel, Field
# from rich.pretty import pretty_repr

from azure.storage.blob import (    
    generate_blob_sas,
    BlobSasPermissions
)

from utils.utils_app import has_valid_response
from utils.utils_blob import update_sql_table,blog_status_update,upload_blob_data,blob_service_client, DefaultAzureCredential, BlobServiceClient
from utils.utils_image import  process_single_image_async,update_sql_table_image
from utils.utils_creds import request_user_delegation_key
from utils.utils_connections import get_sql_connection
from utils.utils_db import get_impact_tracker_tasks, get_impact_submission_summary, get_unique_ama_users, get_impact_leadership, update_impact_tracker, snooze_impact_tracker, insert_initial_response, update_followup_questions, update_followup_error, get_prompt_history, get_share_session_history, insert_upload_record, update_upload_status, get_upload_record, get_user_uploads, mark_upload_deleted
from utils.utils_email import process_impact_tracker_emails
from utils.utils_chat import generate_followup_questions
from utils.utils_promptflow import promptflow_local
from utils.utils_testing import TESTING_KEYS, calculate_latency_metrics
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
    SPN_CLIENT_ID, 
    TENANT_ID, 
    SITE_ID,
    SHAREPOINT_MAIN_FOLDER,
    delete_document_from_sharepoint
)

from tests.test_data import TEST_PROMPTFLOW_PARAMS
logger = logging.getLogger(__name__)
# logging.getLogger().setLevel(logging.ERROR)

# ============================================================================
# STARTUP INITIALIZATION: Verify SentenceTransformer Model is Available
# ============================================================================
def _verify_model_availability():
    """
    Verify that the SentenceTransformer model is available at startup.
    This function runs when the function app starts and ensures the model
    is ready for the reranking component.
    
    Logs model availability status for debugging deployment issues.
    """
    try:
        from utils.utils_retrievers import get_query_fusion_reranker
        
        logger.info("[STARTUP] Verifying SentenceTransformer model availability...")
        
        # Attempt to get the reranker (this will load the model if not already loaded)
        reranker, top_n = get_query_fusion_reranker()
        
        logger.info("[STARTUP] SentenceTransformer model verified and ready!")
        logger.info(f"[STARTUP]    Model: cross-encoder/ms-marco-MiniLM-L-6-v2")
        logger.info(f"[STARTUP]    Top-N: {top_n}")
        
    except Exception as e:
        logger.warning(f"[STARTUP] Model verification failed: {str(e)}")
        logger.warning("[STARTUP]    Model will be downloaded on first request (may cause delay)")


# Run model verification at startup (non-blocking)
try:
    _verify_model_availability()
except Exception as e:
    logger.warning(f"[STARTUP] Model verification error (non-fatal): {str(e)}")

# Custom exception for LLM generation errors
class LLMGenerationError(Exception):
    """Raised when LLM returns an error response"""
    def __init__(self, message, llm_logs=None, aoai_endpoint=None, retriever_type=None, params=None):
        super().__init__(message)
        self.llm_logs = llm_logs
        self.aoai_endpoint = aoai_endpoint
        self.retriever_type = retriever_type
        self.params = params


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


MULTIMODAL_CONTAINER="ama-blog-content"
# DOCUMENTINTELLIGENCE_ENDPOINT="https://cap-dev-dms-di.cognitiveservices.azure.com/"
# account_url = "https://capdevdmssecurestorage.blob.core.windows.net"

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

# Register blueprints (modular endpoints)
from blueprints.bp_sidebar import bp_sidebar
app.register_functions(bp_sidebar)

#SQL TABLES
OverallFeedback = os.getenv("OverallFeedback", "OverallFeedback")
BlogContent= os.getenv("BlogContent", "BlogContent")
GAI_Responses= os.getenv("GAI_Responses", "GAI_Responses")
ImageContent=os.getenv("ImageContent", "ImageContent")
PersonaListGet=os.getenv("PersonaListGet", "PersonaListGet")
PromptHistoryTitle=os.getenv("PromptHistoryTitle", "PromptHistoryTitle")
PromptTable=os.getenv("PromptTable","PromptTable")
ShareChatSessionMapping=os.getenv("ShareChatSessionMapping","ShareChatSessionMapping")
UserAccessEmail=os.getenv("UserAccessEmail","UserAccessEmail")
allowed_subaudiences = os.getenv("allowed_subaudiences","allowed_subaudiences")
SITE_ID = os.getenv("SITE_ID")

trigger_impact_intercept = os.getenv("trigger_impact_intercept","0")

#######

@app.route(route="test")
def test(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Python HTTP trigger function processed a request.')

    name = req.params.get('name')
    if not name:
        try:
            req_body = req.get_json()
        except ValueError:
            pass
        else:
            name = req_body.get('name')

    if name:
        return func.HttpResponse(f"Hello, {name}. This HTTP triggered function executed successfully.")
    else:
        return func.HttpResponse(
             "This HTTP triggered function executed successfully. Pass a name in the query string or in the request body for a personalized response.",
             status_code=200
        )
    
@app.function_name(name="FetchPrompts")
@app.route(route="fetch_prompts", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def fetch_all_prompts(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves and groups available prompt tiles with role-based access control.
    
    Args:
        req (func.HttpRequest): HTTP GET request object.
            Query Parameters:
                - user_email (str, required): User's email address for access control filtering.
    
    Request:
        Method: GET
        URL: /api/fetch_prompts?user_email=<user_email>
        
    Response:
        Success (HTTP 200):
        {
            "Marketing Workbook": [
                {
                    "id": "prompt_001",
                    "title": "Content Generation",
                    "prompt": "<html><body>Prompt content...</body></html>",
                    "order": 1,
                    "group": "Marketing"
                }
            ],
            "Development": [
                {
                    "id": "prompt_002", 
                    "title": "Code Review",
                    "prompt": "<html><body>Prompt content...</body></html>",
                    "order": 2,
                    "group": "Development"
                }
            ]
        }
        
        Error (HTTP 500):
        {
            "error": "SQL fetch failed: Connection timeout"
        }
    """
    try:
        user_email = req.params.get("user_email", "").lower().strip()
        conn = get_sql_connection()
        cursor = conn.cursor()

        # Step 1: Query allowed emails
        sql_query_allowed_emails = f"SELECT user_email FROM {UserAccessEmail}"
        cursor.execute(sql_query_allowed_emails)
        rows_allowed_emails = cursor.fetchall()
        allowed_emails = [row[0].lower().strip() for row in rows_allowed_emails]    
        sql_query = f"SELECT ID, TileName, Task, Prompt_HTML, [Order],[Group] FROM {PromptTable}"
        cursor.execute(sql_query)
        rows = cursor.fetchall()
        # user_email_blog = [
        #     "v-sabirami@microsoft.com",
        #     "v-pgatiyala@microsoft.com",
        #     "v-senallappa@microsoft.com",
        #     "v-arymittal@microsoft.com",
        #     "v-jshubham@microsoft.com",
        #     "v-sanjuyadav@microsoft.com",
        #     "v-mkarthika@microsoft.com",
        #     "v-kmosha@microsoft.com",
        #     "v-kmosha@microsoft.com",
        #     "Romani.Patel@microsoft.com",
        #     "ropate@microsoft.com",
        #     "v-shaikso@microsoft.com",
        #     "v-bikkasanir@microsoft.com",
        #     "v-rishavraj@microsoft.com",
        #     "v-harithash@microsoft.com",
        #     "v-dharsans@microsoft.com"
        # ]
        user_email_image = [
            "v-sabirami@microsoft.com",
            "v-pgatiyala@microsoft.com",
            "v-senallappa@microsoft.com",
            "v-arymittal@microsoft.com",
            "v-jshubham@microsoft.com",
            "v-sanjuyadav@microsoft.com",
            "v-mkarthika@microsoft.com",
            "v-kmosha@microsoft.com",
        ]

        # Step 3: Format results
        grouped_result = {}
        for row in rows:
            task_name = row[2].strip()
            tile = row[1]  # TileName
            if task_name == "Blank Workbook" and user_email not in allowed_emails:
                continue
            # if task_name == "Blog Review & Refine" and user_email not in user_email_blog:
            #     continue
            if task_name == "Image" and user_email not in user_email_image:
                continue
           
            item = {
                "id": row[0],
                "title": row[2],
                "prompt": row[3],
                "order": row[4],
                "group":row[5]
            }

            if tile not in grouped_result:
                grouped_result[tile] = []
            grouped_result[tile].append(item)

        # Step 4: Clean up and return
        cursor.close()
        conn.close()

        return func.HttpResponse(
            json.dumps(grouped_result, ensure_ascii=False),
            status_code=200,
            mimetype="application/json"
        )

    except Exception as e:
        logging.error(f"SQL fetch error: {str(e)}")
        return func.HttpResponse(
            json.dumps({"error": f"SQL fetch failed: {str(e)}"}),
            status_code=500,
            mimetype="application/json"
        )
    

@app.function_name(name="get_audience_details")
@app.route(route="get_audience_details", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def get_audience_details(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves and groups audience/persona data with hierarchical organization and role-based access control.
    
    Args:
        req (func.HttpRequest): HTTP GET request object.
            - user_email (str, required): User's email address for access control and Policy Insiders filtering.
    
    Request:
        GET /api/get_audience_details?user_email=<user_email>
        Body: None
    
    Response:
        HTTP 200:
            [
                {
                    "id": "string",
                    "title": "string",
                    "description": "string",
                    "subAudiences": [
                        {"id": "string", "title": "string", "description": "string", "order": "int"}
                    ]
                }
            ]
    
    Error:
        HTTP 500: {"error": "Failed to retrieve or process audience details.", "details": "<error_message>"}
    """
    try:
        user_email = req.params.get("user_email", "").lower().strip()
        conn = get_sql_connection()
        cursor = conn.cursor()

        # Step 1: Query allowed emails
        sql_query_allowed_emails = f"SELECT user_email FROM {UserAccessEmail}"
        cursor.execute(sql_query_allowed_emails)
        rows_allowed_emails = cursor.fetchall()

        allowed_emails =[row[0].lower().strip() for row in rows_allowed_emails]
        columns_to_fetch = [
            "AudienceType",
            "CustomerType",
            "SubAudience",
            "RowKey",
            "Audience_Description",
            "audienceOrder",
            "audience_id"
        ]
        columns_str = ", ".join(columns_to_fetch)
        query = f"SELECT {columns_str} FROM {PersonaListGet}"
        logging.info(f"Executing SQL query: {query}")
        cursor.execute(query)
        rows = cursor.fetchall()
        column_names = [column[0] for column in cursor.description]
        data = [dict(zip(column_names, row)) for row in rows]
        logging.info(f"Fetched {len(data)} rows from {PersonaListGet}")
        df = pd.DataFrame(data)
        if 'SubAudience' not in df.columns:
            df['SubAudience'] = ""
        if 'Audience_Description' not in df.columns:
            df['Audience_Description'] = ""
        if 'audienceOrder' not in df.columns:
            df['audienceOrder'] = ""

        df = df.dropna(subset=["AudienceType", "CustomerType"])

        # allowed_combinations = {
        #     "AI Sentiment": ["AI Optimist", "AI Neutral", "AI Pessimist"],
        #     "BDM": ["BDM"],
        #     "Developers": ["Developers Overall", "AI Developer", "Developer Decision Maker", "Enterprise Developer", "ISV/SDC Developer"],
        #     "Gaming": ["General Gamers", "Xbox Gamers"],
        #     "Individual Buyers": ["Ambitious Iworker","Self-Employed Professional"],
        #     "ITDM": ["ITDM"],
        #     "iWorker":["iWorker"],
        #     "Microsoft 365 Consumer": ["Microsoft 365 Consumer"],
        #     "Policy Insiders": ["EU Total", "US Democrat", "US Republican", "US Total"],
        #     "Security Decision Maker": ["Security Decision Maker", "CISO", "C - 1", "Other C-Suite", "Risk and Privacy DM"],
        #     "SMB": ["SMB Overall", "Very Small Market", "Mid Market", "Upper Mid Market"],
        #     "Windows Replacers": ["Windows Replacers Overall", "Prosumers", "Gamers", "Creators"]
        # }
        try:
            allowed_combinations = json.loads(allowed_subaudiences)
        except json.JSONDecodeError as e:
            logging.error(f"Invalid JSON format for allowed_subaudiences: {str(e)}")
            allowed_combinations = {}

        filter_mask = df.apply(
            lambda row: (
                (
                    row["AudienceType"] == "SMB"
                    and row["CustomerType"] in allowed_combinations.get("SMB", [])
                    and row.get("SubAudience", "") == "Overall"
                )
                or (
                    row["AudienceType"] == "BDM"
                    and row.get("SubAudience", "") == "Overall"
                )
                or (
                    row["AudienceType"] in allowed_combinations
                    and row["CustomerType"] in allowed_combinations[row["AudienceType"]]
                    and row["AudienceType"] not in ["SMB", "BDM"]
                )
            ),
            axis=1
        )
        df = df[filter_mask]
        logging.info(f"Filtered DataFrame has {len(df)} rows after applying logic.")


        grouped_output = []
        for audience_type, group in df.groupby("AudienceType"):
                    
            if audience_type == "Policy Insiders" and user_email not in allowed_emails:
                continue 

            subaudiences = []
            if "audienceOrder" in group.columns:
                try:
                    group['audienceOrder'] = pd.to_numeric(group['audienceOrder'], errors='coerce')
                    group_sorted = group.sort_values(by="audienceOrder", ascending=True)
                except Exception as e:
                    logging.warning(f"Could not convert 'audienceOrder' to numeric for sorting: {e}")
                    group_sorted = group 
            else:
                group_sorted = group
            
            for _, row in group_sorted.iterrows():
                subaudiences.append({
                    "id": row.get("RowKey", ""),
                    "title": row.get("CustomerType", ""),
                    "description": row.get("Audience_Description", ""),
                    "order": row.get("audienceOrder", "")
                })

            audience_description = group["Audience_Description"].iloc[0] if "Audience_Description" in group.columns and not group["Audience_Description"].empty else ""
            audienceid = group["audience_id"].iloc[0] if "Audience_Description" in group.columns and not group["audience_id"].empty else ""
            audience_obj = {
                #"id": audience_type.lower().replace(" ", "-"),
                "id":audienceid,
                "title": audience_type,
                "description": audience_description,
                "subAudiences": subaudiences
            }
            grouped_output.append(audience_obj)
        
        logging.info(f"Generated grouped output for {len(grouped_output)} audience types.")

        return func.HttpResponse(
            json.dumps(grouped_output, ensure_ascii=False),
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("An error occurred in get_audience_details:")
        return func.HttpResponse(
            json.dumps({"error": "Failed to retrieve or process audience details.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        logging.info("SQL connection and cursor closed.")


@app.function_name(name="prompthistory")
@app.route(route="prompthistory", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def prompthistory(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves conversation history for specific chat sessions.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address.
            - chat_session_id (str, optional): Specific chat session ID to retrieve history for.
    
    Request:
        POST /api/prompthistory
        Headers: x-functions-key (required), Content-Type: application/json
        Body: 
        {
            "parameters": {
                "user_email": "string",
                "chat_session_id": "string"
            }
        }
    
    Response:
        HTTP 200:
            [
                {
                    "chat_session_id": "string",
                    "row_key": "string",
                    "user_query": "string",
                    "response": "string",
                    "timestamp": "string",
                    "audience_selected": "string",
                    "task_type": "string"
                }
            ]
    
    Error:
        HTTP 400: {"error": "User email is required"} | {"error": "Invalid JSON format in request body."} | {"error": "Missing required parameter in request: <param>"}
        HTTP 404: {"error": "<not_found_message>"}
        HTTP 500: {"error": "Database query failed.", "details": "<error_message>"} | {"error": "Something went wrong.", "details": "<error_message>"}
    """
    
    logging.info('Python HTTP trigger function processed a request for Prompt History from AAV2.')

    try:
        req_json = req.get_json()
        parameters = req_json["parameters"]
        
        user_name = parameters.get('user_email')
        user_email = user_name 
        chat_session_id = parameters.get('chat_session_id')

        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email  is required"}),
                mimetype="application/json",
                status_code=400
            )
        
        # Fetch prompt history from database using utility function
        final_output = get_prompt_history(user_email, chat_session_id)
        
        output_str = json.dumps(final_output, ensure_ascii=False)

        logging.info("Successfully processed and generated prompt history output.")
        logging.debug(f"Output JSON (first 500 chars): {output_str[:500]}...")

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
    except KeyError as e:
        logging.error(f"Missing parameter in request: {e}")
        return func.HttpResponse(
            json.dumps({"error": f"Missing required parameter in request: {e}"}),
            mimetype="application/json",
            status_code=400
        )
    except ValueError as ve:
        logging.error(f"No data found: {ve}")
        return func.HttpResponse(
            json.dumps({"error": str(ve)}),
            mimetype="application/json",
            status_code=404
        )
    except pyodbc.Error as db_err:
        logging.exception(f"Database error occurred: {db_err}")
        return func.HttpResponse(
            json.dumps({"error": "Database query failed.", "details": str(db_err)}),
            mimetype="application/json",
            status_code=500
        )
    except Exception as e:
        logging.exception("An unexpected error occurred in main function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )

@app.function_name(name="OverallFeedback")
@app.route(route="OverallFeedback", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def overall_feedback_sql(req: func.HttpRequest) -> func.HttpResponse:
    """
    Stores user session feedback and ratings in the database.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address.
            - session_feedback (str, optional): User's textual feedback about the session.
            - feedback_rating (int, optional): Numeric rating for the session (e.g., 1-5).
    
    Request:
        POST /api/OverallFeedback
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "user_email": "string",
                "session_feedback": "string",
                "feedback_rating": int
            }
        }
    
    Response:
        HTTP 200:
            {
                "status": "success",
                "message": "Feedback inserted for User: <user_email>"
            }
    
    Error:
        HTTP 400: "Missing 'User_Email' in request."
        HTTP 500: {"status": "error", "message": "Exception occurred: <error_message>"}
    """
    try:
        # Parse input JSON
        req_json = req.get_json()
        params = req_json.get("parameters", {})
        user_email=params.get("user_email")
        session_feedback = params.get("session_feedback")    
        feedback_rating= params.get("feedback_rating")   

        if user_email is None:
            return func.HttpResponse(
                "Missing 'User_Email' in request.",
                status_code=400
            )

        # Connect to Azure SQL
        conn = get_sql_connection()
        cursor = conn.cursor()

        insert_query = f"""
            INSERT INTO {OverallFeedback} (
             User_Email, Session_Time, Session_Feedback, Feedback_Rating
            ) VALUES (?, ?, ?, ?)
            """
        cursor.execute(insert_query, (
            user_email,datetime.now(timezone.utc),session_feedback,feedback_rating
        ))
        conn.commit()

        cursor.close()
        conn.close()
        output = {
            "status": "success",
            "message": f"Feedback inserted for User: {user_email}"
        }
        return func.HttpResponse(
            body=json.dumps(output),
            status_code=200,
            mimetype="application/json"
        )


    except Exception as e:
        logging.exception("Error in OverallFeedback")

        if 'cursor' in locals() and cursor:
            cursor.close()
        if 'conn' in locals() and conn:
            conn.close()

        error_output = {
            "status": "error",
            "message": f"Exception occurred: {str(e)}"
        }

        return func.HttpResponse(
            body=json.dumps(error_output),
            status_code=500,
            mimetype="application/json"
        )


@app.function_name(name="FeedbackUpdate")
@app.route(route="FeedbackUpdate", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def update_feedback_sql(req: func.HttpRequest) -> func.HttpResponse:
    """
    Updates like/dislike feedback for AI responses with toggle and multi-audience support.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - chat_session_id (str, required): The chat session identifier.
            - row_key (str, required): The unique row key of the response to update.
            - feedback (str, required): Feedback value - "like" or "dislike".
            - audience_row_key (str, optional): Audience identifier for multi-audience responses.
    
    Request:
        POST /api/FeedbackUpdate
        Content-Type: application/json
        {
            "parameters": {
                "chat_session_id": "string",
                "row_key": "string",
                "feedback": "string",
                "audience_row_key": "string"
            }
        }
    
    Response:
        HTTP 200: "Successfully updated feedback for RowKey=<row_key>, ChatSessionID=<chat_session_id>, audience_row_key=<audience_row_key>"
    
    Error:
        HTTP 400: "Missing 'row_key', 'feedback', or 'chat_session_id' in request." | "Invalid audience_row_key(s)..." | "Invalid or missing audience_row_key..."
        HTTP 404: "No record found with RowKey = <row_key> or ChatSessionID = <chat_session_id>"
        HTTP 500: "Error updating feedback: <error_message>"
    """
    try:
        # Parse input JSON
        req_json = req.get_json()
        params = req_json.get("parameters", {})
        chat_session_id = params.get("chat_session_id")
        row_key = params.get("row_key")
        audience_row_key = params.get("audience_row_key")
        feedback = params.get("feedback")  # expected: "like" / "dislike"

        if not row_key or feedback is None or not chat_session_id:
            return func.HttpResponse(
                "Missing 'row_key', 'feedback', or 'chat_session_id' in request.",
                status_code=400
            )

        conn = get_sql_connection()
        cursor = conn.cursor()

        # Fetch audience_row_key and Feedback from DB
        select_query = f"""
            SELECT audience_row_key, Feedback 
            FROM {GAI_Responses}
            WHERE RowKey = ? AND ChatSessionID = ?
        """
        cursor.execute(select_query, (row_key, chat_session_id))
        result = cursor.fetchone()

        if not result:
            cursor.close()
            conn.close()
            return func.HttpResponse(
                f"No record found with RowKey = {row_key} or ChatSessionID = {chat_session_id}",
                status_code=404
            )

        db_audience_row_key_str, current_feedback = result
        is_multi_audience = ";" in (db_audience_row_key_str or "")

        updated_feedback = None  # initialize

        # --- CASE 3: Combined audience feedback (e.g., "A001;A002") ---
        if is_multi_audience and ";" in (audience_row_key or ""):
            all_db_keys = [k.strip() for k in db_audience_row_key_str.split(";") if k.strip()]
            target_keys = [k.strip() for k in audience_row_key.split(";") if k.strip()]

            # Validate: ensure all target keys exist
            invalid_keys = [k for k in target_keys if k not in all_db_keys]
            if invalid_keys:
                cursor.close()
                conn.close()
                return func.HttpResponse(
                    f"Invalid audience_row_key(s): {invalid_keys}. Valid options: {all_db_keys}",
                    status_code=400
                )

            # Parse current feedback dict (if exists)
            feedback_dict = {}
            if current_feedback and current_feedback.strip().startswith("{"):
                try:
                    feedback_dict = json.loads(current_feedback)
                except json.JSONDecodeError:
                    feedback_dict = {}

            # Apply feedback toggle for all target keys
            for key in target_keys:
                existing_fb = feedback_dict.get(key, "").lower()
                if existing_fb == feedback.lower():
                    feedback_dict[key] = ""  # toggle off
                else:
                    feedback_dict[key] = feedback

            updated_feedback = json.dumps(feedback_dict, ensure_ascii=False)

        # --- CASE 2: Multi-audience feedback (single key) ---
        elif is_multi_audience:
            audience_keys = [k.strip() for k in db_audience_row_key_str.split(";") if k.strip()]
            if not audience_row_key or audience_row_key not in audience_keys:
                cursor.close()
                conn.close()
                return func.HttpResponse(
                    f"Invalid or missing audience_row_key. Must be one of {audience_keys}",
                    status_code=400
                )

            feedback_dict = {}
            if current_feedback and current_feedback.strip().startswith("{"):
                try:
                    feedback_dict = json.loads(current_feedback)
                except json.JSONDecodeError:
                    feedback_dict = {}

            existing_fb = feedback_dict.get(audience_row_key, "").lower()
            if existing_fb == feedback.lower():
                feedback_dict[audience_row_key] = ""
            else:
                feedback_dict[audience_row_key] = feedback

            updated_feedback = json.dumps(feedback_dict, ensure_ascii=False)

        # --- CASE 1: Single audience feedback ---
        else:
            existing_feedback = (current_feedback or "").lower()
            if existing_feedback == feedback.lower():
                updated_feedback = ""  # toggle off
            else:
                updated_feedback = feedback

        # --- Update DB ---
        update_query = f"""
            UPDATE {GAI_Responses}
            SET Feedback = ?
            WHERE RowKey = ? AND ChatSessionID = ?
        """
        cursor.execute(update_query, (updated_feedback, row_key, chat_session_id))
        conn.commit()

        cursor.close()
        conn.close()

        logging.info(
            f"Feedback updated for RowKey={row_key}, ChatSessionID={chat_session_id}, audience_row_key={audience_row_key or 'single'}, final_feedback={updated_feedback}"
        )

        return func.HttpResponse(
            f"Successfully updated feedback for RowKey={row_key}, ChatSessionID={chat_session_id}, audience_row_key={audience_row_key or 'single'}",
            status_code=200
        )

    except Exception as e:
        logging.error(f"Error updating feedback: {str(e)}")
        return func.HttpResponse(
            f"Error updating feedback: {str(e)}",
            status_code=500
        )

@app.function_name(name="MyTask")
@app.route(route="MyTask", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)   
def MyTask(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves a list of user's chat session tasks with titles and audience information.
    
    Args:
        req (func.HttpRequest): HTTP GET request object.
            - user_email (str, required): User's email address to filter tasks.
    
    Request:
        GET /api/MyTask?user_email=<user_email>
        Headers: x-functions-key (required)
        Body: None
    
    Response:
        HTTP 200:
            [
                {
                    "chat_session_id": "string",
                    "title": "string",
                    "time_date": "string"
                }
            ]
    
    Error:
        HTTP 400: "Missing required query parameter: user_email"
        HTTP 500: {"error": "<error_message>"}
    """
    try:
        user_email = req.params.get("user_email")
        if not user_email:
            return func.HttpResponse(
                "Missing required query parameter: user_email",
                status_code=400
            )
        conn = get_sql_connection()
        cursor = conn.cursor()

        columns_to_fetch = [
            "p.ChatSessionID",
            "p.Title",
            "p.TimeDate",
            "g.audience_selected"
        ]
        columns_str = ", ".join(columns_to_fetch)
        query = f"""
            SELECT DISTINCT {columns_str}
            FROM {PromptHistoryTitle} p
            INNER JOIN {GAI_Responses} g on p.ChatSessionID=g.ChatSessionID
            WHERE UserEmail = ?
            ORDER BY TimeDate DESC
        """ 

        cursor.execute(query, user_email)
        rows = cursor.fetchall()

        result = [
            {
                "chat_session_id": row[0],
                "title": f"{row[1]} - {row[3]}",
                "time_date": row[2]
            }
            for row in rows
        ]

        return func.HttpResponse(
            json.dumps(result, default=str), 
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("Error fetching My Task")
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            mimetype="application/json",
            status_code=500
        )

@app.function_name(name="share_session_id_mapping")
@app.route(route="share_session_id_mapping", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)   
def share_session_id_mapping(req: func.HttpRequest) -> func.HttpResponse:
    """
    Creates a mapping between share session ID and chat session for enabling conversation sharing.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address.
            - share_session_id (str, required): Unique identifier for the shared session.
            - chat_session_id (str, required): Original chat session identifier.
            - row_key (str, required): Row key up to which conversation should be shared.
            - audience_row_key (str, optional): Audience identifier for multi-audience responses.
    
    Request:
        POST /api/share_session_id_mapping
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "user_email": "string",
                "share_session_id": "string",
                "chat_session_id": "string",
                "row_key": "string",
                "audience_row_key": "string"
            }
        }
    
    Response:
        HTTP 200:
            {
                "status": "success",
                "message": "Share session ID <share_session_id> mapped to chat session ID <chat_session_id> for user <user_email>."
            }
    
    Error:
        HTTP 400: {"error": "Invalid JSON format in request body."} | {"error": "Missing required parameter in request: <param>"}
        HTTP 500: {"error": "Database query failed.", "details": "<error_message>"} | {"error": "Something went wrong.", "details": "<error_message>"}
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()

        req_json = req.get_json()
        parameters = req_json["parameters"]
        
        user_email = parameters['user_email']
        share_session_id = parameters['share_session_id']
        chat_session_id = parameters['chat_session_id']
        row_key = parameters['row_key']
        audience_row_key = parameters.get('audience_row_key')

        insert_query = f"""
            WITH NumberedResults AS (  
                SELECT   
                    ChatSessionID,   
                    RowKey,   
                    ? as ShareSessionID,
                    user_email,  
                    ? as audience_row_key,
                    ROW_NUMBER() OVER (ORDER BY start_time ASC) as RowNum  
                FROM {GAI_Responses}
                WHERE ChatSessionID = ? 
                AND user_email = ?
            )  

            INSERT INTO {ShareChatSessionMapping} (
            ChatSessionID, RowKey, ShareSessionID, user_email,audience_row_key
            )
            SELECT ChatSessionID, RowKey, ShareSessionID, user_email, audience_row_key
            FROM NumberedResults  
            WHERE RowNum <= (SELECT RowNum FROM NumberedResults WHERE RowKey = ?)  
            """
        cursor.execute(insert_query, (
            share_session_id, audience_row_key,chat_session_id, user_email, row_key
        ))
        conn.commit()

        return func.HttpResponse(
            json.dumps({"status": "success", "message": f"Share session ID {share_session_id} mapped to chat session ID {chat_session_id} for user {user_email}."}),
            mimetype="application/json",
            status_code=200
        )

    except json.JSONDecodeError as e:
        logging.error(f"Invalid JSON in request body: {str(e)}")
        return func.HttpResponse(
            json.dumps({"error": "Invalid JSON format in request body."}),
            mimetype="application/json",
            status_code=400
        )
    except KeyError as e:
        logging.error(f"Missing parameter in request: {e}")
        return func.HttpResponse(
            json.dumps({"error": f"Missing required parameter in request: {str(e)}"}),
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
        logging.exception("An unexpected error occurred in main function.")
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
        logging.info("SQL connection and cursor closed for share_session_id_mapping function.")


@app.function_name(name="share_session_history")
@app.route(route="share_session_history", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def share_session_history(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves shared conversation history for a given share session ID.
    
    Args:
        req (func.HttpRequest): HTTP GET request object.
            - share_session_id (str, required): The unique share session identifier.
    
    Request:
        GET /api/share_session_history?share_session_id=<share_session_id>
        Headers: x-functions-key (required)
        Body: None
    
    Response:
        HTTP 200:
            [
                {
                    "row_key": "string",
                    "user_query": "string",
                    "response": "string",
                    "timestamp": "string",
                    "audience_selected": "string",
                    "task_type": "string"
                }
            ]
    
    Error:
        HTTP 400: {"error": "share_session_id is required in the request parameters."}
        HTTP 404: {"error": "No audience_row_key found for share_session_id: <share_session_id>"}
        HTTP 500: {"error": "Something went wrong.", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request for Share Session History.')

    try:
        share_session_id = req.params.get("share_session_id")

        if not share_session_id:
            return func.HttpResponse(
                json.dumps({"error": "share_session_id is required in the request parameters."}),
                mimetype="application/json",
                status_code=400
            )
        conn = get_sql_connection()
        cursor = conn.cursor()
        cursor.execute(f"SELECT audience_row_key FROM {ShareChatSessionMapping} WHERE ShareSessionID = ?", (share_session_id,))
        result = cursor.fetchone()

        if not result or not result[0]:
            return func.HttpResponse(
                json.dumps({"error": f"No audience_row_key found for share_session_id: {share_session_id}"}),
                mimetype="application/json",
                status_code=404
            )

        audience_row_key = result[0].strip()

        # ✅ Fetch the main share session history (will handle multi/single audience)
        final_output = get_share_session_history(share_session_id, audience_row_key)

        output_str = json.dumps(final_output, ensure_ascii=False)
        logging.info("Successfully processed and generated filtered share session history output.")

        return func.HttpResponse(
            output_str,
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("An unexpected error occurred in share_session_history function.")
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
       
@app.function_name(name="promptflow")
@app.route(route="promptflow", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def promptflow(req: func.HttpRequest) -> func.HttpResponse:
    """
    Main AI processing endpoint that handles user queries and generates audience-specific responses.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address.
            - chat_session_id (str, required): Unique chat session identifier.
            - query (str, required): User's question or prompt.
            - audience_selected (str, required): Target audience name.
            - audience_row_key (str, required): Audience identifier from database.
            - task_type (str, required): Type of task (e.g., "Content Generation").
            - conversation (str, optional): Previous conversation context.
            - prompt_version (int, optional): Version of prompt template to use.
    
    Request:
        POST /api/promptflow
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "user_email": "string",
                "chat_session_id": "string",
                "query": "string",
                "audience_selected": "string",
                "audience_row_key": "string",
                "task_type": "string",
                "conversation": "string",
                "prompt_version": int
            }
        }
    
    Response:
        HTTP 200:
            {
                "status": "success",
                "row_key": "string",
                "chat_session_id": "string",
                "reply": "string",
                "reply_unformatted": "string",
                "audience_selected": "string",
                "generated_title": "string",
                "followup_questions": ["string"]
            }
    
    Error:
        HTTP 400/500: {"status": "error", "error": "<error_description>", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request.')

    output, status_code = promptflow_local(test_num=None, req=req)
    
    # TODO: [USER REVIEW REQUIRED] Check if response is valid, return 500 if all responses are invalid
    if status_code == 200 and not has_valid_response(output.get('responses', [])):
        logging.warning(f"[INVALID RESPONSE] All LLM responses are invalid, returning 500")
        status_code = int(os.getenv("error_status_code", "500"))
    
    filtered_output = dict(filter(lambda item: item[0] not in TESTING_KEYS, output.items()))

    return func.HttpResponse(
        body=json.dumps(filtered_output),
        status_code=status_code,
        mimetype="application/json"
    )

@app.function_name(name="generate_followup")
@app.route(route="generate_followup", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def generate_followup_endpoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Generates follow-up questions for an existing AI response on-demand.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - row_key (str, required): Unique row key of the response to generate follow-ups for.
            - chat_session_id (str, required): Chat session identifier.
            - user_email (str, required): User's email address.
            - query (str, required): Original user query.
            - response_unformatted (str, required): Unformatted AI response text.
            - audience_selected (str, required): Target audience name.
            - task_type (str, required): Type of task (e.g., "Content Generation").
            - conversation (str, optional): Previous conversation context.
            - audience_row_key (str, required): Audience identifier from database.
            - prompt_version (int, optional): Version of prompt template (default: 1).
    
    Request:
        POST /api/generate_followup
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "row_key": "string",
                "chat_session_id": "string",
                "user_email": "string",
                "query": "string",
                "response_unformatted": "string",
                "audience_selected": "string",
                "task_type": "string",
                "conversation": "string",
                "audience_row_key": "string",
                "prompt_version": int
            }
        }
    
    Response:
        HTTP 200:
            {
                "status": "success",
                "row_key": "string",
                "chat_session_id": "string",
                "generated_title": "string",
                "followup_questions": ["string"],
                "llm_logs": {}
            }
    
    Error:
        HTTP 400: {"error": "Missing required field(s): <fields>"} | {"error": "Invalid JSON format in request body."} | {"error": "Missing required parameter: <param>"}
        HTTP 500: {"error": "RowKey not found", "details": "<error>", "message": "The specified response does not exist in the database"} | {"error": "Failed to generate follow-up questions", "details": "<error>"}
    """
    logging.info('Generate follow-up questions endpoint called.')

    try:
        req_json = req.get_json()
        parameters = req_json.get("parameters", {})

        # Validate required fields
        required_fields = [
            "row_key", "chat_session_id", "user_email", "query", "response_unformatted",
            "audience_selected", "task_type",
            "audience_row_key"
        ]

        missing_fields = [field for field in required_fields if not parameters.get(field)]
        if missing_fields:
            return func.HttpResponse(
                json.dumps({"error": f"Missing required field(s): {', '.join(missing_fields)}"}),
                mimetype="application/json",
                status_code=400
            )

        # Extract parameters
        row_key = parameters["row_key"]
        chat_session_id = parameters["chat_session_id"]
        user_email = parameters["user_email"]
        query = parameters["query"]
        response_unformatted = parameters["response_unformatted"]
        audience_selected = parameters["audience_selected"]
        task_type = parameters["task_type"]
        conversation = parameters["conversation"]

        audience_row_key = parameters["audience_row_key"]
        prompt_version = int(parameters.get("prompt_version", 1))

        logging.info(f"Generating follow-ups for row_key: {row_key}, chat_session_id: {chat_session_id}")

        # Generate follow-up questions using existing function
        generated_title, followup_questions, followup_llm_logs = generate_followup_questions(
            query=query,
            audiences_list=[{"audience_selected": audience_selected, "audience_row_key": audience_row_key}], 
            formatted_responses=[{"reply_unformatted": response_unformatted}],
            task_type=task_type,
            conversation=conversation,
            prompt_version=prompt_version
        )

        # Update database with follow-up questions and logs
        update_followup_questions(
            row_key=row_key,
            chat_session_id=chat_session_id,
            user_email=user_email,
            followup_questions=followup_questions,
            generated_title=generated_title,
            followup_llm_logs=followup_llm_logs
        )

        # Return response
        output = {
            "status": "success",
            "row_key": row_key,
            "chat_session_id": chat_session_id,
            "generated_title": generated_title,
            "followup_questions": followup_questions,
            "llm_logs": followup_llm_logs
        }

        return func.HttpResponse(
            body=json.dumps(output),
            status_code=200,
            mimetype="application/json"
        )

    except json.JSONDecodeError as e:
        logging.error(f"Invalid JSON in request body: {e}")
        return func.HttpResponse(
            json.dumps({"error": "Invalid JSON format in request body."}),
            mimetype="application/json",
            status_code=400
        )
    except KeyError as e:
        logging.error(f"Missing parameter in request: {e}")
        return func.HttpResponse(
            json.dumps({"error": f"Missing required parameter: {str(e)}"}),
            mimetype="application/json",
            status_code=400
        )
    except ValueError as ve:
        # Handle missing RowKey specifically
        logging.error(f"RowKey not found: {ve}")
        return func.HttpResponse(
            json.dumps({
                "error": "RowKey not found",
                "details": str(ve),
                "message": "The specified response does not exist in the database"
            }),
            mimetype="application/json",
            status_code=500  # Return 500 as requested
        )
    except Exception as e:
        logging.exception("Error in generate_followup endpoint")

        # Try to save error to database
        try:
            req_json = req.get_json()
            parameters = req_json.get("parameters", {})
            row_key = parameters.get("row_key")

            if row_key:
                error_llm_logs = {
                    "status": "error",
                    "error_message": str(e),
                    "error_type": type(e).__name__,
                    "timestamp": datetime.utcnow().isoformat()
                }
                update_followup_error(row_key, str(e), error_llm_logs)
                logging.info(f"Error saved to database for RowKey: {row_key}")
        except Exception as db_error:
            logging.error(f"Failed to save error to database: {db_error}")

        return func.HttpResponse(
            json.dumps({
                "error": "Failed to generate follow-up questions",
                "details": str(e)
            }),
            mimetype="application/json",
            status_code=500
        )
@app.function_name(name="Blog")
@app.route(route="blog", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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
    

@app.function_name(name="BlogMyFiles")
@app.route(route="BlogMyFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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

@app.function_name(name="BlogPreviewFiles")
@app.route(route="BlogPreviewFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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
                    credential=DefaultAzureCredential(require_envvar=True)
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

#--------------------------------Image Concept-------------------------------------

#------------------ Upload Images----------------------
@app.function_name(name="UploadImages")
@app.route(route="upload", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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


        blob_service_client = BlobServiceClient(account_url, credential=DefaultAzureCredential(require_envvar=True))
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

@app.function_name(name="ProcessImages")
@app.route(route="process", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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
@app.function_name(name="ImageMyFiles")
@app.route(route="ImageMyFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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


@app.function_name(name="ImagePreviewFiles")
@app.route(route="ImagePreviewFiles", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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
                    credential=DefaultAzureCredential(require_envvar=True)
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

# Health Check APIs

@app.function_name(name="health_check_critical")
@app.route(route="health/critical_functions", methods=["GET", "POST"], auth_level=func.AuthLevel.FUNCTION)
def health_check_critical(req: func.HttpRequest) -> func.HttpResponse:
    """ 
    Health check endpoint for critical functions: promptflow and generate_followup.

    Tests:
    1. Database connectivity with latency tracking
    2. All Azure OpenAI instances (LLM + embedding models)
    3. Promptflow: End-to-end RAG pipeline
    4. Generate followup: Follow-up question generation

    Returns comprehensive status report and sends email to configured recipients.

    Args:
        req (func.HttpRequest): HTTP GET or POST request object.
            - No parameters required.
    
    Request:
        GET /api/health/critical_functions
        POST /api/health/critical_functions
        Body: None
    
    Response:
        HTTP 200 (healthy):
            {
                "overall_status": "healthy",
                "trigger": "manual",
                "timestamp": "string",
                "checks": {
                    "database": {"status": "healthy", "latency_ms": float},
                    "azure_openai": {"status": "healthy", "instances": []},
                    "promptflow": {"status": "healthy", "latency_ms": float},
                    "generate_followup": {"status": "healthy", "latency_ms": float}
                }
            }
        
        HTTP 503 (unhealthy):
            {
                "overall_status": "unhealthy",
                "trigger": "manual",
                "timestamp": "string",
                "checks": {
                    "database": {"status": "unhealthy", "error": "string"},
                    ...
                }
            }
    
    Error:
        HTTP 503: System unhealthy - one or more critical components failed health check
    """
    logging.info('[HEALTH CHECK] Manual health check initiated via API endpoint.')

    from utils.utils_health import run_all_health_checks

    health_results = run_all_health_checks(trigger="manual")

    # Determine HTTP status code
    status_code = 200 if health_results["overall_status"] == "healthy" else 503

    logging.info(f"[HEALTH CHECK] Completed. Overall status: {health_results['overall_status']}")

    return func.HttpResponse(
        body=json.dumps(health_results, indent=2),
        status_code=status_code,
        mimetype="application/json"
    )


## Impact Tracker APIs

@app.function_name(name="impacttracker_tasks")
@app.route(route="impacttracker/tasks", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_tasks(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves impact tracker tasks for a specific user.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address to filter tasks.
    
    Request:
        POST /api/impacttracker/tasks
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "user_email": "string"
            }
        }
    
    Response:
        HTTP 200:
            {
                "success": true,
                "data": [{...}],
                "count": int,
                "message": "Impact tracker tasks retrieved successfully"
            }
    
    Error:
        HTTP 400: {"error": "User email is required"}
        HTTP 500: {"error": "Something went wrong.", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request for Prompt History from AAV2.')

    try:
        req_json = req.get_json()
        parameters = req_json["parameters"]
        
        user_email = parameters.get('user_email')
        
        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email  is required"}),
                mimetype="application/json",
                status_code=400
            )
        data = get_impact_tracker_tasks(user_email)
        
        summary_raw = get_impact_submission_summary(user_email)

        # Aggregate summary data
        total_tasks_completed = sum(row.get('CountOfTask', 0) or 0 for row in summary_raw)
        impact_submitted = sum(row.get('ImpactSubmission', 0) or 0 for row in summary_raw)
        total_cost_avoidance = sum(row.get('TotalCostAvoidance', 0) or 0 for row in summary_raw)
        total_cost_avoidance_k = int(total_cost_avoidance / 1000) if total_cost_avoidance else 0
        total_time_saving_days = sum(row.get('TotalTimeSavingDays', 0) or 0 for row in summary_raw)
        total_time_saving_weeks = total_time_saving_days // 7

        summary = {
            "total_tasks_completed": total_tasks_completed,
            "impact_submitted": impact_submitted,
            "impact_yet_to_submit": total_tasks_completed - impact_submitted,
            "total_cost_avoidance": f"${total_cost_avoidance_k}K" if total_cost_avoidance_k else "$0K",
            "total_time_saving": f"{total_time_saving_weeks} Weeks" if total_time_saving_weeks else "0 Weeks"
        }

        final_output = {
            "success": True,
            "data": data,
            "summary": summary,
            "message": "Impact tracker tasks retrieved successfully"
        } 

        final_output_json = json.dumps(final_output, default=str, indent=4)     
        
    
        logging.info("Successfully processed and generated task history output.")
    
        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    
    except Exception as e:
        logging.exception("An unexpected error occurred in main function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )
        
       
@app.function_name(name="impacttracker_leaders")
@app.route(route="impacttracker/leadership", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_leaders(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves the list of leadership contacts for impact tracker submissions.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - No parameters required.
    
    Request:
        POST /api/impacttracker/leadership
        Headers: x-functions-key (required), Content-Type: application/json
        Body: {} or {"parameters": {}}
    
    Response:
        HTTP 200:
            {
                "success": true,
                "data": [{...}],
                "count": int,
                "message": "Leadership list for Impact tracker retrieved successfully"
            }
    
    Error:
        HTTP 500: {"error": "Something went wrong.", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request for Prompt History from AAV2.')

    try:        
        data = get_impact_leadership()

        final_output = {
            "success": True,
            "data": data,
            "count": len(data),
            "message": "Leadership list for Impact tracker retrieved successfully"
        } 

        final_output_json = json.dumps(final_output, default=str, indent=4)     
        
    
        logging.info("Successfully processed and generated Leadership list for Impact tracker.")
    
        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    
    except Exception as e:
        logging.exception("An unexpected error occurred in main function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )



@app.function_name(name="impacttracker_update")
@app.route(route="impacttracker/update", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_update(req: func.HttpRequest) -> func.HttpResponse:
    """
    Submits impact tracker feedback and task submissions for a user.
    
    Args:
        req (func.HttpRequest): HTTP POST request object.
            - user_email (str, required): User's email address.
            - task_submissions (list, required): List of task submission objects with impact data.
    
    Request:
        POST /api/impacttracker/update
        Headers: x-functions-key (required), Content-Type: application/json
        Body:
        {
            "parameters": {
                "user_email": "string",
                "task_submissions": [
                    {
                        "task_id": "string",
                        "impact_description": "string",
                        "leader_id": "string"
                    }
                ]
            }
        }
    
    Response:
        HTTP 200:
            {
                "success": true,
                "data": {
                    "submission_id": "string",
                    "submitted_at": "string",
                    "tasks_submitted": int,
                    "tasks_not_submitted": int
                },
                "message": "Impact feedback submitted successfully"
            }
    
    Error:
        HTTP 400: {"error": "User email is required"}
        HTTP 500: {"error": "Failed to submit impact"} | {"error": "Something went wrong.", "details": "<error_message>"}
    """
    logging.info('Python HTTP trigger function processed a request for Impact Tracker Update.')

    try:
        req_json = req.get_json()
        parameters = req_json["parameters"]

        user_email = parameters.get('user_email')
        task_submissions = parameters.get('task_submissions')

        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email is required"}),
                mimetype="application/json",
                status_code=400
            )

        # Call the utility function to update impact tracker
        submission_results, inserted_uuid, impact_updated_on = update_impact_tracker(user_email, task_submissions)

        if len(submission_results["success"]) == 0:
            return func.HttpResponse(
                json.dumps({"error": "Failed to submit impact"}),
                mimetype="application/json",
                status_code=500
            )

        final_output = {
            "success": True,
            "data": {
                "submission_id": inserted_uuid,
                "submitted_at": impact_updated_on,
                "tasks_submitted": len(submission_results["success"]),
                "tasks_not_submitted": len(submission_results["failed"])
            },
            "message": "Impact feedback submitted successfully"
        }

        final_output_json = json.dumps(final_output, default=str, indent=4)

        logging.info("Successfully submitted task impact.")

        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("An unexpected error occurred in impacttracker_update function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )



@app.function_name(name="impacttracker_snooze")
@app.route(route="impacttracker/snooze", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_snooze(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Python HTTP trigger function processed a request for Impact Tracker Snooze.')

    try:
        req_json = req.get_json()
        parameters = req_json["parameters"]

        user_email = parameters.get('user_email')
        snooze_days = parameters.get('snooze_days')
        reason = parameters.get('snooze_reason')

        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email is required"}),
                mimetype="application/json",
                status_code=400
            )

        try:
            snooze_days = int(snooze_days)
        except ValueError:
            return func.HttpResponse(
                json.dumps({"error": "snooze_days should be a number"}),
                mimetype="application/json",
                status_code=400
            )

        # Call the utility function to snooze impact tracker
        snooze_until = snooze_impact_tracker(user_email, snooze_days, reason)

        final_output = {
            "success": True,
            "data": {
                "snooze_until": snooze_until
            },
            "message": f"Modal snoozed for {snooze_days} days"
        }

        final_output_json = json.dumps(final_output, default=str, indent=4)

        logging.info("Successfully processed impact tracker snooze.")

        return func.HttpResponse(
            final_output_json,
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("An unexpected error occurred in impacttracker_snooze function.")
        return func.HttpResponse(
            json.dumps({"error": "Something went wrong.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )



# @app.function_name(name="impacttracker_mail_trigger")
# @app.timer_trigger(schedule="0 0 9 * * 5",arg_name="impact_mail_timer",run_on_startup=False)
def impacttracker_mail_trigger(impact_mail_timer: func.TimerRequest) -> None:
    
    if impact_mail_timer.past_due:
        logging.info('The timer is past due!')

    unique_users = get_unique_ama_users()  

    if(int(trigger_impact_intercept)==1):  
        success, response_data = process_impact_tracker_emails(unique_users)
        utc_timestamp = datetime.now(timezone.utc).isoformat()
    
        logging.info('Impact Tracker email trigger function ran at %s', utc_timestamp)
        logging.info('Email sending results: %s', json.dumps(response_data))
    else:
        logging.info('Impact Tracker email trigger function skipped at %s as per configuration settings', utc_timestamp)


@app.function_name(name="impacttracker_mail")
@app.route(route="impacttracker/mail", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_mail(req: func.HttpRequest) -> func.HttpResponse:
    try:
        
        req_json = req.get_json()
        parameters = req_json["parameters"]
        
        
        user_email = parameters.get('user_email')
        
        if not user_email:
            unique_users = get_unique_ama_users()  
        else:
            unique_users = [{'user_email':user_email}]      
       
        success, response_data = process_impact_tracker_emails(unique_users)
        utc_timestamp = datetime.now(timezone.utc).isoformat()
    
        logging.info('Impact Tracker email trigger function ran at %s', utc_timestamp)
        logging.info('Email sending results: %s', json.dumps(response_data))
      
        return func.HttpResponse(
            json.dumps(response_data, default=str),
            mimetype="application/json",
            status_code=200 if success else 207  # Use 207 Multi-Status when some emails failed
        )
        
    except Exception as e:
        logging.exception("An unexpected error occurred in impacttracker_mail function")
        return func.HttpResponse(
            json.dumps({
                "success": False,
                "error": "Something went wrong",
                "details": str(e)
            }),
            mimetype="application/json",
            status_code=500
        )




# @app.function_name(name="health_check_timer")
# @app.timer_trigger(schedule="0 0 * * * *", arg_name="health_timer", run_on_startup=False)
def health_check_timer(health_timer: func.TimerRequest) -> None:
    """
    Timer trigger that runs every 1 hour to test critical functions.

    """
    # Check if health check is enabled via environment variable (default: 1 = enabled)
    run_health_check = int(os.getenv("RUN_HEALTH_CHECK", "1"))
    
    if run_health_check != 1:
        logging.info('[HEALTH CHECK] Health check disabled via RUN_HEALTH_CHECK environment variable. Skipping execution.')
        return
    
    if health_timer.past_due:
        logging.warning('[HEALTH CHECK] Timer is past due!')

    utc_timestamp = datetime.now(timezone.utc).isoformat()
    logging.info('='*80)
    logging.info('[HEALTH CHECK] Timer triggered at %s', utc_timestamp)
    logging.info('='*80)

    from utils.utils_health import run_all_health_checks

    health_results = run_all_health_checks(trigger="timer")

    # Summary
    logging.info('='*80)
    logging.info('[HEALTH CHECK] SUMMARY')
    logging.info('='*80)
    logging.info(f'Overall Status: {health_results["overall_status"].upper()}')
    logging.info(f'Total Checks: {health_results["summary"]["total_checks"]}')
    logging.info(f'Passed: {health_results["summary"]["passed"]}')
    logging.info(f'Failed: {health_results["summary"]["failed"]}')
    logging.info(f'Avg Latency: {health_results["summary"]["avg_latency"]:.3f}s')

    # Log individual check results
    for check in health_results["checks"]:
        status_symbol = "OK" if check["status"] == "healthy" else "FAIL"
        slow_indicator = " SLOW" if check.get("is_slow", False) else ""
        logging.info(f'{status_symbol}{slow_indicator} {check["category"]} - {check["instance"]}: '
                    f'{check["latency_seconds"]:.3f}s')

    logging.info('='*80)

    if health_results["overall_status"] == "unhealthy":
        logging.error('ALERT: Health check detected failures! Please investigate.')
        logging.error('Failed checks:')
        for check in health_results["checks"]:
            if check["status"] != "healthy":
                logging.error(f'  - {check["category"]} ({check["instance"]}): {check.get("error", "Unknown error")}')
    else:
        logging.info('All health checks passed successfully.')

    # Log full results as JSON for Application Insights
    logging.info(f'Health check JSON results: {json.dumps(health_results, indent=2)}')


#----------- Stress Testing ------------------------------------


@app.function_name(name="RunParallelTests")
@app.route(route="run_parallel_tests", methods=["POST"])
def run_parallel_tests(req: func.HttpRequest) -> func.HttpResponse:
    """
    POST Body Example:
    {
        "total_tests": 5,
        "num_workers": 3,
        "base_payload": { ... }      
    }
    """
    start_time = time.time()
    file_name = datetime.fromtimestamp(start_time).strftime("%Y%m%d%H%M%S")
    try:
        body = req.get_json()
    except Exception:
        return func.HttpResponse("Invalid JSON body.", status_code=400)

    total_tests = int(body.get("total_tests"))
    num_workers = int(body.get("num_workers"))
    custom_payload = body.get("base_payload")

    # Choose payload
    base_payload = custom_payload or TEST_PROMPTFLOW_PARAMS

    workers_info = f"Starting {total_tests} parallel tests with {num_workers} workers..."

    logging.info(workers_info)

    results = []
    success_count = 0
    failure_count = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        futures = [
            executor.submit(promptflow_local, i + 1, base_payload)
            for i in range(total_tests)
        ]
        for future in concurrent.futures.as_completed(futures):
            res, _ = future.result()
            filtered_res = dict(filter(lambda item: item[0] in TESTING_KEYS, res.items()))
            results.append(filtered_res)
            success_count += res["status_percentage"]
            logging.info(f"Execution Status: {len(results)}/{total_tests} - ({round((len(results)/total_tests)*100,2)}%) completed; TestID: {res['test_num']}; Status : {res['status']}; Percentage : {res['status_percentage']}; Latency: {res['latency']}")
    
    failure_count = total_tests - success_count
    success_results = list(filter(lambda r : r["latency"] and all(i == 'success' for i in r['status']), results))
    failure_results = list(filter(lambda r : r["latency"] and all(i == 'failure' for i in r['status']), results))
    failure_exception_results = list(filter(lambda r : r["latency"] and all(i == 'Exception - failure' for i in r['status']), results))
    partial_results = list(filter(lambda r : r["latency"] and (r["status_percentage"] > 0 and r["status_percentage"] < 1), results))
    elapsed_time = time.time() - start_time

    summary = {
        "file_name": file_name,
        "execution_latency" : round(elapsed_time, 2),
        "workers_info": workers_info,
        "total_tests": total_tests,
        "successes": success_count,
        "failures": failure_count,
        "success_rate": round((success_count / total_tests) * 100, 1) if total_tests else 0,
        "average_latency_for_success": calculate_latency_metrics(success_results),
        "average_latency_for_partial": calculate_latency_metrics(partial_results),
        "average_latency_for_failure": calculate_latency_metrics(failure_results),
        "average_latency_for_failure_exceptions": calculate_latency_metrics(failure_exception_results),
    }
    logging.info(pformat(summary, indent=4))
    summary["results"] = results

    upload_blob_data(
        blob_service_client=blob_service_client, 
        container_name="ama-parallel-testing", 
        blob_name=f"{file_name}.json",
        data = json.dumps(summary, indent=2, ensure_ascii=False).encode("utf-8")
        )

    return func.HttpResponse(
        body=json.dumps(summary, indent=2),
        mimetype="application/json",
        status_code=200

    )


#-----------------AI Foundry Testing -----------------

@app.function_name(name="InvokeAIHubEndpoint")
@app.route(route="invoke_ai_hub_endpoint", methods=["POST"])
def invoke_ai_hub_endpoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Invoke Azure ML Online Endpoint (Promptflow deployment)
    """
    try:
        # --------------------------------------------------
        # 1. Read request body (same as request-file)
        # --------------------------------------------------
        request_payload = req.get_json()

        # --------------------------------------------------
        # 2. Read endpoint configuration
        # --------------------------------------------------
        endpoint_url = os.getenv("AML_ENDPOINT_URL")  
        deployment_name = os.getenv("AML_DEPLOYMENT_NAME")
        # endpoint_url= "https://ama-staging-v2.westus2.inference.ml.azure.com/score"
        # deployment_name = "ama-staging-test-deployment"

        if not endpoint_url or not deployment_name:
            return func.HttpResponse(
                "Missing AML endpoint configuration",
                status_code=500
            )

        # --------------------------------------------------
        # 3. Get AAD token using Managed Identity
        # --------------------------------------------------
        credential = DefaultAzureCredential(require_envvar=True)
        token = credential.get_token("https://ml.azure.com/.default").token

        # --------------------------------------------------
        # 4. Prepare headers
        # --------------------------------------------------
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "azureml-model-deployment": deployment_name
        }

        # --------------------------------------------------
        # 5. Invoke AML Online Endpoint
        # --------------------------------------------------
        response = requests.post(
            endpoint_url,
            headers=headers,
            json=request_payload,
            timeout=180
        )

        # --------------------------------------------------
        # 6. Return response
        # --------------------------------------------------
        return func.HttpResponse(
            body=response.text,
            status_code=response.status_code,
            mimetype="application/json"
        )

    except Exception as e:
        logging.exception("Failed to invoke AML endpoint using Managed Identity")
        return func.HttpResponse(
            json.dumps({"error": str(e)}),
            status_code=500,
            mimetype="application/json"
        )

# ----------------------------------------------------------------------------------------------------
        # Document Reading and Processing 
# ----------------------------------------------------------------------------------------------------

@app.function_name(name="TestSharePointAccess")
@app.route(route="test_sharepoint", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def test_sharepoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Test SharePoint Graph API access using Azure Managed Identity.
    
    This endpoint verifies that the managed identity can:
    1. Acquire an access token
    2. Connect to Microsoft Graph API
    3. Access SharePoint site information
    4. Retrieve drive and folder contents
    
    Request:
        Method: GET
        URL: /api/test_sharepoint
        
    Response:
        Success (HTTP 200):
        {
            "status": "success",
            "site_root": {
                "id": "<site_id>",
                "name": "<site_name>",
                "webUrl": "<url>"
            },
            "drive": {
                "id": "<drive_id>",
                "name": "<drive_name>",
                "owner": "<owner_name>"
            },
            "root_items_count": <count>,
            "root_items": [<item_details>]
        }
        
        Error (HTTP 500):
        {
            "status": "error",
            "error": "<error_message>"
        }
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

@app.function_name(name="ExploreSharePointFolder")
@app.route(route="explore_folder", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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

@app.function_name(name="UploadTextToSharePoint")
@app.route(route="upload_text_to_sharepoint", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def upload_text_to_sharepoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Upload file to SharePoint and record metadata in SQL table.
    
    This endpoint accepts a file upload via multipart form data and uploads it to SharePoint,
    then records all metadata in the SQL database.
    
    Request:
        Method: POST
        URL: /api/upload_text_to_sharepoint
        Content-Type: multipart/form-data
        
        Form Fields:
        - file: The file to upload (required)
        - doc_id: Document Identifier (required)
        - user_email: User's email address (required)
        
    Response:
        Success (HTTP 200):
        {
            "success": true,
            "data": {
                "doc_id": "doc_01JXZQ2E7YQ2Q1W0A8K3T9M4Y6",
                "fileName": "ama-input.pdf",
                "contentType": "application/pdf",
                "sizeBytes": 182734,
                "CreatedTime": "2026-02-26T10:15:21Z"
            }
        }
        
        Error (HTTP 400):
        {
            "success": false,
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "File is required"
            }
        }
        
        Error (HTTP 415):
        {
            "success": false,
            "error": {
                "code": "UNSUPPORTED_FILE_TYPE",
                "message": "Supported file types are PDF, DOCX, CSV, XLSX, XLS"
            }
        }
        
        Error (HTTP 413):
        {
            "success": false,
            "error": {
                "code": "FILE_TOO_LARGE",
                "message": "File exceeds max allowed size of 10 MB"
            }
        }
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
        # is_valid, error_msg = validate_file_has_content(file_content, file_name, max_pages=10)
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
            update_upload_status(doc_id, file_name, user_email, status='failed', error_message=upload_result.get('error'), status_code=500)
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



@app.function_name(name="ReadSharePointDocument")
@app.route(route="read_document", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def read_document(req: func.HttpRequest) -> func.HttpResponse:
    """
    Read and extract structured content from SharePoint documents using MarkItDown with Azure Document Intelligence.
    
    Uses Azure Document Intelligence for intelligent document analysis with support for:
    - Any document format (PDF, DOCX, XLSX, CSV, TXT, Images, etc.)
    - Section-wise structured extraction with headlines and content hierarchy
    - Markdown conversion with HTML formatting for tables and lists
    - Fallback to basic extraction if Document Intelligence is unavailable
    
    Request:
        Method: POST
        URL: /api/read_document
        Content-Type: application/json
        
        Body:
        {
            "item_id": "<sharepoint_item_id>",  # Required - SharePoint file item ID
            "drive_id": "<custom_drive_id>"     # Optional - Custom drive ID (uses default if omitted)
        }
        
    Response:
        Success (HTTP 200):
        {
            "status": "success",
            "file_name": "<filename>",
            "file_size": <bytes>,
            "Response": {
                "sections": [
                    {
                        "headline": "<h1>Section Title</h1>",
                        "content": [
                            "<p>Paragraph text</p>",
                            "<table>...</table>",
                            "<ul><li>List item</li></ul>",
                            "<ol><li>Ordered item</li></ol>"
                        ],
                        "subsections": [
                            {
                                "headline": "<h2>Subsection Title</h2>",
                                "content": [...],
                                "subsections": [...]
                            }
                        ]
                    }
                ]
            }
        }
        
        Error (HTTP 400):
        {
            "success": false,
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Missing required parameter: item_id"
            }
        }
        
        Error (HTTP 500):
        {
            "success": false,
            "error": {
                "code": "EXTRACTION_FAILED|DOCUMENT_NOT_FOUND|INTERNAL_SERVER_ERROR",
                "message": "<error_description>"
            }
        }
        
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
@app.function_name(name="ValidateAndExtract")
@app.route(route="validate_and_extract", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def validate_and_extract_api(req: func.HttpRequest) -> func.HttpResponse:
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
        
        extraction_result = validate_and_extract_content(file_content, file_name, max_pages=10)
        logging.info(f"[VALIDATE_EXTRACT_API] Extraction result: success={extraction_result.get('success')}, error={extraction_result.get('error')}")
        
        if not extraction_result["success"]:
            error_msg = extraction_result["error"]
        
            status_code = 400
            error_code = "VALIDATION_ERROR"

            # Check for File Size / Payload limits (30MB or 30k chars)
            if any(word in error_msg.lower() for word in ["too large", "exceeds", "limit"]):
                status_code = 413
                error_code = "FILE_TOO_LARGE"
            
            # Check for File Type support
            elif "unsupported" in error_msg.lower() or "format" in error_msg.lower():
                status_code = 415
                error_code = "UNSUPPORTED_FILE_TYPE"
            
            # Log the failure in DB
            update_upload_status(
                doc_id, file_name, user_email, 
                status='failed', 
                error_message=error_msg, 
                status_code=status_code
            )
            
            # Construct the exact JSON structure requested
            error_payload = {
                "success": False,
                "error": {
                    "code": error_code,
                    "message": error_msg
                }
            }

            return func.HttpResponse(
                json.dumps(error_payload), 
                mimetype="application/json", 
                status_code=status_code
            )

        # 3. Handle Success
        try:
            update_upload_status(doc_id=doc_id, file_name=file_name, user_email=user_email, status='success')
            logging.info(f"[VALIDATE_EXTRACT_API] Upload status updated to success for doc_id: {doc_id}")
        except Exception as db_error:
            logging.error(f"[VALIDATE_EXTRACT_API] Failed to update success status: {str(db_error)}")
        
        # Build success response with extraction result + additional metadata
        success_response = {
            "success": True,
            "data": {
                "doc_id": doc_id,
                "file_size": len(file_content),
                "file_type": file_ext,
                **extraction_result.get('data', extraction_result) # Include all extraction result fields
                
            }
        }
        
        logging.info(f"[VALIDATE_EXTRACT_API] Returning success response for doc_id: {doc_id}")
        return func.HttpResponse(
            json.dumps(success_response, ensure_ascii=False, indent=2),
            mimetype="application/json",
            status_code=200
        )
        
    except Exception as e:
        error_type = type(e).__name__
        error_msg = str(e)
        logging.error(f"[VALIDATE_EXTRACT_API] [FAILED] Exception type: {error_type}", exc_info=True)
        logging.error(f"[VALIDATE_EXTRACT_API] [FAILED] Error message: {error_msg}", exc_info=True)
        
        # Update DB with error status if doc_id and user_email were created
        if doc_id and file_name and user_email:
            try:
                update_upload_status(
                    doc_id=doc_id,
                    file_name=file_name,
                    user_email=user_email,
                    status='failed',
                    error_message=error_msg,
                    status_code=500
                )
                logging.info(f"[VALIDATE_EXTRACT_API] Upload status updated to failed for doc_id: {doc_id}")
            except Exception as db_error:
                logging.error(f"[VALIDATE_EXTRACT_API] Failed to update error status in DB: {str(db_error)}")
        
        # Return error response using Pydantic models
        err = ErrorResponse(success=False, error=ErrorDetail(code="INTERNAL_SERVER_ERROR", message=error_msg))
        return func.HttpResponse(
            json.dumps(err.model_dump()),
            status_code=500,
            mimetype="application/json"
        )


@app.function_name(name="DeleteDocument")
@app.route(route="delete", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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


@app.function_name(name="ListUserDocuments")
@app.route(route="my_blogs", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def my_blogs(req: func.HttpRequest) -> func.HttpResponse:
    """
    Get list of documents uploaded by user
    
    Request (JSON):
        {
            "parameters": {
                "user_email": "john@company.com"
            }
        }
    """
    try:
        req_json = req.get_json()
        user_email = req_json.get("parameters", {}).get("user_email")
        
        if not user_email:
            return func.HttpResponse(json.dumps({"error": "Missing user_email"}), status_code=400, mimetype="application/json")
        
        # QUERY: SELECT FROM DocumentUpload table
        uploads = get_user_uploads(user_email=user_email)
        
        files = []
        for upload in uploads:
            files.append({
                "doc_id": upload.get('DocId'),
                "file_name": upload.get('FileName'),
                "file_type": upload.get('FileType'),
                "status": upload.get('Status'),
                "created_time": upload.get('CreatedTime').isoformat() if isinstance(upload.get('CreatedTime'), (datetime,)) else str(upload.get('CreatedTime')),
                "updated_time": upload.get('UpdatedTime').isoformat() if isinstance(upload.get('UpdatedTime'), (datetime,)) else str(upload.get('UpdatedTime')),
                "file_size": upload.get('FileSizeBytes'),
                "url": upload.get('SharepointWebUrl')
            })
        
        return func.HttpResponse(
            json.dumps({"status": "success", "total": len(files), "files": files}),
            status_code=200,
            mimetype="application/json"
        )
    
    except Exception as e:
        logging.error(f"Error in my_blogs: {str(e)}", exc_info=True)
        return func.HttpResponse(json.dumps({"error": str(e)}), status_code=500, mimetype="application/json")


@app.function_name(name="PreviewDocument")
@app.route(route="preview", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def preview(req: func.HttpRequest) -> func.HttpResponse:
    """
    Preview document content
    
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
        
        result = extract_text_from_document(
            drive_id=drive_id,
            item_id=upload_record.get('SharepointItemId'),
            file_name=upload_record.get('FileName'),
            token=token
        )
        
        if result.get('status') == 'success':
            return func.HttpResponse(
                json.dumps({
                    "status": "success",
                    "content": result.get('content'),
                    "truncated": result.get('content_truncated'),
                    "file_name": upload_record.get('FileName')
                }),
                status_code=200,
                mimetype="application/json"
            )
        else:
            return func.HttpResponse(json.dumps({"status": "failed", "error": result.get('error')}), status_code=500, mimetype="application/json")
    
    except Exception as e:
        logging.error(f"Error in preview: {str(e)}", exc_info=True)
        return func.HttpResponse(json.dumps({"error": str(e)}), status_code=500, mimetype="application/json")
    

def sample_ml(endpoint_url, headers, payload):
    try:
        response = requests.post(endpoint_url, headers=headers, json=payload, timeout=60)

        if response.status_code == 200:
            return {
                "status": "success",
                "message": response.text
            }
        else:
            return {
                "status": "error",
                "message": response.text
            }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }

@app.function_name(name="CallSampleEndpoint")
@app.route(route="call-sample-endpoint", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def call_sample_endpoint(req: func.HttpRequest) -> func.HttpResponse:

    try:
        payload = req.get_json()
        parallel_calls = payload.get("parallel_calls", 10)
        endpoint_url = payload.get("endpoint_url", os.getenv("SAMPLE_ENDPOINT_URL"))
        deployment_name=payload.get("deployment_name", os.getenv("SAMPLE_DEPLOYMENT_NAME"))

        if not endpoint_url or not deployment_name:
            return func.HttpResponse(
                json.dumps({
                    "status": "error",
                    "message": "Endpoint configuration missing"
                }),
                mimetype="application/json",
                status_code=500
            )

        credential = DefaultAzureCredential(require_envvar=True)
        token = credential.get_token("https://ml.azure.com/.default").token

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "azureml-model-deployment": deployment_name
        }

        results = {}

        with concurrent.futures.ThreadPoolExecutor(max_workers=parallel_calls) as executor:
            futures = [
                executor.submit(sample_ml, endpoint_url, headers, payload)
                for _ in range(parallel_calls)
            ]

            for i, future in enumerate(futures, start=1):
                results[f"request_{i}"] = future.result()

        return func.HttpResponse(
            json.dumps(results),
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("Error calling ML endpoint")

        return func.HttpResponse(
            json.dumps({
                "status": "error",
                "message": str(e)
            }),
            mimetype="application/json",
            status_code=500
        )


def call_ml_endpoint(endpoint_url, headers, payload):
    try:
        response = requests.post(
            endpoint_url,
            headers=headers,
            json=payload,
            timeout=120
        )

        if response.status_code == 200:
            return {
                "status": "success",
                "message": "OpenAI call successful"
            }
        else:
            return {
                "status": "error",
                "message": response.text
            }

    except Exception as e:
        return {
            "status": "error",
            "message": str(e)
        }


@app.function_name(name="ml_openai_testing")
@app.route(route="ml_openai_testing", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def ml_openai_testing(req: func.HttpRequest) -> func.HttpResponse:

    try:
        payload = req.get_json()

        endpoint_url = payload.get("endpoint_url", os.getenv("OPENAI_TEST__ENDPOINT_URL"))
        deployment_name = payload.get("deployment_name", os.getenv("OPENAI_TEST_DEPLOYMENT_NAME"))
        parallel_calls = payload.get("parallel_calls", 1)

        credential = DefaultAzureCredential(require_envvar=True)
        token = credential.get_token("https://ml.azure.com/.default").token

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "azureml-model-deployment": deployment_name
        }

        results = {}

        with concurrent.futures.ThreadPoolExecutor(max_workers=parallel_calls) as executor:
            futures = {
                executor.submit(call_ml_endpoint, endpoint_url, headers, payload): i
                for i in range(parallel_calls)
            }

            for future in concurrent.futures.as_completed(futures):
                index = futures[future]
                results[f"request_{index+1}"] = future.result()

        return func.HttpResponse(
            json.dumps(results),
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        return func.HttpResponse(
            json.dumps({
                "status": "error",
                "message": str(e)
            }),
            mimetype="application/json",
            status_code=500
        )


# ============================================================================
# AZURE DURABLE FUNCTIONS - ASYNC PROMPTFLOW ORCHESTRATION
# ============================================================================
# 
# This section implements Azure Durable Functions alongside the existing 
# synchronous promptflow endpoint. Use /api/promptflow_durable for async 
# processing with polling-based status checks.
#
# Endpoints:
#   POST /api/promptflow_durable      - Start async orchestration (returns instance_id)
#   GET  /api/promptflow_durable/{id} - Check status and get result
#
# ============================================================================

@app.function_name(name="promptflow_durable_starter")
@app.route(route="promptflow_durable", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
@app.durable_client_input(client_name="client")
async def promptflow_durable_starter(req: func.HttpRequest, client: df.DurableOrchestrationClient) -> func.HttpResponse:
    """
    HTTP Starter for Durable Functions promptflow orchestration.
    
    Starts the orchestration asynchronously and returns immediately with an instance_id.
    The client can then poll the status endpoint to check progress and get the result.
    
    Request:
        POST /api/promptflow_durable
        Content-Type: application/json
        Body: Same as /api/promptflow
        {
            "parameters": {
                "user_email": "string",
                "chat_session_id": "string",
                "query": "string",
                "audience_selected": "string",
                "audience_row_key": "string",
                "task_type": "string",
                ...
            }
        }
    
    Response:
        HTTP 202 (Accepted):
        {
            "instance_id": "unique-orchestration-id",
            "request_id": "short-tracking-id",
            "status_url": "/api/promptflow_durable/{instance_id}",
            "message": "Orchestration started. Poll status_url for results."
        }
    
    Error:
        HTTP 400/500: {"error": "error message", "request_id": "..."}
    """
    # Generate unique request_id for end-to-end tracing
    request_id = str(uuid.uuid4())[:8]
    logging.info(f"[DURABLE-STARTER][{request_id}] Received request")
    
    try:
        # Parse the request body
        try:
            req_body = req.get_json()
            logging.info(f"[DURABLE-STARTER][{request_id}] Parsed JSON body successfully")
        except ValueError as ve:
            logging.error(f"[DURABLE-STARTER][{request_id}] FAILED: Invalid JSON - {ve}")
            return func.HttpResponse(
                json.dumps({"error": "Invalid JSON in request body", "request_id": request_id}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Log key parameters for debugging
        params = req_body.get("parameters", {})
        logging.info(f"[DURABLE-STARTER][{request_id}] user_email: {params.get('user_email', 'N/A')}")
        logging.info(f"[DURABLE-STARTER][{request_id}] task_type: {params.get('task_type', 'N/A')}")
        logging.info(f"[DURABLE-STARTER][{request_id}] audiences_count: {len(params.get('audiences_list', []))}")
        logging.info(f"[DURABLE-STARTER][{request_id}] chat_session_id: {params.get('chat_session_id', 'N/A')}")
        
        # Add tracking metadata to payload
        req_body["_request_id"] = request_id
        req_body["_start_time"] = time.time()
        
        # Start the orchestration with the request parameters
        instance_id = await client.start_new(
            orchestration_function_name="promptflow_orchestrator",
            client_input=req_body
        )
        
        logging.info(f"[DURABLE-STARTER][{request_id}] Started orchestration: instance_id={instance_id}")
        
        # Return immediately with status URLs
        response_body = {
            "instance_id": instance_id,
            "request_id": request_id,
            "status_url": f"/api/promptflow_durable/{instance_id}",
            "message": "Orchestration started. Poll status_url for results."
        }
        
        return func.HttpResponse(
            json.dumps(response_body),
            status_code=202,
            mimetype="application/json"
        )
        
    except Exception as e:
        logging.exception(f"[DURABLE-STARTER][{request_id}] FATAL: Failed to start - {e}")
        return func.HttpResponse(
            json.dumps({"error": f"Failed to start orchestration: {str(e)}", "request_id": request_id}),
            status_code=500,
            mimetype="application/json"
        )


@app.function_name(name="promptflow_durable_status")
@app.route(route="promptflow_durable/{instance_id}", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
@app.durable_client_input(client_name="client")
async def promptflow_durable_status(req: func.HttpRequest, client: df.DurableOrchestrationClient) -> func.HttpResponse:
    """
    Status endpoint for checking Durable Functions orchestration progress.
    
    Includes custom_status for real-time stage tracking.
    
    Request:
        GET /api/promptflow_durable/{instance_id}
    
    Response:
        Running (HTTP 202):
        {
            "instance_id": "...",
            "runtime_status": "Running",
            "custom_status": {"stage": "ACTIVITY_RUNNING", "message": "..."},
            "message": "Orchestration is still running. Continue polling."
        }
        
        Completed (HTTP 200):
        {
            "instance_id": "...",
            "runtime_status": "Completed",
            "custom_status": {"stage": "COMPLETED", ...},
            "output": { ... full promptflow response ... }
        }
        
        Failed (HTTP 500):
        {
            "instance_id": "...", 
            "runtime_status": "Failed",
            "custom_status": {"stage": "FAILED", ...},
            "error": "error details"
        }
    """
    try:
        instance_id = req.route_params.get("instance_id")
        
        if not instance_id:
            return func.HttpResponse(
                json.dumps({"error": "instance_id is required"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Get the orchestration status (without history for performance)
        status = await client.get_status(instance_id, show_history=False, show_history_output=False)
        
        if status is None:
            logging.warning(f"[DURABLE-STATUS] No orchestration found: {instance_id}")
            return func.HttpResponse(
                json.dumps({"error": f"No orchestration found with instance_id: {instance_id}"}),
                status_code=404,
                mimetype="application/json"
            )
        
        runtime_status = status.runtime_status.name if status.runtime_status else "Unknown"
        
        response_body = {
            "instance_id": instance_id,
            "runtime_status": runtime_status,
            "created_time": status.created_time.isoformat() if status.created_time else None,
            "last_updated_time": status.last_updated_time.isoformat() if status.last_updated_time else None,
            "custom_status": status.custom_status  # Exposes stage tracking from orchestrator
        }
        
        if runtime_status == "Completed":
            logging.info(f"[DURABLE-STATUS] Orchestration completed: {instance_id}")
            response_body["output"] = status.output
            return func.HttpResponse(
                json.dumps(response_body, default=str),
                status_code=200,
                mimetype="application/json"
            )
        elif runtime_status == "Failed":
            logging.error(f"[DURABLE-STATUS] Orchestration failed: {instance_id}")
            response_body["error"] = str(status.output) if status.output else "Unknown error"
            return func.HttpResponse(
                json.dumps(response_body, default=str),
                status_code=500,
                mimetype="application/json"
            )
        elif runtime_status == "Terminated":
            logging.warning(f"[DURABLE-STATUS] Orchestration terminated: {instance_id}")
            response_body["message"] = "Orchestration was terminated"
            return func.HttpResponse(
                json.dumps(response_body, default=str),
                status_code=410,  # Gone
                mimetype="application/json"
            )
        else:
            # Still running (Pending, Running)
            response_body["message"] = "Orchestration is still running. Continue polling."
            return func.HttpResponse(
                json.dumps(response_body, default=str),
                status_code=202,
                mimetype="application/json"
            )
            
    except Exception as e:
        logging.exception(f"[DURABLE-STATUS] Error checking status for {instance_id}: {e}")
        return func.HttpResponse(
            json.dumps({"error": f"Failed to check status: {str(e)}"}),
            status_code=500,
            mimetype="application/json"
        )


@app.function_name(name="promptflow_orchestrator")
@app.orchestration_trigger(context_name="context")
def promptflow_orchestrator(context: df.DurableOrchestrationContext):
    """
    Orchestrator function that coordinates the promptflow workflow.
    
    This orchestrator calls the main promptflow activity function.
    It provides built-in retry logic, state persistence, and stage tracking
    via custom_status (visible when polling the status endpoint).
    
    Stages (tracked via custom_status):
        - STARTING: Orchestration initialized
        - ACTIVITY_RUNNING: Executing promptflow activity (RAG + LLM)
        - COMPLETED: Orchestration completed successfully
        - FAILED: Orchestration failed
    
    The orchestrator preserves state across potential restarts and provides
    automatic retry for transient failures.
    """
    # Get the input parameters passed from the HTTP starter
    input_params = context.get_input()
    request_id = input_params.get("_request_id", "unknown")
    
    # Stage 1: STARTING
    context.set_custom_status({
        "stage": "STARTING",
        "message": "Orchestration initialized",
        "request_id": request_id,
        "timestamp": context.current_utc_datetime.isoformat()
    })
    
    # Only log on first execution (not on replays)
    if not context.is_replaying:
        logging.info(f"[ORCHESTRATOR][{request_id}] Starting promptflow orchestration")
    
    # Define retry policy for the activity
    retry_options = df.RetryOptions(
        first_retry_interval_in_milliseconds=5000,  # 5 seconds
        max_number_of_attempts=3
    )
    
    try:
        # Stage 2: ACTIVITY_RUNNING
        context.set_custom_status({
            "stage": "ACTIVITY_RUNNING",
            "message": "Executing promptflow activity (RAG + LLM generation)",
            "request_id": request_id,
            "timestamp": context.current_utc_datetime.isoformat()
        })
        
        if not context.is_replaying:
            logging.info(f"[ORCHESTRATOR][{request_id}] Calling activity_run_promptflow with retry policy")
        
        # Inject instance_id into params so it can be stored in DB
        if "parameters" in input_params:
            input_params["parameters"]["_instance_id"] = context.instance_id
        else:
            input_params["_instance_id"] = context.instance_id
        
        # Call the main promptflow activity
        result = yield context.call_activity_with_retry(
            name="activity_run_promptflow",
            retry_options=retry_options,
            input_=input_params
        )
        
        # Stage 3: COMPLETED
        context.set_custom_status({
            "stage": "COMPLETED",
            "message": "Orchestration completed successfully",
            "request_id": request_id,
            "timestamp": context.current_utc_datetime.isoformat()
        })
        
        if not context.is_replaying:
            logging.info(f"[ORCHESTRATOR][{request_id}] Activity completed successfully")
        
        return result
        
    except Exception as e:
        # Stage: FAILED
        context.set_custom_status({
            "stage": "FAILED",
            "message": f"Orchestration failed: {str(e)}",
            "error_type": type(e).__name__,
            "request_id": request_id,
            "timestamp": context.current_utc_datetime.isoformat()
        })
        
        logging.exception(f"[ORCHESTRATOR][{request_id}] FAILED after retries: {e}")
        return {
            "status": "error",
            "error": str(e),
            "error_type": type(e).__name__,
            "request_id": request_id,
            "message": "Orchestration failed after retries"
        }


@app.function_name(name="activity_run_promptflow")
@app.activity_trigger(input_name="input_params")
def activity_run_promptflow(input_params: dict) -> dict:
    """
    Activity function that executes the main promptflow logic.
    
    This wraps the existing promptflow_local function to enable:
    - Automatic retries on transient failures
    - State persistence across function restarts
    - Comprehensive stage logging for debugging
    
    Logging Stages:
        - INIT: Activity started
        - PARSE: Creating mock request
        - PROMPTFLOW: Calling promptflow_local
        - VALIDATE: Checking response validity
        - FILTER: Filtering testing keys
        - COMPLETE: Activity finished successfully
        - ERROR: Activity failed
    
    Args:
        input_params: Dictionary containing the request payload
            (same structure as POST /api/promptflow body)
    
    Returns:
        Dictionary containing the promptflow response
        (same structure as /api/promptflow response)
    """
    request_id = input_params.get("_request_id", "unknown")
    start_time = time.time()
    
    def log_stage(stage: str, message: str, elapsed: float = None):
        """Helper to log with consistent format including request_id and stage"""
        elapsed_str = f" [{elapsed:.2f}s]" if elapsed is not None else ""
        logging.info(f"[ACTIVITY][{request_id}][{stage}] {message}{elapsed_str}")
    
    log_stage("INIT", "Activity started")
    
    # Log input summary
    params = input_params.get("parameters", {})
    log_stage("INIT", f"user_email={params.get('user_email', 'N/A')}, task_type={params.get('task_type', 'N/A')}")
    log_stage("INIT", f"audiences_count={len(params.get('audiences_list', []))}, chat_session_id={params.get('chat_session_id', 'N/A')}")
    
    try:
        # Stage: PARSE - Create mock request
        log_stage("PARSE", "Creating mock request object")
        
        class MockRequest:
            def __init__(self, json_data):
                self._json = json_data
            
            def get_json(self):
                return self._json
        
        mock_req = MockRequest(input_params)
        parse_elapsed = time.time() - start_time
        log_stage("PARSE", "Mock request created successfully", parse_elapsed)
        
        # Stage: PROMPTFLOW - Execute main logic
        log_stage("PROMPTFLOW", "Calling promptflow_local...")
        promptflow_start = time.time()
        
        output, status_code = promptflow_local(test_num=None, req=mock_req)
        
        promptflow_elapsed = time.time() - promptflow_start
        log_stage("PROMPTFLOW", f"Completed with status_code={status_code}", promptflow_elapsed)
        
        # Stage: VALIDATE - Check response validity
        log_stage("VALIDATE", "Checking response validity")
        responses = output.get('responses', [])
        is_valid = has_valid_response(responses)
        log_stage("VALIDATE", f"Response valid={is_valid}, responses_count={len(responses)}")
        
        if status_code == 200 and not is_valid:
            log_stage("VALIDATE", "WARNING: All LLM responses are invalid")
            output["status"] = "error"
            output["error"] = "All LLM responses are invalid"
        
        # Stage: FILTER - Remove testing keys
        log_stage("FILTER", "Filtering testing keys from output")
        filtered_output = dict(filter(lambda item: item[0] not in TESTING_KEYS, output.items()))
        log_stage("FILTER", f"Filtered output keys: {list(filtered_output.keys())[:10]}...")  # Show first 10 keys
        
        # Add comprehensive metadata about the durable execution
        total_elapsed = time.time() - start_time
        filtered_output["_durable_metadata"] = {
            "request_id": request_id,
            "activity_latency": round(total_elapsed, 2),
            "promptflow_latency": round(promptflow_elapsed, 2),
            "status_code": status_code,
            "execution_mode": "durable_function",
            "response_valid": is_valid,
            "responses_count": len(responses)
        }
        
        log_stage("COMPLETE", f"Activity finished successfully with status_code={status_code}", total_elapsed)
        
        return filtered_output
        
    except Exception as e:
        elapsed = time.time() - start_time
        log_stage("ERROR", f"FAILED: {type(e).__name__}: {e}", elapsed)
        logging.exception(f"[ACTIVITY][{request_id}][ERROR] Full traceback:")
        
        return {
            "status": "error",
            "error": str(e),
            "error_type": type(e).__name__,
            "request_id": request_id,
            "_durable_metadata": {
                "request_id": request_id,
                "activity_latency": round(elapsed, 2),
                "status_code": 500,
                "execution_mode": "durable_function",
                "failed_at_stage": "PROMPTFLOW"  # Most likely failure point
            }
        }


@app.function_name(name="promptflow_durable_terminate")
@app.route(route="promptflow_durable/{instance_id}/terminate", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
@app.durable_client_input(client_name="client")
async def promptflow_durable_terminate(req: func.HttpRequest, client: df.DurableOrchestrationClient) -> func.HttpResponse:
    """
    Terminate a running orchestration.
    
    Request:
        POST /api/promptflow_durable/{instance_id}/terminate
    
    Response:
        HTTP 200: {"status": "terminated", "instance_id": "..."}
    """
    try:
        instance_id = req.route_params.get("instance_id")
        
        if not instance_id:
            return func.HttpResponse(
                json.dumps({"error": "instance_id is required"}),
                status_code=400,
                mimetype="application/json"
            )
        
        reason = "Terminated by user request"
        await client.terminate(instance_id, reason)
        
        logging.info(f"[DURABLE] Terminated orchestration: {instance_id}")
        
        return func.HttpResponse(
            json.dumps({"status": "terminated", "instance_id": instance_id, "reason": reason}),
            status_code=200,
            mimetype="application/json"
        )
        
    except Exception as e:
        logging.exception(f"[DURABLE] Error terminating orchestration: {e}")
        return func.HttpResponse(
            json.dumps({"error": f"Failed to terminate: {str(e)}"}),
            status_code=500,
            mimetype="application/json"
        )


# ============================================================================
# UNIFIED ASYNC ENDPOINT: Single endpoint for start + poll
# ============================================================================
@app.function_name(name="promptflow_async")
@app.route(route="promptflow_async", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
@app.durable_client_input(client_name="client")
async def promptflow_async(req: func.HttpRequest, client: df.DurableOrchestrationClient) -> func.HttpResponse:
    """
    Unified async endpoint that combines start and poll operations.
    
    This endpoint simplifies client integration by using a single URL for both:
    1. Starting a new orchestration (when no instance_id provided)
    2. Polling orchestration status (when instance_id is provided)
    
    Request:
        POST /api/promptflow_async
        Content-Type: application/json
        
        To START a new orchestration:
        {
            "parameters": {
                "user_email": "string",
                "chat_session_id": "string",
                "query": "string",
                "audiences_list": [...],
                "task_type": "string",
                ...
            }
        }
        
        To POLL an existing orchestration:
        {
            "instance_id": "string"
        }
    
    Response:
        When STARTING (HTTP 202):
        {
            "status": "accepted",
            "instance_id": "string",
            "request_id": "string",
            "message": "Orchestration started"
        }
        
        When POLLING - Running (HTTP 202):
        {
            "status": "running",
            "instance_id": "string",
            "runtime_status": "Running",
            "custom_status": {...}
        }
        
        When POLLING - Completed (HTTP 200):
        {
            "status": "completed",
            "instance_id": "string",
            "output": {...}  // Full promptflow response
        }
        
        When POLLING - Failed (HTTP 200):
        {
            "status": "failed",
            "instance_id": "string",
            "error": "..."
        }
    """
    try:
        req_body = req.get_json()
    except ValueError:
        return func.HttpResponse(
            json.dumps({"error": "Invalid JSON in request body"}),
            status_code=400,
            mimetype="application/json"
        )
    
    # Check if this is a poll request (instance_id provided)
    instance_id = req_body.get("instance_id")
    
    if instance_id:
        # ===== POLL MODE =====
        logging.info(f"[ASYNC] Polling status for instance_id: {instance_id}")
        
        try:
            status = await client.get_status(instance_id)
            
            if status is None:
                return func.HttpResponse(
                    json.dumps({"error": f"No orchestration found with instance_id: {instance_id}"}),
                    status_code=404,
                    mimetype="application/json"
                )
            
            runtime_status = status.runtime_status.name if status.runtime_status else "Unknown"
            custom_status = status.custom_status or {}
            
            # Check if completed
            if runtime_status == "Completed":
                logging.info(f"[ASYNC] Orchestration {instance_id} completed")
                return func.HttpResponse(
                    json.dumps({
                        "status": "completed",
                        "instance_id": instance_id,
                        "runtime_status": runtime_status,
                        "output": status.output
                    }, default=str),
                    status_code=200,
                    mimetype="application/json"
                )
            
            # Check if failed
            elif runtime_status == "Failed":
                logging.warning(f"[ASYNC] Orchestration {instance_id} failed")
                return func.HttpResponse(
                    json.dumps({
                        "status": "failed",
                        "instance_id": instance_id,
                        "runtime_status": runtime_status,
                        "error": str(status.output) if status.output else "Unknown error",
                        "custom_status": custom_status
                    }, default=str),
                    status_code=200,
                    mimetype="application/json"
                )
            
            # Still running
            else:
                logging.info(f"[ASYNC] Orchestration {instance_id} still running: {runtime_status}")
                return func.HttpResponse(
                    json.dumps({
                        "status": "running",
                        "instance_id": instance_id,
                        "runtime_status": runtime_status,
                        "custom_status": custom_status
                    }, default=str),
                    status_code=202,
                    mimetype="application/json"
                )
                
        except Exception as e:
            logging.exception(f"[ASYNC] Error polling status: {e}")
            return func.HttpResponse(
                json.dumps({"error": f"Failed to check status: {str(e)}"}),
                status_code=500,
                mimetype="application/json"
            )
    
    else:
        # ===== START MODE =====
        logging.info("[ASYNC] Starting new orchestration")
        
        # Validate required parameters
        parameters = req_body.get("parameters", {})
        if not parameters:
            return func.HttpResponse(
                json.dumps({"error": "Missing 'parameters' in request body"}),
                status_code=400,
                mimetype="application/json"
            )
        
        # Generate request_id for tracing
        request_id = str(uuid.uuid4())[:8]
        start_time = datetime.now(timezone.utc).isoformat()
        
        # Inject tracing metadata
        req_body["_request_id"] = request_id
        req_body["_start_time"] = start_time
        
        logging.info(f"[ASYNC][{request_id}] Starting orchestration for user={parameters.get('user_email')}, task={parameters.get('task_type')}")
        
        try:
            # Start the orchestration
            instance_id = await client.start_new(
                orchestration_function_name="promptflow_orchestrator",
                client_input=req_body
            )
            
            logging.info(f"[ASYNC][{request_id}] Orchestration started: instance_id={instance_id}")
            
            return func.HttpResponse(
                json.dumps({
                    "status": "accepted",
                    "instance_id": instance_id,
                    "request_id": request_id,
                    "message": "Orchestration started. Poll this endpoint with instance_id to check status."
                }),
                status_code=202,
                mimetype="application/json"
            )
            
        except Exception as e:
            logging.exception(f"[ASYNC][{request_id}] Failed to start orchestration: {e}")
            return func.HttpResponse(
                json.dumps({
                    "error": f"Failed to start orchestration: {str(e)}",
                    "request_id": request_id
                }),
                status_code=500,
                mimetype="application/json"
            )