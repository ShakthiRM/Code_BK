"""
Retriever Factory Module
Supports multiple retriever types for RAG pipeline testing and production.
"""

import logging
from enum import Enum
from typing import Optional, Dict, Any, Tuple

from llama_index.core import VectorStoreIndex, Settings
from llama_index.core.query_engine import RetrieverQueryEngine, MultiStepQueryEngine
from llama_index.core.response_synthesizers import get_response_synthesizer, ResponseMode
from llama_index.core.indices.query.query_transform.base import StepDecomposeQueryTransform
from llama_index.core.prompts import PromptTemplate

logger = logging.getLogger(__name__)


class RetrieverType(str, Enum):
    """Enum for supported retriever types."""
    SIMPLE = "simple"                    # Current default - VectorStoreIndex retriever
    MULTI_STEP = "multi_step"            # Multi-step query decomposition
    # Future retrievers can be added here:
    # RECURSIVE = "recursive"
    # ROUTER = "router"
    # FUSION = "fusion"
    # AUTO_MERGING = "auto_merging"


# Default configuration for each retriever type
RETRIEVER_CONFIGS = {
    RetrieverType.SIMPLE: {
        "topK_multiplier": 1,  # Uses base topK
        "description": "Simple vector similarity retriever with COMPACT response mode"
    },
    RetrieverType.MULTI_STEP: {
        "topK_multiplier": 1,  # Can use different topK
        "num_steps": 3,        # Number of decomposition steps
        "description": "Multi-step query decomposition for complex questions"
    },
}


def get_simple_retriever(
    vector_store_index: VectorStoreIndex,
    qa_prompt: PromptTemplate,
    topK: int,
    output_cls=None,
    pop_filter: Optional[str] = None
) -> RetrieverQueryEngine:
    """
    Create a simple vector store retriever (current default implementation).
    
    Args:
        vector_store_index: LlamaIndex VectorStoreIndex
        qa_prompt: QA prompt template
        topK: Number of top results to retrieve
        output_cls: Optional output class for structured output
        pop_filter: Optional OData filter for persona filtering
    
    Returns:
        RetrieverQueryEngine configured for simple retrieval
    """
    retriever = vector_store_index.as_retriever(
        similarity_top_k=topK,
        vector_store_kwargs={"pop_filter": pop_filter}
    )

    response_synthesizer = get_response_synthesizer(
        text_qa_template=qa_prompt,
        response_mode=ResponseMode.COMPACT,
        output_cls=output_cls
    )

    query_engine = RetrieverQueryEngine.from_args(
        retriever=retriever,
        response_synthesizer=response_synthesizer,
        output_cls=output_cls,
        verbose=True
    )

    logger.info(f"Created SIMPLE retriever with topK={topK}")
    return query_engine



def get_multi_step_retriever(
    vector_store_index: VectorStoreIndex,
    qa_prompt: PromptTemplate,
    topK: int,
    llm,
    output_cls=None,
    pop_filter: Optional[str] = None,
    num_steps: int = 3
) -> MultiStepQueryEngine:
    """
    Create a multi-step query decomposition retriever.
    
    This retriever breaks down complex queries into simpler sub-queries,
    retrieves information for each, and synthesizes a comprehensive response.
    
    Args:
        vector_store_index: LlamaIndex VectorStoreIndex
        qa_prompt: QA prompt template
        topK: Number of top results to retrieve
        llm: Language model instance for query decomposition
        output_cls: Optional output class for structured output
        pop_filter: Optional OData filter for persona filtering
        num_steps: Number of decomposition steps (default: 3)
    
    Returns:
        MultiStepQueryEngine configured for multi-step retrieval
    """
    # Create base retriever
    retriever = vector_store_index.as_retriever(
        similarity_top_k=topK,
        vector_store_kwargs={"pop_filter": pop_filter}
    )

    # Create response synthesizer for base query engine
    base_response_synthesizer = get_response_synthesizer(
        text_qa_template=qa_prompt,
        response_mode=ResponseMode.COMPACT,
        output_cls=output_cls
    )

    # Create base query engine
    base_query_engine = RetrieverQueryEngine.from_args(
        retriever=retriever,
        response_synthesizer=base_response_synthesizer,
        output_cls=output_cls,
        verbose=True
    )

    # Create step decompose transform
    step_decompose_transform = StepDecomposeQueryTransform(
        llm=llm,
        verbose=True
    )

    # Create response synthesizer for final multi-step synthesis
    # This is REQUIRED for MultiStepQueryEngine to produce final response
    final_response_synthesizer = get_response_synthesizer(
        text_qa_template=qa_prompt,
        response_mode=ResponseMode.COMPACT,
        output_cls=output_cls
    )

    # Create multi-step query engine WITH response_synthesizer
    query_engine = MultiStepQueryEngine(
        query_engine=base_query_engine,
        query_transform=step_decompose_transform,
        response_synthesizer=final_response_synthesizer,  # CRITICAL: This was missing!
        index_summary="Marketing messages and audience insights knowledge base",
        num_steps=num_steps
    )

    logger.info(f"Created MULTI_STEP retriever with topK={topK}, num_steps={num_steps}")
    return query_engine


