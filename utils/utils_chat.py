import os
import json
import logging
import re
from tabnanny import verbose
import time
import asyncio
import nest_asyncio
from datetime import datetime
from typing import Dict, Any, List, Tuple

from jinja2 import Environment, FileSystemLoader
import tiktoken
import markdown
from azure.identity import DefaultAzureCredential, get_bearer_token_provider
from llama_index.core import VectorStoreIndex, Settings
from llama_index.core.response_synthesizers import TreeSummarize, get_response_synthesizer, ResponseMode
from llama_index.core.prompts import PromptTemplate
from llama_index.core.callbacks import CallbackManager, TokenCountingHandler
from tenacity import retry, stop_after_attempt, wait_exponential, before_sleep_log

from utils.utils_blob import download_blob, blob_service_client
from utils.utils_image import json_to_structured_text
from utils.utils_connections import get_sql_connection
from utils.utils_vector_store import get_ai_search_vector_store, get_metadata_filter_cols
from utils.utils_openai import get_llm_instance,AzOAImodels_maxTokens,model_selected,max_history_length

credential = DefaultAzureCredential()
token_provider = get_bearer_token_provider(credential, "https://cognitiveservices.azure.com/.default")

AzOAIConn_swc = json.loads(os.getenv("AOAI_Conn_swc", "{}"))
AzOAIConn_ncus = json.loads(os.getenv("AOAI_Conn_ncus", "{}"))
AzOAIConn_dms = json.loads(os.getenv("AOAI_Conn_dms", "{}"))
GAI_Responses = os.getenv("GAI_Responses", "GAI_Responses")
PersonaListGet = os.getenv("PersonaListGet", "PersonaListGet")



jinja_env = Environment(loader=FileSystemLoader('templates'))

logger = logging.getLogger(__name__)

def build_chat_history(chat_session_id, user_email, task_type, blog_id=None, image_id=None):

    connection = get_sql_connection()
    cursor = connection.cursor()

    chat_history = []

    # Fetch all queries and replies for this session
    cursor.execute(f"""
        SELECT query, reply_formatted
        FROM {GAI_Responses}
        WHERE ChatSessionID = ? AND user_email = ?
        ORDER BY start_time ASC
    """, (chat_session_id, user_email))
    
    rows = cursor.fetchall()
    if not rows:
     return chat_history

    if task_type == "Blog Review & Refine" and blog_id:
        # Blog flow → append blog content to first query
        # for idx, row in enumerate(rows):
        #     if row.query:
        #         if idx == 0:  # first query only
        #             query_text = append_blog_content_to_query(row.query, blog_id)
        #         else:
        #             query_text = row.query
        #         chat_history.append({"inputs": {"query": query_text}})
        #     if row.reply_formatted:
        #         chat_history.append({"outputs": {"reply": row.reply_formatted}})
        first_row = rows[0]
        if first_row.query:
            first_query = append_blog_content_to_query(first_row.query, blog_id)
            chat_history.append({"inputs": {"query": first_query}})
        if first_row.reply_formatted:
            chat_history.append({"outputs": {"reply": first_row.reply_formatted}})
        if len(rows) > 1:
        # Last 2 rows (excluding first if overlap)
            last_rows = rows[-2:]
            for row in last_rows:
                if row.query:
                    chat_history.append({"inputs": {"query": row.query}})
                if row.reply_formatted:
                    chat_history.append({"outputs": {"reply": row.reply_formatted}})

    if task_type == "Image" and image_id:
        for idx, row in enumerate(rows):
            if row.query:
                if idx == 0:  # first query only
                    query_text = append_image_content_to_query(row.query, image_id)
                else:
                    query_text = row.query
                chat_history.append({"inputs": {"query": query_text}})
            if row.reply_formatted:
                chat_history.append({"outputs": {"reply": row.reply_formatted}})
    else:
        # Non-Blog flow → normal query/reply pairs
        # for row in rows:
        #     if row.query:
        #         chat_history.append({"inputs": {"query": row.query}})
        #     if row.reply_formatted:
        #         chat_history.append({"outputs": {"reply": row.reply_formatted}})
        last_rows = rows[-3:]
        for row in last_rows:
            if row.query:
                chat_history.append({"inputs": {"query": row.query}})
            if row.reply_formatted:
                chat_history.append({"outputs": {"reply": row.reply_formatted}})

    cursor.close()
    connection.close()

    return chat_history

