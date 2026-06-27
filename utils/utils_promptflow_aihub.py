import requests
import json
import logging
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from utils.utils_creds import token_provider_ml
from utils.utils_app import validate_llm_response, EmptyResponseError
import os

# enter details of your Azure Machine Learning workspace
AI_HUB_ENDPOINT_URL = os.getenv("AML_ENDPOINT_URL", "https://ama-staging.westus2.inference.ml.azure.com/score")
AI_HUB_DEPLOYMENT_NAME = os.getenv("AML_DEPLOYMENT_NAME", "ama-deploy-staging-latest")
Timeout_Seconds = int(os.getenv("TIMEOUT_SECONDS", "300")) # seconds
min_reply_length = int(os.getenv("MIN_REPLY_LENGTH", "10"))  # Minimum acceptable length for a valid response
error_status_code = int(os.getenv("error_status_code", "500"))  # Status code for error handling

def call_azure_ml_endpoint(data):
    """
    Call an Azure ML endpoint with the provided data.
    
    Args:
        data (dict): The request data to send
        
    Returns:
        tuple: A tuple containing:
            - response_text (str): The generated text response
            - metrics (list): Performance and usage metrics from the endpoint, including Azure ML logs
        
    Raises:
        requests.exceptions.HTTPError: If the request fails
    """
    import time
    # Prepare request
    start_time = time.time()

    bearer_token = token_provider_ml()
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Authorization': ('Bearer ' + bearer_token),
        'azureml-model-deployment': AI_HUB_DEPLOYMENT_NAME
    }
    
    try:
        # Use a thread-based hard wall-clock timeout.
        # requests.post(timeout=N) only triggers if the socket is IDLE for N seconds.
        # Azure infra sends TCP keep-alives that reset the idle timer, so the
        # requests timeout may never fire.  This wrapper kills the call after
        # Timeout_Seconds of total elapsed wall-clock time.
        def _do_post():
            return requests.post(
                AI_HUB_ENDPOINT_URL,
                headers=headers,
                json=data,
                timeout=(10, Timeout_Seconds)  # (connect=10s, read=TIMEOUT_SECONDS)
            )

        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_do_post)
            response = future.result(timeout=Timeout_Seconds)  # Hard wall-clock deadline
        
        # Raise exception for HTTP errors
        response.raise_for_status()
        
        # Parse the JSON response
        response_data = response.json()
        end_time = time.time()
        latency_seconds = round(end_time - start_time, 2)
        
        # Extract response_text and metrics from the parsed data
        # Adjust these keys based on your actual endpoint response structure
        response_text = response_data.get('response_text')
        endpoint_metrics = response_data.get('metrics', [])
        
        # Build comprehensive Azure ML logs with request/response metadata
        azure_ml_logs = {
            "endpoint_url": AI_HUB_ENDPOINT_URL,
            "deployment_name": AI_HUB_DEPLOYMENT_NAME,
            "endpoint_latency_seconds": latency_seconds,
            "request_id": response.headers.get('x-request-id', response.headers.get('x-ms-request-id', 'N/A')),
            "content_type": response.headers.get('content-type'),
            "timestamp": datetime.now().isoformat(),
            "status_code": response.status_code
        }
        
        # Normalize metrics to always be a list of dicts (flatten if necessary)
        metrics = []
        if isinstance(endpoint_metrics, list):
            for m in endpoint_metrics:
                if isinstance(m, dict):
                    metrics.append(m)
                elif isinstance(m, list):
                    # Flatten nested lists
                    metrics.extend([item for item in m if isinstance(item, dict)])
                else:
                    # Convert non-dict items to dict format
                    metrics.append({"raw_metric": m})
        elif isinstance(endpoint_metrics, dict):
            metrics.append(endpoint_metrics)
        elif endpoint_metrics:
            metrics.append({"raw_metric": endpoint_metrics})
        
        # If no metrics were extracted, create a default one
        if not metrics:
            metrics.append({})
        
        # Add Azure ML metadata and endpoint info to the first metric entry
        metrics[0]["azure_ml_logs"] = azure_ml_logs
        metrics[0]["success"] = True
        metrics[0]["rag_type"] = "azure_ml_endpoint"
        
        logging.info(f"Azure ML endpoint response latency: {latency_seconds}s, status: {response.status_code}")
        
        # Validate response_text - raises EmptyResponseError if None/empty/too short
        validate_llm_response(response_text, context="Azure ML Endpoint")
        
        return response_text, metrics
    
    except (requests.exceptions.Timeout, FuturesTimeoutError) as timeout_error:
        # Handle both requests.Timeout (socket idle) and FuturesTimeoutError (wall-clock)
        latency_seconds = round(time.time() - start_time, 2)
        if isinstance(timeout_error, FuturesTimeoutError):
            timeout_kind = "Wall-clock hard timeout"
        else:
            timeout_kind = "Socket idle timeout"
        error_details = f"{timeout_kind} (after {Timeout_Seconds}s, actual: {latency_seconds}s): {str(timeout_error)}"
        logging.error(f"Azure ML Endpoint timeout: {error_details}")
        logging.error(f"Request timeout exceeded {Timeout_Seconds} seconds ({timeout_kind})", exc_info=False)
        
        # Return empty response and metrics with error details
        error_metrics = [{
            "error_details": error_details,
            "endpoint_latency_seconds": latency_seconds,
            "status_code": 504,  # Gateway Timeout
            "error_type": type(timeout_error).__name__,
            "timeout_kind": timeout_kind,
            "is_error": True,
            "timeout_seconds": Timeout_Seconds,
            "timestamp": datetime.now().isoformat()
        }]
        return None, error_metrics
    
    except requests.exceptions.HTTPError as error:
        logging.error("The request failed with status code: " + str(error.response.status_code))
        
        # Sanitize error details for metrics while still logging full traceback
        exc_type = type(error)
        module = exc_type.__module__
        qualname = exc_type.__qualname__
        if module == "builtins":
            error_details = f"Error in Azure ML Endpoint: {qualname}: {error}"
        else:
            error_details = f"Error in Azure ML Endpoint: {module}.{qualname}: {error}"
        logging.exception(error_details, exc_info=True)
        
        # Log only safe headers for debugging (avoid logging sensitive auth tokens)
        safe_headers = {
            'request-id': error.response.headers.get('x-request-id', error.response.headers.get('x-ms-request-id', 'N/A')),
            'date': error.response.headers.get('date', 'N/A'),
            'content-type': error.response.headers.get('content-type', 'N/A'),
            'content-length': error.response.headers.get('content-length', 'N/A'),
        }
        logging.error(f"Response headers (safe): {safe_headers}")
        logging.error(f"Response body: {error.response.text}")
        
        # Return empty response and metrics with error details instead of raising
        error_metrics = [{
            "error_details": error_details,
            "status_code": error.response.status_code,
            "response_body_preview": error.response.text[:500],
            "error_type": type(error).__name__,
            "is_error": True
        }]
        return None, error_metrics
    
    except requests.exceptions.RequestException as req_error:
        # Catch any other requests exceptions (ConnectionError, etc)
        latency_seconds = round(time.time() - start_time, 2)
        error_details = f"Request Error in Azure ML Endpoint: {str(req_error)}"
        logging.error(error_details, exc_info=True)
        
        error_metrics = [{
            "error_details": error_details,
            "endpoint_latency_seconds": latency_seconds,
            "error_type": type(req_error).__name__,
            "is_error": True,
            "timestamp": datetime.now().isoformat()
        }]
        return None, error_metrics
    
    except Exception as unexpected_error:
        # Catch any unexpected errors
        latency_seconds = round(time.time() - start_time, 2)
        error_details = f"Unexpected error in Azure ML Endpoint: {type(unexpected_error).__name__}: {str(unexpected_error)}"
        logging.error(error_details, exc_info=True)
        
        error_metrics = [{
            "error_details": error_details,
            "endpoint_latency_seconds": latency_seconds,
            "error_type": type(unexpected_error).__name__,
            "is_error": True,
            "timestamp": datetime.now().isoformat()
        }]
        return None, error_metrics
    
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