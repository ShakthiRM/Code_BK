
from typing import List, Any, Optional
from azure.search.documents import SearchClient
from azure.search.documents.aio import SearchClient as SearchClientAsync
from llama_index.vector_stores.azureaisearch import IndexManagement, AzureAISearchVectorStore
from llama_index.core.vector_stores.types import (
    VectorStoreQuery, VectorStoreQueryResult, VectorStoreQueryMode
)
from llama_index.vector_stores.azureaisearch.base import (
    AzureQueryResultSearchBase, AzureQueryResultSearchHybrid, AzureQueryResultSearchSemanticHybrid
)
from llama_index.core.vector_stores.utils import (
    legacy_metadata_dict_to_node,
    metadata_dict_to_node,
)
from llama_index.core.schema import TextNode
from llama_index.core import get_response_synthesizer
from llama_index.core.response_synthesizers.type import ResponseMode
import logging
import time
from utils.utils_connections import get_sql_connection
from azure.search.documents.models import VectorizedQuery
from utils.utils_secure_azure_credential import get_secure_credential

credential = get_secure_credential()

"""
Vector Store Utilities Module
==============================
This module provides utilities for Azure AI Search vector store operations.

Key functionalities:
- Azure AI Search client initialization (sync and async)
- Custom vector store implementations with LlamaIndex
- Metadata filtering and query customization
- Response synthesis for RAG pipelines
- Sparse, hybrid, and semantic hybrid search modes

Dependencies:
- Azure AI Search SDK for search operations
- LlamaIndex for vector store abstractions
- Azure Identity for authentication
"""

logger = logging.getLogger(__name__)

AISConn = {"api_base": "https://cap-dev-dms-ncus-ais.search.windows.net/"}

# Config: AI Search columns to carry as metadata on quote blockquotes.
# Format: (index_column_name, html_attribute_name)
# Adding a new field here auto-propagates through retrieval → JTBD summarizer → final response.
QUOTE_METADATA_FIELDS = [
    ("id", "data-quote-id"),
    ("source_fe", "data-source-name"),
]

_metadata_cache = {}
_METADATA_CACHE_TTL = 300  # 5 minutes

def get_table_entities(query, params=None):
    """
    Execute a SQL query and return results as list of dictionaries.

    Args:
        query (str): SQL query string to execute.
        params (list, optional): Query parameters for parameterized queries.

    Returns:
        list: List of dictionaries with column names as keys.
    """
    connection = get_sql_connection()
    cursor = connection.cursor()
    cursor.execute(query, params or [])
    rows = cursor.fetchall()
    columns = [column[0] for column in cursor.description]

    results = [dict(zip(columns, row)) for row in rows]

    cursor.close()
    connection.close()
    return results

def get_metadata_filter_cols(index_name, isList=False):
    """
    Get metadata filter columns for an Azure AI Search index.

    Retrieves column configuration from AISearchIndexColumns SQL table
    and formats them for use in search queries. Results are cached with
    a 5-minute TTL to avoid repeated DB queries for rarely-changing config.

    Args:
        index_name (str): Name of the AI Search index.
        isList (bool, optional): If True, wrap each column in a list.
            Defaults to False.

    Returns:
        dict: Mapping of column names to their formatted values.
            Empty dict if index not found.
    """
    cache_key = (index_name, isList)
    now = time.time()
    cached = _metadata_cache.get(cache_key)
    if cached and (now - cached["ts"]) < _METADATA_CACHE_TTL:
        return cached["value"]

    query = "SELECT * FROM AISearchIndexColumns WHERE [index] = ?"  # Use [index] because it's a reserved word
    result = get_table_entities(query, [index_name])

    if not result:
        _metadata_cache[cache_key] = {"value": {}, "ts": now}
        return {}

    curr_metadata_entity = result[0]

    metadata_entity_formatted = {}
    for curr_column in curr_metadata_entity['column'].split(','):
        curr_column = curr_column.strip()
        if isList:
            metadata_entity_formatted[curr_column] = [curr_column]
        else:
            metadata_entity_formatted[curr_column] = curr_column

    _metadata_cache[cache_key] = {"value": metadata_entity_formatted, "ts": now}
    return metadata_entity_formatted

