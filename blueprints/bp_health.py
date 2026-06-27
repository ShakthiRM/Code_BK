import azure.functions as func
import json
import logging
import os
from datetime import datetime, timezone

bp_health = func.Blueprint()

# Health Check APIs

@bp_health.function_name(name="health_check_critical")
@bp_health.route(route="health/critical_functions", methods=["GET", "POST"], auth_level=func.AuthLevel.FUNCTION)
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

@bp_health.function_name(name="health_check_timer")
@bp_health.timer_trigger(schedule="0 0 */2 * * *", arg_name="health_timer", run_on_startup=False)
def health_check_timer(health_timer: func.TimerRequest) -> None:
    """
    Timer trigger that runs every 2 hours to test critical functions.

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