ERROR_CODE_MAP = {
    "timeout": 504,
    "not found": 404,
    "permission": 403,
    "denied": 403,
    "duplicate": 409
}

def generate_prompt_title_llm(query: str, response_text: str, model_selected: str, audience_row_key: str):
    """
    Generates a short (max 5 words) title for the conversation using your LLM wrapper.
    """
    # Use existing function to get LLM instance
    llm, _ = get_llm_instance(maxTokens=100)

    title_prompt = f"""
    Based on the following interaction, suggest a concise title (max 5 words) that summarizes the topic.

    CUser query: "{query}"
    Assistant response: "{response_text}"
    
    Only return the title. Do not include quotation marks, prefixes, or formatting.
    """

    try:
        response = llm.chat.completions.create(
            messages=[
                {"role": "system", "content": "You are a helpful assistant that summarizes conversations."},
                {"role": "user", "content": title_prompt}
            ]
        )

        generated_title = response.choices[0].message.content.strip()
        return generated_title

    except Exception as e:
        logging.exception("Failed to generate prompt title.")
        return "Untitled"

def get_status_code(e: Exception) -> int:
    # Direct attribute from exception (preferred)
    code = getattr(e, "status_code", None)
    if code:
        return int(code)

    # Response object may hold it (e.g. requests)
    if hasattr(e, "response") and getattr(e.response, "status_code", None):
        return int(e.response.status_code)

    # Fallback: keyword search in message
    message = str(e).lower()
    for keyword, mapped_code in ERROR_CODE_MAP.items():
        if keyword in message:
            return mapped_code

    # Default
    return 500

def append_blog_content_to_query(query, blog_id):
    container_name = "ama-blog-content"
    folder_name = blog_id
    file_name_final = "final_context.json"
    file_name = f"{folder_name}/{file_name_final}"

    if not container_name:
        logging.warning(f"No storage details found for BlogID {folder_name}")
        return query

    blog_content = download_blob(blob_service_client, container_name, file_name)
    if not blog_content:
        logging.warning(f"Could not download blog content for BlogID {folder_name}")
        return query

    logging.info(f"Blog content successfully appended for BlogID {folder_name}")
    return f"{query}\n\n{blog_content}"


def append_image_content_to_query(query, image_ids):
    logging.info("Appending image contents to the query...")
    container_name = "ama-image-content"

    if not container_name:
        logging.warning("No storage details found for image IDs")
        return query

    for image_id in image_ids:
        folder_name = str(image_id)
        file_name_final = "final_content.json"
        file_name = f"{folder_name}/{file_name_final}"

        try:
            blob_content = download_blob(blob_service_client, container_name, file_name)
        except Exception as e:
            logging.error(f"Failed to download blob for ImageId {folder_name}: {e}")
            continue

        if not blob_content:
            logging.warning(f"Could not download blob content for ImageId {folder_name}")
            continue

        img_content = json_to_structured_text(blob_content)
        logging.info(f"Image content successfully appended for ImageId: {folder_name}")
        query += f"\n Content:\n{img_content}"

    return query

def num_tokens_from_string(string: str, encoding_name: str = "cl100k_base") -> int:
    encoding = tiktoken.get_encoding(encoding_name)
    num_tokens = len(encoding.encode(string))
    return num_tokens


def format_turn(speaker: str, message: str) -> str:
    return f"{speaker}:\n{message}\n"


def format_conversation(history: list) -> str:
    

    result = ""
    conversation_history = []

    for history_item in history:
        try:
            conversation_history.append({
                "speaker": "user",
                "message": history_item["inputs"]["query"]
            })
        except Exception as e:
            logging.error(f"Error parsing history input: {e}")
            pass

        try:
            conversation_history.append({
                "speaker": "assistant",
                "message": history_item["outputs"]["reply"]
            })
        except Exception as e:
            logging.error(f"Error parsing history output: {e}")
            pass

    for turn in reversed(conversation_history):
        turnStr = format_turn(turn["speaker"], turn["message"])
        newResult = turnStr + result
        if num_tokens_from_string(newResult) > AzOAImodels_maxTokens.get(model_selected, 8500):
            break
        result = newResult

    trimmed_result = json.dumps(result)[:max_history_length]

    return result,trimmed_result


