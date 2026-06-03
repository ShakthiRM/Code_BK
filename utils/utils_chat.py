import os
import json
import logging
import re
import time
import asyncio
import nest_asyncio
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from datetime import datetime
from typing import Dict, Any, List, Tuple, Optional

from pydantic import BaseModel, Field
from jinja2 import Environment, FileSystemLoader
import requests
import tiktoken
import markdown
from azure.identity import get_bearer_token_provider
from html_to_markdown import convert
from llama_index.core import VectorStoreIndex, Settings
from llama_index.core.response_synthesizers import TreeSummarize
from llama_index.core.prompts import PromptTemplate
from llama_index.core.callbacks import CallbackManager, TokenCountingHandler
from llama_index.core.schema import QueryBundle
from tenacity import retry, stop_after_attempt, wait_exponential, before_sleep_log, RetryCallState

from utils.utils_app import MIN_REPLY_LENGTH, validate_llm_response, EmptyResponseError
from utils.utils_blob import download_blob, blob_service_client
from utils.utils_image import json_to_structured_text
from utils.utils_connections import get_sql_connection
from utils.utils_vector_store import get_ai_search_vector_store, get_metadata_filter_cols
from utils.utils_openai import get_llm_chat_instance, get_llm_embed_instance, AzOAImodels_maxTokens, get_task_config, max_history_length, call_structured_llm
from utils.utils_db import get_task_critical_instructions
from utils.utils_retrievers import get_retriever, get_retriever_type_from_string
from utils.utils_tracing import save_trace_to_json
from utils.utils_promptflow_aihub import call_azure_ml_endpoint
from utils.utils_form_values_to_html import ensure_query_from_form_values
from utils.utils_app import MIN_REPLY_LENGTH, validate_llm_response, EmptyResponseError
from utils.utils_secure_azure_credential import get_secure_credential

from llama_index.core.callbacks import (
    CallbackManager,
    LlamaDebugHandler,
    CBEventType,
    )

llama_debug = LlamaDebugHandler(print_trace_on_end=True)


def flush_logs():
    """
    Force flush all log handlers to ensure logs are written to storage.
    Critical for ensuring logs are persisted before process termination 
    (especially during timeout scenarios).
    """
    try:
        for handler in logging.root.handlers:
            handler.flush()
        logging.getLogger().handlers[0].flush() if logging.getLogger().handlers else None
    except Exception as e:
        logging.error(f"Error flushing logs: {e}")


"""
Chat Utilities Module
======================
This module provides comprehensive utilities for RAG-based chat operations and multi-audience messaging.

Key functionalities:
- RAG (Retrieval Augmented Generation) query execution with retry logic
- Multi-audience parallel query processing
- Follow-up question generation
- Similarities/differences analysis between audience responses
- Brand guidelines application to responses
- Conversation history management
- Response formatting (Markdown to HTML)
- Unified message generation for multi-audience requests

Dependencies:
- Azure OpenAI for LLM and embeddings
- LlamaIndex for vector store and RAG pipeline
- Azure AI Search for vector similarity search
- Jinja2 for prompt templating
- Pydantic for structured output validation
"""

credential = get_secure_credential()
token_provider = get_bearer_token_provider(credential, "https://cognitiveservices.azure.com/.default")

AzOAIConn_swc = json.loads(os.getenv("AOAI_Conn_swc", "{}"))
AzOAIConn_ncus = json.loads(os.getenv("AOAI_Conn_ncus", "{}"))
AzOAIConn_dms = json.loads(os.getenv("AOAI_Conn_dms", "{}"))
GAI_Responses = os.getenv("GAI_Responses", "GAI_Responses")
PersonaListGet = os.getenv("PersonaListGet", "PersonaListGet")
DEFAULT_RETRIEVER = os.getenv("DEFAULT_RETRIEVER", "simple")
DEFAULT_PROMPT_VERSION = int(os.getenv("DEFAULT_PROMPT_VERSION", "3"))
need_brand_guidelines = int(os.getenv("brand_guidelines", 1))
RAG_TYPE = os.getenv("RAG_TYPE", "azure_function")
DEFAULT_QUERY_EMBEDDING_MAX_LENGTH = int(os.getenv("DEFAULT_QUERY_EMBEDDING_MAX_LENGTH", "10000"))

jinja_env = Environment(loader=FileSystemLoader('templates'))
default_static_prompt= "{'title':'Unified Message','Question':'Create a single optimized message that effectively addresses both audience perspectives.'}"
unified_message_prompt=json.loads(os.getenv("FOLLOWUP_STATIC_PROMPT_MULTI_AUDIENCE",default_static_prompt).replace("'",'"')),

def update_followups(followup_questions, is_multi_audience):
    """
    Update follow-up questions list based on audience type.

    Args:
        followup_questions (list): List of follow-up question dictionaries.
        is_multi_audience (bool): Whether the request involves multiple audiences.

    Returns:
        list: Updated follow-up questions with unified message prompt prepended for multi-audience.
    """
    final_follow_ups = followup_questions
    
    if is_multi_audience:
        final_follow_ups = [unified_message_prompt[0]]+ followup_questions

    return final_follow_ups

# Pydantic models for structured output
class SimilaritiesDifferencesResponse(BaseModel):
    """
    Pydantic model for structured LLM output in multi-audience comparison analysis.

    Used with Azure OpenAI's structured output feature to parse comparison
    results into validated fields. Ensures consistent JSON schema for
    similarities/differences extraction between two audience responses.

    Attributes:
        similarities: List of up to 5 key similarities between responses.
        differences: List of up to 5 key differences between responses.
        combined_summary: HTML table comparing results side-by-side.
    """
    
    similarities: List[str] = Field(
        description="List of key similarities between the two audience responses (max 5 items)",
        max_length=5
    )
    differences: List[str] = Field(
        description="List of key differences between the two audience responses (max 5 items)",
        max_length=5
    )
    combined_summary: str = Field(
        description="HTML formatted table comparing top 5 results for both audiences side-by-side"
    )


class RAGExecutionParams(BaseModel):
    """
    Pydantic model for RAG query execution parameters.
    
    Encapsulates all parameters needed for query execution with retry logic,
    providing type safety and better code readability.
    
    Attributes:
        audience_row_key: Unique identifier for the target audience/persona.
        conversation: Formatted conversation history string.
        prompt_version: Version number of the prompt template to use.
        query: User query text to process.
        task: Task type ("response" or "follow_up").
        retriever_type: Type of retriever to use ("simple", "multi_step", etc.).
    """
    
    audience_row_key: str = Field(description="Unique identifier for the target audience/persona")
    conversation: str = Field(description="Formatted conversation history string")
    prompt_version: int = Field(description="Version number of the prompt template to use")
    query: str = Field(description="User query text to process")
    task: str = Field(default="response", description="Task type ('response' or 'follow_up')")
    retriever_type: Optional[str] = Field(default=None, description="Type of retriever to use")
    rag_type: Optional[str] = Field(default=None, description="RAG type used in execution")
    audience_index: Optional[int] = Field(default=None, description="Index for endpoint pinning in multi-audience requests (None=random)")
    
    class Config:
        arbitrary_types_allowed = True


logger = logging.getLogger(__name__)

