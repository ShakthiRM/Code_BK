"""
Retriever Factory Module
Supports multiple retriever types for RAG pipeline testing and production.
"""

import logging
import os
import re
import threading
from enum import Enum
from typing import Optional, Dict, Any, Tuple

from jinja2 import Environment, FileSystemLoader
from llama_index.core import VectorStoreIndex, Settings
from llama_index.core.query_engine import RetrieverQueryEngine, MultiStepQueryEngine, SubQuestionQueryEngine
from llama_index.core.response_synthesizers import get_response_synthesizer, ResponseMode
from llama_index.core.indices.query.query_transform.base import StepDecomposeQueryTransform
from llama_index.core.prompts import PromptTemplate
from llama_index.core.retrievers import QueryFusionRetriever
from llama_index.core.postprocessor import LLMRerank   
from llama_index.core.postprocessor import SentenceTransformerRerank ## pip install torch sentence-transformers 
from llama_index.core.llms import LLM
from llama_index.core.tools import QueryEngineTool, ToolMetadata

from utils.utils_app import sanitize_content_for_llm

logger = logging.getLogger(__name__)

# Initialize Jinja2 environment for template loading
_TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'templates')
_jinja_env = Environment(loader=FileSystemLoader(_TEMPLATE_DIR))

# Thread-local storage for JTBD summary to prevent cross-request data leakage
_jtbd_thread_local = threading.local()

num_queries = (int(os.getenv("query_variants", "2")) + 1 )    # Number of alternative queries for Query Fusion

class RetrieverType(str, Enum):
    """Enum for supported retriever types."""
    SIMPLE = "simple"                    # Current default - VectorStoreIndex retriever
    MULTI_STEP = "multi_step"            # Multi-step query decomposition
    QUERY_FUSION = "query_fusion"        # Query fusion with multiple retrieval strategies
    SUB_QUESTION = "sub_question"        # Sub-question decomposition for complex queries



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
        "num_queries": num_queries,      # Number of alternative queries to generate (reduced from 4 for performance)
        "rerank_top_n": 30,    # Number of chunks after LLMRerank (before JTBD summarization)
        "description": "Query fusion combining multiple retrieval perspectives"
    },
    RetrieverType.SUB_QUESTION: {
        "topK_multiplier": 1,  # Uses base topK for each sub-question
        "verbose": True,       # Show sub-questions and intermediate answers
        "description": "Sub-question decomposition for complex multi-part queries"
    },
}

# Module-level singleton for reranker with lazy initialization
_reranker = None
_reranker_lock = threading.Lock()


def get_query_fusion_reranker():
    """
    Get or create the singleton reranker instance with lazy initialization.
    Thread-safe using double-checked locking pattern.
    
    Returns:
        SentenceTransformerRerank instance
    """
    global _reranker
    top_n = RETRIEVER_CONFIGS.get(RetrieverType.QUERY_FUSION, {}).get("rerank_top_n", 100)
    
    # Fast path: reranker already initialized
    if _reranker is not None:
        return _reranker, top_n
    
    # Slow path: need to initialize (thread-safe)
    with _reranker_lock:
        # Double-check: another thread might have initialized while we waited
        if _reranker is None:
            
            logger.info(f"Initializing SentenceTransformer reranker (model: cross-encoder/ms-marco-MiniLM-L-6-v2, top_n={top_n})")
            # Use local model path to avoid network downloads and reduce latency
            local_model_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "models", "cross-encoder-ms-marco-MiniLM-L-6-v2")
            model_ref = local_model_path if os.path.isdir(local_model_path) else "cross-encoder/ms-marco-MiniLM-L-6-v2"
            _reranker = SentenceTransformerRerank(
                model=model_ref,
                top_n=top_n
            )
            logger.info("Reranker initialized successfully")
        
        return _reranker, top_n


