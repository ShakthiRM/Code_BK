import azure.functions as func
from datetime import datetime, timezone
import json
import logging
import os

from utils.utils_connections import get_sql_connection

bp_feedback = func.Blueprint()

#SQL TABLES
GAI_Responses= os.getenv("GAI_Responses", "GAI_Responses")
OverallFeedback = os.getenv("OverallFeedback", "OverallFeedback")

@bp_feedback.function_name(name="OverallFeedback")
@bp_feedback.route(route="OverallFeedback", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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


@bp_feedback.function_name(name="FeedbackUpdate")
@bp_feedback.route(route="FeedbackUpdate", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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