def clean_markdown(input: str) -> str:
    start = 0
    inBlock = False
    result = ""

    while True:
        nextStart = input.find("```", start)
        if nextStart == -1:
            break
        result += input[start:nextStart]
        if inBlock:
            if nextStart > 0 and input[nextStart - 1] != '\n':
                result += "\n"
            result += "```\n"
            inBlock = False
        else:
            result += "```"
            inBlock = True
        start = nextStart + 3

    result += input[start:]
    if inBlock:
        result += "```"
    return result


def format_reply(reply: str) -> str:
    reply = clean_markdown(reply)
    reply = reply.strip('assistant:').strip()
    return reply


def replace_format_reply(text: str):
    output = markdown.markdown(text, extensions=['tables', 'nl2br', 'sane_lists'])

    output = output.replace('<table>', '<table class="bot-response-table">') \
        .replace('<tr>', '<tr class="bot-response-row">') \
        .replace('<th>', '<th class="bot-response-header">') \
        .replace('<td>', '<td class="bot-response-cell">')

    output = output.replace('<p>', '<p class="bot-response-paragraph">')

    for h in range(1, 7):
        output = output.replace(f'<h{h}>', f'<h{h} class="bot-response-heading bot-response-h{h}">')

    output = output.replace('<ul>', '<ul class="bot-response-list">')
    output = output.replace('<ol>', '<ol class="bot-response-list bot-response-ordered">')
    output = output.replace('<li>', '<li class="bot-response-list-item">')

    output = f'<div class="bot-response-content">{output}</div>'
    return output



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


def getIfExists(doc, fieldName, notExistValue):
    try:
        if fieldName in doc and doc[fieldName] is not None:
            return doc[fieldName]
        else:
            return notExistValue
    except:
        return notExistValue


def get_persona_details(persona_row_key):
    query = f"SELECT * FROM {PersonaListGet} WHERE RowKey = ?"
    result = get_table_entities(query, [persona_row_key])

    if result:
        return result[0]
    else:
        raise ValueError(f"Persona with RowKey {persona_row_key} not found.")


# def get_backend_summary(curr_persona_entity):
#     backend_summary = getIfExists(curr_persona_entity, 'BackendSummary', None)

#     if backend_summary:
#         return f"\n## Backend Summary:\n{backend_summary}"
#     return ""

def get_backend_summary(curr_persona_entity):
    audience_description_backend_1 = getIfExists(curr_persona_entity, 'Summary_Backend', "")
    # audience_description_backend_2 = getIfExists(curr_persona_entity, 'Summary_Backend_2', "")
    # audience_description_backend_3 = getIfExists(curr_persona_entity, 'Summary_Backend_3', "")
    audience_description_backend = audience_description_backend_1

    return audience_description_backend

def initialize_prompt_simplify(audience_name, conversation, audience_description_frontend, audience_description_backend, prompt_version=0):
    logging.info(f"Using prompt version - {prompt_version}")

    template_map = {
        0: 'qa_prompt_v0.jinja',
        1: 'qa_prompt_v1.jinja'
    }

    template_name = template_map.get(prompt_version, 'qa_prompt_v0.jinja')
    template = jinja_env.get_template(template_name)

    qa_prompt_tmpl = template.render(
        audience_name=audience_name,
        conversation=conversation,
        audience_description_frontend=audience_description_frontend,
        audience_description_backend=audience_description_backend
    )

    qa_prompt = PromptTemplate(qa_prompt_tmpl)
    return qa_prompt


def marketingMessageRetriever(vector_store_index_curr, qa_prompt, topK, output_cls=None, pop_filter=None):
 

    retriever_qf = vector_store_index_curr.as_retriever(
        similarity_top_k=topK,
        vector_store_kwargs={"pop_filter": pop_filter}
    )

    response_synthesizer = get_response_synthesizer(
        text_qa_template=qa_prompt,
        response_mode=ResponseMode.COMPACT,
        output_cls=output_cls
    )

    from llama_index.core.query_engine import RetrieverQueryEngine
    query_engine = RetrieverQueryEngine.from_args(
        retriever=retriever_qf,
        response_synthesizer=response_synthesizer,
        output_cls=output_cls, verbose= True
    )

    return query_engine