def get_simple_retriever(
    vector_store_index: VectorStoreIndex,
    qa_prompt: PromptTemplate,
    topK: int,
    output_cls=None,
    pop_filter: Optional[str] = None
) -> RetrieverQueryEngine:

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
    num_queries: int = 3,
) -> RetrieverQueryEngine:
    """
    Create a Query Fusion retriever with JTBD-based semantic summarization.
    
    ARCHITECTURE NOTES:
    -------------------
    QueryFusionRetriever with a single vector retriever is INTENTIONAL here.
    The value comes from generating multiple query variants (rephrased questions)
    and merging results via Reciprocal Rank Fusion (RRF).
    

    
    Pipeline:
        1. Generate num_queries query variants via LLM
        2. Each variant retrieves retrieval_topK chunks from vector store
        3. RRF merges and ranks results from all variants
        4. LLMRerank filters to topK most relevant chunks
        5. JTBD Summarizer distills chunks into 12 framework elements
        6. Final synthesis generates response from JTBD-structured summary
    
    Args:
        vector_store_index: LlamaIndex VectorStoreIndex
        qa_prompt: QA prompt template (must contain {context_str} and {query_str})
        topK: Base topK (used for fallback in JTBD summarizer)
        llm: Language model instance
        output_cls: Optional output class for structured output
        pop_filter: Optional OData filter for persona filtering
        num_queries: Number of alternative queries to generate
    
    Returns:
        RetrieverQueryEngine configured with JTBD summarization pipeline
    """
    # Import dependencies at function level to avoid circular imports
    from llama_index.core.postprocessor.types import BaseNodePostprocessor
    from llama_index.core.schema import NodeWithScore, TextNode, QueryBundle
    from typing import List, Any, Optional as TypingOptional
    from pydantic import Field, PrivateAttr
    
    # --- Stage 1: High-recall retrieval ---
    # Retrieve more chunks initially to ensure good recall before filtering
    # RRF benefits from having more candidates to merge across query variants
    retrieval_topK = min(topK * 15, 300)
    
    base_retriever = vector_store_index.as_retriever(
        similarity_top_k=retrieval_topK,
        vector_store_kwargs={"pop_filter": pop_filter}
    )
    logger.info(f"Query Fusion: Base retriever configured for {retrieval_topK} chunks per query variant")

    # --- Stage 2: Query Fusion with RRF ---
    # NOTE: Using single retriever with multiple query variants is a valid pattern.
    # The diversity comes from LLM-generated query rephrases, not multiple retriever types.
    # RRF will boost chunks that appear across multiple query variants.
    query_fusion_retriever = QueryFusionRetriever(
        retrievers=[base_retriever],
        llm=llm,
        similarity_top_k=retrieval_topK,  # High recall per variant
        num_queries=num_queries,          # Number of query variants to generate
        mode="reciprocal_rerank",         # RRF merges results from all variants
        use_async=False,                  # NOTE: Async disabled - incompatible with custom vector_store_kwargs (pop_filter)
        verbose=False
    )
    logger.info(f"Query Fusion: Will generate {num_queries} query variants, RRF merge results")

    # --- Stage 3: Rerank (filter before summarization) ---
    
    # reranker = LLMRerank(
    #     llm=llm,
    #     top_n=rerank_top_n,
    # )

    reranker, rerank_top_n = get_query_fusion_reranker()
    
    logger.info(f"Rerank: Will filter fused results to top {rerank_top_n} chunks")

    # --- Stage 4: JTBD Summarizer NodePostProcessor ---
    class JTBDSummarizerPostProcessor(BaseNodePostprocessor):
        """
        Summarizes retrieved chunks into 12 JTBD framework elements using LLM.
        
        This is a heavy postprocessor that performs semantic compression.
        The output is a single node containing structured JTBD analysis.
        """
        
        # Pydantic v2: Use Field for serializable attributes, PrivateAttr for non-serializable
        topK_fallback: int = Field(default=5, description="Fallback number of chunks on error")
        
        # Non-serializable LLM must use PrivateAttr
        _llm: Any = PrivateAttr()
        
        def __init__(self, llm: Any, topK_fallback: int = 5, **kwargs):
            # Pass Pydantic fields to super().__init__
            super().__init__(topK_fallback=topK_fallback, **kwargs)
            # Set private attributes after super().__init__
            self._llm = llm
        
        def _postprocess_nodes(
            self, 
            nodes: List[NodeWithScore], 
            query_bundle: TypingOptional[QueryBundle] = None
        ) -> List[NodeWithScore]:
            if not nodes:
                logger.warning("JTBD Summarizer received empty nodes list")
                return nodes
            
            logger.info(f"JTBD Summarizer processing {len(nodes)} nodes")
            
            # Combine all chunk texts for summarization
            # Include all configured metadata fields as tags for the LLM
            from utils.utils_vector_store import QUOTE_METADATA_FIELDS
            def _build_chunk_header(node):
                node_obj = node.node
                meta = getattr(node_obj, 'metadata', {}) or {}
                tags = []
                for col_name, attr_name in QUOTE_METADATA_FIELDS:
                    if col_name == 'id':
                        val = meta.get(col_name, '') or getattr(node_obj, 'id_', 'unknown')
                    else:
                        val = meta.get(col_name, 'unknown')
                    tags.append(f"[{attr_name.upper()}: {val}]")
                text = node_obj.get_content() if hasattr(node_obj, 'get_content') else str(node_obj)
                return " ".join(tags) + "\n" + text

            all_chunks_text = "\n\n---CHUNK---\n\n".join([
                _build_chunk_header(node) for node in nodes
            ])
            
            # Sanitize before passing to LLM to reduce content filter triggers
            all_chunks_text = sanitize_content_for_llm(all_chunks_text)
            
            # query_bundle is ALWAYS provided by RetrieverQueryEngine during retrieval
            # Fallback message only for edge cases (direct postprocessor calls)
            query_str = query_bundle.query_str if query_bundle else "User query not available"
            
            logger.info(f"JTBD Summarizer - Query: {query_str[:100]}..." if len(query_str) > 100 else f"JTBD Summarizer - Query: {query_str}")
            
            # Load JTBD summarization prompt from Jinja template
            # Task type detection is now handled by the LLM within the template
            jtbd_template = _jinja_env.get_template('jtbd_summarizer_prompt.jinja')
            jtbd_summarization_prompt = jtbd_template.render(
                query_str=query_str,
                all_chunks_text=all_chunks_text
            )

            try:
                logger.info("JTBD Summarizer: Calling LLM for summarization...")
                jtbd_summary = self._llm.complete(jtbd_summarization_prompt)
                jtbd_summary_text = str(jtbd_summary)
                logger.info(
                    f"JTBD Summarization completed - converted {len(nodes)} "
                    f"reranked chunks into 5 task-relevant categories with citable quotes"
                )
                
                # Return single summary node for final synthesis
                _jtbd_thread_local.jtbd_summary = jtbd_summary_text
                summary_node = TextNode(
                    text=jtbd_summary_text,
                    metadata={
                        "source": "jtbd_summary",
                        "num_chunks_summarized": len(nodes)
                    }
                )
                return [NodeWithScore(node=summary_node, score=1.0)]
                
            except Exception as e:
                logger.error(f"JTBD summarization failed: {e}", exc_info=True)
                logger.warning(f"Falling back to top {self.topK_fallback} reranked chunks")
                return nodes[:self.topK_fallback]  # Already reranked, so these are best

    # --- Stage 5: Response Synthesis ---
    # The qa_prompt template (e.g., qa_prompt_v2.jinja) already contains comprehensive
    # instructions for using JTBD context. The JTBD summary itself has clear section
    # headers. No need to inject additional instructions here.
    
    response_synthesizer = get_response_synthesizer(
        text_qa_template=qa_prompt,
        response_mode=ResponseMode.COMPACT,
        output_cls=output_cls
    )
    
    # Create JTBD summarizer instance
    jtbd_summarizer = JTBDSummarizerPostProcessor(
        llm=llm,
        topK_fallback=topK
    )
    
    # --- Assemble Query Engine ---
    # Postprocessors run in order: reranker filters, then JTBD summarizes
    query_engine = RetrieverQueryEngine.from_args(
        retriever=query_fusion_retriever,
        response_synthesizer=response_synthesizer,
        node_postprocessors=[
            reranker,         # FIRST: Filter to top-K relevant chunks
            jtbd_summarizer   # THEN: Summarize into JTBD structure
        ],
        output_cls=output_cls,
        verbose=False
    )
    
    # Log the complete pipeline
    logger.info(f"  Created QUERY_FUSION retriever with JTBD summarization:")
    logger.info(f"  Pipeline: QueryFusion(RRF) → LLMRerank → JTBD Summary (5 categories) → Synthesis")
    logger.info(f"  Stage 1: Generate {num_queries} query variants via LLM")
    logger.info(f"  Stage 2: Each variant retrieves {retrieval_topK} chunks")
    logger.info(f"  Stage 3: RRF merges results from all variants")
    logger.info(f"  Stage 4: Rerank filters to top {rerank_top_n} chunks")
    logger.info(f"  Stage 5: JTBD Summarizer distills into 5 task-relevant categories + citable quotes")
    logger.info(f"  Stage 6: Synthesis generates response with inline citations")
    
    return query_engine