## Others - marketingMessageRetriever removed (duplicate in utils_chat.py)
def getIfExists(doc, fieldName, notExistValue):
    """
    Safely retrieve a field value from a document with fallback.

    Args:
        doc (dict): Document/dictionary to retrieve value from.
        fieldName (str): Name of the field to retrieve.
        notExistValue: Default value to return if field doesn't exist or is None.

    Returns:
        The field value if exists and not None, otherwise notExistValue.
    """
    try:
        value = doc.get(fieldName)
        if value is None:
            return notExistValue
        else:
            return value
    except Exception as e:
        logging.error(str(e))
        return notExistValue

# Azure AI Search Configuration
def _get_credential():
    """
    Get Azure credential for AI Search authentication.

    Returns the module-level credential created by `get_secure_credential()`,
    using an explicit identity strategy (Managed Identity in Azure or Azure CLI locally).

    Returns:
        TokenCredential: Azure credential instance.
    """
    return credential

def _get_ais_connection():
    """
    Get Azure AI Search connection configuration.

    Returns:
        dict: Connection config with 'api_base' endpoint URL.
    """
    return {"api_base": "https://cap-dev-dms-ncus-ais.search.windows.net/"}

## Initialize AI Search
class AzureQueryResultSearchBaseCustom(AzureQueryResultSearchBase):
    """
    Custom Azure AI Search query result handler extending LlamaIndex base.

    Provides customized search behavior with:
    - Extended select fields including metadata citations and custom fields
    - Query term limiting to prevent exceeding Azure Search clause limits
    - Text-based search without vector embeddings (returns None for vectors)
    - Legacy node conversion support for backward compatibility

    Attributes:
        Inherits from AzureQueryResultSearchBase with custom field mappings.

    Methods:
        _select_fields: Returns list of fields to retrieve from search.
        _create_search_query: Returns the raw query string.
        _create_query_vector: Returns None (text-only search).
        _limit_search_terms: Limits query terms to stay under 3000 clause limit.
        _create_query_result: Executes search and returns VectorStoreQueryResult.
    """
    @property
    def _select_fields(self) -> List[str]:
        """
        Get the list of fields to retrieve from Azure AI Search.

        Args:
            None

        Returns:
            List[str]: Field names including id, chunk, metadata, doc_id,
                metadata citations, and custom fields (opentextquestion,
                opentextanswer, source).
        """
        res = [
            self._field_mapping["id"],
            self._field_mapping["chunk"],
            self._field_mapping["metadata"],
            self._field_mapping["doc_id"],
        ]
        res_1 = list(self._field_mapping["metadata_citations"].values())

        res.extend(res_1)

        res.extend(['opentextquestion', 'opentextanswer', 'source', 'source_fe'])

        return res
    
    def _create_search_query(self) -> str:
        """
        Create the search query string.

        Args:
            None

        Returns:
            str: The raw query string from the VectorStoreQuery.
        """
        return self._query.query_str
    
    def _create_query_vector(self) -> Optional[List[Any]]:
        """
        Create the query vector for similarity search.

        Args:
            None

        Returns:
            None: This implementation uses text-only search without vectors.
        """

        vector_query = VectorizedQuery(
                    vector=self._query.query_embedding,
                    k_nearest_neighbors=self._query.similarity_top_k,
                    fields="opentextVector",
                    kind="vector",
                    exhaustive=True
                )
        return [vector_query]


    def _limit_search_terms(self, full_text_query):
        """
        Limit search terms to stay under Azure Search clause limit.

        Azure AI Search has a maximum of 3000 clauses per query.
        This method truncates query terms if the estimated clause
        count exceeds the limit.

        Args:
            full_text_query (str): Original full-text search query.

        Returns:
            str: Potentially truncated query string within clause limits.
        """
        terms = full_text_query.split()
        num_terms = len(terms)
        num_search_fields = len(self._select_fields)
        total_clauses = num_terms * num_search_fields

        print(f"Estimated total clauses: {total_clauses}")

        MAX_CLAUSES = 3000
        if total_clauses > MAX_CLAUSES:
            allowed_terms = MAX_CLAUSES #num_search_fields
            full_text_query = ' '.join(terms[:allowed_terms])
        
        return full_text_query

    def _create_query_result(
            self, search_query: str, vectors: Optional[List[Any]]
        ) -> VectorStoreQueryResult:
        """
        Execute search and create VectorStoreQueryResult.

        Performs the actual Azure AI Search query, processes results,
        and converts them to LlamaIndex TextNode format with legacy
        fallback support.

        Args:
            search_query (str): The search query string.
            vectors (Optional[List[Any]]): Vector embeddings for similarity
                search (not used in this text-only implementation).

        Returns:
            VectorStoreQueryResult: Contains nodes (TextNode objects),
                similarity scores, and document IDs.
        """
        search_query = self._limit_search_terms(search_query)

            ## Hybrid Search - Full Text + Vector query
        results = self._search_client.search(
            search_text=search_query,
            vector_queries=vectors, #remove to make it full text only
            top=self._query.similarity_top_k,
            select=self._select_fields,
            filter=self._odata_filter,
            scoring_profile="recency-boost",
        )

        id_result = []
        node_result = []
        score_result = []
        for result in results:
            try:
                node_id = result[self._field_mapping["id"]]
                # metadata = json.loads(result[self._field_mapping["metadata"]])
                # if isinstance(metadata, str):
                #     metadata = json.loads(metadata)
                metadata = {}
                score = result["@search.score"]
                chunk = result[self._field_mapping["chunk"]]

                # Store configured quote metadata fields
                for col_name, _ in QUOTE_METADATA_FIELDS:
                    val = result.get(col_name, "")
                    if val:
                        metadata[col_name] = val

                try:
                    node = metadata_dict_to_node(metadata)
                    node.set_content(chunk)
                except Exception:
                    # NOTE: deprecated legacy logic for backward compatibility
                    metadata, node_info, relationships = legacy_metadata_dict_to_node(
                        metadata
                    )

                    node = TextNode(
                        text=chunk,
                        id_=node_id,
                        metadata=metadata,
                        start_char_idx=node_info.get("start", None),
                        end_char_idx=node_info.get("end", None),
                        relationships=relationships,
                    )

                logger.debug(f"Retrieved node id {node_id} with node data of {node}")

                id_result.append(node_id)
                node_result.append(node)
                score_result.append(score)

            except Exception as e:
                logging.error(str(e))
                pass

        logger.debug(
            f"Search query '{search_query}' returned {len(id_result)} results."
        )

        return VectorStoreQueryResult(
            nodes=node_result, similarities=score_result, ids=id_result
        )