# ============================================================================
# REFACTORED HELPER FUNCTIONS FOR LLM QUERY EXECUTION
# ============================================================================

def _collect_llm_metrics(
    start_time: float,
    llm_endpoint: str,
    embed_endpoint: str,
    query: str,
    response: str,
    actual_prompt_tokens: int = 0,
    actual_completion_tokens: int = 0,
    retry_count: int = 0,
    success: bool = True,
    error_details: str = ""
) -> Dict[str, Any]:
    """
    Collect comprehensive metrics for LLM query execution.

    Args:
        actual_prompt_tokens: ACTUAL prompt tokens from LLM API (includes system prompt + RAG context + user query)
        actual_completion_tokens: ACTUAL completion tokens from LLM API

    Returns:
        Dictionary with comprehensive metrics including ACTUAL token usage
    """
    end_time = time.time()
    latency_seconds = round(end_time - start_time, 2)

    # Use ACTUAL tokens from LLM API if available, fallback to tiktoken estimation
    # IMPORTANT: actual_prompt_tokens includes system prompt, RAG context, conversation history, and user query
    input_tokens = actual_prompt_tokens if actual_prompt_tokens > 0 else (num_tokens_from_string(query) if query else 0)
    output_tokens = actual_completion_tokens if actual_completion_tokens > 0 else (num_tokens_from_string(response) if response else 0)

    return {
        "response_latency_seconds": latency_seconds,
        "response_llm_used": llm_endpoint,
        "response_embedding_model_used": embed_endpoint,
        "response_input_tokens": input_tokens,
        "response_output_tokens": output_tokens,
        "retry_count": retry_count,
        "success": success,
        "error_details": error_details,
        "timestamp": datetime.utcnow().isoformat()
    }


@retry(
    stop=stop_after_attempt(1),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True
)
async def _execute_query_with_retry(
    index_name: str,
    metadata_string_column: str,
    query: str,
    iteration: int,
    qa_prompt,
    persona_odata_filter,
    topK: int = 3
) -> Tuple[str, Dict[str, Any]]:
    """
    Execute a single query with automatic retry using tenacity.

    Returns:
        Tuple of (response_text, metrics_dict)
    """
    start_time = time.time()
    retry_count = 0
    error_details = ""

    # Get LLM and embed model
    llm, embed_model, aoai_endpoint, aoai_embed_endpoint = get_llm_instance()

    # Create TokenCountingHandler to track ACTUAL token usage (system + RAG + query)
    token_counter = TokenCountingHandler(
        tokenizer=tiktoken.encoding_for_model("gpt-4o").encode
    )

    # Attach token counter to Settings for tracking
    Settings.llm = llm
    Settings.embed_model = embed_model
    Settings.callback_manager = CallbackManager([token_counter])

    # Initialize vector store
    vector_store_curr = get_ai_search_vector_store(
        index_name=index_name,
        metadata_fields=get_metadata_filter_cols(index_name),
        metadata_string=metadata_string_column
    )
    vector_store_index_curr = VectorStoreIndex.from_vector_store(vector_store=vector_store_curr)

    # Create query engine
    query_engine = marketingMessageRetriever(
        vector_store_index_curr=vector_store_index_curr,
        qa_prompt=qa_prompt,
        topK=topK,
        pop_filter=persona_odata_filter
    )

    logging.info(f"Iteration {iteration}: Starting query execution")
    logging.info(f"Using LLM: {aoai_endpoint}, Embedding: {aoai_embed_endpoint}")

    try:
        # Reset token counter before query
        token_counter.reset_counts()

        # Execute query
        response = query_engine.query(query)
        response_text = str(response.response)

        # Get ACTUAL token usage from LLM API (includes system prompt + RAG + query)
        actual_prompt_tokens = token_counter.prompt_llm_token_count
        actual_completion_tokens = token_counter.completion_llm_token_count

        # Collect metrics for successful query with ACTUAL tokens
        metrics = _collect_llm_metrics(
            start_time=start_time,
            llm_endpoint=aoai_endpoint,
            embed_endpoint=aoai_embed_endpoint,
            query=query,
            response=response_text,
            actual_prompt_tokens=actual_prompt_tokens,
            actual_completion_tokens=actual_completion_tokens,
            retry_count=retry_count,
            success=True
        )

        logging.info(f"Iteration {iteration}: Completed successfully in {metrics['response_latency_seconds']}s")
        logging.info(f"Iteration {iteration}: Token usage - Prompt: {actual_prompt_tokens}, Completion: {actual_completion_tokens}, Total: {actual_prompt_tokens + actual_completion_tokens}")
        return response_text, metrics

    except Exception as e:
        retry_count += 1
        error_details = f"Iteration {iteration}: {str(e)}"
        logging.error(f"{error_details}")

        # Tenacity will automatically retry, so we just re-raise
        # On final failure, collect error metrics
        metrics = _collect_llm_metrics(
            start_time=start_time,
            llm_endpoint=aoai_endpoint,
            embed_endpoint=aoai_embed_endpoint,
            query=query,
            response="",
            retry_count=retry_count,
            success=False,
            error_details=error_details
        )

        # Re-raise to trigger tenacity retry or final failure
        raise


