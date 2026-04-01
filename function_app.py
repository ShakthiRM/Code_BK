 #sudo docker build --rm -t docker-causal .
#sudo docker compose --profile all up

import azure.functions as func
import logging
import json
import os
from datetime import datetime, timezone
import concurrent.futures
import json
import requests
# from rich.pretty import pretty_repr

from utils.utils_secure_azure_credential import get_secure_credential
from utils.utils_db import get_impact_tracker_tasks, get_impact_submission_summary, get_unique_ama_users, get_impact_leadership, update_impact_tracker, snooze_impact_tracker
from utils.utils_email import process_impact_tracker_emails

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

# DOCUMENTINTELLIGENCE_ENDPOINT="https://cap-dev-dms-di.cognitiveservices.azure.com/"
# account_url = "https://capdevdmssecurestorage.blob.core.windows.net"

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

# Register blueprints (modular endpoints)
from blueprints.bp_audience import bp_audience
from blueprints.bp_blog import bp_blog
from blueprints.bp_chat import bp_chat
from blueprints.bp_feedback import bp_feedback
from blueprints.bp_followup import bp_followup
from blueprints.bp_image import bp_image
from blueprints.bp_prompt import bp_prompt
from blueprints.bp_promptflow import bp_promptflow
from blueprints.bp_sharepoint import bp_sharepoint
from blueprints.bp_sidebar import bp_sidebar
from blueprints.bp_testing import bp_testing

app.register_functions(bp_audience)
app.register_functions(bp_blog)
app.register_functions(bp_chat)
app.register_functions(bp_feedback)
app.register_functions(bp_followup)
app.register_functions(bp_image)
app.register_functions(bp_prompt)
app.register_functions(bp_promptflow)
app.register_functions(bp_sharepoint)
app.register_functions(bp_sidebar)
app.register_functions(bp_testing)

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



@app.function_name(name="impacttracker_mail_trigger")
@app.timer_trigger(schedule="0 0 9 * * 5",arg_name="impact_mail_timer",run_on_startup=False)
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
        credential = get_secure_credential()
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

        credential = get_secure_credential()
        token = credential.get_token("https://ml.azure.com/.default").token

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "azureml-model-deployment": deployment_name
        }

        results = {}

        with concurrent.futures.ThreadPoolExecutor(max_workers=parallel_calls) as executor:
            futures = [
                executor.submit(call_ml_endpoint, endpoint_url, headers, payload)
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

        credential = get_secure_credential()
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
