import azure.functions as func
from datetime import datetime
import json
import logging

from utils.utils_chat import generate_followup_questions
from utils.utils_db import update_followup_questions, update_followup_error
from utils.utils_observability import trace_operation

bp_followup = func.Blueprint()

@bp_followup.function_name(name="generate_followup")
@bp_followup.route(route="generate_followup", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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
        with trace_operation("followup_generation", {
            "query": query[:200],
            "audience": audience_selected,
            "task_type": task_type,
        }):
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