async def _run_parallel_queries(
    index_name: str,
    metadata_string_column: str,
    query: str,
    no_of_iterations: int,
    curr_persona_entity: dict,
    qa_prompt,
    persona_odata_filter,
    topK: int = 3
) -> Tuple[List[str], List[Dict[str, Any]], str]:
    """
    Run multiple query iterations in parallel and collect all metrics.

    Returns:
        Tuple of (responses_list, metrics_list, error_message)
    """
    responses = []
    all_metrics = []
    error_message = ""

    # Create tasks for parallel execution
    tasks = [
        _execute_query_with_retry(
            index_name = index_name,
            metadata_string_column = metadata_string_column,
            query=query,
            iteration=i,
            qa_prompt=qa_prompt,
            persona_odata_filter=persona_odata_filter,
            topK=topK
        )
        for i in range(no_of_iterations)
    ]

    # Execute all tasks in parallel
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # Process results
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            # Query failed even after retries
            error_msg = f"Iteration {i} failed: {str(result)}"
            logging.error(error_msg)
            error_message += f"{error_msg}. "
            responses.append("Error generating response. Please try again later.")

            # Add error metrics
            all_metrics.append({
                "response_latency_seconds": 0,
                "response_llm_used": "unknown",
                "response_embedding_model_used": "unknown",
                "response_input_tokens": 0,
                "response_output_tokens": 0,
                "retry_count": 2,  # Max retries reached
                "success": False,
                "error_details": error_msg,
                "timestamp": datetime.utcnow().isoformat()
            })
        else:
            # Query succeeded
            response_text, metrics = result
            responses.append(response_text)
            all_metrics.append(metrics)

    return responses, all_metrics, error_message


