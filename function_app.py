 #sudo docker build --rm -t docker-causal .
#sudo docker compose --profile all up

import azure.functions as func
import logging
import json
import os
from datetime import datetime, timezone

import json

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
from blueprints.bp_impact import bp_impact
from blueprints.bp_mlendpoint import bp_mlendpoint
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
app.register_functions(bp_impact)
app.register_functions(bp_mlendpoint)
app.register_functions(bp_prompt)
app.register_functions(bp_promptflow)
app.register_functions(bp_sharepoint)
app.register_functions(bp_sidebar)
app.register_functions(bp_testing)

SITE_ID = os.getenv("SITE_ID")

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
