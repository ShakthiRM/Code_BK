import requests
import json
import logging
from utils.utils_creds import token_provider_ml
from utils.utils_app import validate_llm_response, EmptyResponseError
import os

# enter details of your Azure Machine Learning workspace
AI_HUB_ENDPOINT_URL = os.getenv("AML_ENDPOINT_URL", "https://ama-production.westus2.inference.ml.azure.com/score")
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
            - metrics (dict): Performance and usage metrics from the endpoint
        
    Raises:
        requests.exceptions.HTTPError: If the request fails
    """
    # Prepare request

    bearer_token = token_provider_ml()
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Authorization': ('Bearer ' + bearer_token),
        'azureml-model-deployment': AI_HUB_DEPLOYMENT_NAME
    }
    
    try:
        response = requests.post(
            AI_HUB_ENDPOINT_URL,
            headers=headers,
            json=data,
            timeout=Timeout_Seconds
        )
        
        # Raise exception for HTTP errors
        response.raise_for_status()
        
        # Parse the JSON response
        response_data = response.json()
        
        # Extract response_text and metrics from the parsed data
        # Adjust these keys based on your actual endpoint response structure
        response_text = response_data.get('response_text')
        metrics = response_data.get('metrics', data.get('metrics', []))
        logging.info(metrics)
        # Validate response_text - raises EmptyResponseError if None/empty/too short
        validate_llm_response(response_text, context="Azure ML Endpoint")
        
        return response_text, metrics
    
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

        raise