def get_sub_question_retriever(
    vector_store_index: VectorStoreIndex,
    qa_prompt: PromptTemplate,
    topK: int,
    llm,
    output_cls=None,
    pop_filter: Optional[str] = None,
    verbose: bool = True,
    topK_multiplier: int = 15
) -> SubQuestionQueryEngine:
    """
    Create a Sub-Question Query Engine that breaks complex queries into sub-questions.
    
    The sub-question approach:
    1. Decomposes the user's complex query into multiple simpler sub-questions
    2. Answers each sub-question independently using the base retriever
    3. Synthesizes all sub-answers into a comprehensive final response
    
    This is particularly effective for:
    - Multi-part questions (e.g., "Compare X and Y")
    - Questions requiring information from different sources
    - Complex analytical queries that benefit from divide-and-conquer
    
    Args:
        vector_store_index: LlamaIndex VectorStoreIndex
        qa_prompt: QA prompt template
        topK: Base number of top results for each sub-question retrieval
        llm: Language model instance for sub-question generation and synthesis
        output_cls: Optional output class for structured output
        pop_filter: Optional OData filter for persona filtering
        verbose: Whether to display sub-questions and intermediate answers
        topK_multiplier: Multiplier for topK to retrieve more contextual chunks (default: 10)
    
    Returns:
        SubQuestionQueryEngine configured for complex query decomposition
    """
    # Import dependencies for chunk logging postprocessor
    from llama_index.core.postprocessor.types import BaseNodePostprocessor
    from llama_index.core.schema import NodeWithScore, QueryBundle
    from typing import List, Optional as TypingOptional
    from pydantic import Field
    
    # Calculate expanded topK for more contextual knowledge
    expanded_topK = topK * topK_multiplier
    logger.info(f"SUB_QUESTION: Expanding topK from {topK} to {expanded_topK} (multiplier: {topK_multiplier})")
    
    # --- Chunk Logging PostProcessor ---
    class ChunkLoggingPostProcessor(BaseNodePostprocessor):
        """
        Logs the first 100 characters of each retrieved chunk for debugging and visibility.
        """
        log_chars: int = Field(default=100, description="Number of characters to log per chunk")
        
        def __init__(self, log_chars: int = 100, **kwargs):
            super().__init__(log_chars=log_chars, **kwargs)
        
        def _postprocess_nodes(
            self, 
            nodes: List[NodeWithScore], 
            query_bundle: TypingOptional[QueryBundle] = None
        ) -> List[NodeWithScore]:
            query_str = query_bundle.query_str if query_bundle else "Unknown query"
            logger.info(f"SUB_QUESTION Retrieved {len(nodes)} chunks for query: {query_str[:100]}...")
            logger.info("=" * 80)
            
            for i, node in enumerate(nodes):
                # Get chunk content
                content = node.node.get_content() if hasattr(node.node, 'get_content') else str(node.node)
                # Get first 100 chars, replace newlines for cleaner logging
                preview = content[:self.log_chars].replace('\n', ' ').replace('\r', '')
                score = node.score if node.score is not None else "N/A"
                
                # Log chunk info
                logger.info(f"  Chunk {i+1}/{len(nodes)} [score: {score:.4f}]: {preview}...")
            
            logger.info("=" * 80)
            return nodes  # Pass through unchanged
    
    # Create chunk logging postprocessor
    chunk_logger = ChunkLoggingPostProcessor(log_chars=100)
    
    # Create base retriever with expanded topK
    retriever = vector_store_index.as_retriever(
        similarity_top_k=expanded_topK,
        vector_store_kwargs={"pop_filter": pop_filter}
    )

    # Create response synthesizer for base query engine
    base_response_synthesizer = get_response_synthesizer(
        text_qa_template=qa_prompt,
        response_mode=ResponseMode.TREE_SUMMARIZE,
        output_cls=output_cls
    )

    # Create base query engine with chunk logging
    base_query_engine = RetrieverQueryEngine.from_args(
        retriever=retriever,
        response_synthesizer=base_response_synthesizer,
        node_postprocessors=[chunk_logger],  # Log chunks before synthesis
        output_cls=output_cls,
        verbose=False
    )

    # Wrap query engine as a tool for sub-question engine
    query_engine_tool = QueryEngineTool(
        query_engine=base_query_engine,
        metadata=ToolMetadata(
            name="vector_search_tool",
            description=(
                "Useful for answering specific questions about marketing messages, "
                "audience insights, customer needs, and communication strategies. "
                "Use this tool for each sub-question that requires retrieving relevant information."
            ),
        ),
    )

    # Create sub-question query engine
    query_engine = SubQuestionQueryEngine.from_defaults(
        query_engine_tools=[query_engine_tool],
        llm=llm,
        verbose=verbose,
        use_async=False,  # Synchronous execution for simplicity
    )

    logger.info(f"Created SUB_QUESTION retriever with expanded_topK={expanded_topK}, verbose={verbose}")
    logger.info(f" Pipeline: Query → LLM generates sub-questions → Retrieve {expanded_topK} chunks per sub-question → Log chunks → Answer each → Synthesize")
    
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
            num_queries=num_queries,
        )
    
    elif retriever_type == RetrieverType.SUB_QUESTION:
        if llm is None:
            raise ValueError("LLM instance is required for SUB_QUESTION retriever")
        
        verbose = kwargs.get("verbose", config.get("verbose", True))
        return get_sub_question_retriever(
            vector_store_index=vector_store_index,
            qa_prompt=qa_prompt,
            topK=topK_adjusted,
            llm=llm,
            output_cls=output_cls,
            pop_filter=pop_filter,
            verbose=verbose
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