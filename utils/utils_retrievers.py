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
from llama_index.core.retrievers import QueryFusionRetriever
from llama_index.core.postprocessor import LLMRerank
from llama_index.core.llms import LLM

logger = logging.getLogger(__name__)


class RetrieverType(str, Enum):
    """Enum for supported retriever types."""
    SIMPLE = "simple"                    # Current default - VectorStoreIndex retriever
    MULTI_STEP = "multi_step"            # Multi-step query decomposition
    QUERY_FUSION = "query_fusion"        # Query fusion with multiple retrieval strategies
    # Future retrievers can be added here:
    # RECURSIVE = "recursive"
    # ROUTER = "router"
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
    RetrieverType.QUERY_FUSION: {
        "topK_multiplier": 1,  # Can use different topK
        "num_queries": 4,      # Number of alternative queries to generate
        "description": "Query fusion combining multiple retrieval perspectives"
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
        verbose=False
    )

    # Create step decompose transform
    step_decompose_transform = StepDecomposeQueryTransform(
        llm=llm,
        verbose=False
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
        response_synthesizer=final_response_synthesizer,
        index_summary="Marketing messages and audience insights knowledge base",
        num_steps=num_steps
    )

    logger.info(f"Created MULTI_STEP retriever with topK={topK}, num_steps={num_steps}")
    return query_engine

