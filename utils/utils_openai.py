import json

from sqlalchemy import true
from utils.utils_credential_cache import get_cached_token_provider
import random
import os
import threading
from typing import Dict, Tuple, Optional
# Initialize Azure OpenAI Service client with Entra ID authentication
from llama_index.llms.azure_openai import AzureOpenAI
from llama_index.embeddings.azure_openai import AzureOpenAIEmbedding
from openai import AzureOpenAI as NativeAzureOpenAI
from pydantic import BaseModel

"""
Azure OpenAI Utilities Module
==============================
This module provides utilities for interacting with Azure OpenAI services.

Key functionalities:
- LLM chat instance creation with LlamaIndex AzureOpenAI (with client pooling)
- Embedding model instance creation for vector operations (with client pooling)
- Structured LLM calls with Pydantic response parsing (with client pooling)
- Task-based model configuration (response, follow-up, similarity, etc.)
- Load balancing across multiple Azure OpenAI endpoints

Dependencies:
- Azure OpenAI Service with Entra ID authentication
- LlamaIndex for LLM and embedding abstractions
- Pydantic for structured output validation

Performance optimizations:
- Thread-safe client pooling to reduce initialization overhead
- Clients are cached and reused based on configuration
"""

max_history_length = 5000

## TODO : Add gpt-4o in env
AzOAImodels = {
            "gpt-5-nano": json.loads(os.getenv("AzOAI_model_config_gpt_5_nano", "[]").replace("'",'"')),
            "gpt-4.1": json.loads(os.getenv("AzOAI_model_config_gpt_4_1", "[]").replace("'",'"')),
            "gpt-4.1-mini": json.loads(os.getenv("AzOAI_model_config_gpt_4_1_mini", "[]").replace("'",'"')),
            "gpt-4.1-nano": json.loads(os.getenv("AzOAI_model_config_gpt_4_1_nano", "[]").replace("'",'"')),
            "gpt-4o": json.loads(os.getenv("AzOAI_model_config_gpt_4o", "[]").replace("'",'"')),
            "embedding": json.loads(os.getenv("embedding_config", "[]").replace("'",'"')),
        }

# Token limits per model
AzOAImodels_maxTokens = {
            'gpt-5-nano': 32000,
            'gpt-4.1': 32000,
            'gpt-4.1-mini': 32000,
            "gpt-4.1-nano": 32000,
            "gpt-4o": 16000,
        } 

tasks_config = {
    "response": {"model_name": os.getenv("gpt_model_response", "gpt-4.1"), "timeout": 360},
    "follow_up": {"model_name": os.getenv("gpt_model_followup", "gpt-4.1"), "timeout": 45},
    "similarity_difference": {"model_name": os.getenv("gpt_model_similarity_difference", "gpt-4.1"), "timeout": 45},
    "structured_llm": {"model_name": os.getenv("gpt_model_structured_llm", "gpt-4.1"), "timeout": 45},
    "brand_guidelines": {"model_name": os.getenv("gpt_model_brand_guidelines","gpt-4.1"), "timeout": 45},
}

topK= int(os.getenv("topK", 5))
Ocp_Apim_Subscription_Key=os.getenv("Ocp_Apim_Subscription_Key", "")

# Client pooling infrastructure
_llm_client_pool: Dict[str, Tuple[AzureOpenAI, str, str]] = {}
_embed_client_pool: Dict[str, Tuple[AzureOpenAIEmbedding, str, str]] = {}
_structured_client_pool: Dict[str, Tuple[NativeAzureOpenAI, str, str]] = {}
_pool_lock = threading.Lock()

def _get_llm_cache_key(endpoint: str, deployment: str, model: str, max_tokens: int, timeout: int) -> str:
    """
    Generate cache key for LLM client pooling.
    
    Args:
        endpoint: Azure OpenAI endpoint URL
        deployment: Model deployment name
        model: Model name
        max_tokens: Maximum tokens for response
        timeout: Request timeout in seconds
    
    Returns:
        str: Cache key for client lookup
    """
    return f"llm:{endpoint}:{deployment}:{model}:{max_tokens}:{timeout}"

