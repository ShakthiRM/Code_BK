import azure.functions as func
import concurrent.futures
import json
import logging
import os
import requests

from utils.utils_secure_azure_credential import get_secure_credential
from utils.utils_promptflow_aihub import call_ml_endpoint

bp_mlendpoint = func.Blueprint()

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

@bp_mlendpoint.function_name(name="ml_openai_testing")
@bp_mlendpoint.route(route="ml_openai_testing", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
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