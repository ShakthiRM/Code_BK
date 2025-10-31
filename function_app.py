 #sudo docker build --rm -t docker-causal .
#sudo docker compose --profile all up

import azure.functions as func
import logging
import pyodbc

import pandas as pd
import json
import os

from datetime import datetime, timedelta, timezone
import asyncio

import threading
import base64

import concurrent.futures

from azure.storage.blob import (    
    generate_blob_sas,
    BlobSasPermissions
)
from utils.utils_blob import update_sql_table,blog_status_update,upload_blob_data
from utils.utils_image import  process_single_image_async,update_sql_table_image
from utils.utils_creds import request_user_delegation_key
from utils.utils_connections import get_sql_connection
from utils.utils_db import _build_response_output, _build_new_response_output, get_impact_tracker_tasks,get_unique_ama_users, get_impact_leadership, update_impact_tracker, snooze_impact_tracker, insert_initial_response, update_response_failed,update_final_response, update_response_error, update_followup_questions, update_followup_error, get_prompt_history, get_share_session_history 
from utils.utils_email import send_email, process_impact_tracker_emails

from utils.utils_blob import blob_service_client, DefaultAzureCredential, BlobServiceClient
from utils.utils_chat import (
        extract_and_validate_parameters, prepare_query, build_chat_history,
        format_conversation,  
        generate_followup_questions, generate_followup_questions_unified,
        is_multi_audience_request, run_multi_audience_queries,
        format_multi_audience_responses, generate_similarities_differences,update_followups,unified_message_prompt,
        generate_unified_message, get_persona_details, format_reply, replace_format_reply
    )

from utils.utils_testing import *

logger = logging.getLogger(__name__)


# Custom exception for LLM generation errors
class LLMGenerationError(Exception):
    """Raised when LLM returns an error response"""
    def __init__(self, message, llm_logs=None, aoai_endpoint=None, retriever_type=None, params=None):
        super().__init__(message)
        self.llm_logs = llm_logs
        self.aoai_endpoint = aoai_endpoint
        self.retriever_type = retriever_type
        self.params = params


