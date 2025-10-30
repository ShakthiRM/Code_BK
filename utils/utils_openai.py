

import json

from sqlalchemy import true
from utils.utils_creds import token_provider
import random
import os
# Initialize Azure OpenAI Service client with Entra ID authentication
from llama_index.llms.azure_openai import AzureOpenAI
from llama_index.embeddings.azure_openai import AzureOpenAIEmbedding

max_history_length = 5000


AzOAImodels = {
            "gpt-4.1": json.loads(os.getenv("AzOAI_model_config_gpt_4_1", "[]").replace("'",'"')),
            "gpt-4o": json.loads(os.getenv("AzOAI_model_config_gpt_4_1", "[]").replace("'",'"')),
            "embedding": json.loads(os.getenv("embedding_config", "[]").replace("'",'"')),
        }

# Token limits per model
AzOAImodels_maxTokens = {
            'gpt-4.1': 32000,
            "gpt-4o": 16000,
            "gpt-4": 2000,
            "gpt-4o-mini": 6000,
            "gpt-35-instruct": 2000,
            "gpt-3.5": 2000,
            'finetune': 500
        } 


model_selected = os.getenv("gpt_model", "gpt-4.1")
topK=os.getenv("topK", 5)

def get_llm_instance(selected_instance=0, maxTokens=None, timeout=360):

    if maxTokens is None:
        maxTokens=AzOAImodels_maxTokens[model_selected]

    if selected_instance==0:
        curr_AzOAI_embed_details = random.choices(AzOAImodels['embedding'])[selected_instance]
        curr_AzOAI_details = random.choices(AzOAImodels[model_selected])[selected_instance]
    else:
        curr_AzOAI_embed_details =AzOAImodels['embedding'][selected_instance]
        curr_AzOAI_details = AzOAImodels[model_selected][selected_instance]
    
    curr_AzOAI_model = curr_AzOAI_details['conn']
    aoai_endpoint = curr_AzOAI_model["api_base"]
    aoai_api_version = curr_AzOAI_model["api_version"]

    llm = AzureOpenAI(
        model=curr_AzOAI_details['model'],
        deployment_name=curr_AzOAI_details['deployment'],
        use_azure_ad=True,
        azure_endpoint=aoai_endpoint,
        api_version=aoai_api_version,
        temperature=0.4,
        max_tokens=maxTokens,
        timeout=timeout
    )

    curr_AzOAI_embed_model = curr_AzOAI_embed_details['conn']
    aoai_embed_endpoint = curr_AzOAI_embed_model["api_base"]
    aoai_embed_api_version = curr_AzOAI_embed_model["api_version"]

    embed_model = AzureOpenAIEmbedding(
        model=curr_AzOAI_embed_details['model'],
        deployment_name=curr_AzOAI_embed_details['deployment'],
        use_azure_ad=True,
        azure_ad_token_provider=token_provider,
        azure_endpoint=aoai_embed_endpoint,
        api_version=aoai_embed_api_version
    )

    return llm, embed_model, aoai_endpoint, aoai_embed_endpoint