def run_marketingMessagesRAGSimple(audience_row_key: str, query: str, conversation: str, no_of_iterations: int, prompt_version=0, task="response") -> dict:
    
    from utils.utils_openai import topK

    if task=="follow_up":
        topK = 1
   
    error_message = ""
    csv_file_name = ""
    all_metrics = []
    overall_start_time = time.time()

    # Apply nest_asyncio to handle nested event loops (Azure Functions environment)
    nest_asyncio.apply()

    curr_persona_entity = get_persona_details(audience_row_key)

    # Extract persona configuration
    index_name = curr_persona_entity['index']
    metadata_string_column = getIfExists(curr_persona_entity, 'metadata_string', 'demographics')
    persona_odata_filter = getIfExists(curr_persona_entity, 'odata', None)
    audience_name = getIfExists(curr_persona_entity, 'audience_name_formatted', None)
    audience_description_frontend = getIfExists(curr_persona_entity, 'Summary', "Not available")
    audience_description_backend = get_backend_summary(curr_persona_entity=curr_persona_entity)

    logging.info(f"OData filter: {persona_odata_filter}")
    logging.info(f"Vector store topK: {topK}")

    try:
        if task=="follow_up":
            qa_prompt=None
        else:     
            # Initialize prompt
            qa_prompt = initialize_prompt_simplify(
                audience_name=audience_name,
                conversation=conversation,
                audience_description_frontend=audience_description_frontend,
                audience_description_backend=audience_description_backend,
                prompt_version=prompt_version
            )

             

      
        try:
            

            # Execute parallel queries with retry logic and metrics collection
            logging.info(f"Starting {no_of_iterations} parallel iterations")
            parallel_start_time = time.time()

            loop = asyncio.get_event_loop()
            qe_responses, all_metrics, error_message = loop.run_until_complete(
                _run_parallel_queries(
                    index_name = index_name,
                    metadata_string_column = metadata_string_column,
                    query=query,
                    no_of_iterations=no_of_iterations,
                    curr_persona_entity=curr_persona_entity,
                    qa_prompt=qa_prompt,
                    persona_odata_filter=persona_odata_filter,
                    topK=topK
                )
            )

            parallel_end_time = time.time()
            logging.info(f"Parallel execution completed in {parallel_end_time - parallel_start_time:.2f}s")
            logging.info(f"Total iterations: {len(qe_responses)}")

            # Process responses
            if no_of_iterations == 1:
                logging.info('Single iteration mode')
                final_response = qe_responses[0]
            else:
                # Summarize multiple responses
                logging.info('Multiple iterations - summarizing responses')
                llm_summarize, embed_model_summarize, aoai_endpoint_summarize = get_llm_instance()
                Settings.llm = llm_summarize
                Settings.embed_model = embed_model_summarize

                summarizer = TreeSummarize(verbose=True)
                final_response = summarizer.get_response(
                    f'Summarize all the individual results that answers the query given: {query}. '
                    f'Put the summarized output in the required format properly. Include all the details.',
                    text_chunks=[str(resp) for resp in qe_responses]
                )
                logging.info('Summarization completed')

            logging.info(f"Final response length: {len(str(final_response))}")

            # Format response
            source_nodes = json.dumps({"retrieved_memory": []})
            reply_with_citations = str(final_response).replace('\"', '')

        except Exception as e:
            logging.exception(f"Inner exception during query execution: {e}")
            reply_with_citations = "Please try again!"
            source_nodes = json.dumps({"retrieved_memory": []})
            error_message = f"Query execution failed: {str(e)}"

    except Exception as e:
        logging.exception(f"Outer exception during initialization: {e}")
        reply_with_citations = "Audience details not available!"
        source_nodes = json.dumps({"retrieved_memory": []})
        error_message = f"Initialization failed: {str(e)}"

    # Calculate overall execution time
    overall_end_time = time.time()
    overall_latency_seconds = round(overall_end_time - overall_start_time, 2)

    # Aggregate metrics
    total_input_tokens = sum(m.get('response_input_tokens', 0) for m in all_metrics)
    total_output_tokens = sum(m.get('response_output_tokens', 0) for m in all_metrics)
    total_retries = sum(m.get('retry_count', 0) for m in all_metrics)
    all_successful = all(m.get('success', False) for m in all_metrics) if all_metrics else False

    # Extract LLM endpoints used
    llm_endpoints_used = list(set(m.get('response_llm_used', 'unknown') for m in all_metrics))
    embed_endpoints_used = list(set(m.get('response_embedding_model_used', 'unknown') for m in all_metrics))

    # Build comprehensive llm_error log (includes both success and failure info)
    llm_logs = {
        "status": "success" if all_successful and not error_message else "partial_failure" if all_metrics else "failure",
        "error_message": error_message,
        "overall_latency_seconds": overall_latency_seconds,
        "iterations": no_of_iterations,
        "iterations_completed": len(all_metrics),
        "total_retries": total_retries,
        "llm_endpoints_used": llm_endpoints_used,
        "embed_endpoints_used": embed_endpoints_used,
        "timestamp": datetime.utcnow().isoformat(),
        "individual_metrics": all_metrics
    }

    # Return comprehensive response with metrics
    return {
        "reply": reply_with_citations,
        "source_nodes": source_nodes,
        "no_of_iterations": no_of_iterations,
        "MTFileName": csv_file_name,
        "aoai_endpoint": ", ".join(llm_endpoints_used),
        "llm_logs": json.dumps(llm_logs),  # Comprehensive error and success log
        "llm_metrics": {
            "response_latency_seconds": overall_latency_seconds,
            "response_llm_used": llm_endpoints_used,
            "response_embedding_model_used": embed_endpoints_used,
            "response_input_tokens": total_input_tokens,
            "response_output_tokens": total_output_tokens,
            "retry_count": total_retries,
            "success": all_successful and not error_message
        }
    }