class AzureQueryResultSearchSparseCustom(AzureQueryResultSearchBaseCustom):
    """
    Sparse search variant of the custom Azure query result handler.

    Inherits all behavior from AzureQueryResultSearchBaseCustom.
    Used for keyword-based sparse retrieval without vector similarity.
    """
    pass

class AzureQueryResultSearchDefaultCustom(AzureQueryResultSearchBaseCustom):
    """
    Default search variant of the custom Azure query result handler.

    Inherits all behavior from AzureQueryResultSearchBaseCustom.
    Used as the default search mode when no specific mode is specified.
    """
    pass

class AzureAISearchVectorStoreCustom(AzureAISearchVectorStore):
    """
    Custom Azure AI Search vector store extending LlamaIndex implementation.

    Provides enhanced query capabilities with:
    - Support for additional OData filters via 'pop_filter' kwarg
    - Automatic filter combination (AND logic) when multiple filters exist
    - Multiple search modes: DEFAULT, SPARSE, HYBRID, SEMANTIC_HYBRID
    - Custom query result handlers for each search mode

    Methods:
        query: Execute a vector store query with optional OData filtering.
            Supports pop_filter kwarg for additional filtering beyond
            standard LlamaIndex MetadataFilters.
    """
    def query(self, query: VectorStoreQuery, **kwargs: Any) -> VectorStoreQueryResult:
        """
        Execute a vector store query with optional OData filtering.

        Supports multiple search modes (DEFAULT, SPARSE, HYBRID, SEMANTIC_HYBRID)
        and combines filters from both LlamaIndex MetadataFilters and custom
        pop_filter kwargs using AND logic.

        Args:
            query (VectorStoreQuery): LlamaIndex query object containing
                query string, filters, mode, and similarity_top_k.
            **kwargs: Additional arguments including:
                - pop_filter (str, optional): Additional OData filter string
                  to combine with existing filters.

        Returns:
            VectorStoreQueryResult: Search results containing nodes,
                similarity scores, and document IDs.
        """
        odata_filter = None

        pop_filter = kwargs.get("pop_filter", None)

        if query.filters is not None:
            try:
                odata_filter = self._create_odata_filter(query.filters)
            except Exception as e:
                logging.error(str(e))
                logger.exception(e)

        if pop_filter is None:
            pass
        else:
            if odata_filter is None:
                odata_filter = pop_filter
            else:
                odata_filter = f"({pop_filter}) and ({odata_filter})"

        logging.info(f"Final Odata filter : {odata_filter}")

        azure_query_result_search: AzureQueryResultSearchBaseCustom = (
            AzureQueryResultSearchDefaultCustom(
                query, self._field_mapping, odata_filter, self._search_client, self._async_search_client
            )
        )
        if query.mode == VectorStoreQueryMode.SPARSE:
            azure_query_result_search = AzureQueryResultSearchSparseCustom(
                query, self._field_mapping, odata_filter, self._search_client, self._async_search_client
            )
        elif query.mode == VectorStoreQueryMode.HYBRID:
            azure_query_result_search = AzureQueryResultSearchHybrid(
                query, self._field_mapping, odata_filter, self._search_client, self._async_search_client
            )
        elif query.mode == VectorStoreQueryMode.SEMANTIC_HYBRID:
            azure_query_result_search = AzureQueryResultSearchSemanticHybrid(
                query, self._field_mapping, odata_filter, self._search_client, self._async_search_client
            )
        return azure_query_result_search.search()

