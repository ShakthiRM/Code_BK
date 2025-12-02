

import json

from sqlalchemy import true
from utils.utils_creds import token_provider
import random
import os
# Initialize Azure OpenAI Service client with Entra ID authentication
from llama_index.llms.azure_openai import AzureOpenAI
from llama_index.embeddings.azure_openai import AzureOpenAIEmbedding
from openai import AzureOpenAI as NativeAzureOpenAI
from pydantic import BaseModel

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
Ocp_Apim_Subscription_Key=os.getenv("Ocp_Apim_Subscription_Key")

def get_task_config(task: str = 'response'):
    task_config = tasks_config[task]
    return task_config['model_name'], task_config['timeout']

def get_llm_chat_instance(selected_instance=None, maxTokens=None, task="response"):

    model_selected, timeout = get_task_config(task=task)

    if maxTokens is None:
        maxTokens=AzOAImodels_maxTokens[model_selected]

    curr_AzOAI_details = random.choices(AzOAImodels[model_selected])[0] if selected_instance is None else AzOAImodels[model_selected][selected_instance]
    
    curr_AzOAI_model = curr_AzOAI_details['conn']
    aoai_endpoint = curr_AzOAI_model["api_base"]
    aoai_api_version = curr_AzOAI_model["api_version"]
    model_name = curr_AzOAI_details['model']
    deployment_name = curr_AzOAI_details['deployment']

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

    return llm, aoai_endpoint, deployment_name

def get_llm_embed_instance(selected_instance=None):

    curr_AzOAI_embed_details = random.choices(AzOAImodels['embedding'])[0] if selected_instance is None else AzOAImodels['embedding'][selected_instance]

    curr_AzOAI_embed_model = curr_AzOAI_embed_details['conn']
    aoai_embed_endpoint = curr_AzOAI_embed_model["api_base"]
    aoai_embed_api_version = curr_AzOAI_embed_model["api_version"]
    model_name = curr_AzOAI_embed_details['model']
    deployment_name = curr_AzOAI_embed_details['deployment']

    embed_model = AzureOpenAIEmbedding(
        model=model_name,
        deployment_name=deployment_name,
        use_azure_ad=True,
        azure_ad_token_provider=token_provider,
        azure_endpoint=aoai_embed_endpoint,
        api_version=aoai_embed_api_version,
        default_headers  ={"Ocp-Apim-Subscription-Key": Ocp_Apim_Subscription_Key}
    )

    return embed_model, aoai_embed_endpoint, deployment_name

def get_structured_llm_client(selected_instance=None, task='structured_llm'):

    model_selected, timeout = get_task_config(task=task)
    
    if selected_instance is None:
        curr_AzOAI_details = random.choices(AzOAImodels[model_selected])[0]
    else:
        curr_AzOAI_details = AzOAImodels[model_selected][selected_instance]
    
    curr_AzOAI_model = curr_AzOAI_details['conn']
    aoai_endpoint = curr_AzOAI_model["api_base"]
    aoai_api_version = curr_AzOAI_model["api_version"]
    deployment_name = curr_AzOAI_details['deployment']
    
    # Create native Azure OpenAI client with managed identity
    client = NativeAzureOpenAI(
        azure_endpoint=aoai_endpoint,
        api_version=aoai_api_version,
        azure_ad_token_provider=token_provider,
        timeout=timeout,
        default_headers  ={"Ocp-Apim-Subscription-Key": Ocp_Apim_Subscription_Key}
    )
    
    return client, deployment_name, aoai_endpoint


def call_structured_llm(
    prompt: str,
    response_model: BaseModel,
    system_message: str = "You are a helpful AI assistant.",
    temperature: float = 0.1,
    max_tokens: int = 4000,
    selected_instance: int = None,
    task: str = "structured_llm"
):
    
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