def extract_and_validate_parameters(req):
    activity = req.get_json().get("parameters", {})

    required_fields = [
        "row_key", "query", "audience_row_key",
        "user_email", "user_name", "task_type", "audience_selected", "tasks"
    ]

    missing_fields = [field for field in required_fields if not activity.get(field)]

    if missing_fields:
        raise ValueError(f"Missing required field(s): {', '.join(missing_fields)}")

    params = {
        'row_key': activity["row_key"],
        'query': activity["query"],
        'audience_row_key': activity["audience_row_key"],
        'chat_session_id': activity["chat_session_id"],
        'user_email': activity["user_email"],
        'user_name': activity["user_name"],
        'no_of_iterations': activity["no_of_iterations"],
        'task_type': activity["task_type"],
        'feedback': activity["feedback"],
        'audience_selected': activity["audience_selected"],
        'tasks': activity["tasks"],
        'prompt_version': int(activity.get("prompt_version", 1)),
        'audience_id': activity["audience_id"],
        'blog_id': activity.get("blog_id"),
        'image_id': activity.get("image_id"),
        'need_followup': bool(activity.get("need_followup",True))
    }

    return params


def prepare_query(query, task_type, params):
    if task_type == "Blog Review & Refine":
        blog_id = params.get('blog_id')
        if blog_id:
            query = append_blog_content_to_query(query, blog_id)
            logging.info(f"Blog query prepared. Task Type: {task_type}")
    elif task_type == "Image":
        image_ids = params.get('image_id')
        if image_ids:
            query = append_image_content_to_query(query, image_ids)
            logging.info(f"Image query prepared. Task Type: {task_type}")
    else:
        logging.info(f"query: {query}")

    return query



def generate_followup_questions(query, response, audience, task_type, conversation, audience_key, prompt_version):
    template = jinja_env.get_template('followup_prompt.jinja')

    followup_prompt = template.render(
        query=query,
        response_unformatted=response,
        audience_selected=audience,
        task_type=task_type,
        trimmed_conversation=conversation
    )

    res_followup = run_marketingMessagesRAGSimple(
        audience_row_key=audience_key,
        query=followup_prompt,
        conversation=[],
        no_of_iterations=1,
        prompt_version=prompt_version,
        task="follow_up"
    )

    logging.info(f"GPT followup response:\n{res_followup}")

    followup_response_str = res_followup.get("reply", "")
    generated_title, followup_questions = parse_followup_response(followup_response_str, task_type, audience)

    return generated_title, followup_questions, res_followup["llm_logs"]


def parse_followup_response(response_text, task_type, audience):
    generated_title = ""
    followup_questions = []

    try:
        title_match = re.search(r"(?:Prompt Title:)?\s*(.*?)\n+1\.\s*Title:", response_text, re.DOTALL)
        if title_match:
            generated_title = title_match.group(1).strip()
        else:
            logging.warning("Prompt title not found in the response.")
    except Exception as e:
        logging.error(f"Error extracting prompt title: {e}")
        generated_title = ""

    try:
        pattern = r"\d+\.\s*Title:\s*(.*?)\s*Question:\s*(.*?)(?=\n\d+\.|$)"
        matches = re.findall(pattern, response_text, re.DOTALL)

        for title, question in matches:
            followup_questions.append({
                "title": title.strip(),
                "Question": question.strip()
            })
    except Exception as e:
        logging.error(f"Error extracting follow-up questions: {e}")
        followup_questions = []

    if not followup_questions:
        followup_questions = [
            {
                "title": "Refine for Audience",
                "Question": "Adjust the response further to better match your target audience's tone and style?"
            },
            {
                "title": "Expand Content Ideas",
                "Question": f"Suggest additional angles, examples, or details that could strengthen this {task_type} for {audience}?"
            },
            {
                "title": "Next Step Guidance",
                "Question": "Recommend the next steps—such as formatting, structure, or related improvements—based on this output?"
            }
        ]

    while len(followup_questions) < 3:
        followup_questions.append({"title": "", "Question": ""})

    return generated_title, followup_questions[:3]