MULTIMODAL_CONTAINER="ama-blog-content"
# DOCUMENTINTELLIGENCE_ENDPOINT="https://cap-dev-dms-di.cognitiveservices.azure.com/"
# account_url = "https://capdevdmssecurestorage.blob.core.windows.net"

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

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

        allowed_combinations = {
            "AI Sentiment": ["AI Optimist", "AI Neutral", "AI Pessimist"],
            "BDM": ["BDM"],
            "Developers": ["Developers Overall", "AI Developer", "Decision Maker", "Enterprise Developer", "ISV/SDC Developer"],
            "Gaming": ["General Gamers", "Xbox Gamers"],
            "ITDM": ["ITDM"],
            "iWorker":["iWorker"],
            "Microsoft 365 Consumer": ["Microsoft 365 Consumer"],
            "Policy Insiders": ["EU Total", "US Democrat", "US Republican", "US Total"],
            "Security Decision Maker": ["Security Decision Maker", "CISO", "C - 1", "Other C-Suite", "Risk and Privacy DM"],
            "SMB": ["SMB Overall", "Very Small Market", "Mid Market", "Upper Mid Market"],
            "Windows Replacers": ["Windows Replacers Overall", "Prosumers", "Gamers", "Creators"]
        }
        # allowed_combinations = json.loads(allowed_subaudiences)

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
    try:
        # Parse input JSON
        req_json = req.get_json()
        params = req_json.get("parameters", {})
        chat_session_id = params.get("chat_session_id")
        row_key = params.get("row_key")
        audience_row_key = params.get("audience_row_key")
        feedback = params.get("feedback")

        if not row_key or feedback is None or not chat_session_id:
            return func.HttpResponse(
                "Missing 'row_key', 'feedback', or 'chat_session_id' in request.",
                status_code=400
            )

        conn = get_sql_connection()
        cursor = conn.cursor()

        # Fetch audience_row_key and current feedback for the given row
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

        # --- Multi-audience case ---
        if is_multi_audience:
            audience_keys = [k.strip() for k in db_audience_row_key_str.split(";") if k.strip()]
            
            # Validate provided audience_row_key
            if not audience_row_key or audience_row_key not in audience_keys:
                cursor.close()
                conn.close()
                return func.HttpResponse(
                    f"Invalid or missing audience_row_key. Must be one of {audience_keys}",
                    status_code=400
                )

            # Load existing feedback as JSON if available
            feedback_dict = {}
            if current_feedback and current_feedback.strip().startswith("{"):
                try:
                    feedback_dict = json.loads(current_feedback)
                except json.JSONDecodeError:
                    feedback_dict = {}

            # Update feedback only for this audience
            feedback_dict[audience_row_key] = feedback
            updated_feedback = json.dumps(feedback_dict, ensure_ascii=False)

        # --- Single audience case ---
        else:
            updated_feedback = feedback

        # --- Update database ---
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
            f"Successfully updated feedback for RowKey = {row_key}, ChatSessionID = {chat_session_id}, audience_row_key = {audience_row_key or 'single'}"
        )
        return func.HttpResponse(
            f"Successfully updated feedback for RowKey = {row_key}, ChatSessionID = {chat_session_id}, audience_row_key = {audience_row_key or 'single'}",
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
            "ChatSessionID",
            "Title",
            "TimeDate"
        ]
        columns_str = ", ".join(columns_to_fetch)
        query = f"""
            SELECT {columns_str}
            FROM {PromptHistoryTitle}
            WHERE UserEmail = ?
            ORDER BY TimeDate DESC
        """ 

        cursor.execute(query, user_email)
        rows = cursor.fetchall()

        result = [
            {
                "chat_session_id": row[0],
                "title": row[1],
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

    combined_llm_logs={}
    retriever_type = "MarketingMessageSimplify"
    logging.info('Python HTTP trigger function processed a request.')

    try:
        params = extract_and_validate_parameters(req)

        query = prepare_query(params['query'], params['task_type'], params)
        logging.info(f"user email:{params['user_email']}")

        # Check if this is a multi-audience request
        audiences_list = params['audiences_list']
        is_multi_audience = is_multi_audience_request(params)
        is_unified_message = params.get('is_unified_message', 0)  # Default 0 (not unified)
        logging.info(f"Multi-audience request: {is_multi_audience}, audiences count: {len(audiences_list)}")
        logging.info(f"Unified message mode: {is_unified_message}")

        chat_history = build_chat_history(
            params['chat_session_id'],
            params['user_email'],
            params['task_type'],
            blog_id=params.get('blog_id'),
            image_id=params.get('image_id')
        )

        logging.info(f"Chat history: {chat_history}")
        res_format_conversation,trimmed_conversation = format_conversation(history=chat_history)
     
        starttime = datetime.now(timezone.utc)

        insert_initial_response(params['task_type'], params, trimmed_conversation)

        # Create new event loop for this thread if needed
        try:
            loop = asyncio.get_event_loop()
            if loop.is_closed():
                raise RuntimeError("Event loop is closed")
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        # ============================================================================
        # UNIFIED MESSAGE GENERATION (NEW FUNCTIONALITY)
        # ============================================================================
        if (is_unified_message == 1 or params['query']==unified_message_prompt[0]['Question']) and is_multi_audience:
            # User requested unified message generation (is_unified_message=1 from frontend)
            logging.info("=" * 80)
            logging.info("UNIFIED MESSAGE GENERATION WORKFLOW")
            logging.info("=" * 80)
            
            try:
                # Extract previous response from chat history
                # Search from the end to find the most recent response with 'outputs'
                previous_response = None
                for item in reversed(chat_history):
                    if 'outputs' in item:
                        previous_response = item['outputs']
                        break
                
                if not previous_response:
                    raise ValueError("No previous response found in chat history")
                
                # Get audience details
                audience_1_key = params['audiences_list'][0]['audience_row_key']
                audience_2_key = params['audiences_list'][1]['audience_row_key']
                audience_1_name = params['audiences_list'][0]['audience_selected']
                audience_2_name = params['audiences_list'][1]['audience_selected']
                
                # Parse multi-audience response
                try:
                    response_json = json.loads(previous_response['reply'])
                    audience_1_response = response_json[audience_1_key]
                    audience_2_response = response_json[audience_2_key]
                except Exception as e:
                    logging.warning("Error parsing previous response for unified message")
                    audience_1_response = previous_response['reply']
                    audience_2_response = previous_response['reply']
                
                logging.info(f"Creating unified message for: {audience_1_name} and {audience_2_name}")
                
                # Get audience descriptions
                _, _, _, _, _, audience_1_description_frontend, _ = get_persona_details(audience_1_key)
                _, _, _, _, _, audience_2_description_frontend, _ = get_persona_details(audience_2_key)
                
                # Generate unified message using async function
                loop = asyncio.get_event_loop()
                unified_response, unified_metrics = loop.run_until_complete(
                    generate_unified_message(
                        query=query,
                        audience_1_key=audience_1_key,
                        audience_2_key=audience_2_key,
                        audience_1_name=audience_1_name,
                        audience_2_name=audience_2_name,
                        audience_1_response=audience_1_response,
                        audience_2_response=audience_2_response,
                        audience_1_description_frontend=audience_1_description_frontend,
                        audience_2_description_frontend=audience_2_description_frontend,
                        prompt_version=params['prompt_version']
                    )
                )
                
                # Format the unified response
                formatted_unified = replace_format_reply(format_reply(unified_response))
                
                # Create response in single-audience format (since we're returning one unified response)
                # Use semicolon separator for audience_row_key and audience_selected
                unified_audience_row_key = f"{audience_1_key};{audience_2_key}"
                unified_audience_selected = f"{audience_1_name};{audience_2_name}"
                
                formatted_responses = [{
                    "audience_row_key": unified_audience_row_key,
                    "audience_id": "unified",
                    "audience_selected": unified_audience_selected,
                    "reply": formatted_unified,
                    "reply_unformatted": unified_response,
                    "llm_url": unified_metrics.get("unified_message_llm_used", ""),
                    "llm_error_message": unified_metrics.get("unified_message_error", "")
                }]
                
                logging.info(f"Unified response created successfully")
                logging.info(f"Unified audience_row_key: {unified_audience_row_key}")
                logging.info(f"Unified audience_selected: {unified_audience_selected}")
                
                # Generate follow-ups for the unified response using simplified LLM call
                generated_title, followup_questions, followup_llm_logs = generate_followup_questions_unified(
                    query=params['query'],
                    unified_response=unified_response,
                    task_type=params['task_type'],
                    unified_audience_names=unified_audience_selected
                )
                
                
                # Build output (no similarities/differences for unified message)
                output = _build_new_response_output(
                    responses=formatted_responses,
                    followup_questions=followup_questions,
                    row_key=params['row_key'],
                    chat_session_id=params['chat_session_id'],
                    similarities_differences=""
                )
                
                # Prepare DB update
                results = {
                    'reply_unformatted': unified_response,
                    'reply_formatted': formatted_unified,
                    'retriever_type': 'UnifiedMessage',
                    'mt_filename': '',
                    'no_of_iterations': 1,
                    'aoai_endpoint': unified_metrics.get("unified_message_llm_used", ""),
                    'llm_logs': json.dumps(unified_metrics),
                    'followup_questions': followup_questions,
                    'generated_title': generated_title,
                    'response_comparison': ""
                }
                
                update_final_response(params['row_key'], params['chat_session_id'],
                                    params['user_email'], results)
                
                endtime = datetime.now(timezone.utc)
                
                # Send email
                email_thread = threading.Thread(
                    target=send_email,
                    args=(params['user_email'], params['user_name'], params['query'], 
                          unified_audience_selected,
                          starttime, endtime, formatted_unified, 1, "")
                )
                email_thread.start()
                
                logging.info("=" * 80)
                logging.info("UNIFIED MESSAGE GENERATION COMPLETED SUCCESSFULLY")
                logging.info("=" * 80)
                
                return func.HttpResponse(
                    body=json.dumps(output),
                    status_code=200,
                    mimetype="application/json"
                )
                
            except Exception as unified_error:
                logging.exception(f"Error in unified message generation: {unified_error}")
                # Fall through to normal processing if unified message fails
                logging.warning("Falling back to normal multi-audience processing")
        
     
        # Run queries for all audiences (single or multi)
        logging.info(f"=== RUNNING QUERIES FOR {len(audiences_list)} AUDIENCE(S) ===")

        

        # Run queries in parallel (works for both single and multi-audience)
        processed_results, error_message = loop.run_until_complete(
            run_multi_audience_queries(
                audiences_list=audiences_list,
                query=query,
                conversation=trimmed_conversation,
                no_of_iterations=int(params['no_of_iterations']),
                prompt_version=params['prompt_version']
            )
        )

        # Format responses for new structure
        formatted_responses = format_multi_audience_responses(
            processed_results=processed_results,
            is_multi_audience=is_multi_audience
        )

        # Check for errors
        if error_message:
            logging.warning(f"Query execution had errors: {error_message}")

        endtime = datetime.now(timezone.utc)

        # Generate follow-up questions using first audience's data
        logging.info("Generating follow-up questions")
        
        generated_title, followup_questions, followup_llm_logs = generate_followup_questions(
            query=query,
            audiences_list=audiences_list, 
            formatted_responses=formatted_responses,
            task_type=params['task_type'],
            conversation=trimmed_conversation,
            prompt_version=params['prompt_version']
        )

        followup_questions = update_followups(followup_questions, is_multi_audience )



        # Generate similarities/differences for multi-audience
        similarities_differences = ""
        similarities_differences_metrics = {}
        if is_multi_audience:
            similarities_differences, similarities_differences_metrics = loop.run_until_complete(
                generate_similarities_differences(
                    query=query,
                    responses_list=formatted_responses,
                    audiences_list=audiences_list
                )
            )
            logging.info(f"Similarities/differences generation completed: {similarities_differences_metrics.get('comparison_success', False)}")

        # Build new response output
        output = _build_new_response_output(
            responses=formatted_responses,
            followup_questions=followup_questions,
            row_key=params['row_key'],
            chat_session_id=params['chat_session_id'],
            similarities_differences=similarities_differences
        )

        # Prepare data for database update (using first audience for backward compatibility)
        # For multi-audience, we store responses as JSON in the existing columns
        db_reply_formatted = formatted_responses[0]['reply'] if len(formatted_responses) == 1 else json.dumps({
            r['audience_row_key']: r['reply'] for r in formatted_responses
        })
        db_reply_unformatted = formatted_responses[0]['reply_unformatted'] if len(formatted_responses) == 1 else json.dumps({
            r['audience_row_key']: r['reply_unformatted'] for r in formatted_responses
        })
        
        # Combine LLM URLs and logs
        all_llm_urls = [r['llm_url'] for r in formatted_responses if r['llm_url']]
        combined_llm_url = ", ".join(set(all_llm_urls))
        
        # Build comprehensive LLM logs with detailed metrics for each audience
        comprehensive_llm_logs = {
            "type": "multi_audience" if is_multi_audience else "single_audience",
            "audiences": {},
            "followup_generation": json.loads(followup_llm_logs) if isinstance(followup_llm_logs, str) else followup_llm_logs,
            "similarities_differences": similarities_differences_metrics
        }
        
        # Extract detailed metrics from each audience's response
        for idx, (response_data, audience) in enumerate(zip(processed_results, audiences_list)):
            aud_id = audience['audience_id']
            result = response_data.get("result", {})
            
            logging.info(f"Processing logs for audience {aud_id}")
            logging.info(f"Response data keys: {list(response_data.keys())}")
            logging.info(f"Result keys: {list(result.keys()) if isinstance(result, dict) else 'Not a dict'}")
            
            # Parse the detailed llm_logs from the individual audience response
            llm_logs_str = result.get("llm_logs", "{}")
            logging.info(f"LLM logs type for {aud_id}: {type(llm_logs_str)}")
            if isinstance(llm_logs_str, str):
                logging.info(f"LLM logs preview for {aud_id}: {llm_logs_str[:500]}...")
            
            try:
                detailed_logs = json.loads(llm_logs_str) if isinstance(llm_logs_str, str) else llm_logs_str
            except Exception as parse_error:
                logging.error(f"Failed to parse detailed logs for {aud_id}: {parse_error}")
                detailed_logs = {"error": f"Failed to parse detailed logs: {str(parse_error)}"}
            
            # Extract key metrics from detailed logs for easier access
            main_response_metrics = detailed_logs.get("individual_metrics", [])
            brand_guidelines_metrics = detailed_logs.get("brand_guidelines_metrics", {})
            
            logging.info(f"Brand guidelines metrics for {aud_id}: {brand_guidelines_metrics}")
            logging.info(f"Individual metrics count for {aud_id}: {len(main_response_metrics)}")
            
            comprehensive_llm_logs["audiences"][aud_id] = {
                "llm_url": result.get("aoai_endpoint", ""),
                "error_message": response_data.get("error", ""),
                "success": response_data.get("success", True),
                "response_latency_seconds": detailed_logs.get("overall_latency_seconds", 0),
                "llm_endpoints_used": detailed_logs.get("llm_endpoints_used", []),
                "embed_endpoints_used": detailed_logs.get("embed_endpoints_used", []),
                "iterations": detailed_logs.get("iterations", 1),
                "iterations_completed": detailed_logs.get("iterations_completed", 1),
                "total_retries": detailed_logs.get("total_retries", 0),
                "status": detailed_logs.get("status", "unknown"),
                "individual_metrics": main_response_metrics,  # Detailed per-iteration metrics
                "brand_guidelines_metrics": brand_guidelines_metrics,  # Brand guidelines application metrics
                "timestamp": detailed_logs.get("timestamp", ""),
                "raw_logs_preview": str(detailed_logs)[:200] + "..." if detailed_logs else "No logs"
            }

        results = {
            'reply_unformatted': db_reply_unformatted,
            'reply_formatted': db_reply_formatted,
            'retriever_type': retriever_type,
            'mt_filename': '',  # Not used in new structure
            'no_of_iterations': params['no_of_iterations'],
            'aoai_endpoint': combined_llm_url,
            'llm_logs': json.dumps(comprehensive_llm_logs),
            'followup_questions': followup_questions,
            'generated_title': generated_title,
            'response_comparison': similarities_differences
        }

        update_final_response(params['row_key'], params['chat_session_id'],
                            params['user_email'], results)

        # Get audience names for email
        audience_names = ";".join([aud['audience_selected'] for aud in audiences_list])
        
        email_thread = threading.Thread(
            target=send_email,
            args=(params['user_email'], params['user_name'], query, audience_names,
                  starttime, endtime, db_reply_formatted, params['no_of_iterations'], 
                  similarities_differences)
        )
        email_thread.start()

        return func.HttpResponse(
            body=json.dumps(output),
            status_code=200,
            mimetype="application/json"
        )


    except Exception as e:
        logging.exception("Error in promptflow")

        # Build error response in new format
        error_responses = []
        if 'audiences_list' in locals() and params.get('audiences_list'):
            for audience in params['audiences_list']:
                error_responses.append({
                    "audience_row_key": audience.get('audience_row_key', ''),
                    "audience_id": audience.get('audience_id', ''),
                    "audience_selected": audience.get('audience_selected', ''),
                    "reply": "<p class='bot-response-paragraph'>Please try again!</p>",
                    "reply_unformatted": "Please try again!",
                    "llm_url": "",
                    "llm_error_message": str(e)
                })
        else:
            # Fallback if params not available
            error_responses.append({
                "audience_row_key": "",
                "audience_id": "",
                "audience_selected": "",
                "reply": "<p class='bot-response-paragraph'>Please try again!</p>",
                "reply_unformatted": "Please try again!",
                "llm_url": "",
                "llm_error_message": str(e)
            })

        error_output = _build_new_response_output(
            responses=error_responses,
            followup_questions=[{"title": "", "Question": ""}] * 3,
            row_key=params.get('row_key', '') if 'params' in locals() else '',
            chat_session_id=params.get('chat_session_id', '') if 'params' in locals() else '',
            similarities_differences=""
        )

        if 'params' in locals() and params.get('row_key'):
            update_response_error(
                "", 
                json.dumps({"error": str(e)}), 
                str(e), 
                params['row_key']
            )

        return func.HttpResponse(
            body=json.dumps(error_output),
            status_code=500,
            mimetype="application/json"
        )

@app.function_name(name="generate_followup")
@app.route(route="generate_followup", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def generate_followup_endpoint(req: func.HttpRequest) -> func.HttpResponse:
    """
    Standalone endpoint to generate follow-up questions for an existing response.
    This allows the UI to request follow-ups on-demand without re-running the main promptflow.

    Request body:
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
                    credential=DefaultAzureCredential()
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


        blob_service_client = BlobServiceClient(account_url, credential=DefaultAzureCredential())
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
                    credential=DefaultAzureCredential()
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

## Health Check APIs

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

        final_output = {
            "success": True,
            "data": data,
            "count": len(data),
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



@app.function_name(name="impacttracker_mail_trigger")
@app.timer_trigger(schedule="0 30 9 * * *",arg_name="impact_mail_timer",run_on_startup=False)
def impacttracker_mail_trigger(impact_mail_timer: func.TimerRequest) -> None:
    
    if impact_mail_timer.past_due:
        logging.info('The timer is past due!')

    unique_users = get_unique_ama_users()    
    success, response_data = process_impact_tracker_emails(unique_users)
    utc_timestamp = datetime.now(timezone.utc).isoformat()
    
    logging.info('Impact Tracker email trigger function ran at %s', utc_timestamp)
    logging.info('Email sending results: %s', json.dumps(response_data))


@app.function_name(name="impacttracker_mail")
@app.route(route="impacttracker/mail", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def impacttracker_mail(req: func.HttpRequest) -> func.HttpResponse:
    try:
        
        req_json = req.get_json()
        parameters = req_json["parameters"]
        
        unique_users = get_unique_ama_users()  
        user_email = parameters.get('user_email')
        
        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "User email  is required"}),
                mimetype="application/json",
                status_code=400
            )
        unique_users = [{'user_email':user_email}]
        
        success, response_data = process_impact_tracker_emails(unique_users)
        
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




@app.function_name(name="health_check_timer")
@app.timer_trigger(schedule="0 0 * * * *", arg_name="health_timer", run_on_startup=False)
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
        "environment": "staging",     # or "prod"
        "total_tests": 5,
        "num_workers": 3,
        "base_payload": { ... }      
    }
    """
    try:
        body = req.get_json()
    except Exception:
        return func.HttpResponse("Invalid JSON body.", status_code=400)

    environment = body.get("environment", "prod").lower()
    total_tests = int(body.get("total_tests"))
    num_workers = int(body.get("num_workers"))
    custom_payload = body.get("base_payload")
       

    # Choose payload
    base_payload = custom_payload or DEFAULT_PAYLOADS[environment]
    if environment =='staging':
        function_url = os.getenv("FUNCTION_URLS_STAGING")
    elif environment=='prod':
        function_url= os.getenv("FUNCTION_URLS_PROD")
    else:
        return func.HttpResponse(
            f"Invalid environment '{environment}'. Must be 'staging' or 'prod'.",
            status_code=400
        )



    logging.info(
        f"Starting {total_tests} parallel tests on '{environment.upper()}' with {num_workers} workers..."
    )

    results = []
    success_count = 0
    failure_count = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        futures = [
            executor.submit(run_test, i + 1, function_url, base_payload)
            for i in range(total_tests)
        ]
        for future in concurrent.futures.as_completed(futures):
            res = future.result()
            results.append(res)
            if res["status"] == "SUCCESS":
                success_count += 1
            else:
                failure_count += 1

    summary = {
        "environment": environment,
        "total_tests": total_tests,
        "successes": success_count,
        "failures": failure_count,
        "success_rate": round((success_count / total_tests) * 100, 1) if total_tests else 0,
        "average_latency": round(sum(r["latency"] for r in results if r["latency"]) / success_count, 2)
        if success_count else None,
        "results": results
    }

    return func.HttpResponse(
        body=json.dumps(summary, indent=2),
        mimetype="application/json",
        status_code=200
    )
