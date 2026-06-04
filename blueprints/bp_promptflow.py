import azure.durable_functions as dfns
import azure.functions as func
import json
import logging
import os
import time
import uuid

from utils.utils_form_values_to_html import ensure_query_from_form_values, form_values_to_html
from utils.utils_app import has_valid_response
from utils.utils_db import insert_submit_row, get_job_status, get_completed_job_response
from utils.utils_promptflow import promptflow_local, _format_status_response
from utils.utils_testing import TESTING_KEYS
from utils.utils_observability import trace_operation

bp_promptflow = func.Blueprint()

@bp_promptflow.function_name(name="promptflow")
@bp_promptflow.route(route="promptflow", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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

    # Extract request attributes for trace context
    try:
        req_body = req.get_json()
        req_params = req_body.get("parameters", {})
        trace_attrs = {
            "query": str(req_params.get("query", ""))[:200],
            "task_type": req_params.get("task_type"),
            "user_email": req_params.get("user_email"),
        }
    except Exception:
        trace_attrs = {}

    with trace_operation("promptflow", trace_attrs):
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

# ============================================================================
# SUBMIT / STATUS API  -  Django-friendly polling pattern
# ============================================================================
#
# These endpoints expose a simple submit-then-poll interface using
# chat_session_id + row_key as the polling key (no instance_id exposed).
#
# Endpoints:
#   POST /api/promptflow/submit  - Submit job, returns 202 with row_key
#   GET  /api/promptflow/status   - Poll by chat_session_id + row_key
# ============================================================================

@bp_promptflow.function_name(name="promptflow_submit")
@bp_promptflow.route(route="promptflow/submit", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
@bp_promptflow.durable_client_input(client_name="client")
async def promptflow_submit(req: func.HttpRequest, client: dfns.DurableOrchestrationClient) -> func.HttpResponse:
    """
    Submit a promptflow job for async processing.

    Starts a durable orchestration and inserts a minimal ACCEPTED row in the DB.
    Returns immediately with chat_session_id + row_key for status polling.

    Request:
        POST /api/promptflow/submit
        Body: Same as /api/promptflow

    Response:
        HTTP 202:
        {
            "success": true,
            "status": "accepted",
            "chat_session_id": "string",
            "row_key": "string"
        }
    """
    request_id = str(uuid.uuid4())[:8]
    logging.info(f"[SUBMIT][{request_id}] Received submit request")

    try:
        try:
            req_body = req.get_json()
        except ValueError:
            return func.HttpResponse(
                json.dumps({"success": False, "error": "InvalidJSON", "message": "Invalid JSON in request body"}),
                status_code=400, mimetype="application/json"
            )

        params = req_body.get("parameters", {})
        if not params:
            return func.HttpResponse(
                json.dumps({"success": False, "error": "MissingParameters", "message": "Missing 'parameters' in request body"}),
                status_code=400, mimetype="application/json"
            )

        try:
            params = ensure_query_from_form_values(params=dict(params), html_builder=form_values_to_html)
        except ValueError as exc:
            return func.HttpResponse(
                json.dumps({"success": False, "error": "MissingField", "message": str(exc)}),
                status_code=400, mimetype="application/json"
            )

        chat_session_id = params.get("chat_session_id", "")
        if not chat_session_id:
            return func.HttpResponse(
                json.dumps({"success": False, "error": "MissingField", "message": "chat_session_id is required"}),
                status_code=400, mimetype="application/json"
            )

        row_key = params.get("row_key", "")
        if not row_key:
            return func.HttpResponse(
                json.dumps({"success": False, "error": "MissingField", "message": "row_key is required"}),
                status_code=400, mimetype="application/json"
            )
        # Generate a stable instance_id upfront so the activity can
        # carry it through to insert_initial_response (prevents the
        # MERGE UPDATE from wiping the value set by insert_submit_row).
        instance_id = f"{row_key}-orch"
        params["_instance_id"] = instance_id

        req_body["parameters"] = params
        req_body["_request_id"] = request_id
        req_body["_start_time"] = time.time()

        # Start durable orchestration with explicit instance_id
        instance_id = await client.start_new(
            orchestration_function_name="promptflow_orchestrator",
            instance_id=instance_id,
            client_input=req_body
        )

        logging.info(f"[SUBMIT][{request_id}] Orchestration started: instance_id={instance_id}, row_key={row_key}")

        # Insert minimal ACCEPTED row so status endpoint finds it immediately
        insert_submit_row(
            row_key=row_key,
            chat_session_id=chat_session_id,
            user_email=params.get("user_email", ""),
            instance_id=instance_id,
            task_type=params.get("task_type", ""),
            query=params.get("query", ""),
            prompt_id=params.get("prompt_id"),
            form_values=params.get("form_values"),
            brief_html=params.get("brief_html")
        )

        return func.HttpResponse(
            json.dumps({
                "success": True,
                "status": "accepted",
                "chat_session_id": chat_session_id,
                "row_key": row_key
            }),
            status_code=202, mimetype="application/json"
        )

    except Exception as e:
        logging.exception(f"[SUBMIT][{request_id}] Failed: {e}")
        return func.HttpResponse(
            json.dumps({"success": False, "error": "InternalError", "message": str(e)}),
            status_code=500, mimetype="application/json"
        )


@bp_promptflow.function_name(name="promptflow_status")
@bp_promptflow.route(route="promptflow/status", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
@bp_promptflow.durable_client_input(client_name="client")
async def promptflow_status(req: func.HttpRequest, client: dfns.DurableOrchestrationClient) -> func.HttpResponse:
    """
    Check the status of a submitted promptflow job.

    Uses chat_session_id + row_key to look up the job in the DB,
    then checks durable orchestration status for the full result.

    Request:
        GET /api/promptflow/status?chat_session_id=...&row_key=...

    Response:
        Processing (HTTP 202):
        {"success": true, "status": "processing", "stage": "ACTIVITY_RUNNING"}

        Completed (HTTP 200):
        {"success": true, "status": "completed", "data": {...}}

        Failed (HTTP 200):
        {"success": false, "status": "failed", "error": "...", "message": "..."}

        Not Found (HTTP 404):
        {"success": false, "error": "NotFound", "message": "Job not found or expired"}
    """
    chat_session_id = req.params.get("chat_session_id", "")
    row_key = req.params.get("row_key", "")

    if not chat_session_id or not row_key:
        return func.HttpResponse(
            json.dumps({"success": False, "error": "MissingParameters", "message": "chat_session_id and row_key are required"}),
            status_code=400, mimetype="application/json"
        )

    logging.info(f"[STATUS] Checking: chat_session_id={chat_session_id}, row_key={row_key}")

    try:
        job = get_job_status(chat_session_id, row_key)

        if not job:
            return func.HttpResponse(
                json.dumps({"success": False, "error": "NotFound", "message": "Job not found or expired"}),
                status_code=404, mimetype="application/json"
            )

        db_status = job["status"]
        instance_id = job.get("instance_id")

        # ---- COMPLETED ----
        if db_status == "DONE" and instance_id:
            try:
                durable_status = await client.get_status(instance_id)
                if durable_status and durable_status.runtime_status:
                    runtime_name = durable_status.runtime_status.name

                    # Happy path: durable has full output
                    if runtime_name == "Completed" and durable_status.output:
                        return func.HttpResponse(
                            json.dumps({
                                "success": True,
                                "status": "completed",
                                "data": _format_status_response(durable_status.output)
                            }, default=str),
                            status_code=200, mimetype="application/json"
                        )

                    # Race condition: DB wrote DONE but orchestrator still running
                    if runtime_name in ("Running", "Pending"):
                        logging.warning(f"[STATUS] Race detected: DB=DONE but durable={runtime_name} for {instance_id}")
                        stage = "ACTIVITY_RUNNING"
                        if durable_status.custom_status and isinstance(durable_status.custom_status, dict):
                            stage = durable_status.custom_status.get("stage", stage)
                        return func.HttpResponse(
                            json.dumps({"success": True, "status": "processing", "stage": stage}),
                            status_code=202, mimetype="application/json"
                        )
            except Exception as e:
                logging.warning(f"[STATUS] Durable check failed for {instance_id}: {e}")

            # Fallback: durable output expired / unavailable — read full response from DB
            db_response = get_completed_job_response(chat_session_id, row_key)
            if db_response:
                return func.HttpResponse(
                    json.dumps({"success": True, "status": "completed", "data": db_response}, default=str),
                    status_code=200, mimetype="application/json"
                )

            # DB response columns not committed yet — keep polling
            logging.warning(f"[STATUS] DB=DONE but no response data yet for row_key={row_key}")
            return func.HttpResponse(
                json.dumps({"success": True, "status": "processing", "stage": "FINALIZING"}),
                status_code=202, mimetype="application/json"
            )

        # ---- FAILED ----
        if db_status == "FAILED":
            return func.HttpResponse(
                json.dumps({"success": False, "status": "failed", "error": "GenerationFailed", "message": "Content generation failed"}),
                status_code=200, mimetype="application/json"
            )

        # ---- ACCEPTED / WIP  (still processing) ----
        custom_status = {}
        if instance_id:
            try:
                durable_status = await client.get_status(instance_id)
                if durable_status:
                    if durable_status.custom_status:
                        custom_status = durable_status.custom_status

                    runtime = durable_status.runtime_status
                    # Durable completed but DB never updated (daemon thread failed)
                    if runtime and runtime.name == "Completed":
                        output = durable_status.output
                        if output and isinstance(output, dict):
                            if output.get("status") == "error":
                                return func.HttpResponse(
                                    json.dumps({
                                        "success": False,
                                        "status": "failed",
                                        "error": output.get("error_type", "GenerationFailed"),
                                        "message": output.get("message", "Content generation failed")
                                    }),
                                    status_code=200, mimetype="application/json"
                                )
                            return func.HttpResponse(
                                json.dumps({
                                    "success": True,
                                    "status": "completed",
                                    "data": _format_status_response(output)
                                }, default=str),
                                status_code=200, mimetype="application/json"
                            )
                        # Completed with no usable output
                        return func.HttpResponse(
                            json.dumps({
                                "success": False,
                                "status": "failed",
                                "error": "EmptyOutput",
                                "message": "Orchestration completed but produced no output"
                            }),
                            status_code=200, mimetype="application/json"
                        )

                    # Durable framework itself failed
                    if runtime and runtime.name == "Failed":
                        return func.HttpResponse(
                            json.dumps({
                                "success": False,
                                "status": "failed",
                                "error": "OrchestrationFailed",
                                "message": "Orchestration failed unexpectedly"
                            }),
                            status_code=200, mimetype="application/json"
                        )
            except Exception:
                pass

        return func.HttpResponse(
            json.dumps({
                "success": True,
                "status": "processing",
                "stage": custom_status.get("stage", db_status)
            }),
            status_code=202, mimetype="application/json"
        )

    except Exception as e:
        logging.exception(f"[STATUS] Error: {e}")
        return func.HttpResponse(
            json.dumps({"success": False, "error": "InternalError", "message": str(e)}),
            status_code=500, mimetype="application/json"
        )


# ============================================================================
# DURABLE FUNCTIONS ENGINE - Orchestrator + Activity
# ============================================================================
# Used by promptflow_submit (and the sync path via insert_initial_response).
# ============================================================================

@bp_promptflow.function_name(name="promptflow_orchestrator")
@bp_promptflow.orchestration_trigger(context_name="context")
def promptflow_orchestrator(context: dfns.DurableOrchestrationContext):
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
    retry_options = dfns.RetryOptions(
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


@bp_promptflow.function_name(name="activity_run_promptflow")
@bp_promptflow.activity_trigger(input_name="input_params")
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