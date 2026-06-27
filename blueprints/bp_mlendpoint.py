import azure.functions as func
import concurrent.futures
import json
import logging
import os
import requests

from urllib.parse import urlparse

from utils.utils_secure_azure_credential import get_secure_credential
from utils.utils_promptflow_aihub import call_ml_endpoint

bp_mlendpoint = func.Blueprint()

# ---------------------------------------------------------------------------
# Security guards for the ML test endpoints (CONS-01 / Bug 2307)
#
# These endpoints previously read 'endpoint_url' directly from the request body
# and attached a Managed Identity bearer token to it, allowing SSRF / token
# exfiltration. The helpers below enforce that:
#   1. The test endpoints are disabled unless explicitly enabled via env flag.
#   2. The destination URL is resolved from server configuration ONLY and is
#      validated against an allowlist of Azure ML inference hosts BEFORE any
#      token is acquired.
#   3. The fan-out (parallel_calls) is bounded to a safe maximum.
# ---------------------------------------------------------------------------

# Suffix that a destination host must end with to be considered a trusted
# Azure ML inference endpoint. Overridable via app setting for sovereign clouds.
ALLOWED_ML_HOST_SUFFIX = os.getenv(
    "ALLOWED_ML_HOST_SUFFIX", ".inference.ml.azure.com"
)

# Hard upper bound on concurrent fan-out requests to prevent resource exhaustion.
# Clamp to at least 1 to avoid ThreadPoolExecutor(max_workers=0/-n) ValueError.
try:
    MAX_PARALLEL_CALLS = max(1, int(os.getenv("MAX_PARALLEL_CALLS", "10")))
except (TypeError, ValueError):
    MAX_PARALLEL_CALLS = 10


def _ml_test_endpoints_enabled() -> bool:
    """Return True only when the ML test endpoints are explicitly enabled.

    Defaults to disabled so the diagnostic routes are inert in staging/prod
    unless ENABLE_ML_TEST_ENDPOINTS is set to "1". Follows the handler-level
    gating convention used by bp_health.py.
    """
    return os.getenv("ENABLE_ML_TEST_ENDPOINTS", "0").strip() == "1"


def _disabled_response() -> func.HttpResponse:
    """Standard response returned when the test endpoints are disabled."""
    return func.HttpResponse(
        json.dumps({
            "status": "disabled",
            "message": "ML test endpoints are disabled in this environment."
        }),
        mimetype="application/json",
        status_code=404
    )


def _is_allowed_ml_endpoint(url: str) -> bool:
    """Validate that 'url' is an HTTPS Azure ML inference endpoint.

    A destination is only trusted when it uses the https scheme and its host
    ends with the configured Azure ML inference suffix. This is checked BEFORE
    a Managed Identity token is ever minted, eliminating the confused-deputy /
    SSRF token-exfiltration path.
    """
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url)
    except ValueError:
        return False

    if parsed.scheme != "https":
        return False

    host = (parsed.hostname or "").lower()
    if not host:
        return False

    suffix = (ALLOWED_ML_HOST_SUFFIX or "").strip().lower()
    if not suffix:
        return False

    return host.endswith(suffix)


def _bounded_parallel_calls(value) -> int:
    """Clamp the requested parallel_calls into the range [1, MAX_PARALLEL_CALLS]."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 1
    if n < 1:
        return 1
    return min(n, MAX_PARALLEL_CALLS)

#-----------------AI Foundry Testing -----------------

@bp_mlendpoint.function_name(name="InvokeAIHubEndpoint")
@bp_mlendpoint.route(route="invoke_ai_hub_endpoint", methods=["POST"])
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

@bp_mlendpoint.function_name(name="CallSampleEndpoint")
@bp_mlendpoint.route(route="call-sample-endpoint", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def call_sample_endpoint(req: func.HttpRequest) -> func.HttpResponse:

    try:
        if not _ml_test_endpoints_enabled():
            return _disabled_response()

        try:
            payload = req.get_json()
        except ValueError:
            return func.HttpResponse(
                json.dumps({"status": "error", "message": "Request body must be valid JSON"}),
                mimetype="application/json",
                status_code=400
            )

        # Destination is resolved from server configuration ONLY. The caller is
        # not permitted to supply 'endpoint_url' (CONS-01: prevents SSRF / token
        # exfiltration via a caller-controlled URL).
        endpoint_url = os.getenv("SAMPLE_ENDPOINT_URL")
        deployment_name = os.getenv("SAMPLE_DEPLOYMENT_NAME")
        parallel_calls = _bounded_parallel_calls(payload.get("parallel_calls", 10))

        if not endpoint_url or not deployment_name:
            return func.HttpResponse(
                json.dumps({
                    "status": "error",
                    "message": "Endpoint configuration missing"
                }),
                mimetype="application/json",
                status_code=500
            )

        # Validate the configured destination BEFORE minting any token.
        if not _is_allowed_ml_endpoint(endpoint_url):
            logging.error(
                "Configured SAMPLE_ENDPOINT_URL is not an allowed Azure ML host."
            )
            return func.HttpResponse(
                json.dumps({
                    "status": "error",
                    "message": "Configured endpoint is not an allowed Azure ML host."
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

@bp_mlendpoint.function_name(name="ml_openai_testing")
@bp_mlendpoint.route(route="ml_openai_testing", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def ml_openai_testing(req: func.HttpRequest) -> func.HttpResponse:

    try:
        if not _ml_test_endpoints_enabled():
            return _disabled_response()

        try:
            payload = req.get_json()
        except ValueError:
            return func.HttpResponse(
                json.dumps({
                    "status": "error",
                    "message": "Invalid JSON payload."
                }),
                mimetype="application/json",
                status_code=400
            )

        # Destination is resolved from server configuration ONLY (CONS-01).
        endpoint_url = os.getenv("OPENAI_TEST__ENDPOINT_URL")
        deployment_name = os.getenv("OPENAI_TEST_DEPLOYMENT_NAME")
        parallel_calls = _bounded_parallel_calls(payload.get("parallel_calls", 1))

        if not endpoint_url or not deployment_name:
            return func.HttpResponse(
                json.dumps({
                    "status": "error",
                    "message": "Endpoint configuration missing"
                }),
                mimetype="application/json",
                status_code=500
            )

        # Validate the configured destination BEFORE minting any token.
        if not _is_allowed_ml_endpoint(endpoint_url):
            logging.error(
                "Configured OPENAI_TEST__ENDPOINT_URL is not an allowed Azure ML host."
            )
            return func.HttpResponse(
                json.dumps({
                    "status": "error",
                    "message": "Configured endpoint is not an allowed Azure ML host."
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