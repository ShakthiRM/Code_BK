import azure.functions as func
import json
import logging
import os
import pyodbc

from utils.utils_connections import get_sql_connection
from utils.utils_db import get_prompt_history, get_share_session_history

bp_chat = func.Blueprint()

#SQL TABLES
GAI_Responses= os.getenv("GAI_Responses", "GAI_Responses")
PromptHistoryTitle=os.getenv("PromptHistoryTitle", "PromptHistoryTitle")
ShareChatSessionMapping=os.getenv("ShareChatSessionMapping","ShareChatSessionMapping")

@bp_chat.function_name(name="prompthistory")
@bp_chat.route(route="prompthistory", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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

@bp_chat.function_name(name="MyTask")
@bp_chat.route(route="MyTask", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)   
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

@bp_chat.function_name(name="share_session_id_mapping")
@bp_chat.route(route="share_session_id_mapping", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)   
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


@bp_chat.function_name(name="share_session_history")
@bp_chat.route(route="share_session_history", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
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