def _get_embed_cache_key(endpoint: str, deployment: str, model: str) -> str:
    """
    Generate cache key for embedding client pooling.
    
    Args:
        endpoint: Azure OpenAI endpoint URL
        deployment: Model deployment name
        model: Model name
    
    Returns:
        str: Cache key for client lookup
    """
    return f"embed:{endpoint}:{deployment}:{model}"

def _get_structured_cache_key(endpoint: str, deployment: str, timeout: int) -> str:
    """
    Generate cache key for structured LLM client pooling.
    
    Args:
        endpoint: Azure OpenAI endpoint URL
        deployment: Model deployment name
        timeout: Request timeout in seconds
    
    Returns:
        str: Cache key for client lookup
    """
    return f"structured:{endpoint}:{deployment}:{timeout}"

def get_task_config(task: str = 'response'):
    """
    Get model configuration for a specific task type.

    Args:
        task (str, optional): Task type identifier. Defaults to 'response'.
            Valid values: 'response', 'follow_up', 'similarity_difference',
            'structured_llm', 'brand_guidelines'.

    Returns:
        tuple: (model_name, timeout) - Model name string and timeout in seconds.
    """
    task_config = tasks_config[task]
    return task_config['model_name'], task_config['timeout']

def get_llm_chat_instance(selected_instance=None, maxTokens=None, task="response"):
    """
    Create or retrieve a cached LlamaIndex AzureOpenAI LLM chat instance.

    Randomly selects an Azure OpenAI endpoint for load balancing,
    or uses a specific instance if provided. Clients are cached and reused
    for improved performance.

    Args:
        selected_instance (int, optional): Specific endpoint index to use.
            If None, randomly selects from available endpoints.
        maxTokens (int, optional): Maximum tokens for response.
            If None, uses model-specific default from AzOAImodels_maxTokens.
        task (str, optional): Task type for model selection. Defaults to "response".

    Returns:
        tuple: (llm, aoai_endpoint, deployment_name)
            - llm: LlamaIndex AzureOpenAI instance (cached or new)
            - aoai_endpoint: Azure OpenAI endpoint URL
            - deployment_name: Model deployment name
    """
    model_selected, timeout = get_task_config(task=task)

    if maxTokens is None:
        maxTokens=AzOAImodels_maxTokens[model_selected]

    curr_AzOAI_details = random.choices(AzOAImodels[model_selected])[0] if selected_instance is None else AzOAImodels[model_selected][selected_instance]
    
    curr_AzOAI_model = curr_AzOAI_details['conn']
    aoai_endpoint = curr_AzOAI_model["api_base"]
    aoai_api_version = curr_AzOAI_model["api_version"]
    model_name = curr_AzOAI_details['model']
    deployment_name = curr_AzOAI_details['deployment']

    # Generate cache key
    cache_key = _get_llm_cache_key(aoai_endpoint, deployment_name, model_name, maxTokens, timeout)
    
    # Check if client exists in pool
    with _pool_lock:
        if cache_key in _llm_client_pool:
            return _llm_client_pool[cache_key]
    
    # Create new client
    llm = AzureOpenAI(
        model=model_name,
        deployment_name=deployment_name,
        use_azure_ad=True,
        azure_endpoint=aoai_endpoint,
        api_version=aoai_api_version,
        temperature=0.4,
        max_tokens=maxTokens,
        timeout=timeout,
        default_headers ={"Ocp-Apim-Subscription-Key": Ocp_Apim_Subscription_Key}
    )

    result = (llm, aoai_endpoint, deployment_name)
    
    # Cache the client
    with _pool_lock:
        if cache_key in _llm_client_pool:
            return _llm_client_pool[cache_key]
        _llm_client_pool[cache_key] = result
    
    return result

