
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
from utils.utils_connections import get_sql_connection
import os
from azure.identity import DefaultAzureCredential
credential = DefaultAzureCredential()

logger = logging.getLogger(__name__)



AISConn = {"api_base": "https://cap-dev-dms-ncus-ais.search.windows.net/"}

def get_table_entities(query, params=None):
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
    query = "SELECT * FROM AISearchIndexColumns WHERE [index] = ?"  # Use [index] because it's a reserved word
    result = get_table_entities(query, [index_name])

    if not result:
        return {}

    curr_metadata_entity = result[0]

    metadata_entity_formatted = {}
    for curr_column in curr_metadata_entity['column'].split(','):
        curr_column = curr_column.strip()
        if isList:
            metadata_entity_formatted[curr_column] = [curr_column]
        else:
            metadata_entity_formatted[curr_column] = curr_column

    return metadata_entity_formatted


## Initialize AI Search
class AzureQueryResultSearchBaseCustom(AzureQueryResultSearchBase):
    @property
    def _select_fields(self) -> List[str]:
        res = [
            self._field_mapping["id"],
            self._field_mapping["chunk"],
            self._field_mapping["metadata"],
            self._field_mapping["doc_id"],
        ]
        res_1 = list(self._field_mapping["metadata_citations"].values())

        res.extend(res_1)

        res.extend(['opentextquestion', 'opentextanswer', 'source'])

        return res

    def _create_query_result(
            self, search_query: str, vectors: Optional[List[Any]]
        ) -> VectorStoreQueryResult:
            results = self._search_client.search(
                search_text=search_query,
                vector_queries=vectors,
                top=self._query.similarity_top_k,
                select=self._select_fields,
                filter=self._odata_filter,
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
                    for curr_metadata in list(self._field_mapping["metadata_citations"].values()):
                        if result[curr_metadata] is None:
                            pass
                        else:
                            try:
                                metadata[curr_metadata] = result[curr_metadata]
                            except Exception as e:
                                print(e)
                                pass
                    for curr_metadata in ['opentextquestion', 'opentextanswer', 'source']:
                        if result[curr_metadata] is None:
                            pass
                        else:
                            try:
                                metadata[curr_metadata] = result[curr_metadata]
                            except Exception as e:
                                print(e)
                                pass
                    score = result["@search.score"]
                    chunk = result[self._field_mapping["chunk"]]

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
                    print(str(e))
                    pass

            logger.debug(
                f"Search query '{search_query}' returned {len(id_result)} results."
            )

            return VectorStoreQueryResult(
                nodes=node_result, similarities=score_result, ids=id_result
            )

class AzureQueryResultSearchSparseCustom(AzureQueryResultSearchBaseCustom):
    pass

class AzureQueryResultSearchDefaultCustom(AzureQueryResultSearchBaseCustom):
    pass

class AzureAISearchVectorStoreCustom(AzureAISearchVectorStore):
    def query(self, query: VectorStoreQuery, **kwargs: Any) -> VectorStoreQueryResult:
        odata_filter = None

        pop_filter = kwargs.get("pop_filter", None)

        if query.filters is not None:
            try:
                odata_filter = self._create_odata_filter(query.filters)
            except Exception as e:
                print(str(e))
                logger.exception(e)

        if pop_filter is None:
            pass
        else:
            if odata_filter is None:
                odata_filter = pop_filter
            else:
                odata_filter = f"({pop_filter}) and ({odata_filter})"

        print(f"Final Odata filter : {odata_filter}")
        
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
    search_service_endpoint = AISConn['api_base']

    # Use search client to demonstration using existing index
    search_client = SearchClient(
        endpoint=search_service_endpoint,
        index_name=index_name,
        credential=credential,
    )

    return search_client

def get_ai_search_client_async(index_name):
    search_service_endpoint = AISConn['api_base']

    # Use search client to demonstration using existing index
    search_client_async = SearchClientAsync(
        endpoint=search_service_endpoint,
        index_name=index_name,
        credential=credential,
    )

    return search_client_async

def get_ai_search_vector_store(index_name, metadata_fields, metadata_string):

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
    
    response_synthesizer_customTextqaRefine_compact = get_response_synthesizer(text_qa_template=qa_prompt, refine_template=qa_prompt, response_mode=ResponseMode.COMPACT, output_cls = output_cls)
    response_synthesizer_customTextqa_compact = get_response_synthesizer(text_qa_template=qa_prompt, response_mode=ResponseMode.COMPACT, output_cls = output_cls)

    response_synthesizers_all  = [response_synthesizer_customTextqaRefine_compact, response_synthesizer_customTextqa_compact]

    return response_synthesizers_all[idx]

## Others - marketingMessageRetriever removed (duplicate in utils_chat.py)
def getIfExists(doc, fieldName, notExistValue):
    try:
        value = doc.get(fieldName)
        if value is None:
            return notExistValue
        else:
            return value
    except Exception as e:
        print(e)
        return notExistValue


# Azure AI Search Configuration
def _get_credential():
    """Get Azure credential for AI Search"""
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential()

def _get_ais_connection():
    """Get AI Search connection configuration"""
    return {"api_base": "https://cap-dev-dms-ncus-ais.search.windows.net/"}


## Initialize AI Search
class AzureQueryResultSearchBaseCustom(AzureQueryResultSearchBase):
    @property
    def _select_fields(self) -> List[str]:
        res = [
            self._field_mapping["id"],
            self._field_mapping["chunk"],
            self._field_mapping["metadata"],
            self._field_mapping["doc_id"],
        ]
        res_1 = list(self._field_mapping["metadata_citations"].values())

        res.extend(res_1)

        res.extend(['opentextquestion', 'opentextanswer', 'source'])

        return res

    def _create_query_result(
            self, search_query: str, vectors: Optional[List[Any]]
        ) -> VectorStoreQueryResult:
            results = self._search_client.search(
                search_text=search_query,
                vector_queries=vectors,
                top=self._query.similarity_top_k,
                select=self._select_fields,
                filter=self._odata_filter,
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
                    for curr_metadata in list(self._field_mapping["metadata_citations"].values()):
                        if result[curr_metadata] is None:
                            pass
                        else:
                            try:
                                metadata[curr_metadata] = result[curr_metadata]
                            except Exception as e:
                                print(e)
                                pass
                    for curr_metadata in ['opentextquestion', 'opentextanswer', 'source']:
                        if result[curr_metadata] is None:
                            pass
                        else:
                            try:
                                metadata[curr_metadata] = result[curr_metadata]
                            except Exception as e:
                                print(e)
                                pass
                    score = result["@search.score"]
                    chunk = result[self._field_mapping["chunk"]]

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
                    print(str(e))
                    pass

            logger.debug(
                f"Search query '{search_query}' returned {len(id_result)} results."
            )

            return VectorStoreQueryResult(
                nodes=node_result, similarities=score_result, ids=id_result
            )

class AzureQueryResultSearchSparseCustom(AzureQueryResultSearchBaseCustom):
    pass

class AzureQueryResultSearchDefaultCustom(AzureQueryResultSearchBaseCustom):
    pass

class AzureAISearchVectorStoreCustom(AzureAISearchVectorStore):
    def query(self, query: VectorStoreQuery, **kwargs: Any) -> VectorStoreQueryResult:
        odata_filter = None

        pop_filter = kwargs.get("pop_filter", None)

        if query.filters is not None:
            try:
                odata_filter = self._create_odata_filter(query.filters)
            except Exception as e:
                print(str(e))
                logger.exception(e)

        if pop_filter is None:
            pass
        else:
            if odata_filter is None:
                odata_filter = pop_filter
            else:
                odata_filter = f"({pop_filter}) and ({odata_filter})"

        print(f"Final Odata filter : {odata_filter}")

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
    AISConn = _get_ais_connection()
    credential = _get_credential()
    search_service_endpoint = AISConn['api_base']

    # Use search client to demonstration using existing index
    search_client = SearchClient(
        endpoint=search_service_endpoint,
        index_name=index_name,
        credential=credential,
    )

    return search_client

def get_ai_search_client_async(index_name):
    AISConn = _get_ais_connection()
    credential = _get_credential()
    search_service_endpoint = AISConn['api_base']

    # Use search client to demonstration using existing index
    search_client_async = SearchClientAsync(
        endpoint=search_service_endpoint,
        index_name=index_name,
        credential=credential,
    )

    return search_client_async

def get_ai_search_vector_store(index_name, metadata_fields, metadata_string):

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

    response_synthesizer_customTextqaRefine_compact = get_response_synthesizer(text_qa_template=qa_prompt, refine_template=qa_prompt, response_mode=ResponseMode.COMPACT, output_cls = output_cls)
    response_synthesizer_customTextqa_compact = get_response_synthesizer(text_qa_template=qa_prompt, response_mode=ResponseMode.COMPACT, output_cls = output_cls)

    response_synthesizers_all  = [response_synthesizer_customTextqaRefine_compact, response_synthesizer_customTextqa_compact]

    return response_synthesizers_all[idx]