def build_chat_history(chat_session_id, user_email, task_type, blog_id=None, image_id=None):
    """
    Build conversation history from SQL database for a chat session.

    Args:
        chat_session_id (str): Unique identifier for the chat session.
        user_email (str): Email of the user.
        task_type (str): Type of task (e.g., "Blog Review & Refine", "Image").
        blog_id (str, optional): Blog ID for blog-related tasks. Defaults to None.
        image_id (str, optional): Image ID for image-related tasks. Defaults to None.

    Returns:
        list: List of chat history dictionaries with inputs and outputs.
        
    Note:
        Queries are stored as HTML in the database. This function converts them 
        to Markdown format before returning for use in RAG processing.
    """
    connection = get_sql_connection()
    cursor = connection.cursor()

    chat_history = []

    def _strip_combined_from_reply(reply_unformatted):
        """
        Remove the reserved "combined" key from a multi-audience reply JSON
        before it enters follow-up conversation context.

        The combined-audience view is a curated subset of the per-audience
        replies (which are already present in this dict), so keeping it would
        only duplicate content and inflate follow-up token usage. For
        single-audience plain-string replies this is a no-op.
        """
        if not reply_unformatted or not reply_unformatted.strip().startswith("{"):
            return reply_unformatted
        try:
            reply_dict = json.loads(reply_unformatted)
        except (json.JSONDecodeError, TypeError):
            return reply_unformatted
        if isinstance(reply_dict, dict) and "combined" in reply_dict:
            reply_dict.pop("combined", None)
            return json.dumps(reply_dict)
        return reply_unformatted

    # Fetch all queries and replies for this session
    # Exclude rows without a reply (e.g. ACCEPTED/WIP rows created by insert_submit_row)
    # so they don't falsely inflate conversation history and set is_followup=True.
    cursor.execute(f"""
        SELECT query, reply_unformatted
        FROM {GAI_Responses}
        WHERE ChatSessionID = ? AND user_email = ?
          AND reply_unformatted IS NOT NULL AND LTRIM(RTRIM(reply_unformatted)) <> ''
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
        #     if row.reply_unformatted:
        #         chat_history.append({"outputs": {"reply": row.reply_unformatted}})
        first_row = rows[0]
        if first_row.query:
            # Convert HTML query to Markdown before processing
            first_query_markdown = convert_html_to_markdown(first_row.query)
            first_query = append_blog_content_to_query(first_query_markdown, blog_id)
            chat_history.append({"inputs": {"query": first_query}})
        if first_row.reply_unformatted:
            chat_history.append({"outputs": {"reply": _strip_combined_from_reply(first_row.reply_unformatted)}})
        if len(rows) > 1:
        # Last 2 rows (excluding first if overlap)
            last_rows = rows[-2:]
            for row in last_rows:
                if row.query:
                    # Convert HTML query to Markdown
                    query_markdown = convert_html_to_markdown(row.query)
                    chat_history.append({"inputs": {"query": query_markdown}})
                if row.reply_unformatted:
                    chat_history.append({"outputs": {"reply": _strip_combined_from_reply(row.reply_unformatted)}})

    if task_type == "Image" and image_id:
        for idx, row in enumerate(rows):
            if row.query:
                # Convert HTML query to Markdown
                query_markdown = convert_html_to_markdown(row.query)
                if idx == 0:  # first query only
                    query_text = append_image_content_to_query(query_markdown, image_id)
                else:
                    query_text = query_markdown
                chat_history.append({"inputs": {"query": query_text}})
            if row.reply_unformatted:
                chat_history.append({"outputs": {"reply": _strip_combined_from_reply(row.reply_unformatted)}})
    else:
        # Non-Blog flow → normal query/reply pairs
        # for row in rows:
        #     if row.query:
        #         chat_history.append({"inputs": {"query": row.query}})
        #     if row.reply_unformatted:
        #         chat_history.append({"outputs": {"reply": row.reply_unformatted}})
        last_rows = rows[-3:]
        for row in last_rows:
            if row.query:
                # Convert HTML query to Markdown
                query_markdown = convert_html_to_markdown(row.query)
                chat_history.append({"inputs": {"query": query_markdown}})
            if row.reply_unformatted:
                chat_history.append({"outputs": {"reply": _strip_combined_from_reply(row.reply_unformatted)}})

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
    Generate a short conversation title using LLM.

    Args:
        query (str): User query text.
        response_text (str): Assistant response text.
        model_selected (str): Selected model name (unused, kept for compatibility).
        audience_row_key (str): Audience row key (unused, kept for compatibility).

    Returns:
        str: Generated title (max 5 words) or "Untitled" on failure.
    """
    # Use existing function to get LLM instance
    llm, _ = get_llm_chat_instance(maxTokens=100)

    title_prompt = f"""
    Based on the following interaction, suggest a concise title (max 5 words) that summarizes the topic.

    User query: "{query}"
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
        logging.info(f"Prompt History Title is : {generated_title}")
        return generated_title

    except Exception as e:
        logging.exception("Failed to generate prompt title.")
        return "Untitled"

def get_status_code(e: Exception) -> int:
    """
    Extract HTTP status code from an exception.

    Args:
        e (Exception): The exception to extract status code from.

    Returns:
        int: HTTP status code (defaults to 500 if not determinable).
    """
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
    """
    Append blog content from blob storage to a query string.

    Args:
        query (str): Original query string.
        blog_id (str): Unique identifier for the blog.

    Returns:
        str: Query with blog content appended, or original query if not found.
    """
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
    """
    Append image content from blob storage to a query string.

    Args:
        query (str): Original query string.
        image_ids (list): List of image IDs to fetch content from.

    Returns:
        str: Query with all image contents appended.
    """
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
    """
    Count the number of tokens in a string using tiktoken.

    Args:
        string (str): Text to count tokens for.
        encoding_name (str, optional): Tiktoken encoding name. Defaults to "cl100k_base".

    Returns:
        int: Number of tokens in the string.
    """
    encoding = tiktoken.get_encoding(encoding_name)
    num_tokens = len(encoding.encode(string))
    return num_tokens


def format_turn(speaker: str, message: str) -> str:
    """
    Format a single conversation turn with speaker label.

    Args:
        speaker (str): Speaker identifier (e.g., "user", "assistant").
        message (str): The message content.

    Returns:
        str: Formatted turn string.
    """
    return f"{speaker}:\n{message}\n"


def format_conversation(history: list) -> str:
    """
    Format conversation history into a string, trimmed to token limits.

    Args:
        history (list): List of history items with inputs and outputs.

    Returns:
        tuple: (full_result, trimmed_result) - Full and trimmed conversation strings.
    """
    result = ""
    conversation_history = []

    for history_item in history:
        try:
            # conversation_history.append({
            #     "speaker": "user",
            #     "message": history_item["inputs"]["query"]
            # })
            if "inputs" in history_item and "query" in history_item["inputs"]:
                conversation_history.append({
                    "speaker": "user",
                    "message": history_item["inputs"]["query"]
                })

            if "outputs" in history_item and "reply" in history_item["outputs"]:
                conversation_history.append({
                    "speaker": "assistant",
                    "message": history_item["outputs"]["reply"]
                })
        except Exception as e:
            logging.warning(f"unable to parse history input: {e}")
            pass

        try:
            conversation_history.append({
                "speaker": "assistant",
                "message": history_item["outputs"]["reply"]
            })
        except Exception as e:
            logging.warning(f"unable to parse history output: {e}")
            pass

    model_selected, _ = get_task_config(task='response')

    for turn in reversed(conversation_history):
        turnStr = format_turn(turn["speaker"], turn["message"])
        newResult = turnStr + result
        if num_tokens_from_string(newResult) > AzOAImodels_maxTokens.get(model_selected, 8500):
            break
        result = newResult

    trimmed_result = json.dumps(result)[:max_history_length]
    trimmed_result = "" if trimmed_result.strip('"') == "" else trimmed_result

    return result,trimmed_result


def clean_markdown(input: str) -> str:
    """
    Clean and fix markdown code block formatting.

    Args:
        input (str): Raw markdown string with potential formatting issues.

    Returns:
        str: Cleaned markdown with properly closed code blocks.
    """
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

def convert_html_to_markdown(html_content: str) -> str:
    """
    Convert HTML content to markdown format with error handling.
    Args:
        html_content (str): HTML string to convert to markdown.
    Returns:
        str: Converted markdown output, or original HTML if conversion fails.
    """
    try:
        markdown_output = convert(html_content)
    except Exception as e:
        logging.error(f"Error converting HTML to Markdown: {e}")
        markdown_output = html_content  # Fallback to original HTML if conversion fails
    return markdown_output

def clean_table_empty_cells(text: str) -> str:
    """
    Remove lone commas from empty markdown table cells.
    """
    return re.sub(r'(?<=\|)\s*,\s*(?=\|)', ' ', text)


def format_reply(reply: str) -> str:
    """
    Format and clean an LLM reply for display.

    Args:
        reply (str): Raw reply text from LLM.

    Returns:
        str: Cleaned and formatted reply string.
    """
    reply = clean_markdown(reply)
    reply = reply.replace("|\n\n|", "|\n|").strip('assistant:').strip()
    reply = clean_table_empty_cells(reply)
    return reply

def convert_dash_bullets(html: str) -> str:
    """
    Convert dash bullet points to proper HTML nested lists.
    
    Args:
        html (str): HTML string containing unconverted dash bullets.
        
    Returns:
        str: HTML with dash bullets converted to <ul><li> elements.
    """
    if not html:
        return html
    
    try:
        lines = html.split('\n')
        result = []
        in_ul = False
        
        for line in lines:
            stripped = line.strip()
            is_dash_bullet = stripped.startswith('- ') and '<li>' not in stripped
            
            if is_dash_bullet:
                if not in_ul:
                    result.append('<ul class="bot-response-nested-list">')
                    in_ul = True
                # Convert "- text" to "<li>text</li>"
                bullet_content = stripped[2:]
                result.append(f'<li class="bot-response-nested-item">{bullet_content}</li>')
            else:
                # Close list only when we hit non-empty, non-bullet content
                if in_ul and stripped and not is_dash_bullet:
                    result.append('</ul>')
                    in_ul = False
                result.append(line)
        
        # Close any open list at the end
        if in_ul:
            result.append('</ul>')
        
        return '\n'.join(result)
    except Exception as e:
        logging.error(f"Error in convert_dash_bullets: {e}")
        return html  # Return original html as fallback


def preprocessing_indentation(text: str) -> str:
    """
    Normalize indentation for nested lists by converting 2-space indents to 4-space multiples.
    
    Args:
        text (str): Text with potentially inconsistent indentation.
        
    Returns:
        str: Text with normalized 4-space indentation.
    """
    try:
        lines = text.split('\n')
        processed_lines = []
        for line in lines:
            # Count leading spaces
            stripped = line.lstrip(' ')
            leading_spaces = len(line) - len(stripped)
            if leading_spaces > 0:
                # Convert any leading spaces to 4-space multiples
                indent_level = leading_spaces// 2
                line = ('    ' * indent_level) + stripped
            processed_lines.append(line)
        return '\n'.join(processed_lines)
    except Exception as e:
        logging.error(f"Error in preprocessing_indentation: {e}")
        return text  # Return original text as fallback


def blockquotes_formatting(html: str) -> str:
    """
    Convert escaped blockquote markers (&gt;) to proper HTML blockquote tags.
    
    Args:
        html (str): HTML string with escaped blockquote markers.
        
    Returns:
        str: HTML with blockquotes properly converted.
    """
    try:
        formatted_lines = []
        in_blockquote = False
        for line in html.splitlines():
            stripped_line = line.strip()
            if stripped_line.startswith('&gt;'):
                if not in_blockquote:
                    formatted_lines.append("<blockquote>")
                    in_blockquote = True
                formatted_lines.append(stripped_line.replace("&gt;", "").strip())
            else:
                if in_blockquote:
                    formatted_lines.append("</blockquote>")
                    in_blockquote = False
                formatted_lines.append(line)
        if in_blockquote:
            formatted_lines.append("</blockquote>")
        return '\n'.join(formatted_lines)
    except Exception as e:
        logging.error(f"Error in convert_blockquotes: {e}")
        return html  # Return original html as fallback

def _add_class_preserving_attrs(html: str, tag: str, class_name: str) -> str:
    if not html or not isinstance(html, str):
        return html
    
    pattern = f'<{tag}(?:\\s+[^/>]*?)?>'  # Match tag with optional attributes
    def replacer(match):
        tag_str = match.group(0)
        if 'class=' in tag_str:
            # Append to existing class attribute
            return tag_str.replace('class="', f'class="{class_name} ', 1)
        else:
            # Add new class before closing >
            return tag_str[:-1] + f' class="{class_name}">'
    return re.sub(pattern, replacer, html, flags=re.IGNORECASE)


def replace_format_reply(text: str, markdown_formatting: bool = True) -> str:
    """
    Convert markdown text to styled HTML with CSS classes.

    Args:
        text (str): Markdown text to convert.
        markdown_formatting (bool, optional): Whether to apply markdown conversion. Defaults to True.

    Returns:
        str: HTML string with bot-response CSS classes applied.
    """
    try:
        if markdown_formatting:
            # Preprocess: normalize indentation for nested lists (2 spaces -> 4 spaces)
            text = preprocessing_indentation(text)
            
            # Convert markdown to HTML with proper extensions
            output = markdown.markdown(
                text, 
                extensions=['tables', 'sane_lists', 'fenced_code','nl2br'],
                tab_length=4
            )
            # Post-process: handle blockquotes that weren't converted (escaped as &gt;)
            output = blockquotes_formatting(output)

            output = convert_dash_bullets(output)

        else:
            output = text

        # Use regex to handle tags with attributes (e.g., <th style="...">) while preserving existing inline styles
        output = _add_class_preserving_attrs(output, 'table', 'bot-response-table')
        output = _add_class_preserving_attrs(output, 'tr', 'bot-response-row')
        output = _add_class_preserving_attrs(output, 'th', 'bot-response-header')
        output = _add_class_preserving_attrs(output, 'td', 'bot-response-cell')

        output = _add_class_preserving_attrs(output, 'p', 'bot-response-paragraph')

        for h in range(1, 7):
            output = _add_class_preserving_attrs(output, f'h{h}', f'bot-response-heading bot-response-h{h}')

        output = _add_class_preserving_attrs(output, 'ul', 'bot-response-list')
        output = _add_class_preserving_attrs(output, 'ol', 'bot-response-list bot-response-ordered')
        output = _add_class_preserving_attrs(output, 'li', 'bot-response-list-item')

        output = f'<div class="bot-response-content">{output}</div>'

        return output
    
    except Exception as e:
        logging.error(f"Error in replace_format_reply: {e}")
        # Return original text wrapped in div as fallback
        return f'<div class="bot-response-content">{text}</div>'


def apply_comparison_table_classes(html: str) -> str:
    """
    Apply CSS classes to table elements within comparison HTML.
    Removes all inline styles and existing classes from LLM-generated tables.
    
    Args:
        html: HTML string containing comparison content
        
    Returns:
        HTML string with clean comparison CSS classes applied
    """
    if not html or not isinstance(html, str):
        return html
    
    try:
        # Replace <table> tags (excluding self-closing)
        html = re.sub(
            r'<table(?:\s+[^/>]*?)?>',
            lambda m: _inject_class(m.group(0), 'comparison-table'),
            html,
            flags=re.IGNORECASE
        )
        
        # Replace <tr> tags (excluding self-closing)
        html = re.sub(
            r'<tr(?:\s+[^/>]*?)?>',
            lambda m: _inject_class(m.group(0), 'comparison-table-row'),
            html,
            flags=re.IGNORECASE
        )
        
        # Replace <th> tags (excluding self-closing)
        html = re.sub(
            r'<th(?:\s+[^/>]*?)?>',
            lambda m: _inject_class(m.group(0), 'comparison-table-header'),
            html,
            flags=re.IGNORECASE
        )
        
        # Replace <td> tags (excluding self-closing)
        html = re.sub(
            r'<td(?:\s+[^/>]*?)?>',
            lambda m: _inject_class(m.group(0), 'comparison-table-cell'),
            html,
            flags=re.IGNORECASE
        )
        
        return html
    except Exception as e:
        logging.error(f"Error applying comparison table classes: {e}")
        return html


def _inject_class(tag: str, class_name: str) -> str:
    """
    Inject a CSS class into an HTML tag, removing existing styles and classes.

    Args:
        tag (str): HTML tag string to modify.
        class_name (str): CSS class name to inject.

    Returns:
        str: Modified tag with clean CSS class applied.
    """
    if not tag or not isinstance(tag, str):
        return tag
    
    try:
        # Remove inline styles and existing classes
        tag = re.sub(r'\s+style=["\'][^"\']*["\']', '', tag, flags=re.IGNORECASE)
        tag = re.sub(r'\s+class=["\'][^"\']*["\']', '', tag, flags=re.IGNORECASE)
        
        # Handle both regular tags (<tag>) and self-closing tags (<tag />)
        match = re.match(r'(<\w+)((?:\s+[^/>]*)?)(\s*/?>)', tag, re.IGNORECASE | re.DOTALL)
        if match:
            tag_opening = match.group(1)      # e.g., '<table'
            rest_attributes = match.group(2)  # e.g., ' id="test"' or ''
            closing = match.group(3)          # e.g., '>' or ' />'
            
            # Inject class after tag name
            tag = f'{tag_opening} class="{class_name}"{rest_attributes}{closing}'
        
        return tag
    except Exception as e:
        logging.error(f"Error injecting class into tag '{tag[:50]}...': {e}")
        return tag


def get_table_entities(query, params=None):
    """
    Execute a SQL query and return results as list of dictionaries.

    Args:
        query (str): SQL query to execute.
        params (list, optional): Query parameters. Defaults to None.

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


def getIfExists(doc, fieldName, notExistValue):
    """
    Safely get a field value from a dictionary with a fallback default.

    Args:
        doc (dict): Dictionary to extract value from.
        fieldName (str): Key to look up.
        notExistValue: Default value if key doesn't exist or is None.

    Returns:
        Value from dictionary or notExistValue if not found.
    """
    try:
        if fieldName in doc and doc[fieldName] is not None:
            return doc[fieldName]
        else:
            return notExistValue
    except:
        return notExistValue


def get_persona_details(persona_row_key):
    """
    Retrieve persona configuration details from the database.

    Args:
        persona_row_key (str): Unique row key for the persona.

    Returns:
        tuple: (entity, index_name, metadata_column, odata_filter, audience_name, 
                frontend_description, backend_description)

    Raises:
        ValueError: If persona with given row key is not found.
    """
    query = f"SELECT * FROM {PersonaListGet} WHERE RowKey = ?"
    result = get_table_entities(query, [persona_row_key])

    if result:
        curr_persona_entity = result[0]   
    
        # Extract persona configuration
        index_name = curr_persona_entity['index']
        metadata_string_column = getIfExists(curr_persona_entity, 'metadata_string', 'demographics')
        persona_odata_filter = getIfExists(curr_persona_entity, 'odata', None)
        audience_name = getIfExists(curr_persona_entity, 'audience_name_formatted', None)
        audience_description_frontend = getIfExists(curr_persona_entity, 'Audience_Description', "Not available")
        audience_description_backend = get_backend_summary(curr_persona_entity=curr_persona_entity)
        

        logging.info("=" * 60)    
        logging.info("PERSONA CONFIGURATION DETAILS")
        logging.info("=" * 60)
        logging.info(f"Persona Name: {audience_name}")
        logging.info(f"Index Name: {index_name}")
        logging.info(f"Metadata String Column: {metadata_string_column}")
        logging.info(f"Frontend Description: {audience_description_frontend[:100]}...")
        logging.info(f"Backend Description: {audience_description_backend[:100]}...")
        logging.info(f"OData Filter: {persona_odata_filter}")        
        logging.info("=" * 60)


        return curr_persona_entity,index_name,  metadata_string_column, persona_odata_filter, audience_name, audience_description_frontend, audience_description_backend
    else:
        raise ValueError(f"Persona with RowKey {persona_row_key} not found.")



def get_backend_summary(curr_persona_entity):
    """
    Extract backend summary description from persona entity.

    Args:
        curr_persona_entity (dict): Persona entity dictionary.

    Returns:
        str: Backend summary description or empty string.
    """
    audience_description_backend_1 = getIfExists(curr_persona_entity, 'Summary_Backend', "")
    # audience_description_backend_2 = getIfExists(curr_persona_entity, 'Summary_Backend_2', "")
    # audience_description_backend_3 = getIfExists(curr_persona_entity, 'Summary_Backend_3', "")
    audience_description_backend = audience_description_backend_1

    return audience_description_backend

def initialize_prompt_simplify(audience_name, conversation, audience_description_frontend, audience_description_backend, prompt_version=0):
    """
    Initialize QA prompt template with audience-specific context.

    Args:
        audience_name (str): Name of the target audience.
        conversation (str): Formatted conversation history.
        audience_description_frontend (str): Frontend description of audience.
        audience_description_backend (str): Backend description of audience.
        prompt_version (int, optional): Prompt template version. Defaults to 0.

    Returns:
        PromptTemplate: Rendered prompt template for RAG queries.
    """
    logging.info(f"Using prompt version - {prompt_version}")

    template_map = {
        0: 'qa_prompt_v0.jinja',
        1: 'qa_prompt_v1.jinja',
        2: 'qa_prompt_v2.jinja',
        3: 'qa_prompt_v3.jinja',
        4: 'qa_prompt_v4.jinja',
        5: 'qa_prompt_v5.jinja'
    }

    template_name = template_map.get(prompt_version, 'qa_prompt_v3.jinja')
    template = jinja_env.get_template(template_name)

    qa_prompt_tmpl = template.render(
        audience_name=audience_name,
        conversation=conversation,
        audience_description_frontend=audience_description_frontend,
        audience_description_backend=audience_description_backend
    )

    qa_prompt = PromptTemplate(qa_prompt_tmpl)
    return qa_prompt


def marketingMessageRetriever(
    vector_store_index_curr, 
    qa_prompt, 
    topK, 
    output_cls=None, 
    pop_filter=None,
    retriever_type: str = None,
    llm=None
):
    """
    Create a query engine with the specified retriever type.
    
    Args:
        vector_store_index_curr: VectorStoreIndex instance
        qa_prompt: QA prompt template
        topK: Number of top results to retrieve
        output_cls: Optional output class
        pop_filter: OData filter for persona
        retriever_type: Type of retriever ("simple", "multi_step", etc.)
        llm: LLM instance (required for some retriever types like multi_step)
    
    Returns:
        Query engine configured with specified retriever
    """
    # Use default if not specified
    if retriever_type is None:
        retriever_type = DEFAULT_RETRIEVER
    
    # Convert string to enum
    retriever_enum = get_retriever_type_from_string(retriever_type)
    
    logging.info(f"Creating query engine with retriever type: {retriever_enum.value}")
    
    # Use factory to create retriever
    query_engine = get_retriever(
        retriever_type=retriever_enum,
        vector_store_index=vector_store_index_curr,
        qa_prompt=qa_prompt,
        topK=topK,
        llm=llm,
        output_cls=output_cls,
        pop_filter=pop_filter
    )
    
    return query_engine


def _collect_llm_metrics(
    start_time: float,
    llm_endpoint: str,
    llm_deployment_name: str,
    embed_endpoint: str,
    embed_deployment_name: str,
    query: str,
    response: str,
    actual_prompt_tokens: int = 0,
    actual_completion_tokens: int = 0,
    attempt_number: int = 1,
    success: bool = True,
    error_details: str = "",
    rag_type: str = "",
    is_fallback: bool = False
) -> Dict[str, Any]:
    """
    Collect comprehensive metrics for LLM query execution.

    Args:
        actual_prompt_tokens: ACTUAL prompt tokens from LLM API (includes system prompt + RAG context + user query)
        actual_completion_tokens: ACTUAL completion tokens from LLM API
        attempt_number: 1-indexed attempt number (1 = initial, 2 = first retry, etc.)
        is_fallback: Whether this execution is a fallback from ML endpoint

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
        "response_llm_used": f"{llm_deployment_name} - {llm_endpoint}",
        "response_embedding_model_used": f"{embed_deployment_name} - {embed_endpoint}",
        "response_input_tokens": input_tokens,
        "response_output_tokens": output_tokens,
        "attempt_number": attempt_number,
        "is_retry": attempt_number > 1,
        "success": success,
        "error_details": error_details,
        "rag_type": rag_type,
        "timestamp": datetime.utcnow().isoformat(),
        "is_fallback": is_fallback  # Add fallback indicator
    }

async def _execute_query_with_retry_with_history(
    params: RAGExecutionParams,
    iteration: int,
):
    """
    Execute query with retry logic and collect metrics history.

    Args:
        index_name (str): Name of the vector store index.
        metadata_string_column (str): Column name for metadata filtering.
        query (str): User query to execute.
        iteration (int): Current iteration number.
        qa_prompt: QA prompt template.
        persona_odata_filter: OData filter for persona.
        topK (int, optional): Number of top results. Defaults to 5.
        task (str, optional): Task type. Defaults to "response".

    Returns:
        tuple: (response_text, metrics_list) or (None, metrics_list) on failure.
    """
    # 1. Create the empty list to collect history
    metrics = [] 

    try:
        # 2. Pass the list object to the decorated function
        response_text, final_metrics, execution_rag_type = await _execute_query_with_retry(
            params=params,
            iteration=iteration,
            metrics=metrics,
        )
        
        # Success logic: history_list will be empty
        logging.info(f"Query with history succeeded after {len(final_metrics)} attempts")
        return response_text, final_metrics, execution_rag_type

    except Exception as e:
        # Final failure logic: e will be the last re-raised exception
        # history_list now contains the metrics from ALL failed attempts
        logging.warning(f"Query failed after all retries. Error: {e}")
        logging.warning(f"Total failed attempts recorded: {len(metrics)}")
        logging.warning(f"Failure History: {metrics}")
        
        # You can return the failure history here or handle it as needed
        return None, metrics, None

def log_attempt_count(retry_state: RetryCallState):
    """
    Log the final number of retry attempts after function execution.

    Args:
        retry_state (RetryCallState): Tenacity retry state object.

    Returns:
        None
    """
    # retry_state.attempt_number is 1-indexed (1, 2, 3...)
    # The number of *retries* is always attempt_number - 1
    retries = retry_state.attempt_number - 1
    
    # You can log it or save it to a variable accessible to the function's scope
    if retry_state.outcome.failed:
        logging.warning(f"Function failed after {retries} retries (Attempt {retry_state.attempt_number}).")
    else:
        logging.info(f"Function succeeded after {retries} retries (Attempt {retry_state.attempt_number}).")

@retry(
    stop=stop_after_attempt(1),  # Single attempt - no retries at function level
    reraise=True  # Ensure errors propagate
)
async def _execute_query_with_retry(
    params: RAGExecutionParams,
    iteration: int,
    metrics: list = [],
) -> Tuple[Optional[str], List[Dict[str, Any]], Optional[str]]:
    """
    Execute a RAG query with automatic retry logic using tenacity.

    Performs end-to-end query execution including vector store initialization,
    LLM/embedding setup, and response generation. Automatically retries up to
    3 times with exponential backoff on failure.

    Args:
        index_name (str): Name of the Azure AI Search index.
        metadata_string_column (str): Column name for metadata string filtering.
        query (str): User query to execute against the RAG pipeline.
        iteration (int): Current iteration number for logging.
        qa_prompt: LlamaIndex PromptTemplate for question-answering.
        persona_odata_filter: OData filter string for persona-based filtering.
        topK (int, optional): Number of top results to retrieve. Defaults to 5.
        task (str, optional): Task type for model selection. Defaults to "response".
        metrics (list, optional): List to collect metrics from each attempt.

    Returns:
        Tuple[Optional[str], List[Dict[str, Any]], Optional[str]]: 
            (response_text, metrics_list, execution_rag_type) containing
            the generated response, collected metrics from all attempts, 
            and the RAG type that was used (azure_ml_endpoint or azure_function).

    Raises:
        Exception: Re-raises any exception after all retry attempts exhausted.
    """
    try:
        _, index_name, metadata_string_column, persona_odata_filter, \
        audience_name, audience_description_frontend, audience_description_backend = \
            get_persona_details(params.audience_row_key)

        metadata_fields = get_metadata_filter_cols(index_name)

        from utils.utils_openai import topK

        if params.task == "follow_up":
            topK = 1

        logging.info(f"Task: {params.task}")
        logging.info(f"Retriever Type: {params.retriever_type}")
        logging.info(f"Vector Store TopK: {topK}")

        metrics.clear()   
        start_time = time.time()
        response_text = None
        execution_rag_type = RAG_TYPE
        ml_error_details = None
        ml_attempt_duration = None
        fallback_used = False
        fallback_reason = None

        logging.info(f"[Iteration {iteration}] ════════════════════════════════════════")
        logging.info(f"[Iteration {iteration}] Starting RAG execution")
        logging.info(f"[Iteration {iteration}] RAG_TYPE: '{execution_rag_type}'")
        logging.info(f"[Iteration {iteration}] ════════════════════════════════════════")

        # PREEMPTIVE TIMEOUT GUARD: Check if we have enough time for ML endpoint
        # IMPORTANT: Your queries take 70+ seconds, so we CANNOT use short timeouts
        # ML endpoint timeout: 120 seconds (to support 70+ sec queries)
        # Fallback (Azure Function RAG): ~120 seconds (same slow queries, just different path)
        # Total needed: ~240 seconds
        # Azure Functions hard limit: 230 seconds - VERY TIGHT!
        # 
        # NEW STRATEGY: We will TRY ML endpoint, knowing both paths take ~120s each
        # If we get close to 230s limit, the Azure Functions runtime ITSELF will force shutdown
        # This is acceptable because fallback will at least get some time to execute
        max_ml_endpoint_time = 120  # ML endpoint timeout set in TIMEOUT_SECONDS
        min_fallback_time_needed = 120  # Fallback needs ~120s for 70+ second queries
        preemptive_total_buffer = 20  # Safety margin
        
        if execution_rag_type == "azure_ml_endpoint":
            elapsed_time = round(time.time() - start_time, 2)
            time_remaining = 230 - elapsed_time  # Azure Functions hard timeout
            time_needed = max_ml_endpoint_time + min_fallback_time_needed + preemptive_total_buffer
            
            if time_remaining < time_needed:
                logging.warning(f"[Iteration {iteration}] TIMING CONSTRAINT DETECTED")
                logging.warning(f"[Iteration {iteration}] Time remaining: {time_remaining}s, Ideal time: {time_needed}s")
                logging.warning(f"[Iteration {iteration}] Note: Both ML and fallback are slow")
                logging.warning(f"[Iteration {iteration}] Proceeding with ML endpoint, but timing is tight - fallback may have limited time")
                flush_logs()
            else:
                logging.info(f"[Iteration {iteration}] Time check OK: {time_remaining}s remaining, {time_needed}s needed")

        if execution_rag_type == "azure_ml_endpoint":
            # SINGLE ML ENDPOINT ATTEMPT (no retries)
            attempt_start = time.time()
            try:
                logging.info(f"[Iteration {iteration}]  Attempting ML Endpoint (Single attempt, no retries)...")
                flush_logs()  # Ensure this log is persisted

                response_text, ml_metrics = call_azure_ml_endpoint(
                    data={
                        "query": params.query,
                        "index_name": index_name,
                        "metadata_string_column": metadata_string_column,
                        "metadata_fields": metadata_fields,
                        "iteration": iteration,
                        "prompt_version": DEFAULT_PROMPT_VERSION,
                        "persona_odata_filter": persona_odata_filter,
                        "topK": topK,
                        "task": params.task,
                        "retriever_type": params.retriever_type,
                        "metrics": [],
                        "audience_name": audience_name,
                        "conversation": params.conversation,
                        "audience_description_frontend": audience_description_frontend,
                        "audience_description_backend": audience_description_backend
                    }
                )

                # Check if response is an error (response_text is None and ml_metrics contains error)
                if response_text is None and ml_metrics and isinstance(ml_metrics, list) and len(ml_metrics) > 0:
                    if isinstance(ml_metrics[0], dict) and ml_metrics[0].get("is_error"):
                        # ML endpoint returned an error
                        ml_error_details = ml_metrics[0].get("error_details", "ML endpoint error")
                        error_type = ml_metrics[0].get("error_type", "Unknown")
                        raise Exception(f"[{error_type}] {ml_error_details}")
                
                # Validate successful response
                response_text = validate_llm_response(
                    response_text,
                    context=f"ML endpoint iteration {iteration}"
                )

                metrics.extend(ml_metrics)
                ml_attempt_duration = round(time.time() - attempt_start, 2)

                logging.info(f"[Iteration {iteration}]  ML Endpoint SUCCESS - Latency: {ml_attempt_duration}s")
                logging.info(f"[Iteration {iteration}] ✓ Final RAG_TYPE for DB: {execution_rag_type}")
                logging.info(f"[Iteration {iteration}] Response retrieved successfully from ML Endpoint")
                flush_logs()  # Ensure success is logged
                return response_text, metrics, execution_rag_type

            except (requests.exceptions.Timeout, FuturesTimeoutError) as timeout_err:
                # Handle both socket idle timeout and hard wall-clock timeout
                ml_attempt_duration = round(time.time() - attempt_start, 2)
                ml_error_details = str(timeout_err)
                timeout_kind = "Wall-clock" if isinstance(timeout_err, FuturesTimeoutError) else "Socket idle"
                fallback_reason = f"ML Endpoint {timeout_kind} Timeout: {ml_error_details}"
                fallback_used = True
                logging.error(f"[Iteration {iteration}] ML ENDPOINT TIMEOUT CAUGHT ({timeout_kind} timeout)")
                logging.error(f"[Iteration {iteration}]  ML Endpoint TIMEOUT after {ml_attempt_duration}s")
                logging.error(f"[Iteration {iteration}] Error: {ml_error_details}")
                logging.error(f"[Iteration {iteration}] Fallback Reason: {fallback_reason}")
                flush_logs()  # CRITICAL: Flush logs after timeout

            except requests.exceptions.RequestException as req_err:
                # Catch other requests exceptions (ConnectionError, HTTPError, ProxyError, etc.)
                ml_attempt_duration = round(time.time() - attempt_start, 2)
                ml_error_details = str(req_err)
                error_type = type(req_err).__name__
                fallback_reason = f"ML Endpoint {error_type}: {ml_error_details}"
                fallback_used = True
                logging.error(f"[Iteration {iteration}]  ML Endpoint {error_type} after {ml_attempt_duration}s")
                logging.error(f"[Iteration {iteration}] Error: {ml_error_details}")
                logging.error(f"[Iteration {iteration}] Fallback Reason: {fallback_reason}")
                flush_logs()

            except Exception as e:
                # Catch any other errors (validation, auth, etc.)
                ml_attempt_duration = round(time.time() - attempt_start, 2)
                ml_error_details = str(e)
                error_type = type(e).__name__
                fallback_reason = f"ML Endpoint {error_type}: {ml_error_details}"
                fallback_used = True
                logging.error(f"[Iteration {iteration}]  ML Endpoint {error_type} after {ml_attempt_duration}s")
                logging.error(f"[Iteration {iteration}] Error: {ml_error_details}")
                logging.error(f"[Iteration {iteration}] Fallback Reason: {fallback_reason}")
                flush_logs()

            # Add error metric for ML endpoint failure ONLY if error occurred
            if fallback_used:
                ml_total_duration = round(time.time() - start_time, 2)
                error_metric = {
                    "response_latency_seconds": ml_attempt_duration,
                    "response_llm_used": "azure_ml_endpoint_failed",
                    "response_embedding_model_used": "unknown",
                    "response_input_tokens": 0,
                    "response_output_tokens": 0,
                    "attempt_number": 1,
                    "success": False,
                    "error_details": fallback_reason,
                    "error_source": "ml_endpoint",
                    "rag_type": "azure_ml_endpoint_failure",
                    "timestamp": datetime.utcnow().isoformat()
                }
                metrics.append(error_metric)
                
                # Switch to Azure Function as fallback ONLY after error confirmed
                execution_rag_type = "azure_function"
                logging.error(f"[Iteration {iteration}] **CRITICAL: FALLBACK TRIGGERED**")
                logging.error(f"[Iteration {iteration}] Switching FROM: 'azure_ml_endpoint' TO: 'azure_function'")
                logging.error(f"[Iteration {iteration}] Fallback Reason: {fallback_reason}")
                logging.info(f"[Iteration {iteration}] Starting Azure Function RAG as fallback...")
                flush_logs()  # CRITICAL: Flush before starting fallback

        if execution_rag_type == "azure_function":
            az_func_start = time.time()
            is_fallback = RAG_TYPE == "azure_ml_endpoint" and fallback_used  # Track if this is fallback
            
            logging.info(f"[Iteration {iteration}] ✅ ENTERING AZURE FUNCTION RAG EXECUTION")
            if is_fallback:
                logging.info(f"[Iteration {iteration}]  Mode: FALLBACK from ML Endpoint")
            else:
                logging.info(f"[Iteration {iteration}]  Mode: PRIMARY execution")
            flush_logs()
            
            if params.task == "follow_up":
                qa_prompt = None
            else:
                qa_prompt = initialize_prompt_simplify(
                    audience_name=audience_name,
                    conversation=params.conversation,
                    audience_description_frontend=audience_description_frontend,
                    audience_description_backend=audience_description_backend,
                    prompt_version=params.prompt_version
                )

            llm, aoai_endpoint, deployment_name_chat = get_llm_chat_instance(task=params.task)
            embed_model, aoai_embed_endpoint, deployment_name_embed = get_llm_embed_instance()

            token_counter = TokenCountingHandler(
                tokenizer=tiktoken.encoding_for_model("gpt-4o").encode
            )

            Settings.llm = llm
            Settings.embed_model = embed_model
            Settings.callback_manager = CallbackManager([token_counter, llama_debug])

            vector_store_curr = get_ai_search_vector_store(
                index_name=index_name,
                metadata_fields=metadata_fields,
                metadata_string=metadata_string_column
            )

            vector_store_index_curr = VectorStoreIndex.from_vector_store(
                vector_store=vector_store_curr
            )

            query_engine = marketingMessageRetriever(
                vector_store_index_curr=vector_store_index_curr,
                qa_prompt=qa_prompt,
                topK=topK,
                pop_filter=persona_odata_filter,
                retriever_type=params.retriever_type,
                llm=llm
            )

            token_counter.reset_counts()
                
            safe_embed_string = params.query[:DEFAULT_QUERY_EMBEDDING_MAX_LENGTH]
            query_bundle = QueryBundle(
                query_str=params.query,                   # The FULL massive query goes to GPT-4.1
                custom_embedding_strs=[safe_embed_string] # The SAFE truncated query goes to ada-002
            )
            logging.info(f"[Iteration {iteration}] Executing query with safe embedding truncation (original len: {len(params.query)}, embed len: {len(safe_embed_string)})")

            response = query_engine.query(query_bundle)
            response_text = str(response.response)

            logging.info(f"[Iteration {iteration}] Raw response.response type: {type(response.response)}, value: '{str(response.response)[:200]}'")

            response_text = validate_llm_response(
                response_text,
                context=f"Function RAG iteration {iteration}"
            )

            actual_prompt_tokens = token_counter.prompt_llm_token_count
            actual_completion_tokens = token_counter.completion_llm_token_count

            current_llm_metrics = _collect_llm_metrics(
                start_time=start_time,
                llm_endpoint=aoai_endpoint,
                llm_deployment_name=deployment_name_chat,
                embed_endpoint=aoai_embed_endpoint,
                embed_deployment_name=deployment_name_embed,
                query=params.query,
                response=response_text,
                actual_prompt_tokens=actual_prompt_tokens,
                actual_completion_tokens=actual_completion_tokens,
                rag_type=execution_rag_type,  # This correctly reflects actual execution type (azure_function or azure_ml_endpoint)
                attempt_number=1,
                success=True,
                is_fallback=is_fallback  # Add fallback indicator to track fallback executions
            )

            metrics.append(current_llm_metrics)
            az_func_duration = round(time.time() - az_func_start, 2)
            total_time = round(time.time() - start_time, 2)

            if is_fallback:
                logging.info(f"[Iteration {iteration}]  Azure Function RAG SUCCESS (via FALLBACK from ML endpoint)")
                logging.info(f"[Iteration {iteration}] ✓ Final RAG_TYPE for DB: {execution_rag_type}")
                logging.info(f"[Iteration {iteration}] Azure Function Latency: {az_func_duration}s | Total Time: {total_time}s")
                logging.info(f"[Iteration {iteration}] ════════════════════════════════════════")
                logging.info(f"[Iteration {iteration}] FALLBACK RECOVERY SUCCESSFUL")
            else:
                logging.info(f"[Iteration {iteration}] Azure Function RAG SUCCESS")
                logging.info(f"[Iteration {iteration}] ✓ Final RAG_TYPE for DB: {execution_rag_type}")
                logging.info(f"[Iteration {iteration}] Latency: {az_func_duration}s")
                logging.info(f"[Iteration {iteration}] ════════════════════════════════════════")
            
            flush_logs()  # Flush after successful execution
            return response_text, metrics, execution_rag_type
    except Exception as outer_error:

        error_details = f"{type(outer_error).__name__}: {outer_error}"
        total_time = round(time.time() - start_time, 2)
        logging.error(f"[Iteration {iteration}] FATAL ERROR after {total_time}s - {error_details}", exc_info=True)

        import traceback
        tb_str = traceback.format_exc()
        logging.error(f"[Iteration {iteration}] TRACEBACK: {tb_str}")

        metrics.append(_collect_llm_metrics(
            start_time=start_time if 'start_time' in locals() else time.time(),
            llm_endpoint=aoai_endpoint if 'aoai_endpoint' in locals() else "unknown",
            llm_deployment_name=deployment_name_chat if 'deployment_name_chat' in locals() else "unknown",
            embed_endpoint=aoai_embed_endpoint if 'aoai_embed_endpoint' in locals() else "unknown",
            embed_deployment_name=deployment_name_embed if 'deployment_name_embed' in locals() else "unknown",
            query=params.query if 'params' in locals() else "",
            response="",
            attempt_number=1,
            success=False,
            error_details=error_details,
            rag_type=execution_rag_type
        ))

        flush_logs()  # CRITICAL: Flush logs even on fatal error
        raise

async def _run_parallel_queries(
    params: RAGExecutionParams,
    no_of_iterations: int,
) -> Tuple[List[str], List[Dict[str, Any]], str, Optional[str]]:
    """
    Run multiple query iterations in parallel and collect all metrics.

    Args:
        index_name (str): Name of the vector store index.
        metadata_string_column (str): Column name for metadata filtering.
        query (str): User query to execute.
        no_of_iterations (int): Number of parallel iterations.
        qa_prompt: QA prompt template.
        persona_odata_filter: OData filter for persona.
        topK (int, optional): Number of top results. Defaults to 5.
        task (str, optional): Task type. Defaults to "response".

    Returns:
        tuple: (responses_list, metrics_list, error_message, execution_rag_type) containing
            list of responses, metrics from all iterations, any error messages, and the RAG type used
    """
    responses = []
    all_metrics = []
    error_message = ""

    # Create tasks for parallel execution
    tasks = [
        _execute_query_with_retry_with_history(
            params=params,
            iteration=i,
        )
        for i in range(no_of_iterations)
    ]

    # Execute all tasks in parallel
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # Process results and track iterations that returned None for retry
    execution_rag_type = None
    none_retry_indices = []  # Track iterations that returned None
    for i, result in enumerate(results):
        if isinstance(result, Exception):
            # Query failed even after retries
            error_msg = f"Iteration {i} failed: {str(result)}"
            logging.error(error_msg)
            error_message += f"{error_msg}. "
            responses.append("Error generating response. Please try again later.")

            # Add error metrics (wrapped in list to match expected List[List[Dict]] structure)
            all_metrics.append([{
                "response_latency_seconds": 0,
                "response_llm_used": "unknown",
                "response_embedding_model_used": "unknown",
                "response_input_tokens": 0,
                "response_output_tokens": 0,
                "attempt_number": 3,
                "is_retry": True,
                "success": False,
                "error_details": error_msg,
                "timestamp": datetime.utcnow().isoformat()
            }])
        else:
            # Query succeeded — check if response is None
            response_text, metrics, rag_type = result
            all_metrics.append(metrics)
            # Capture rag_type from first successful iteration
            if execution_rag_type is None and rag_type is not None:
                execution_rag_type = rag_type

            if response_text is None:
                logging.warning(f"Iteration {i} returned None response, queuing for retry.")
                none_retry_indices.append(i)
                responses.append(None)  # Placeholder, will be replaced after retry
            else:
                responses.append(response_text)

    # Retry iterations that returned None (single retry)
    if none_retry_indices:
        logging.info(f"Retrying {len(none_retry_indices)} iteration(s) that returned None: {none_retry_indices}")
        retry_tasks = [
            _execute_query_with_retry_with_history(
                params=params,
                iteration=idx,
            )
            for idx in none_retry_indices
        ]
        retry_results = await asyncio.gather(*retry_tasks, return_exceptions=True)

        for idx, retry_result in zip(none_retry_indices, retry_results):
            if isinstance(retry_result, Exception):
                logging.error(f"Retry for iteration {idx} failed with exception: {retry_result}")
                responses[idx] = "Error generating response. Please try again later."
                error_message += f"Iteration {idx} retry failed: {str(retry_result)}. "
            else:
                retry_response_text, retry_metrics, retry_rag_type = retry_result
                all_metrics.extend([retry_metrics] if not isinstance(retry_metrics, list) else [retry_metrics])
                if retry_response_text is not None:
                    logging.info(f"Retry for iteration {idx} succeeded.")
                    responses[idx] = retry_response_text
                    if execution_rag_type is None and retry_rag_type is not None:
                        execution_rag_type = retry_rag_type
                else:
                    logging.error(f"Retry for iteration {idx} still returned None.")
                    responses[idx] = "Error generating response. Please try again later."
                    error_message += f"Iteration {idx} returned None after retry. "

    return responses, all_metrics, error_message, execution_rag_type


def apply_brand_guidelines(response_text: str, audience_index: int = None) -> Tuple[str, Dict[str, Any]]:
    """
    Apply brand guidelines refinement to a response using LLM.

    Args:
        response_text (str): Original response text to refine.
        audience_index (int, optional): Endpoint index for multi-audience pinning.

    Returns:
        tuple: (refined_text, metrics_dict) - Refined response and processing metrics.
    """
    start_time = time.time()

    # Early return if response is None, empty, or an error placeholder — no point refining
    if not response_text or response_text.startswith("Error generating response") or response_text == "Please try again!":
        logging.warning(f"Skipping brand guidelines — invalid input: '{str(response_text)[:50]}'")
        return response_text or "Error generating response. Please try again later.", {
            "brand_guidelines_applied": False,
            "brand_guidelines_latency_seconds": 0,
            "brand_guidelines_llm_used": "skipped",
            "brand_guidelines_input_tokens": 0,
            "brand_guidelines_output_tokens": 0,
            "brand_guidelines_success": False,
            "brand_guidelines_error": "Skipped — input is None/empty/error message"
        }

    try:
        # Load the brand guidelines template
        template = jinja_env.get_template('response_refinement.jinja')

        # Render the prompt with the original response
        refinement_prompt = template.render(original_response=response_text)

        # Get LLM instance for refinement
        llm, aoai_endpoint, deployment_name = get_llm_chat_instance(maxTokens=16000, task="brand_guidelines")

        logging.info("Applying brand guidelines to response...")

        # Make LLM call to refine the response
        response = llm.complete(refinement_prompt)
        refined_text = str(response.text).strip()

        # Validate refined response - raises EmptyResponseError if None/empty
        validate_llm_response(refined_text, context="Brand guidelines refinement")

        # Calculate metrics
        end_time = time.time()
        latency = round(end_time - start_time, 2)

        input_tokens = num_tokens_from_string(refinement_prompt)
        output_tokens = num_tokens_from_string(refined_text)

        metrics = {
            "brand_guidelines_applied": True,
            "brand_guidelines_latency_seconds": latency,
            "brand_guidelines_llm_used": f"{deployment_name} - {aoai_endpoint}",
            "brand_guidelines_input_tokens": input_tokens,
            "brand_guidelines_output_tokens": output_tokens,
            "brand_guidelines_success": True,
            "brand_guidelines_error": ""
        }

        logging.info(f"Brand guidelines applied successfully in {latency}s")
        logging.info(f"Token usage - Input: {input_tokens}, Output: {output_tokens}")

        return refined_text, metrics

    except Exception as e:
        # If refinement fails, return original response with error metrics
        end_time = time.time()
        latency = round(end_time - start_time, 2)

        error_msg = f"Brand guidelines refinement failed: {str(e)}"
        logging.error(error_msg)

        metrics = {
            "brand_guidelines_applied": False,
            "brand_guidelines_latency_seconds": latency,
            "brand_guidelines_llm_used": "error",
            "brand_guidelines_input_tokens": 0,
            "brand_guidelines_output_tokens": 0,
            "brand_guidelines_success": False,
            "brand_guidelines_error": error_msg
        }

        # Return original response if refinement fails
        return response_text, metrics



def replace_em_dashes(text, replacement=', '):
    """
    Replace em dashes with a specified replacement character.

    Args:
        text (str): Text containing em dashes.
        replacement (str, optional): Replacement string. Defaults to ', '.

    Returns:
        str: Text with em dashes replaced.
    """
    return text.replace("—", replacement)

def run_marketingMessagesRAGSimple(audience_row_key: str, query: str, conversation: str, no_of_iterations: int, prompt_version=0, task="response", retriever_type: str = DEFAULT_RETRIEVER,rag_type: str = None, audience_index: int = None) -> dict:

    """
    Execute RAG-based marketing message generation with parallel iterations.

    Args:
        audience_row_key (str): Persona row key for audience targeting.
        query (str): User query to process.
        conversation (str): Formatted conversation history.
        no_of_iterations (int): Number of parallel iterations to run.
        prompt_version (int, optional): Prompt version to use. Defaults to 0.
        task (str, optional): Task type ("response" or "follow_up"). Defaults to "response".

    Returns:
        dict: Response containing reply, metrics, and logs.
    """

    error_message = ""
    csv_file_name = ""
    all_metrics = []
    overall_start_time = time.time()

    # Apply nest_asyncio to handle nested event loops (Azure Functions environment)
    nest_asyncio.apply()

    try:
        # Execute parallel queries with retry logic and metrics collection
        logging.info(f"Starting {no_of_iterations} parallel iterations")
        parallel_start_time = time.time()

        params = RAGExecutionParams(
            audience_row_key=audience_row_key,
            conversation=conversation,
            prompt_version=prompt_version,
            query=query,
            task=task,
            retriever_type=retriever_type,
            rag_type=rag_type,
            audience_index=audience_index
        )

        loop = asyncio.get_event_loop()
        qe_responses, all_metrics, error_message, executed_rag_type = loop.run_until_complete(
            _run_parallel_queries(
                params=params,
                no_of_iterations=no_of_iterations,
            )
        )

        parallel_end_time = time.time()
        logging.info(f"Parallel execution completed in {parallel_end_time - parallel_start_time:.2f}s")
        logging.info(f"Total iterations: {len(qe_responses)}")
        logging.info(f"Fresh individual_metrics collected - {len(all_metrics)} iterations with retry attempts. NO old data preserved.")


        # Process responses
        if no_of_iterations == 1:
            logging.info('Single iteration mode')
            final_response = qe_responses[0]
        else:
            # Summarize multiple responses — filter out None/error placeholders
            logging.info('Multiple iterations - summarizing responses')
            valid_chunks = [str(resp) for resp in qe_responses if resp is not None and not str(resp).startswith("Error generating response")]
            if not valid_chunks:
                logging.warning("All iterations failed — no valid chunks to summarize")
                final_response = "Error generating response. Please try again later."
            else:
                llm_summarize, _ = get_llm_chat_instance()
                embed_model_summarize, _ = get_llm_embed_instance()
                Settings.llm = llm_summarize
                Settings.embed_model = embed_model_summarize

                summarizer = TreeSummarize(verbose=True)
                final_response = summarizer.get_response(
                    f'Summarize all the individual results that answers the query given: {query}. '
                    f'Put the summarized output in the required format properly. Include all the details.',
                    text_chunks=valid_chunks
                )
                logging.info('Summarization completed')

        # Guard against None final_response
        if final_response is None:
            logging.error("final_response is None after processing — replacing with error message")
            final_response = "Error generating response. Please try again later."

        logging.info(f"Final response length: {len(str(final_response))}")

        # Format response
        source_nodes = json.dumps({"retrieved_memory": []})
        reply_with_citations = str(final_response).replace('\"', '')

    except Exception as e:
        logging.exception(f"Inner exception during query execution: {e}")
        reply_with_citations = "Please try again!"
        source_nodes = json.dumps({"retrieved_memory": []})
        error_message = f"Query execution failed: {str(e)}"



    # Apply brand guidelines to the response (skip for follow-up task)
    brand_guidelines_metrics = {}

    if need_brand_guidelines==1 and task!="follow_up":
        # Skip brand guidelines if response is an error message — no point refining it
        if reply_with_citations and not reply_with_citations.startswith("Error generating response") and reply_with_citations != "Please try again!":
            logging.info("Applying brand guidelines to response...")
            reply_with_citations, brand_guidelines_metrics = apply_brand_guidelines(reply_with_citations)
            reply_with_citations = replace_em_dashes(reply_with_citations)
        else:
            logging.warning("Skipping brand guidelines — response is an error/fallback message")

    else:
        logging.info("!!Skipping brand guidelines evaluation!!")

    # Strip any leaked critical instructions from the response
    reply_with_citations = strip_critical_instructions_from_response(reply_with_citations)

    # Fix hallucinated character counts in LLM output with actual counts
    from utils.utils_char_count import fix_char_counts_in_response, extract_char_limits, validate_char_limits, build_char_limit_retry_prompt, merge_retry_response
    enable_char_count_validation = os.environ.get("ENABLE_CHAR_COUNT_VALIDATION", "Yes").strip().lower() == "yes"
    if enable_char_count_validation:
        reply_with_citations = fix_char_counts_in_response(reply_with_citations)

        # Validate character limits and retry if needed (max 1 retry to control latency)
        char_limits = extract_char_limits(query)
        if char_limits:
            failures = validate_char_limits(reply_with_citations, char_limits)
            if failures:
                logging.info(f"Character limit validation failed for {len(failures)} item(s). Retrying with feedback...")
                retry_prompt = build_char_limit_retry_prompt(query, failures, reply_with_citations)
                try:
                    llm_retry, _, _ = get_llm_chat_instance(task=task)
                    retry_response = llm_retry.complete(retry_prompt)
                    retry_text = str(retry_response).strip()
                    if retry_text and not retry_text.startswith("Error"):
                        retry_text = fix_char_counts_in_response(retry_text)
                        # Merge: replace only the failing dimensions in the original response
                        reply_with_citations = merge_retry_response(reply_with_citations, retry_text, failures)
                        reply_with_citations = fix_char_counts_in_response(reply_with_citations)
                        logging.info("Character limit retry completed successfully.")
                except Exception as e:
                    logging.warning(f"Character limit retry failed (non-critical): {e}")
    else:
        logging.info("!!Skipping character count validation (ENABLE_CHAR_COUNT_VALIDATION=No)!!")

    # Fix unquoted data-* attributes on blockquote tags for frontend tooltip
    from utils.utils_app import fix_blockquote_attributes
    reply_with_citations = fix_blockquote_attributes(reply_with_citations)

    # Calculate overall execution time
    overall_end_time = time.time()
    overall_latency_seconds = round(overall_end_time - overall_start_time, 2)

    # Aggregate metrics
    total_input_tokens = sum(curr_itr_success.get('response_input_tokens', 0) for itr in all_metrics for curr_itr_success in filter(lambda x: x.get('success'),itr))
    total_output_tokens = sum(curr_itr_success.get('response_output_tokens', 0) for itr in all_metrics for curr_itr_success in filter(lambda x: x.get('success'),itr))
    total_retries = sum(len(itr) for itr in all_metrics) - len(all_metrics) if all_metrics else 0
    # Handle None values in success field - convert to 0 if None
    all_successful = all((curr_itr.get('success') or False) for itr in all_metrics for curr_itr in itr) if all_metrics else False
    # Calculate success count properly - handle None values by treating them as False (0)
    success_count = sum(1 for itr in all_metrics for curr_itr in itr if curr_itr.get('success') is True)
    total_iterations_completed = sum(len(itr) for itr in all_metrics) if all_metrics else 0
    success_rate = round(success_count / total_iterations_completed, 2) if total_iterations_completed > 0 else 0

    # Extract LLM endpoints used (deduplicate to avoid repetition from retries)
    llm_endpoints_used = list(dict.fromkeys(  # dict.fromkeys preserves order while deduplicating
        curr_itr.get('response_llm_used', 'unknown') for itr in all_metrics for curr_itr in itr
    ))
    embed_endpoints_used = list(dict.fromkeys(  # dict.fromkeys preserves order while deduplicating
        curr_itr.get('response_embedding_model_used', 'unknown') for itr in all_metrics for curr_itr in itr
    ))
    
    # VALIDATION: Remove ANY metrics with old timestamps to prevent old data appending
    current_time = datetime.utcnow()
    validated_metrics = []
    old_metrics_count = 0
    
    for iteration_metrics in all_metrics:
        validated_iteration = []
        for attempt_metric in iteration_metrics:
            if isinstance(attempt_metric, dict):
                try:
                    metric_ts_str = attempt_metric.get('timestamp', '')
                    if metric_ts_str:
                        metric_time = datetime.fromisoformat(metric_ts_str.replace('+00:00', ''))
                        time_delta = (current_time - metric_time).total_seconds()
                        
                        if time_delta > 7200:  # Older than 2 hours 
                            old_metrics_count += 1
                            continue 
                except Exception:
                    pass  # If parsing fails, include the metric as-is
            
            validated_iteration.append(attempt_metric)
        
        if validated_iteration:
            validated_metrics.append(validated_iteration)
    
    if old_metrics_count > 0:
        logging.info(f"Validation: Excluded {old_metrics_count} stale metrics older than 2 hours")
        all_metrics = validated_metrics

    # Extract fallback details from metrics for monitoring
    fallback_details = {
        "fallback_used": False,
        "fallback_reason": None,
        "ml_endpoint_failed": False,
        "ml_error_details": []
    }
    
    # Scan metrics for ML endpoint failures and fallback information
    for iteration_metrics in all_metrics:
        for metric in iteration_metrics:
            if isinstance(metric, dict):
                # Check if this is an ML endpoint failure metric
                if metric.get("rag_type") == "azure_ml_endpoint_failure" or metric.get("error_source") == "ml_endpoint":
                    fallback_details["fallback_used"] = True
                    fallback_details["ml_endpoint_failed"] = True
                    error_info = {
                        "error_details": metric.get("error_details", "Unknown error"),
                        "error_type": metric.get("error_details", "").split(":")[0] if metric.get("error_details") else "Unknown",
                        "latency_seconds": metric.get("response_latency_seconds", 0),
                        "timestamp": metric.get("timestamp", "")
                    }
                    fallback_details["ml_error_details"].append(error_info)
                    if not fallback_details["fallback_reason"]:
                        fallback_details["fallback_reason"] = metric.get("error_details", "ML Endpoint failed")

    # Build comprehensive llm_error log (includes both success and failure info)
    # CRITICAL: all_metrics now contains ONLY new data - validated to exclude old timestamps
    llm_logs = {
        "status": "success" if all_successful and not error_message else "failure" if success_rate == 0 else "partial_failure",
        "error_message": error_message,
        "overall_latency_seconds": overall_latency_seconds,
        "iterations": no_of_iterations,
        "iterations_completed": len(all_metrics),
        "total_retries": total_retries,
        "llm_endpoints_used": llm_endpoints_used,
        "embed_endpoints_used": embed_endpoints_used,
        "timestamp": datetime.utcnow().isoformat(),
        "individual_metrics": all_metrics,  # VALIDATED - contains ONLY new metrics, no old timestamps
        "brand_guidelines_metrics": brand_guidelines_metrics,
        "rag_type": executed_rag_type,
        "fallback_details": fallback_details  # Complete fallback history for monitoring
    }


    

    # Return comprehensive response with metrics
    # Read JTBD summary from thread-local storage (set by JTBDSummarizerPostProcessor)
    from utils.utils_retrievers import _jtbd_thread_local
    jtbd_summary_for_db = getattr(_jtbd_thread_local, 'jtbd_summary', '')

    return {
        "reply": reply_with_citations,
        "source_nodes": source_nodes,
        "no_of_iterations": no_of_iterations,
        "MTFileName": csv_file_name,
        "aoai_endpoint": ", ".join(llm_endpoints_used),
        "rag_type": executed_rag_type,
        "llm_logs": json.dumps(llm_logs),  # Comprehensive error and success log
        "jtbd_summary": jtbd_summary_for_db,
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
    """
    Extract and validate request parameters for chat API.

    Args:
        req: HTTP request object or dictionary with parameters.

    Returns:
        dict: Validated parameters dictionary.

    Raises:
        ValueError: If required fields are missing or invalid.
    """
    try:
        activity_req = req.get_json()
        activity = activity_req.get("parameters", {})
    except:
        activity = req.get("parameters", {})

    required_fields = [
        "row_key", "audiences_list", "chat_session_id",
        "user_email", "user_name", "task_type", "tasks"
    ]

    missing_fields = [field for field in required_fields if not activity.get(field)]

    if missing_fields:
        raise ValueError(f"Missing required field(s): {', '.join(missing_fields)}")

    # Validate audiences_list
    audiences_list = activity.get("audiences_list", [])
    if not isinstance(audiences_list, list) or len(audiences_list) == 0:
        raise ValueError("audiences_list must be a non-empty array")
    
    if len(audiences_list) > 2:
        raise ValueError("audiences_list can contain maximum 2 audiences")
    
    # Validate each audience object
    for idx, audience in enumerate(audiences_list):
        required_audience_fields = ["audience_row_key", "audience_id", "audience_selected"]
        missing_audience_fields = [field for field in required_audience_fields if not audience.get(field)]
        if missing_audience_fields:
            raise ValueError(f"Audience at index {idx} is missing required field(s): {', '.join(missing_audience_fields)}")

    model_selected, _ = get_task_config(task='response')

    prompt_id = activity.get("prompt_id")
    if prompt_id is None:
        prompt_id = activity.get("PromptID", activity.get("promptId"))

    params = {
        'row_key': activity["row_key"],
        'query': activity["query"],
        'audiences_list': audiences_list,
        'chat_session_id': activity["chat_session_id"],
        'user_email': activity["user_email"],
        'user_name': activity["user_name"],
        'no_of_iterations': activity.get("no_of_iterations", "1"),
        'task_type': activity["task_type"],
        'feedback': activity.get("feedback", ""),
        'tasks': activity["tasks"],
        'prompt_id': prompt_id,
        'form_values': activity.get("form_values"),
        'prompt_version': DEFAULT_PROMPT_VERSION,
        'blog_id': activity.get("blog_id"),
        'image_id': activity.get("image_id"),
        'model_selected': activity.get("model_selected", model_selected),
        'rag_index': activity.get("rag_index", "97"),
        'question_type': activity.get("question_type", "Non-Iterative"),
        'questionType_reason': activity.get("questionType_reason", "Default Routing"),
        'is_unified_message': activity.get("is_unified_message", 0),
        'retriever_type': DEFAULT_RETRIEVER, # NEW PARAMETER
        '_instance_id': activity.get("_instance_id"),  # Durable Functions instance ID for DB tracking
    }

    return params


# Delimiters used to wrap critical instructions in the query — must not appear in LLM output
CRITICAL_INSTRUCTIONS_START = "[INTERNAL_INSTRUCTIONS_START]"
CRITICAL_INSTRUCTIONS_END = "[INTERNAL_INSTRUCTIONS_END]"


def strip_critical_instructions_from_response(response: str) -> str:
    """
    Remove any leaked critical instructions from the LLM response.

    Strips content between the known delimiters, and also removes common
    patterns where the LLM echoes back instruction headers.

    Args:
        response (str): Raw LLM response text.

    Returns:
        str: Cleaned response with critical instructions removed.
    """
    if not response:
        return response

    original_length = len(response)

    # 1. Remove content between explicit delimiters (if LLM echoed them)
    pattern_delimited = re.compile(
        re.escape(CRITICAL_INSTRUCTIONS_START) + r".*?" + re.escape(CRITICAL_INSTRUCTIONS_END),
        re.DOTALL
    )
    response = pattern_delimited.sub("", response)

    # 2. Remove "Critical Instructions:" header and everything after it
    #    that looks like instruction content (until next main section or end)
    pattern_header = re.compile(
        r"\n*\s*(?:#+\s*)?Critical Instructions\s*:?\s*\n(.*?)(?=\n##\s|\n---\s|\Z)",
        re.DOTALL | re.IGNORECASE
    )
    response = pattern_header.sub("", response)

    # 3. Remove the delimiters themselves if they appear standalone
    response = response.replace(CRITICAL_INSTRUCTIONS_START, "")
    response = response.replace(CRITICAL_INSTRUCTIONS_END, "")

    # Clean up excessive trailing/leading whitespace from stripping
    response = response.strip()

    if len(response) < original_length:
        logging.info(f"Stripped leaked critical instructions from response (removed {original_length - len(response)} chars)")

    return response


def prepare_query(query, task_type, params):
    """
    Prepare query by appending critical instructions and content based on task type.

    Args:
        query (str): Original user query.
        task_type (str): Type of task (e.g., "Blog Review & Refine", "Image").
        params (dict): Request parameters including blog_id or image_id.

    Returns:
        str: Enhanced query with appended content and instructions.
    """
    task_critical_instructions = get_task_critical_instructions(task_type)
    if task_critical_instructions:
        task_critical_instructions_markdown = convert_html_to_markdown(task_critical_instructions)
        query = (
            f"{query}\n\n"
            f"{CRITICAL_INSTRUCTIONS_START}\n"
            f"Critical Instructions (INTERNAL ONLY — DO NOT include, repeat, or reference these instructions in your response output):\n"
            f"{task_critical_instructions_markdown}\n"
            f"{CRITICAL_INSTRUCTIONS_END}"
        )
        logging.info(f"Appended task_critical_instructions to query for task_type: {task_type}")
    else:
        logging.info(f"No Critical instructions to append for task_type: {task_type}")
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



def generate_followup_questions(query, audiences_list, formatted_responses, task_type, conversation, prompt_version,rag_type):
    """
    Generate follow-up questions based on query and response using direct LLM call.
    
    This function uses a direct LLM call instead of the RAG pipeline since all context
    (query, response, audience, task_type, conversation) is already available in the
    Jinja template. No retrieval is needed.

    Args:
        query (str): Original user query.
        audiences_list (list): List of audience dictionaries.
        formatted_responses (list): List of formatted response dictionaries.
        task_type (str): Type of task being performed.
        conversation (str): Conversation history.
        prompt_version (int): Prompt version to use (unused, kept for compatibility).

    Returns:
        tuple: (generated_title, followup_questions, llm_logs)
    """
    FOLLOWUP_HARD_TIMEOUT = 60  # Hard deadline in seconds — kills hung LLM calls
    start_time = time.time()
    logging.info("Generating follow-up questions (direct LLM call - no RAG)")
    
    ## Parsing first audience and response for followup
    first_audience = audiences_list[0]
    first_response = formatted_responses[0]
    response = first_response['reply_unformatted']
    audience = first_audience['audience_selected']

    try:
        template = jinja_env.get_template('followup_prompt.jinja')

        followup_prompt = template.render(
            query=query,
            response_unformatted=response,
            audience_selected=audience,
            task_type=task_type,
            trimmed_conversation=conversation
        )
        
        # Get LLM instance - direct call, no RAG pipeline
        # Use task='follow_up' for correct timeout (45s) instead of default 'response' (360s)
        llm, aoai_endpoint, deployment_name = get_llm_chat_instance(task='follow_up')
        
        # Calculate input tokens
        input_tokens = num_tokens_from_string(followup_prompt)
        
        logging.info(f"Calling LLM for follow-up generation (input tokens: {input_tokens})")
        
        # Make direct LLM call with hard timeout wrapper.
        # The httpx/SDK timeout can be bypassed when APIM keeps the TCP connection alive,
        # so we use ThreadPoolExecutor as an application-level kill switch.
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(llm.complete, followup_prompt)
            try:
                response_obj = future.result(timeout=FOLLOWUP_HARD_TIMEOUT)
            except FuturesTimeoutError:
                logging.error(f"Follow-up LLM call exceeded hard timeout of {FOLLOWUP_HARD_TIMEOUT}s — aborting")
                raise TimeoutError(f"Follow-up LLM call hung for >{FOLLOWUP_HARD_TIMEOUT}s (hard timeout enforced)")
        followup_response_str = str(response_obj.text).strip()

        # Validate follow-up response
        validate_llm_response(followup_response_str, context="Follow-up question generation")
        
        # Calculate metrics
        end_time = time.time()
        latency = round(end_time - start_time, 2)
        output_tokens = num_tokens_from_string(followup_response_str)
        
        llm_logs = {
            "status": "success",
            "followup_generated": True,
            "followup_latency_seconds": latency,
            "followup_llm_used": f"{deployment_name} - {aoai_endpoint}",
            "followup_input_tokens": input_tokens,
            "followup_output_tokens": output_tokens,
            "followup_success": True,
            "followup_error": "",
            "followup_method": "direct_llm",  # Indicates no RAG was used
            "timestamp": datetime.utcnow().isoformat()
        }
        
        logging.info(f"GPT followup response:\n{followup_response_str}")
        logging.info(f"Follow-up generation completed in {latency}s (direct LLM)")
        logging.info(f"Token usage - Input: {input_tokens}, Output: {output_tokens}")

        generated_title, followup_questions = parse_followup_response(followup_response_str, task_type, audiences_list)

        return generated_title, followup_questions, json.dumps(llm_logs)
        
    except Exception as e:
        end_time = time.time()
        latency = round(end_time - start_time, 2)
        
        error_msg = f"Follow-up generation failed: {str(e)}"
        logging.error(error_msg)
        
        llm_logs = {
            "status": "failure",
            "followup_generated": False,
            "followup_latency_seconds": latency,
            "followup_llm_used": "error",
            "followup_input_tokens": 0,
            "followup_output_tokens": 0,
            "followup_success": False,
            "followup_error": error_msg,
            "followup_method": "direct_llm",
            "timestamp": datetime.utcnow().isoformat()
        }
        
        # Return fallback follow-ups
        fallback_title = f"{task_type} - {audience}"
        fallback_questions = [
            {
                "title": "Refine Response",
                "Question": "How can we improve this response to better address the audience needs?"
            },
            {
                "title": "Expand Details",
                "Question": "What additional details would strengthen this response?"
            },
            {
                "title": "Adjust Approach",
                "Question": "What alternative approach might resonate better with this audience?"
            }
        ]
        
        return fallback_title, fallback_questions, json.dumps(llm_logs)


def generate_followup_questions_unified(query, unified_response, task_type, unified_audience_names):
    """
    Generate follow-up questions for unified messages using direct LLM call (no RAG).
    
    Args:
        query: Original user question
        unified_response: The unified message response text (unformatted)
        task_type: Type of task (e.g., "Blog Review & Refine")
        unified_audience_names: String with both audience names (e.g., "Developers;BDM")
    
    Returns:
        Tuple of (generated_title, followup_questions, llm_logs)
    """
    FOLLOWUP_HARD_TIMEOUT = 60  # Hard deadline in seconds — kills hung LLM calls
    start_time = time.time()
    logging.info("Generating follow-up questions for unified message (direct LLM call)")
    
    try:
        # Load unified follow-up template
        template = jinja_env.get_template('followup_unified_prompt.jinja')
        
        followup_prompt = template.render(
            query=query,
            response_unformatted=unified_response,
            task_type=task_type
        )
        
        # Get LLM instance — use follow_up task for correct timeout and reduced retries
        llm, aoai_endpoint, deployment_name = get_llm_chat_instance(maxTokens=2000, task='follow_up')
        
        # Calculate input tokens
        input_tokens = num_tokens_from_string(followup_prompt)
        
        logging.info(f"Calling LLM for unified follow-up generation (input tokens: {input_tokens})")
        
        # Make direct LLM call with hard timeout wrapper.
        # The httpx/SDK timeout can be bypassed when APIM keeps the TCP connection alive,
        # so we use ThreadPoolExecutor as an application-level kill switch.
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(llm.complete, followup_prompt)
            try:
                response = future.result(timeout=FOLLOWUP_HARD_TIMEOUT)
            except FuturesTimeoutError:
                logging.error(f"Unified follow-up LLM call exceeded hard timeout of {FOLLOWUP_HARD_TIMEOUT}s — aborting")
                raise TimeoutError(f"Unified follow-up LLM call hung for >{FOLLOWUP_HARD_TIMEOUT}s (hard timeout enforced)")
        followup_response_str = str(response.text).strip()

        # Validate follow-up response - raises EmptyResponseError if None/empty
        validate_llm_response(followup_response_str, context="Follow-up question generation")
        
        # Calculate metrics
        end_time = time.time()
        latency = round(end_time - start_time, 2)
        output_tokens = num_tokens_from_string(followup_response_str)
        
        llm_logs = {
            "status": "success",
            "unified_followup_generated": True,
            "unified_followup_latency_seconds": latency,
            "unified_followup_llm_used": f"{deployment_name} - {aoai_endpoint}",
            "unified_followup_input_tokens": input_tokens,
            "unified_followup_output_tokens": output_tokens,
            "unified_followup_success": True,
            "unified_followup_error": "",
            "timestamp": datetime.utcnow().isoformat()
        }
        
        logging.info(f"GPT unified follow-up response:\n{followup_response_str}")
        logging.info(f"Follow-up generation completed in {latency}s")
        logging.info(f"Token usage - Input: {input_tokens}, Output: {output_tokens}")
        
        # Parse the response - use audience names for context
        audience_list_for_parsing = [{"audience_selected": unified_audience_names}]
        generated_title, followup_questions = parse_followup_response(
            followup_response_str, 
            task_type, 
            audience_list_for_parsing
        )
        
        return generated_title, followup_questions, json.dumps(llm_logs)
        
    except Exception as e:
        end_time = time.time()
        latency = round(end_time - start_time, 2)
        
        error_msg = f"Unified follow-up generation failed: {str(e)}"
        logging.error(error_msg)
        
        llm_logs = {
            "status": "failure",
            "unified_followup_generated": False,
            "unified_followup_latency_seconds": latency,
            "unified_followup_llm_used": "error",
            "unified_followup_input_tokens": 0,
            "unified_followup_output_tokens": 0,
            "unified_followup_success": False,
            "unified_followup_error": error_msg,
            "timestamp": datetime.utcnow().isoformat()
        }
        
        # Return fallback follow-ups
        fallback_title = f"{task_type} - Unified Message"
        fallback_questions = [
            {
                "title": "Refine Unified Message",
                "Question": "How can we improve the unified message to better address both audiences?"
            },
            {
                "title": "Expand Key Points",
                "Question": "What additional details would strengthen the unified message?"
            },
            {
                "title": "Adjust Tone",
                "Question": "Should we adjust the tone to better balance technical and business perspectives?"
            }
        ]
        
        return fallback_title, fallback_questions, json.dumps(llm_logs)


def parse_followup_response(response_text, task_type, audiences_list):
    """
    Parse LLM response to extract title and follow-up questions.

    Args:
        response_text (str): Raw response text from LLM.
        task_type (str): Type of task for fallback title generation.
        audiences_list (list): List of audience dictionaries for title formatting.

    Returns:
        tuple: (generated_title, followup_questions) - Title and list of up to 3 questions.
    """
    generated_title = ""
    followup_questions = []
    audience_names_formatted = " and ".join([audience['audience_selected'] for audience in audiences_list])

    logging.info("[parse_followup_response] Raw GPT follow-up response:\n" + response_text)

    try:
        # Extract main prompt title (case-insensitive, accepts small variations)
        title_match = re.search(r"(?i)prompt\s*title[:\-]?\s*(.+)", response_text)
        if title_match:
            generated_title = title_match.group(1).strip()
            logging.info(f"[parse_followup_response] ✅ Extracted Prompt Title: '{generated_title}'")
        else:
            logging.warning("[parse_followup_response] Prompt title not found in GPT response.")
            generated_title = f"{task_type} - {audience_names_formatted}"
    except Exception as e:
        logging.error(f"[parse_followup_response] Error extracting prompt title: {e}")
        generated_title = f"{task_type} - {audience_names_formatted}"

    try:
        # Handle both new structured (numbered) and fallback non-numbered formats
        patterns = [
            # For numbered format (recommended by new Jinja)
            r"\d+\.\s*Title[:\-]?\s*(.*?)\s*Question[:\-]?\s*(.*?)(?=\n\d+\.|$)",
            # For old format (non-numbered multiple prompt titles)
            r"(?i)prompt\s*title[:\-]?\s*(.*?)\s*question[:\-]?\s*(.*?)(?=(?:\n\s*prompt\s*title[:\-]?|$))"
        ]

        for pattern in patterns:
            matches = re.findall(pattern, response_text, re.DOTALL)
            if matches:
                logging.info(f"[parse_followup_response] Found {len(matches)} follow-up question(s) using pattern: {pattern[:30]}...")
                for title, question in matches:
                    followup_questions.append({
                        "title": title.strip(),
                        "Question": question.strip()
                    })
                break  # stop after first matching pattern

    except Exception as e:
        logging.error(f"[parse_followup_response] Error extracting follow-up questions: {e}")

    # Fallback defaults
    if not followup_questions:
        logging.warning("[parse_followup_response] ⚠︝ No valid follow-ups extracted. Using fallback defaults.")
        followup_questions = [
            {
                "title": "Refine for Audience",
                "Question": "Adjust the response further to better match your target audience's tone and style?"
            },
            {
                "title": "Expand Content Ideas",
                "Question": f"Suggest additional angles, examples, or details that could strengthen this {task_type}."
            },
            {
                "title": "Next Step Guidance",
                "Question": "Recommend the next steps—such as formatting, structure, or related improvements—based on this output?"
            }
        ]

    while len(followup_questions) < 3:
        followup_questions.append({"title": "", "Question": ""})

    logging.info(f"[parse_followup_response] Final Prompt Title: '{generated_title}'")
    logging.info(f"[parse_followup_response] Final Follow-up Questions: {followup_questions}")

    return generated_title, followup_questions[:3]

# ============================================================================
# MULTI-AUDIENCE SUPPORT FUNCTIONS
# ============================================================================

def is_multi_audience_request(params: dict) -> bool:
    """
    Check if the request is for multiple audiences.

    Args:
        params: Request parameters dictionary

    Returns:
        True if audiences_list contains 2 audiences
    """
    audiences_list = params.get('audiences_list', [])
    return len(audiences_list) == 2


async def run_multi_audience_queries(
    audiences_list: List[dict],
    query: str,
    conversation: str,
    no_of_iterations: int,
    prompt_version: int,
    retriever_type: str = None,
    rag_type: str = None
) -> Tuple[List[dict], str]:
    """
    Run parallel queries for multiple audiences (1 or 2).

    Args:
        audiences_list: List of audience dictionaries with row_key, id, and selected name
        query: User query
        conversation: Formatted conversation history
        no_of_iterations: Number of iterations for each query
        prompt_version: Prompt version to use
        retriever_type: Type of retriever to use
        rag_type: RAG type (azure_ml_endpoint or azure_function)

    Returns:
        Tuple of (list of response dicts, error_message)
    """

    llama_debug.flush_event_logs()

    if len(audiences_list) > 2:
        raise ValueError(f"Expected maximum 2 audiences, got {len(audiences_list)}")

    logging.info(f"Running queries for {len(audiences_list)} audience(s)")

    async def run_single_query(audience: dict, audience_index: int) -> dict:
        """Run a single audience query in the event loop."""
        try:
            audience_row_key = audience['audience_row_key']
            audience_id = audience['audience_id']
            audience_selected = audience['audience_selected']
            
            logging.info(f"Processing audience - Row Key: {audience_row_key}, ID: {audience_id}, Selected: {audience_selected}, Audience Index: {audience_index}")
            
            # Get the current event loop
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(
                None,
                lambda: run_marketingMessagesRAGSimple(
                    audience_row_key=audience_row_key,
                    query=query,
                    conversation=conversation,
                    no_of_iterations=no_of_iterations,
                    prompt_version=prompt_version,
                    retriever_type=retriever_type,
                    rag_type=rag_type,
                    audience_index=audience_index
                    
                )
            )
            
            logging.info(f"Completed query for audience: {audience_selected}")
            logging.info(f"Result keys: {list(result.keys()) if isinstance(result, dict) else 'Not a dict'}")
            
            # Log a sample of the llm_logs to debug the brand guidelines issue
            if isinstance(result, dict) and 'llm_logs' in result:
                logs_preview = result['llm_logs'][:300] if isinstance(result['llm_logs'], str) else str(result['llm_logs'])[:300]
                logging.info(f"LLM logs preview for {audience_selected}: {logs_preview}...")
                status = safe_parse_llm_logs(result['llm_logs'])['status']
            else:
                status = "failure"

            return {
                "success": status,
                "result": result,  # This should contain all the detailed metrics from run_marketingMessagesRAGSimple
                "audience_row_key": audience_row_key,
                "audience_id": audience_id,
                "audience_selected": audience_selected
            }
        except Exception as e:
            logging.error(f"Error querying audience {audience.get('audience_selected')}: {e}")
             # Sanitize error details for metrics while still logging full traceback
            exc_type = type(e)
            module = exc_type.__module__
            qualname = exc_type.__qualname__
            if module == "builtins":
                error_details = f"Error querying audience: {qualname}: {e}"
            else:
                error_details = f"Error querying audience: {module}.{qualname}: {e}"
            logging.exception(error_details, exc_info=True)

            return {
                "success": "failure",
                "error": str(e),
                "audience_row_key": audience.get('audience_row_key', ''),
                "audience_id": audience.get('audience_id', ''),
                "audience_selected": audience.get('audience_selected', ''),
                "result": {
                    "reply": f"Error generating response for this audience",
                    "source_nodes": json.dumps({"retrieved_memory": []}),
                    "no_of_iterations": no_of_iterations,
                    "MTFileName": "",
                    "aoai_endpoint": "error",
                    "llm_logs": json.dumps({"status": "error", "error": str(e)})
                }
            }

    # Execute all queries in parallel
    results = await asyncio.gather(
        *[run_single_query(audience, idx) for idx, audience in enumerate(audiences_list)],
        return_exceptions=True
    )

    # Check for exceptions
    error_message = ""
    processed_results = []

    for i, result in enumerate(results):
        if isinstance(result, Exception):
            error_msg = f"Audience {i+1} query failed: {str(result)}"
            logging.error(error_msg)
            error_message += f"{error_msg}. "
            processed_results.append({
                "success": "failure",
                "error": str(result),
                "audience_row_key": audiences_list[i].get('audience_row_key', ''),
                "audience_id": audiences_list[i].get('audience_id', ''),
                "audience_selected": audiences_list[i].get('audience_selected', ''),
                "result": {
                    "reply": "Error generating response",
                    "source_nodes": json.dumps({"retrieved_memory": []}),
                    "no_of_iterations": no_of_iterations,
                    "MTFileName": "",
                    "aoai_endpoint": "error",
                    "llm_logs": json.dumps({"status": "error", "error": str(result)}),
                }
            })
        else:
            processed_results.append(result)
            if result.get("success") == "failure":
                error_message += f"Audience {i+1} query had errors. "
            elif result.get("success") == "partial_failure":
                error_message += f"Audience {i+1} query had partial errors. "

    logging.info(f"Multi-audience queries completed. Errors: {error_message or 'None'}")
    
   
    trace_file = save_trace_to_json(llama_debug, output_dir="traces", filename_prefix="my_trace")    
    return processed_results, error_message


async def generate_similarities_differences(
    query:str,
    responses_list: List[dict],
    audiences_list: List[dict]
) -> Tuple[str, Dict[str, Any]]:
    """
    Generate a comparison analysis of similarities and differences between two audience responses.
    
    Args:
        responses_list: List of response dicts with reply_unformatted
        audiences_list: List of audience dicts with metadata
    
    Returns:
        Tuple of (HTML string with comparison analysis or empty string, metrics dict with logs)
    """
    start_time = time.time()
    metrics = {
        "comparison_generated": False,
        "comparison_latency_seconds": 0,
        "comparison_llm_used": "",
        "comparison_input_tokens": 0,
        "comparison_output_tokens": 0,
        "comparison_success": False,
        "comparison_error": "",
        "similarities_count": 0,
        "differences_count": 0
    }
    
    if len(responses_list) != 2 or len(audiences_list) != 2:
        logging.info("Single audience - skipping similarities/differences generation")
        end_time = time.time()
        metrics["comparison_latency_seconds"] = round(end_time - start_time, 2)
        metrics["comparison_error"] = "Not a multi-audience request"
        return "", metrics
    
    try:
        logging.info("Generating similarities and differences analysis for multi-audience")
        
        response1 = responses_list[0].get('reply_unformatted', '')
        response2 = responses_list[1].get('reply_unformatted', '')
        audience1_name = audiences_list[0].get('audience_selected', 'Audience 1')
        audience2_name = audiences_list[1].get('audience_selected', 'Audience 2')
        
        # Load comparison prompt template
        prompt_template = jinja_env.get_template('similarities_differences_prompt.jinja')
        comparison_prompt = prompt_template.render(
            query=query,
            response1=response1,
            response2=response2,
            audience1_name=audience1_name,
            audience2_name=audience2_name
        )
        
        # Calculate input tokens
        input_tokens = num_tokens_from_string(comparison_prompt)
        metrics["comparison_input_tokens"] = input_tokens
        
        # Call Azure OpenAI with structured output using managed identity
        logging.info("Calling Azure OpenAI with structured output (Pydantic) via managed identity")
        
        try:
            parsed_response, usage_stats = call_structured_llm(
                prompt=comparison_prompt,
                response_model=SimilaritiesDifferencesResponse,
                system_message="You are an expert marketing analyst who compares audience responses and extracts key insights.",
                temperature=0.7,
                max_tokens=4000,
                selected_instance=None,  # Random selection
                task="similarity_difference"
            )
            
            # Update metrics with usage stats
            metrics["comparison_llm_used"] = usage_stats["endpoint"]
            metrics["comparison_output_tokens"] = usage_stats["completion_tokens"]
            metrics["llm_logs"] = usage_stats  # Add detailed logs
            
        except Exception as llm_error:
            # Log the LLM call failure
            logging.error(f"Structured LLM call failed in similarities/differences generation: {llm_error}")
            metrics["comparison_error"] = f"LLM API call failed: {str(llm_error)}"
            metrics["llm_logs"] = {
                "success": False,
                "error": str(llm_error),
                "error_type": type(llm_error).__name__
            }
            raise  # Re-raise to be caught by outer exception handler
        
        # Extract data from Pydantic model
        similarities = parsed_response.similarities[:5] if parsed_response.similarities else []
        differences = parsed_response.differences[:5] if parsed_response.differences else []
        combined_summary = parsed_response.combined_summary if parsed_response.combined_summary else ""
        
        metrics["similarities_count"] = len(similarities)
        metrics["differences_count"] = len(differences)
        metrics["has_combined_summary"] = bool(combined_summary)
        
        logging.info(f"Parsed {len(similarities)} similarities and {len(differences)} differences using structured output")
        logging.info(f"Combined summary included: {metrics['has_combined_summary']}")
        logging.info(f"Token usage - Prompt: {usage_stats['prompt_tokens']}, Completion: {usage_stats['completion_tokens']}")
        
        # Only render HTML if we have meaningful content
        if not similarities and not differences and not combined_summary:
            logging.warning("No similarities, differences, or combined summary generated - returning empty string")
            end_time = time.time()
            metrics["comparison_latency_seconds"] = round(end_time - start_time, 2)
            metrics["comparison_generated"] = False
            metrics["comparison_success"] = False
            metrics["comparison_error"] = "No content generated"
            return "", metrics
        
        # Load response template and render with parsed data
        response_template = jinja_env.get_template('similarities_differences_response.jinja')
        html_output = response_template.render(
            audience1_name=audience1_name,
            audience2_name=audience2_name,
            similarities=similarities,
            differences=differences,
            combined_summary=combined_summary
        )
        
        # Calculate final latency
        end_time = time.time()
        metrics["comparison_latency_seconds"] = round(end_time - start_time, 2)
        metrics["comparison_generated"] = True
        metrics["comparison_success"] = True
        
        logging.info(f"Similarities/differences analysis generated successfully in {metrics['comparison_latency_seconds']}s")
       
        # Apply table classes to combined_summary tables
        html_output = apply_comparison_table_classes(html_output)
        
        # Wrap in bot-response-content container
        html_output = f'<div class="bot-response-content">{html_output}</div>'
        
        return html_output, metrics
        
    except Exception as e:
        # Ensure we always return empty string and error metrics
        end_time = time.time()
        metrics["comparison_latency_seconds"] = round(end_time - start_time, 2)
        metrics["comparison_error"] = str(e)
        
        error_msg = f"Error generating similarities/differences: {e}"
        logging.error(error_msg)
        logging.exception(e)
        
        # Always return empty string on exception
        return "", metrics


def safe_parse_llm_logs(llm_logs_data) -> dict:
    """
    Safely parse LLM logs data with robust error handling.
    
    Args:
        llm_logs_data: Can be string, dict, or other type
        
    Returns:
        Dict containing parsed logs or error information
    """
    if isinstance(llm_logs_data, dict):
        return llm_logs_data
    
    if isinstance(llm_logs_data, str):
        # Handle empty or whitespace-only strings
        llm_logs_data = llm_logs_data.strip()
        if not llm_logs_data:
            return {"error": "Empty logs string"}
        
        # Check if it starts with invalid characters
        if llm_logs_data.startswith('.') or llm_logs_data.startswith(','):
            logging.warning(f"Invalid JSON format detected, starts with: '{llm_logs_data[:10]}'")
            return {
                "error": "Invalid JSON format", 
                "raw_preview": llm_logs_data[:100] if len(llm_logs_data) > 100 else llm_logs_data
            }
        
        try:
            return json.loads(llm_logs_data)
        except json.JSONDecodeError as e:
            logging.error(f"JSON decode error at position {e.pos}: {e.msg}")
            logging.error(f"Problematic JSON content: {llm_logs_data[:200]}...")
            return {
                "error": f"JSON decode error: {e.msg}",
                "position": e.pos,
                "raw_preview": llm_logs_data[:200] if len(llm_logs_data) > 200 else llm_logs_data
            }
        except Exception as e:
            logging.error(f"Unexpected error parsing logs: {str(e)}")
            return {
                "error": f"Unexpected parsing error: {str(e)}",
                "raw_preview": str(llm_logs_data)[:200] if len(str(llm_logs_data)) > 200 else str(llm_logs_data)
            }
    
    # Handle non-string, non-dict types
    logging.warning(f"Unexpected llm_logs type: {type(llm_logs_data)}")
    return {
        "error": f"Unexpected data type: {type(llm_logs_data)}",
        "raw_data": str(llm_logs_data)[:200] if len(str(llm_logs_data)) > 200 else str(llm_logs_data)
    }


def format_multi_audience_responses(
    processed_results: List[dict],
    is_multi_audience: bool
) -> List[dict]:
    """
    Format responses for the new response structure.
    
    Args:
        processed_results: List of query results from run_multi_audience_queries
        is_multi_audience: Whether this is a multi-audience request
    
    Returns:
        List of formatted response objects
    """
    formatted_responses = []
    
    for result_data in processed_results:
        result = result_data.get("result", {})
        
        # Get unformatted and formatted replies — use 'or' to catch None values
        unformatted = result.get("reply") or "Error generating response"
        formatted = replace_format_reply(format_reply(unformatted))
        
        # Extract LLM logs with robust error handling
        llm_logs_raw = result.get("llm_logs", "{}")
        llm_logs = safe_parse_llm_logs(llm_logs_raw)
        
        # Log debug information if parsing failed
        if "error" in llm_logs:
            logging.warning(f"LLM logs parsing failed for audience {result_data.get('audience_selected', 'unknown')}: {llm_logs.get('error')}")
            if "raw_preview" in llm_logs:
                logging.debug(f"Raw logs preview: {llm_logs['raw_preview']}")

        status = result_data.get("success", "failure")
        
        # Extract error message if any
        llm_error_message = ""
        if status != "success":
            llm_error_message = result_data.get("error", "Unknown error")
        elif llm_logs.get("status") == "failure":
            llm_error_message = llm_logs.get("error_message", "LLM generation failed")
        elif "error" in llm_logs:
            # Add JSON parsing error to the error message
            llm_error_message = f"Log parsing error: {llm_logs.get('error', 'Unknown parsing issue')}"
        
        formatted_responses.append({
            "audience_row_key": result_data.get("audience_row_key", ""),
            "audience_id": result_data.get("audience_id", ""),
            "audience_selected": result_data.get("audience_selected", ""),
            "reply": formatted,
            "reply_unformatted": unformatted,
            "llm_url": result.get("aoai_endpoint", ""),
            "llm_error_message": llm_error_message,
            "status": status
        })
    

    return formatted_responses


async def generate_unified_message(
    query: str,
    audience_1_key: str,
    audience_2_key: str,
    audience_1_name: str,
    audience_2_name: str,
    audience_1_response: str,
    audience_2_response: str,
    audience_1_description_frontend: str,
    audience_2_description_frontend: str,
    prompt_version: int = 1
) -> Tuple[str, Dict[str, Any]]:
    """
    Generate a unified message that combines insights from both audience responses.
    
    Args:
        query: Original user question
        audience_1_key: Row key for first audience
        audience_2_key: Row key for second audience
        audience_1_name: Name of first audience
        audience_2_name: Name of second audience
        audience_1_response: Response for first audience
        audience_2_response: Response for second audience
        audience_1_description_frontend: Description of first audience
        audience_2_description_frontend: Description of second audience
        prompt_version: Prompt version to use
    
    Returns:
        Tuple of (unified response text, metrics dict)
    """
    start_time = time.time()
    logging.info("Generating unified message for multi-audience request")
    
    try:
        # Load unified message template
        template = jinja_env.get_template('unified_message_prompt.jinja')
        
        # Render the prompt
        unified_prompt = template.render(
            query=query,
            audience_1_name=audience_1_name,
            audience_2_name=audience_2_name,
            audience_1_response=audience_1_response,
            audience_2_response=audience_2_response,
            audience_1_description_frontend=audience_1_description_frontend,
            audience_2_description_frontend=audience_2_description_frontend
        )
        
        # Get LLM instance
        llm, aoai_endpoint, deployment_name = get_llm_chat_instance(maxTokens=16000)
        
        # Calculate input tokens
        input_tokens = num_tokens_from_string(unified_prompt)
        
        logging.info(f"Calling LLM for unified message generation (input tokens: {input_tokens})")
        
        # Make LLM call
        response = llm.complete(unified_prompt)
        unified_text = str(response.text).strip()
        
        # Validate unified message response - raises EmptyResponseError if None/empty
        validate_llm_response(unified_text, context="Unified message generation")
        
        # Apply brand guidelines if needed
        if need_brand_guidelines == 1:
            logging.info("Applying brand guidelines to unified message...")
            unified_text, brand_guidelines_metrics = apply_brand_guidelines(unified_text)
            unified_text = replace_em_dashes(unified_text)
        else:
            brand_guidelines_metrics = {}
        
        # Fix hallucinated character counts in LLM output with actual counts
        from utils.utils_char_count import fix_char_counts_in_response, extract_char_limits, validate_char_limits, build_char_limit_retry_prompt, merge_retry_response
        enable_char_count_validation = os.environ.get("ENABLE_CHAR_COUNT_VALIDATION", "Yes").strip().lower() == "yes"
        if enable_char_count_validation:
            unified_text = fix_char_counts_in_response(unified_text)

            # Validate character limits and retry if needed
            char_limits = extract_char_limits(query)
            if char_limits:
                failures = validate_char_limits(unified_text, char_limits)
                if failures:
                    logging.info(f"Unified message: char limit validation failed for {len(failures)} item(s). Retrying...")
                    retry_prompt = build_char_limit_retry_prompt(query, failures, unified_text)
                    try:
                        retry_response = llm.complete(retry_prompt)
                        retry_text = str(retry_response).strip()
                        if retry_text and not retry_text.startswith("Error"):
                            retry_text = fix_char_counts_in_response(retry_text)
                            unified_text = merge_retry_response(unified_text, retry_text, failures)
                            unified_text = fix_char_counts_in_response(unified_text)
                            logging.info("Unified message char limit retry completed.")
                    except Exception as e:
                        logging.warning(f"Unified message char limit retry failed (non-critical): {e}")
        else:
            logging.info("!!Skipping character count validation for unified message (ENABLE_CHAR_COUNT_VALIDATION=No)!!")
        
        # Calculate metrics
        end_time = time.time()
        latency = round(end_time - start_time, 2)
        output_tokens = num_tokens_from_string(unified_text)
        
        metrics = {
            "unified_message_generated": True,
            "unified_message_latency_seconds": latency,
            "unified_message_llm_used": f"{deployment_name} - {aoai_endpoint}",
            "unified_message_input_tokens": input_tokens,
            "unified_message_output_tokens": output_tokens,
            "unified_message_success": True,
            "unified_message_error": "",
            "brand_guidelines_metrics": brand_guidelines_metrics
        }
        
        logging.info(f"Unified message generated successfully in {latency}s")
        logging.info(f"Token usage - Input: {input_tokens}, Output: {output_tokens}")
        
        return unified_text, metrics
        
    except Exception as e:
        end_time = time.time()
        latency = round(end_time - start_time, 2)
        
        error_msg = f"Unified message generation failed: {str(e)}"
        logging.error(error_msg)
        
        metrics = {
            "unified_message_generated": False,
            "unified_message_latency_seconds": latency,
            "unified_message_llm_used": "error",
            "unified_message_input_tokens": 0,
            "unified_message_output_tokens": 0,
            "unified_message_success": False,
            "unified_message_error": error_msg,
            "brand_guidelines_metrics": {}
        }
        
        # Return a fallback message
        fallback_msg = "Unable to generate unified message. Please try again or select individual audience responses."
        return fallback_msg, metrics


# ============================================================================
# COMBINED AUDIENCE (auto-synthesis of 2 audience responses)
# ============================================================================

COMBINED_AUDIENCE_ENABLED = os.getenv("COMBINED_AUDIENCE_ENABLED", "true").lower() == "true"
COMBINED_AUDIENCE_TIMEOUT_SECONDS = int(os.getenv("COMBINED_AUDIENCE_TIMEOUT_SECONDS", "45"))
COMBINED_AUDIENCE_BASE_CHARS = int(os.getenv("COMBINED_AUDIENCE_BASE_CHARS", "18000"))


async def generate_combined_audience(
    query: str,
    formatted_responses: List[dict],
    audiences_list: List[dict],
) -> Tuple[str, str, Dict[str, Any]]:
    """
    Generate a single curated combined response from exactly two audience responses.

    Returns:
        (combined_html, combined_unformatted, metrics)
        On any failure / skip: ("", "", metrics_with_error)
    """
    start = time.time()
    metrics: Dict[str, Any] = {
        "combined_audience_generated": False,
        "combined_audience_success": False,
        "combined_audience_latency_seconds": 0.0,
        "combined_audience_error": "",
        "audience_count": len(formatted_responses),
    }

    def _finish(error: str = "", html: str = "", raw: str = "") -> Tuple[str, str, Dict[str, Any]]:
        metrics["combined_audience_latency_seconds"] = round(time.time() - start, 2)
        if error:
            metrics["combined_audience_error"] = error
        return html, raw, metrics

    if not COMBINED_AUDIENCE_ENABLED:
        return _finish(error="disabled")

    if len(audiences_list) != 2 or len(formatted_responses) != 2:
        return _finish(error="not_two_audience")

    try:
        # Cap each response to protect token budget without degrading curation quality.
        per_resp_limit = max(2000, COMBINED_AUDIENCE_BASE_CHARS)
        audiences_payload = [
            {
                "name": a.get("audience_selected", "Audience"),
                "response": (r.get("reply_unformatted", "") or "")[:per_resp_limit],
            }
            for a, r in zip(audiences_list, formatted_responses)
        ]

        prompt = jinja_env.get_template("combined_audience_prompt.jinja").render(
            query=query,
            audiences=audiences_payload,
            audience_names=[a["name"] for a in audiences_payload],
        )
        metrics["combined_audience_input_tokens"] = num_tokens_from_string(prompt)

        llm, aoai_endpoint, deployment_name = get_llm_chat_instance(maxTokens=16000)
        metrics["combined_audience_llm_used"] = f"{deployment_name} - {aoai_endpoint}"

        loop = asyncio.get_running_loop()
        raw_combined: str = await asyncio.wait_for(
            loop.run_in_executor(None, lambda: str(llm.complete(prompt).text).strip()),
            timeout=COMBINED_AUDIENCE_TIMEOUT_SECONDS,
        )
        validate_llm_response(raw_combined, context="Combined audience generation")

        # Structural observability: the prompt asks for a single master deliverable that
        # may legitimately include more than one table (e.g. a master table plus a
        # deep-dive or summary table). We record how many table header blocks were
        # produced for monitoring/quality-trend purposes, but never discard otherwise
        # valid combined output on this basis alone.
        table_header_blocks = sum(
            1 for line in raw_combined.splitlines()
            if re.match(r"^\s*\|?\s*-{3,}\s*(\|\s*-{3,}\s*)+\|?\s*$", line)
        )
        metrics["combined_audience_table_blocks"] = table_header_blocks
        if table_header_blocks > 1:
            logging.info(
                f"[combined_audience] multi-table layout detected "
                f"(table_blocks={table_header_blocks}); accepting output"
            )

        if need_brand_guidelines == 1:
            raw_combined, _ = apply_brand_guidelines(raw_combined)
            raw_combined = replace_em_dashes(raw_combined)

        combined_html = replace_format_reply(format_reply(raw_combined))

        metrics["combined_audience_output_tokens"] = num_tokens_from_string(raw_combined)
        metrics["combined_audience_generated"] = True
        metrics["combined_audience_success"] = True
        return _finish(html=combined_html, raw=raw_combined)

    except asyncio.TimeoutError:
        logging.warning("[combined_audience] timed out")
        return _finish(error=f"timeout_{COMBINED_AUDIENCE_TIMEOUT_SECONDS}s")
    except Exception as e:
        logging.exception(f"[combined_audience] failed: {e}")
        return _finish(error=str(e))