def get_llm_embed_instance(selected_instance=None):
    """
    Create or retrieve a cached LlamaIndex AzureOpenAI embedding model instance.

    Randomly selects an Azure OpenAI embedding endpoint for load balancing,
    or uses a specific instance if provided. Clients are cached and reused
    for improved performance.

    Args:
        selected_instance (int, optional): Specific endpoint index to use.
            If None, randomly selects from available embedding endpoints.

    Returns:
        tuple: (embed_model, aoai_embed_endpoint, deployment_name)
            - embed_model: LlamaIndex AzureOpenAIEmbedding instance (cached or new)
            - aoai_embed_endpoint: Azure OpenAI endpoint URL
            - deployment_name: Embedding model deployment name
    """
    curr_AzOAI_embed_details = random.choices(AzOAImodels['embedding'])[0] if selected_instance is None else AzOAImodels['embedding'][selected_instance]

    curr_AzOAI_embed_model = curr_AzOAI_embed_details['conn']
    aoai_embed_endpoint = curr_AzOAI_embed_model["api_base"]
    aoai_embed_api_version = curr_AzOAI_embed_model["api_version"]
    model_name = curr_AzOAI_embed_details['model']
    deployment_name = curr_AzOAI_embed_details['deployment']

    # Generate cache key
    cache_key = _get_embed_cache_key(aoai_embed_endpoint, deployment_name, model_name)
    
    # Check if client exists in pool
    with _pool_lock:
        if cache_key in _embed_client_pool:
            return _embed_client_pool[cache_key]
    
    # Create new client
    embed_model = AzureOpenAIEmbedding(
        model=model_name,
        deployment_name=deployment_name,
        use_azure_ad=True,
        azure_ad_token_provider=get_cached_token_provider(),
        azure_endpoint=aoai_embed_endpoint,
        api_version=aoai_embed_api_version,
        default_headers  ={"Ocp-Apim-Subscription-Key": Ocp_Apim_Subscription_Key}
    )

    result = (embed_model, aoai_embed_endpoint, deployment_name)
    
    # Cache the client
    with _pool_lock:
        if cache_key in _embed_client_pool:
            return _embed_client_pool[cache_key]
        _embed_client_pool[cache_key] = result
    
    return result

def get_structured_llm_client(selected_instance=None, task='structured_llm'):
    """
    Create or retrieve a cached native Azure OpenAI client for structured output parsing.

    Uses the native OpenAI SDK with managed identity authentication
    for structured LLM calls with Pydantic response models. Clients are cached
    and reused for improved performance.

    Args:
        selected_instance (int, optional): Specific endpoint index to use.
            If None, randomly selects from available endpoints.
        task (str, optional): Task type for model selection. Defaults to 'structured_llm'.

    Returns:
        tuple: (client, deployment_name, aoai_endpoint)
            - client: Native AzureOpenAI client instance (cached or new)
            - deployment_name: Model deployment name
            - aoai_endpoint: Azure OpenAI endpoint URL
    """
    model_selected, timeout = get_task_config(task=task)
    
    if selected_instance is None:
        curr_AzOAI_details = random.choices(AzOAImodels[model_selected])[0]
    else:
        curr_AzOAI_details = AzOAImodels[model_selected][selected_instance]
    
    curr_AzOAI_model = curr_AzOAI_details['conn']
    aoai_endpoint = curr_AzOAI_model["api_base"]
    aoai_api_version = curr_AzOAI_model["api_version"]
    deployment_name = curr_AzOAI_details['deployment']
    
    # Generate cache key
    cache_key = _get_structured_cache_key(aoai_endpoint, deployment_name, timeout)
    
    # Check if client exists in pool
    with _pool_lock:
        if cache_key in _structured_client_pool:
            return _structured_client_pool[cache_key]
    
    # Create native Azure OpenAI client with managed identity
    client = NativeAzureOpenAI(
        azure_endpoint=aoai_endpoint,
        api_version=aoai_api_version,
        azure_ad_token_provider=get_cached_token_provider(),
        timeout=timeout,
        default_headers  ={"Ocp-Apim-Subscription-Key": Ocp_Apim_Subscription_Key}
    )
    
    result = (client, deployment_name, aoai_endpoint)
    
    # Cache the client
    with _pool_lock:
        if cache_key in _structured_client_pool:
            return _structured_client_pool[cache_key]
        _structured_client_pool[cache_key] = result
    
    return result


