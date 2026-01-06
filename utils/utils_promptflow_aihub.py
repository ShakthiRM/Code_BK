import urllib.request
import json
import logging
from utils.utils_creds import token_provider_ml
import os

# enter details of your Azure Machine Learning workspace
AI_HUB_ENDPOINT_URL = os.getenv("AI_HUB_ENDPOINT_URL")
AI_HUB_DEPLOYMENT_NAME = os.getenv("AI_HUB_DEPLOYMENT_NAME")

def call_azure_ml_endpoint(data):
    """
    Call an Azure ML endpoint with the provided data.
    
    Args:
        data (dict): The request data to send
        
    Returns:
        bytes: The response data from the endpoint
        
    Raises:
        urllib.error.HTTPError: If the request fails
    """
    # Prepare request
    body = str.encode(json.dumps(data))
    bearer_token = token_provider_ml()
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'Authorization': ('Bearer ' + bearer_token),
        'azureml-model-deployment': AI_HUB_DEPLOYMENT_NAME
    }
    
    req = urllib.request.Request(AI_HUB_ENDPOINT_URL, body, headers)
    
    try:
        response = urllib.request.urlopen(req)
        result_bytes = response.read()
        result = json.loads(result_bytes.decode("utf8", 'ignore'))
        return result['response_text'], result['metrics']
    except urllib.error.HTTPError as error:
        logging.error("The request failed with status code: " + str(error.code))
        
        # Sanitize error details for metrics while still logging full traceback
        exc_type = type(error)
        module = exc_type.__module__
        qualname = exc_type.__qualname__
        if module == "builtins":
            error_details = f"Error in Azure ML Endpoint: {qualname}: {error}"
        else:
            error_details = f"Error in Azure ML Endpoint: {module}.{qualname}: {error}"
        logging.exception(error_details, exc_info=True)
        
        # Log the headers - they include the request ID and the timestamp, which are useful for debugging the failure
        logging.error(error.info())
        logging.error(error.read().decode("utf8", 'ignore'))
        raise