def get_query_fusion_retriever(
    vector_store_index: VectorStoreIndex,
    qa_prompt: PromptTemplate,
    topK: int,
    llm,
    output_cls=None,
    pop_filter: Optional[str] = None,
    num_queries: int = 4
) -> RetrieverQueryEngine:
    
    retrieval_topK = min(topK * 10, 50)
    
    retriever = vector_store_index.as_retriever(
        similarity_top_k=retrieval_topK,
        vector_store_kwargs={"pop_filter": pop_filter}
    )
    
    logger.info(f"Query Fusion: Retrieving {retrieval_topK} chunks initially")
    logger.info(f"Query Fusion: Will rerank to {topK} chunks using LLM + JTBD framework")

    # STEP 2: Create JTBD-aware response synthesizer with enhanced prompt
    jtbd_enhanced_prompt = PromptTemplate(
        f"""{qa_prompt.template if hasattr(qa_prompt, 'template') else str(qa_prompt)}

When analyzing the retrieved context, organize and prioritize information based on these 12 customer-centric dimensions:

1. **Job to Be Done (JTBD)**: What progress is the user trying to make?
   - Look for: Goals, objectives, desired transformations

2. **Desired Outcomes**: How do they define success?
   - Look for: Success metrics, achievement indicators, end states

3. **Pains (Struggles)**: Current frustrations and challenges
   - Look for: Problems, obstacles, friction points

4. **Gains (Value Drivers)**: Benefits and value sought
   - Look for: Improvements, advantages, positive outcomes

5. **Constraints**: Limitations and requirements
   - Look for: Technical limits, compliance needs, resource boundaries

6. **Pulls (Attractors)**: What draws them to solutions
   - Look for: Appealing features, compelling capabilities

7. **Anxieties (Fears)**: Concerns that need addressing
   - Look for: Risks, security issues, potential downsides

8. **Habits (Inertia)**: Current behaviors and workflows
   - Look for: Existing processes, established patterns

9. **Triggers**: What initiates action
   - Look for: Catalysts, timing factors, decision points

10. **Ecosystem Context**: Environmental factors
    - Look for: Integration needs, compatibility requirements

11. **Switching Costs**: Barriers to change
    - Look for: Migration effort, learning curves, transition challenges

12. **Selection Criteria**: Decision-making factors
    - Look for: Evaluation points, comparison criteria, requirements

IMPORTANT: From the retrieved chunks, focus on the most relevant information that addresses these 12 dimensions. 
Synthesize a comprehensive response that covers multiple perspectives while maintaining clarity and actionability."""
    )

    response_synthesizer = get_response_synthesizer(
        text_qa_template=jtbd_enhanced_prompt,
        response_mode=ResponseMode.COMPACT,
        output_cls=output_cls
    )

    # STEP 3: Create Query Fusion retriever (broad, diverse recall via RRF)
    query_fusion_retriever = QueryFusionRetriever(
        retrievers=[retriever],
        llm=llm,
        similarity_top_k=retrieval_topK,
        num_queries=num_queries,
        mode="reciprocal_rerank",
        use_async=False,
        verbose=False
    )

    # STEP 4: Create LLM-based reranker for semantic JTBD filtering
    # This uses the LLM to evaluate semantic relevance to JTBD dimensions
    jtbd_reranker_prompt = PromptTemplate(
        """Given the user query and the candidate text, evaluate the relevance of the text to the user's 
actual needs as expressed through these 12 JTBD (Jobs-To-Be-Done) dimensions:

1. Job/Progress - Is this helping them make progress toward their goal?
2. Outcomes - Does this clarify success metrics or desired results?
3. Pains - Does this address current frustrations or obstacles?
4. Gains - Does this offer valuable improvements or benefits?
5. Constraints - Does this help navigate limitations or requirements?
6. Pulls - Does this highlight compelling or appealing aspects?
7. Anxieties - Does this address concerns or risks?
8. Habits - Does this relate to current workflows or behaviors?
9. Triggers - Does this identify catalysts for action or decision points?
10. Ecosystem - Does this address integration or compatibility needs?
11. Switching Costs - Does this help reduce migration effort or barriers?
12. Criteria - Does this inform decision-making or evaluation?

Query: {query_str}
Text: {node_text}

Rate the text's relevance to the user's JTBD (0-10 scale):
- 0-2: Irrelevant to JTBD
- 3-4: Marginally relevant
- 5-6: Somewhat relevant (addresses 1-2 JTBD dimensions)
- 7-8: Relevant (addresses 3-4 JTBD dimensions clearly)
- 9-10: Highly relevant (addresses multiple JTBD dimensions clearly)

Score (0-10):"""
    )

    jtbd_reranker = LLMRerank(
        llm=llm,
        choice_batch_size=5,  # Rerank in batches to control token usage
        top_n=topK,  # Keep only top-K after reranking
        prompt=jtbd_reranker_prompt,  # ✅ CRITICAL: Ensures JTBD rubric is used for evaluation
    )

    logger.info(f"Using LLMRerank for JTBD-aware post-processing")
    logger.info(f"  - Reranker evaluates semantic relevance to 12 JTBD dimensions")
    logger.info(f"  - LLMRerank behavior: Orders and filters, does not produce absolute numeric scores")

    # STEP 5: Create standard query engine with node_postprocessors (correct pattern)
    # This follows LlamaIndex's intended architecture
    query_engine = RetrieverQueryEngine.from_args(
        retriever=query_fusion_retriever,
        response_synthesizer=response_synthesizer,
        node_postprocessors=[jtbd_reranker],  # ✅ Correct extension point
        output_cls=output_cls,
        verbose=False
    )

    logger.info(f"✅ Created CORRECTED QUERY_FUSION retriever:")
    logger.info(f"  - Architecture: QueryFusionRetriever (RRF) → LLMRerank (JTBD semantic filter) → ResponseSynthesizer (JTBD-aware)")
    logger.info(f"  - Initial retrieval (RRF fusion): {retrieval_topK} chunks")
    logger.info(f"  - After JTBD-aware LLM reranking: {topK} chunks")
    logger.info(f"  - Num alternative queries for RRF: {num_queries}")
    logger.info(f"  - JTBD filtering: LLM-based semantic evaluation (12 dimensions)")
    logger.info(f"  - LLMRerank scores: Relative ordering, not absolute numeric scale")
    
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
    
    elif retriever_type == RetrieverType.QUERY_FUSION:
        if llm is None:
            raise ValueError("LLM instance is required for QUERY_FUSION retriever")
        
        num_queries = kwargs.get("num_queries", config.get("num_queries", 4))
        return get_query_fusion_retriever(
            vector_store_index=vector_store_index,
            qa_prompt=qa_prompt,
            topK=topK_adjusted,
            llm=llm,
            output_cls=output_cls,
            pop_filter=pop_filter,
            num_queries=num_queries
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