def call_structured_llm(
    prompt: str,
    response_model: BaseModel,
    system_message: str = "You are a helpful AI assistant.",
    temperature: float = 0.1,
    max_tokens: int = 4000,
    selected_instance: int = None,
    task: str = "structured_llm"
):
    """
    Call Azure OpenAI with structured output parsing using Pydantic models.

    Sends a prompt to Azure OpenAI and parses the response into a
    structured Pydantic model format using beta.chat.completions.parse.
    Uses cached clients for improved performance.

    Args:
        prompt (str): User prompt to send to the model.
        response_model (BaseModel): Pydantic model class for response parsing.
        system_message (str, optional): System message for context.
            Defaults to "You are a helpful AI assistant.".
        temperature (float, optional): Sampling temperature. Defaults to 0.1.
        max_tokens (int, optional): Maximum response tokens. Defaults to 4000.
        selected_instance (int, optional): Specific endpoint index to use.
        task (str, optional): Task type for model selection. Defaults to "structured_llm".

    Returns:
        tuple: (parsed_response, usage_stats)
            - parsed_response: Pydantic model instance with parsed data
            - usage_stats: Dict with endpoint, deployment, token counts, success status

    Raises:
        Exception: If the API call fails, includes error details in message.
    """
    import logging
    
    try:
        client, deployment_name, endpoint = get_structured_llm_client(selected_instance, task=task)
        
        logging.info(f"Calling structured LLM at {endpoint} with deployment {deployment_name}")
        
        completion = client.beta.chat.completions.parse(
            model=deployment_name,
            messages=[
                {"role": "system", "content": system_message},
                {"role": "user", "content": prompt}
            ],
            response_format=response_model,
            # temperature=temperature,
            #max_tokens=max_tokens
        )
        
        parsed_response = completion.choices[0].message.parsed
        
        usage_stats = {
            "endpoint": endpoint,
            "deployment": deployment_name,
            "prompt_tokens": completion.usage.prompt_tokens if completion.usage else 0,
            "completion_tokens": completion.usage.completion_tokens if completion.usage else 0,
            "total_tokens": completion.usage.total_tokens if completion.usage else 0,
            "success": True,
            "error": None
        }
        
        logging.info(f"Structured LLM call successful. Tokens used: {usage_stats['total_tokens']}")
        
        return parsed_response, usage_stats
        
    except Exception as e:
        error_msg = f"Structured LLM call failed: {str(e)}"
        logging.error(error_msg)
        logging.exception(e)
        
        # Return error stats with None response
        error_stats = {
            "endpoint": endpoint if 'endpoint' in locals() else "unknown",
            "deployment": deployment_name if 'deployment_name' in locals() else "unknown",
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "success": False,
            "error": str(e)
        }
        
        # Re-raise the exception so caller can handle it
        raise Exception(f"Structured LLM API call failed: {str(e)}") from e


def clear_client_pools():
    """
    Clear all cached clients from the pools.
    
    Useful for testing or when you need to force client recreation
    (e.g., after configuration changes or credential refresh).
    """
    with _pool_lock:
        _llm_client_pool.clear()
        _embed_client_pool.clear()
        _structured_client_pool.clear()


def get_pool_stats() -> Dict[str, int]:
    """
    Get statistics about the current client pools.
    
    Returns:
        dict: Dictionary with pool sizes
            - llm_clients: Number of cached LLM clients
            - embed_clients: Number of cached embedding clients
            - structured_clients: Number of cached structured clients
            - total_clients: Total number of cached clients
    """
    with _pool_lock:
        return {
            "llm_clients": len(_llm_client_pool),
            "embed_clients": len(_embed_client_pool),
            "structured_clients": len(_structured_client_pool),
            "total_clients": len(_llm_client_pool) + len(_embed_client_pool) + len(_structured_client_pool)
        }