def get_retriever(
    retriever_type: RetrieverType,
    vector_store_index: VectorStoreIndex,
    qa_prompt: PromptTemplate,
    topK: int,
    llm=None,
    output_cls=None,
    pop_filter: Optional[str] = None,
    **kwargs
) -> Any:
    """
    Factory function to create retriever based on type.
    
    Args:
        retriever_type: Type of retriever to create (from RetrieverType enum)
        vector_store_index: LlamaIndex VectorStoreIndex
        qa_prompt: QA prompt template
        topK: Base number of top results to retrieve
        llm: Language model instance (required for some retriever types)
        output_cls: Optional output class for structured output
        pop_filter: Optional OData filter for persona filtering
        **kwargs: Additional arguments for specific retriever types
    
    Returns:
        Query engine configured with the specified retriever
    
    Raises:
        ValueError: If retriever_type is not supported or required args missing
    """
    logger.info(f"Creating retriever of type: {retriever_type}")
    
    # Get config for this retriever type
    config = RETRIEVER_CONFIGS.get(retriever_type, {})
    topK_adjusted = topK * config.get("topK_multiplier", 1)
    
    if retriever_type == RetrieverType.SIMPLE:
        return get_simple_retriever(
            vector_store_index=vector_store_index,
            qa_prompt=qa_prompt,
            topK=topK_adjusted,
            output_cls=output_cls,
            pop_filter=pop_filter
        )
    
    elif retriever_type == RetrieverType.MULTI_STEP:
        if llm is None:
            raise ValueError("LLM instance is required for MULTI_STEP retriever")
        
        num_steps = kwargs.get("num_steps", config.get("num_steps", 3))
        return get_multi_step_retriever(
            vector_store_index=vector_store_index,
            qa_prompt=qa_prompt,
            topK=topK_adjusted,
            llm=llm,
            output_cls=output_cls,
            pop_filter=pop_filter,
            num_steps=num_steps
        )
    
    else:
        raise ValueError(f"Unsupported retriever type: {retriever_type}. "
                        f"Supported types: {[r.value for r in RetrieverType]}")


def get_retriever_type_from_string(retriever_name: str) -> RetrieverType:
    """
    Convert string retriever name to RetrieverType enum.
    
    Args:
        retriever_name: String name of retriever (case-insensitive)
    
    Returns:
        RetrieverType enum value
    
    Raises:
        ValueError: If retriever name is not recognized
    """
    try:
        return RetrieverType(retriever_name.lower())
    except ValueError:
        valid_types = [r.value for r in RetrieverType]
        raise ValueError(f"Unknown retriever type: '{retriever_name}'. "
                        f"Valid types: {valid_types}")


def list_available_retrievers() -> Dict[str, str]:
    """
    List all available retriever types and their descriptions.
    
    Returns:
        Dictionary mapping retriever name to description
    """
    return {
        rt.value: RETRIEVER_CONFIGS.get(rt, {}).get("description", "No description")
        for rt in RetrieverType
    }