def get_ai_search_client(index_name):
    """
    Create a synchronous Azure AI Search client.

    Args:
        index_name (str): Name of the search index to connect to.

    Returns:
        SearchClient: Azure AI Search client for the specified index.
    """
    search_client = SearchClient(
        endpoint=AISConn['api_base'],
        index_name=index_name,
        credential=_get_credential(),
    )

    return search_client

def get_ai_search_client_async(index_name):
    """
    Create an asynchronous Azure AI Search client.

    Args:
        index_name (str): Name of the search index to connect to.

    Returns:
        SearchClientAsync: Async Azure AI Search client for the specified index.
    """
    search_client_async = SearchClientAsync(
        endpoint=AISConn['api_base'],
        index_name=index_name,
        credential=_get_credential(),
    )

    return search_client_async

def get_ai_search_vector_store(index_name, metadata_fields, metadata_string):
    """
    Create a custom Azure AI Search vector store instance.

    Initializes both sync and async search clients and configures
    the vector store with proper field mappings for RAG operations.

    Args:
        index_name (str): Name of the AI Search index.
        metadata_fields (dict): Mapping of metadata field names for filtering.
        metadata_string (str): Field key for metadata string storage.

    Returns:
        AzureAISearchVectorStoreCustom: Configured vector store instance
            with 1536-dimensional embeddings and custom field mappings.
    """
    search_client = get_ai_search_client(index_name=index_name)

    search_client_async = get_ai_search_client_async(index_name=index_name)

    vector_store = AzureAISearchVectorStoreCustom(
        search_or_index_client=search_client,
        async_search_or_index_client=search_client_async,
        filterable_metadata_field_keys=metadata_fields,
        index_management=IndexManagement.VALIDATE_INDEX,
        id_field_key="id",
        chunk_field_key="opentext",
        embedding_field_key="opentextVector",
        embedding_dimensionality=1536,
        metadata_string_field_key=metadata_string,
        doc_id_field_key="id",
    )

    vector_store._field_mapping['metadata_citations'] = metadata_fields

    return vector_store

## Initialize Prompt
## Setup response synthesizer
def retrieve_response_synthesizer(idx, qa_prompt, output_cls=None):
    """
    Get a LlamaIndex response synthesizer for RAG pipelines.

    Creates response synthesizers with COMPACT mode for efficient
    token usage in question-answering workflows.

    Args:
        idx (int): Index to select synthesizer variant:
            - 0: Compact with text QA and refine templates
            - 1: Compact with text QA template only
        qa_prompt: Prompt template for question-answering.
        output_cls (class, optional): Pydantic class for structured output.

    Returns:
        ResponseSynthesizer: Configured response synthesizer instance.
    """
    response_synthesizer_customTextqaRefine_compact = get_response_synthesizer(text_qa_template=qa_prompt, refine_template=qa_prompt, response_mode=ResponseMode.COMPACT, output_cls = output_cls)
    response_synthesizer_customTextqa_compact = get_response_synthesizer(text_qa_template=qa_prompt, response_mode=ResponseMode.COMPACT, output_cls = output_cls)

    response_synthesizers_all  = [response_synthesizer_customTextqaRefine_compact, response_synthesizer_customTextqa_compact]

    return response_synthesizers_all[idx]   