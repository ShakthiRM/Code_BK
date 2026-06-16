import logging
import os
import threading
import time
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from utils.utils_app import has_valid_response, validate_llm_response, EmptyResponseError
from utils.utils_chat import (
        extract_and_validate_parameters, prepare_query, build_chat_history,
        format_conversation,  
        generate_followup_questions, generate_followup_questions_unified,
        is_multi_audience_request, run_multi_audience_queries,
        format_multi_audience_responses, generate_similarities_differences, update_followups, unified_message_prompt,
        generate_unified_message, get_persona_details, format_reply, replace_format_reply,
        DEFAULT_RETRIEVER, convert_html_to_markdown, flush_logs
    )
from utils.utils_testing import make_payload
from utils.utils_db import _build_new_response_output, insert_initial_response, update_ama_response, get_previous_rag_type, get_render_configs, get_section_config, build_slide_payload, is_email_notification_enabled
from utils.utils_email import send_email
from utils.utils_response_audience_title import extract_response_title, join_semicolon_values, build_audience_title, should_store_audience_title as _should_store_audience_title
from utils.utils_slide_render import build_slide_renders
from utils.utils_sections import build_sections, prepend_preamble_to_first_section

min_reply_length = int(os.getenv("MIN_REPLY_LENGTH", "10"))  # Minimum acceptable length for a valid response


def _run_db_thread(target_func, args, label, timeout=30):
    """Run a DB write in a daemon thread with exception capture.

    Returns a dict with 'success' (bool) and optionally 'error' (Exception).
    If the thread is still alive after *timeout* seconds the result will be
    ``{'success': False, 'error': TimeoutError(...)}``.
    """
    result = {"success": False, "error": None}

    def _wrapper():
        try:
            target_func(*args)
            result["success"] = True
        except Exception as exc:
            result["error"] = exc
            logging.exception(f"[DB-THREAD][{label}] FAILED: {exc}")

    t = threading.Thread(target=_wrapper, daemon=True)
    t.start()
    t.join(timeout=timeout)

    if t.is_alive():
        result["error"] = TimeoutError(f"{label} still running after {timeout}s")
        logging.error(f"[DB-THREAD][{label}] Still running after {timeout}s — DB write may not have completed")
    elif result["success"]:
        logging.info(f"[DB-THREAD][{label}] Completed successfully")
    else:
        logging.error(f"[DB-THREAD][{label}] Thread exited with error: {result.get('error')}")

    return result

def _format_status_response(output: dict) -> dict:
    """Extract the frontend-facing response fields from durable function output.

    Per the API contract, each item in ``responses`` carries its own ``tabs[]``
    (Insights / Brief / html / template), so no separate top-level
    ``slide_renders`` is emitted - the template tabs hold the rendered previews.
    """
    return {
        "row_key": output.get("row_key", ""),
        "chat_session_id": output.get("chat_session_id", ""),
        "responses": output.get("responses", []),
        "similarities_differences": output.get("similarities_differences", ""),
        "followup_questions": output.get("followup_questions", [])
    }


"""
Promptflow Orchestration Module
===============================

This module provides the core orchestration logic for the AMA (AI Messaging Assistant) prompt flow.

Overview:
    - Orchestrates end-to-end query processing for marketing content generation
    - Supports single-audience, multi-audience, and unified message modes
    - Manages asynchronous parallel execution across multiple target audiences
    - Handles database persistence, email notifications, and comprehensive logging

Key Workflows:
    1. Single-Audience Mode: Generate content for one target audience
    2. Multi-Audience Mode: Generate separate tailored content for 2+ audiences in parallel
    3. Unified Message Mode: Create one message effective across multiple audiences

Functions:
    - promptflow_local: Main orchestration function for query processing

Dependencies:
    - utils_chat: Query preparation, RAG execution, follow-up generation
    - utils_db: Database operations for response persistence
    - utils_email: Email notification dispatch
    - utils_testing: Test payload transformations
"""

def promptflow_local(test_num:int, req):
    """Execute the main prompt flow logic for processing user queries with single or multi-audience support.

    **Business Overview:**

    This is the core orchestration function for the marketing content generation system. It handles
    user requests to create tailored messaging for different target audiences (e.g., executives, 
    technical teams, general public). The system can generate separate messages for each audience or
    create a unified message that works across multiple audiences.

    **Technical Overview:**

    This function orchestrates the complete end-to-end workflow for query processing, including:

    1. HTTP request parsing and parameter validation
    2. Single-audience, multi-audience, or unified message mode detection
    3. Asynchronous parallel query execution across selected audiences
    4. LLM-powered response generation with brand guideline compliance
    5. Follow-up question generation for continued user engagement
    6. Comparative analysis generation (for multi-audience scenarios)
    7. Database persistence of all interactions and metadata
    8. Background email notification dispatch to users

    **Workflow Modes:**

    1. **Single-Audience Mode**: Generates content for one target audience
    2. **Multi-Audience Mode**: Generates separate, tailored content for 2+ audiences in parallel
    3. **Unified Message Mode**: Creates one message that effectively addresses multiple audiences

    Args:
        **test_num**: Optional test identifier for automated testing and thread tracking.

            When provided (not None), the function operates in test mode:

            - Enables test-specific payload transformations
            - Sets custom thread naming for debugging (e.g., "Worker-1")
            - Disables email notifications
            - Includes test_num in response output

            Pass None for production/normal operation.
        
        **req**: HTTP request object from Azure Functions or Flask framework.

            Expected to contain JSON payload with the following required fields:

            - 'query' (str): The user's content generation request
            - 'user_email' (str): Requester's email for notifications
            - 'user_name' (str): Requester's display name
            - 'task_type' (str): Type of content task (e.g., 'marketing_message')
            - 'audiences_list' (List[Dict]): Target audience configurations, each with:

              * 'audience_selected' (str): Audience name (e.g., 'Executives')
              * 'audience_row_key' (str): Database identifier for audience
              * 'audience_id' (str): Unique audience identifier

            - 'chat_session_id' (str): Session identifier for conversation continuity
            - 'row_key' (str): Database row identifier for this response
            - 'no_of_iterations' (int): Number of refinement iterations (typically 1-3)
            - 'prompt_version' (str): Version of the prompt template to use
            - 'is_unified_message' (int): Flag for unified message mode (0 or 1)

            **Optional fields**:

            - 'blog_id' (str): Associated blog post identifier
            - 'image_id' (str): Associated image identifier

    Returns:
        A tuple containing two elements:
        
        1. **Response Dictionary** (Dict[str, Any]) with the following structure:

           - 'responses': List[Dict] - Array of audience-specific responses, each containing:

                * 'audience_row_key': Database identifier for the audience
                * 'audience_id': Unique audience identifier
                * 'audience_selected': Human-readable audience name
                * 'reply': HTML-formatted response content for display
                * 'reply_unformatted': Plain text response content
                * 'llm_url': Azure OpenAI endpoint used for generation
                * 'llm_error_message': Any error messages from LLM calls
                * 'status': Success/failure status for this audience

           - 'followup_questions': List[Dict] - Suggested next questions (typically 3), each with:

                * 'title': Brief question title/summary
                * 'Question': Full text of the suggested question

           - 'similarities_differences': str - Comparative analysis text (multi-audience only)
                Explains how responses differ across audiences and what's shared

           - 'row_key': str - Database identifier for tracking this response

           - 'chat_session_id': str - Session identifier for conversation continuity

           - 'status': List[str] - Status for each audience response

           - 'status_percentage': float - Success rate (0.0 to 1.0)

           - 'latency': float - Total processing time in seconds

           - 'test_num': Optional[int] - Test identifier (if provided in input)

           - 'llm_logs': Dict - Comprehensive execution metrics including:

                * 'type': 'single_audience' or 'multi_audience'
                * 'query_type': 'unified_message' or 'not unified'
                * 'audiences': Per-audience detailed metrics (latency, retries, endpoints used)
                * 'followup_generation': Metrics for follow-up question generation
                * 'similarities_differences': Metrics for comparison generation
                * 'unified_metrics': Metrics for unified message generation (if applicable)

        2. **HTTP Status Code** (int):

            - 200: Successful processing (even if some audiences had errors)
            - 500: Critical failure with exception

    Raises:
        Exception: 
            - All exceptions are caught internally and returned as error responses with status code 500.
            - The function does not raise exceptions to callers.
            - Errors are logged and included in the response structure for client handling.

    Example:
        **Basic Single-Audience Request:**

        >>> mock_request = {
        ...     'query': 'Create marketing content for new product launch',
        ...     'user_email': 'marketer@company.com',
        ...     'user_name': 'Jane Smith',
        ...     'task_type': 'marketing_message',
        ...     'audiences_list': [{
        ...         'audience_selected': 'General Public',
        ...         'audience_row_key': 'aud_001',
        ...         'audience_id': 'general_public'
        ...     }],
        ...     'chat_session_id': 'session_123',
        ...     'row_key': 'row_456',
        ...     'no_of_iterations': 2,
        ...     'prompt_version': 'v1',
        ...     'is_unified_message': 0
        ... }
        >>> output, status = promptflow_local(test_num=None, req=mock_request)
        >>> print(f"Status: {status}, Latency: {output['latency']}s")
        Status: 200, Latency: 3.45s
        
        **Multi-Audience Request:**

        >>> mock_request['audiences_list'] = [
        ...     {'audience_selected': 'Executives', 'audience_row_key': 'aud_exec', 'audience_id': 'exec'},
        ...     {'audience_selected': 'Engineers', 'audience_row_key': 'aud_eng', 'audience_id': 'eng'}
        ... ]
        >>> output, status = promptflow_local(test_num=None, req=mock_request)
        >>> print(f"Generated {len(output['responses'])} audience-specific responses")
        Generated 2 audience-specific responses
    
    Note:

        - This function manages its own asyncio event loop for concurrent operations
        - Database updates occur at multiple stages: initial insert, final update, and error states
        - Email notifications are sent asynchronously in background threads (production mode only)
        - All LLM interactions include comprehensive retry logic and error handling
        - Response generation time scales with number of audiences and iterations requested
        - The function is thread-safe and can handle concurrent requests via thread pools
    """

    comprehensive_llm_logs = {}
    results = {
        'reply_unformatted': "",
        'reply_formatted': "",
        'retriever_type': '',
        'mt_filename': '',  # Not used in new structure
        'no_of_iterations': '',
        'aoai_endpoint': '',
        'llm_logs': '',
        'followup_questions': [{"title": "", "Question": ""} for i in range(3)],
        'generated_title': '',
        'response_comparison': '',
        'llm_error_message': '',
        'execution_rag_type': '',
        'response_json_landscape': None,
        'response_json_portrait': None,
        'audience_title': None
    }

    test_flag = test_num is not None

    if test_flag:
        threading.current_thread().name = f"Worker-{test_num}"
    start_time_promptflow = time.time()

    logging.info('Python HTTP trigger function processed a request.')

    try:
        params = extract_and_validate_parameters(req)

        if test_flag:
            params = make_payload(params)

        # Store original HTML query for database (params['query'] remains as HTML)
        # Convert HTML to Markdown only for RAG processing
        query_markdown = convert_html_to_markdown(params['query'])

        # Run prepare_query and build_chat_history in parallel (independent DB reads)
        with ThreadPoolExecutor(max_workers=2) as executor:
            future_query = executor.submit(prepare_query, query_markdown, params['task_type'], params)
            future_history = executor.submit(
                build_chat_history,
                params['chat_session_id'],
                params['user_email'],
                params['task_type'],
                blog_id=params.get('blog_id'),
                image_id=params.get('image_id'),
            )

        logging.info(f"user email:{params['user_email']}")

        # Check if this is a multi-audience request
        audiences_list = params['audiences_list']
        is_multi_audience = is_multi_audience_request(params)
        is_unified_message = params.get('is_unified_message', 0)  # Default 0 (not unified)
        should_store_audience_title = _should_store_audience_title(params.get('task_type', ''))
        logging.info(f"Multi-audience request: {is_multi_audience}, audiences count: {len(audiences_list)}")
        logging.info(f"Unified message mode: {is_unified_message}")

        comprehensive_llm_logs["type"] = "multi_audience" if is_multi_audience else "single_audience"
        comprehensive_llm_logs["query_type"] = "unified_message" if is_unified_message else "not unified"
        comprehensive_llm_logs["audiences"] = {audience['audience_selected'] : None for audience in audiences_list}

        results['no_of_iterations'] = params['no_of_iterations']
        results['llm_logs'] = json.dumps(comprehensive_llm_logs)

        # Collect parallel results (blocks until both complete; re-raises any exception)
        query_with_critical_instructions = future_query.result()
        chat_history = future_history.result()

        logging.info(f"Chat history: {chat_history}")
        _,trimmed_conversation = format_conversation(history=chat_history)
     
        starttime = datetime.now(timezone.utc)

        # Insert initial response asynchronously to avoid blocking main request path
        # Extract instance_id if present (from Durable Functions)
        instance_id = params.get('_instance_id')
        _run_db_thread(
            insert_initial_response,
            (params['task_type'], params, trimmed_conversation, instance_id),
            label="insert_initial_response",
            timeout=30
        )

        # Create new event loop for this thread if needed
        try:
            loop = asyncio.get_event_loop()
            if loop.is_closed():
                raise RuntimeError("Event loop is closed")
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        # Initialize execution_rag_type before unified/multi-audience paths
        execution_rag_type = ""

        # ============================================================================
        # UNIFIED MESSAGE GENERATION (NEW FUNCTIONALITY)
        # ============================================================================
        if (is_unified_message == 1 or params['query']==unified_message_prompt[0]['Question']) and is_multi_audience:
            # User requested unified message generation (is_unified_message=1 from frontend)
            logging.info("=" * 80)
            logging.info("UNIFIED MESSAGE GENERATION WORKFLOW")
            logging.info("=" * 80)

            results['retriever_type'] = "UnifiedMessage"

            # Inherit RAG_TYPE from the previous multi-audience turn in this session
            execution_rag_type = get_previous_rag_type(params['chat_session_id'], params['user_email'])
            logging.info(f"Unified message: inherited rag_type='{execution_rag_type}' from previous turn")

            try:
                # Extract previous response from chat history
                # Search from the end to find the most recent response with 'outputs'
                previous_response = None
                for item in reversed(chat_history):
                    if 'outputs' in item:
                        previous_response = item['outputs']
                        break
                
                if not previous_response:
                    raise ValueError("No previous response found in chat history")
                
                # Get audience details
                audience_1_key = params['audiences_list'][0]['audience_row_key']
                audience_2_key = params['audiences_list'][1]['audience_row_key']
                audience_1_name = params['audiences_list'][0]['audience_selected']
                audience_2_name = params['audiences_list'][1]['audience_selected']
                
                # Parse multi-audience response
                try:
                    response_json = json.loads(previous_response['reply'])
                    audience_1_response = response_json[audience_1_key]
                    audience_2_response = response_json[audience_2_key]
                except Exception as e:
                    logging.warning("Error parsing previous response for unified message")
                    audience_1_response = previous_response['reply']
                    audience_2_response = previous_response['reply']
                
                logging.info(f"Creating unified message for: {audience_1_name} and {audience_2_name}")
                
                # Get audience descriptions
                _, _, _, _, _, audience_1_description_frontend, _ = get_persona_details(audience_1_key)
                _, _, _, _, _, audience_2_description_frontend, _ = get_persona_details(audience_2_key)
                
                # Generate unified message using async function
                loop = asyncio.get_event_loop()
                unified_response, unified_metrics = loop.run_until_complete(
                    generate_unified_message(
                        query=query_with_critical_instructions,
                        audience_1_key=audience_1_key,
                        audience_2_key=audience_2_key,
                        audience_1_name=audience_1_name,
                        audience_2_name=audience_2_name,
                        audience_1_response=audience_1_response,
                        audience_2_response=audience_2_response,
                        audience_1_description_frontend=audience_1_description_frontend,
                        audience_2_description_frontend=audience_2_description_frontend,
                        prompt_version=params['prompt_version']
                    )
                )
                comprehensive_llm_logs["unified_metrics"] = unified_metrics

                # Validate unified response - raises EmptyResponseError if None/empty
                validate_llm_response(unified_response, context="Unified message (promptflow)")

                # Format the unified response
                formatted_unified = replace_format_reply(format_reply(unified_response))

                results['llm_logs'] = json.dumps(comprehensive_llm_logs)
                results['reply_unformatted'] = unified_response
                results['rag_type'] = execution_rag_type
                results['aoai_endpoint'] = unified_metrics.get("unified_message_llm_used", "") 
                results['reply_formatted'] = formatted_unified

                # Create response in single-audience format (since we're returning one unified response)
                # Use semicolon separator for audience_row_key and audience_selected
                unified_audience_row_key = f"{audience_1_key};{audience_2_key}"
                unified_audience_selected = f"{audience_1_name};{audience_2_name}"
                if "audiences_list" in params and params["audiences_list"]:
                    audience_ids = ";".join([a.get("audience_id", "") for a in params["audiences_list"] if a.get("audience_id")])
                else:
                    audience_ids = "unified"
                
                formatted_responses = [{
                    "audience_row_key": unified_audience_row_key,
                    #"audience_id": "unified",
                    "audience_id": audience_ids,                   
                    "audience_selected": unified_audience_selected,
                    "reply": formatted_unified,
                    "reply_unformatted": unified_response,
                    "llm_url": unified_metrics.get("unified_message_llm_used", ""),
                    "llm_error_message": unified_metrics.get("unified_message_error", "")
                }]

                if should_store_audience_title:
                    unified_title = extract_response_title(unified_response)
                    # Build audience_title for both audiences with the same title
                    unified_audience_title_1 = build_audience_title(unified_title, audience_1_name)
                    unified_audience_title_2 = build_audience_title(unified_title, audience_2_name)
                    results['audience_title'] = join_semicolon_values([unified_audience_title_1, unified_audience_title_2])
                else:
                    results['audience_title'] = None
                
                logging.info(f"Unified response created successfully")
                logging.info(f"Unified audience_row_key: {unified_audience_row_key}")
                logging.info(f"Unified audience_selected: {unified_audience_selected}")

                logging.info("Performing early DB save of main response (before follow-up generation)")
                early_save_result = _run_db_thread(
                    update_ama_response,
                    (params['row_key'], params['chat_session_id'], params['user_email'], results, 2),
                    label="early_db_save",
                    timeout=30
                )
                if not early_save_result["success"]:
                    logging.error(f"Early DB save failed: {early_save_result.get('error')} - will retry in final save")
                
                # Generate follow-ups for the unified response using simplified LLM call
                generated_title, followup_questions, followup_llm_logs = generate_followup_questions_unified(
                    query=params['query'],
                    unified_response=unified_response,
                    task_type=params['task_type'],
                    unified_audience_names=unified_audience_selected
                )
                
                comprehensive_llm_logs["followup_generation"] = json.loads(followup_llm_logs) if isinstance(followup_llm_logs, str) else followup_llm_logs
                comprehensive_llm_logs["similarities_differences"] = None

                results['llm_logs'] = json.dumps(comprehensive_llm_logs)
                results['followup_questions'] = followup_questions
                results['generated_title'] = generated_title
                results['rag_type'] = execution_rag_type

                _run_db_thread(
                    update_ama_response,
                    (params['row_key'], params['chat_session_id'], params['user_email'], results, 1),
                    label="unified_message_db_save",
                    timeout=30
                )

                # Build output (no similarities/differences for unified message)
                # is_followup=True if user has previous conversation (asking follow-up question)
                output = _build_new_response_output(
                    responses=formatted_responses,
                    followup_questions=followup_questions,
                    row_key=params['row_key'],
                    chat_session_id=params['chat_session_id'],
                    similarities_differences="",
                    is_followup=bool(trimmed_conversation) and len(trimmed_conversation.strip()) > 0
                )
                
                endtime = datetime.now(timezone.utc)

                output['status'] = [i.get('status') for i in formatted_responses]
                output['status_percentage'] = round(sum([1 if status == "success" else 0 for status in output['status']])/len(output['status']),2) if len(output['status']) > 0 else 0
                elapsed_time_promptflow = time.time() - start_time_promptflow
                output["latency"] = round(elapsed_time_promptflow, 2)
                output['llm_logs'] = comprehensive_llm_logs
                
                # Check if raw LLM response is valid (unified_response is the direct LLM output)
                is_valid_response = unified_response and unified_response not in [None, "None", "Empty Response"] and len(str(unified_response)) > min_reply_length
                
                email_enabled_for_card = is_email_notification_enabled(
                    params.get('task_type', ''),
                    params.get('tasks', '')
                )
                if not test_flag and is_valid_response and email_enabled_for_card:
                    # Send email only if raw LLM response is valid and card allows notifications.
                    email_thread = threading.Thread(
                        target=send_email,
                        args=(params['user_email'], params['user_name'], params['query'], 
                            unified_audience_selected,
                            starttime, endtime, formatted_unified, 1, "")
                    )
                    email_thread.start()
                elif not test_flag and not email_enabled_for_card:
                    logging.info(
                        f"[EMAIL SKIPPED] EmailNotificationEnabled=0 for "
                        f"task_type='{params.get('task_type', '')}', tasks='{params.get('tasks', '')}'."
                    )
                elif not test_flag:
                    logging.warning(f"[EMAIL SKIPPED] Unified response_text is None or invalid (raw: '{str(unified_response)[:100] if unified_response else 'None'}'), not sending email to {params['user_email']}")
                
                logging.info("=" * 80)
                logging.info("UNIFIED MESSAGE GENERATION COMPLETED SUCCESSFULLY")
                logging.info("=" * 80)
                
                return output, 200
                
            except Exception as unified_error:
                logging.exception(f"Error in unified message generation: {unified_error}")
                # Fall through to normal processing if unified message fails
                logging.warning("Falling back to normal multi-audience processing")
        
     
        # Run queries for all audiences (single or multi)
        logging.info(f"=== RUNNING QUERIES FOR {len(audiences_list)} AUDIENCE(S) ===")

        results['retriever_type'] = DEFAULT_RETRIEVER
        # Run queries in parallel (works for both single and multi-audience)
        processed_results, error_message = loop.run_until_complete(
            run_multi_audience_queries(
                audiences_list=audiences_list,
                query=query_with_critical_instructions,
                conversation=trimmed_conversation,
                no_of_iterations=int(params['no_of_iterations']),
                prompt_version=params['prompt_version'],
                retriever_type=DEFAULT_RETRIEVER
            )
        )
        # Extract rag_type from successful metrics - this ensures we get the type that ACTUALLY succeeded,
        # not just the first attempted type. Critical for fallback scenarios where ML endpoint fails and
        # Azure Functions is used as fallback.
        final_rag_type = ""
        
        logging.info(f"=== EXTRACTING RAG_TYPE FROM {len(processed_results)} RESULT(S) ===")
        
        for res_idx, res in enumerate(processed_results):
            success_status = res.get("success", "unknown")
            logging.info(f"Result {res_idx}: success={success_status}")
            
            if res.get("success") != "failure":
                result = res.get("result", {})
                aud_name = res.get("audience_selected", f"Audience{res_idx}")
                
                # First try to get rag_type from the result dict
                rag_type = result.get("rag_type", "")
                logging.info(f"  → {aud_name}: direct rag_type='{rag_type}'")
                
                # If not found, extract from llm_logs - look for the SUCCESSFUL execution's rag_type
                if not rag_type or rag_type == "":
                    try:
                        llm_logs_str = result.get("llm_logs", "{}")
                        llm_logs = json.loads(llm_logs_str) if isinstance(llm_logs_str, str) else llm_logs_str
                        
                        # Extract from individual_metrics - find the LAST successful attempt
                        individual_metrics = llm_logs.get("individual_metrics", [])
                        logging.info(f"  → {aud_name}: Searching {len(individual_metrics)} iterations in llm_logs...")
                        
                        for iter_idx, iteration_metrics in enumerate(individual_metrics):
                            if isinstance(iteration_metrics, list):
                                # Get the last/most recent metric from this iteration (usually the success)
                                for attempt_idx, attempt_metric in enumerate(reversed(iteration_metrics)):
                                    if isinstance(attempt_metric, dict):
                                        # Look for successful executions (success=true)
                                        if attempt_metric.get("success") is True:
                                            attempt_rag_type = attempt_metric.get("rag_type", "")
                                            is_fallback = attempt_metric.get("is_fallback", False)
                                            if attempt_rag_type and attempt_rag_type != "azure_ml_endpoint_failure":
                                                rag_type = attempt_rag_type
                                                logging.info(f"  → {aud_name}: Found successful metric rag_type='{rag_type}' (fallback={is_fallback})")
                                                break
                    except Exception as e:
                        logging.warning(f"  → {aud_name}: Could not extract rag_type from llm_logs: {e}")
                
                # Use first valid rag_type found
                if rag_type and rag_type != "":
                    final_rag_type = rag_type
                    logging.info(f"=== ✓ EXTRACTED RAG_TYPE: '{final_rag_type}' from {aud_name} ===")
                    break

        if not final_rag_type:
            logging.warning("=== ⚠ WARNING: No rag_type found in results, using empty string ===")

        results["rag_type"] = final_rag_type
        execution_rag_type = final_rag_type
        logging.info(f"=== Final execution_rag_type set to: '{execution_rag_type}' ===")

        # Check for errors
        if error_message:
            logging.warning(f"Query execution had errors: {error_message}")

        # Format responses for new structure
        formatted_responses = format_multi_audience_responses(
            processed_results=processed_results,
            is_multi_audience=is_multi_audience,
            should_store_audience_title=should_store_audience_title
        )

        if should_store_audience_title:
            per_audience_titles = [
                build_audience_title(
                    extract_response_title(resp.get('reply_unformatted', '')),
                    resp.get('audience_selected', '')
                )
                for resp in formatted_responses
            ]
            results['audience_title'] = join_semicolon_values(per_audience_titles)
        else:
            results['audience_title'] = None

        # Extract detailed metrics from each audience's response
        # NOTE: Azure ML endpoint errors appear in individual_metrics array with:
        #   - "error_details": Contains the exact error message
        #   - "rag_type": "azure_ml_endpoint_failure" (identifies the source)
        #   - "success": false
        # If ML fails, fallback Azure Function call will have separate success entry
        for idx, (response_data, audience) in enumerate(zip(processed_results, audiences_list)):
            #aud_id = audience['audience_id']
            result = response_data.get("result", {})
            rag_type_used = result.get("rag_type", "")
            aud_name = audience['audience_selected']
            result = response_data.get("result", {})
            
            logging.info(f"Processing logs for audience {aud_name}")
            logging.info(f"Response data keys: {list(response_data.keys())}")
            logging.info(f"Result keys: {list(result.keys()) if isinstance(result, dict) else 'Not a dict'}")
            
            # Parse the detailed llm_logs from the individual audience response
            llm_logs_str = result.get("llm_logs", "{}")
            logging.info(f"LLM logs type for {aud_name}: {type(llm_logs_str)}")
            if isinstance(llm_logs_str, str):
                logging.info(f"LLM logs preview for {aud_name}: {llm_logs_str[:500]}...")
            
            try:
                detailed_logs = json.loads(llm_logs_str) if isinstance(llm_logs_str, str) else llm_logs_str
            except Exception as parse_error:
                logging.error(f"Failed to parse detailed logs for {aud_name}: {parse_error}")
                detailed_logs = {"error": f"Failed to parse detailed logs: {str(parse_error)}"}
            
            # Extract key metrics from detailed logs for easier access
            # CRITICAL: Only use individual_metrics from CURRENT execution, never from database
            # Filter out any old metrics by checking timestamp freshness
            all_metrics_from_result = detailed_logs.get("individual_metrics", [])
            current_time = datetime.utcnow()
            
            # Validate and filter individual_metrics to ensure only FRESH data (generated in last hour)
            main_response_metrics = all_metrics_from_result
            old_metric_count = 0
            fresh_metrics = []
            
            for iteration_metrics in all_metrics_from_result:
                if isinstance(iteration_metrics, list):
                    fresh_iteration = []
                    for attempt_metric in iteration_metrics:
                        if isinstance(attempt_metric, dict):
                            try:
                                metric_timestamp_str = attempt_metric.get('timestamp', '')
                                if metric_timestamp_str:
                                    # Parse timestamp and check if it's recent (within last hour)
                                    metric_time = datetime.fromisoformat(metric_timestamp_str.replace('+00:00', ''))
                                    time_delta = (current_time - metric_time).total_seconds()
                                    
                                    if time_delta < 3600:  # Within last hour = FRESH
                                        fresh_iteration.append(attempt_metric)
                                    else:  # Older than 1 hour = STALE
                                        old_metric_count += 1
                                        logging.warning(f"STALE metric detected ({time_delta}s old) for {aud_name} - EXCLUDING from individual_metrics to prevent old data appending")
                                else:
                                    fresh_iteration.append(attempt_metric)
                            except Exception as ts_error:
                                logging.warning(f"Could not parse timestamp for metric: {ts_error}")
                                fresh_iteration.append(attempt_metric)
                        else:
                            fresh_iteration.append(attempt_metric)
                    if fresh_iteration:
                        fresh_metrics.append(fresh_iteration)
                else:
                    fresh_metrics.append(iteration_metrics)
            
            # Use filtered fresh metrics instead of potentially stale ones
            main_response_metrics = fresh_metrics
            if old_metric_count > 0:
                logging.warning(f"Filtered out {old_metric_count} stale individual metrics for {aud_name} to prevent old data from being stored")
            
            brand_guidelines_metrics = detailed_logs.get("brand_guidelines_metrics", {})
            
            logging.info(f"Brand guidelines metrics for {aud_name}: {brand_guidelines_metrics}")
            logging.info(f"Individual metrics count for {aud_name}: {len(main_response_metrics)}")
            
            # Validate that individual_metrics is FRESH (not mixing old and new data)
            # Check timestamps to ensure metrics aren't from old response generations
            if main_response_metrics:
                metric_timestamps = []
                for iteration_metrics in main_response_metrics:
                    if isinstance(iteration_metrics, list):
                        for attempt in iteration_metrics:
                            if isinstance(attempt, dict) and 'timestamp' in attempt:
                                metric_timestamps.append(attempt['timestamp'])
                
                if metric_timestamps:
                    # Log timestamp range to detect old data
                    oldest = min(metric_timestamps)
                    newest = max(metric_timestamps)
                    logging.debug(f"Audience {aud_name} metrics timestamps: oldest={oldest}, newest={newest}")
                    # If there's a large gap, it might indicate old + new data mixed
                    if oldest != newest:
                        time_delta = (datetime.fromisoformat(newest.replace('+00:00', '')) - 
                                      datetime.fromisoformat(oldest.replace('+00:00', ''))).total_seconds()
                        if time_delta > 300:  # More than 5 minute gap between metrics
                            logging.warning(f"Audience {aud_name} has metrics spanning {time_delta}s - may contain old data mixed with new!")

            
            # Extract Azure ML logs from individual metrics for easier access
            azure_ml_logs_list = []
            for m in main_response_metrics:
                if isinstance(m, dict) and "azure_ml_logs" in m:
                    azure_ml_logs_list.append(m["azure_ml_logs"])
            
            # Build FRESH audience metrics - do NOT merge with database
            # This ensures each response generation has only current metrics (not historical)
            # Each row_key's llm_logs is COMPLETELY REPLACED when a new response is generated
            # Only followup_generation section is updated separately by update_followup_questions()
            comprehensive_llm_logs["audiences"][aud_name] = {
                "llm_url": result.get("aoai_endpoint", ""),
                "error_message": response_data.get("error", ""),
                "success": response_data.get("success", True),
                "response_latency_seconds": detailed_logs.get("overall_latency_seconds", 0),
                "llm_endpoints_used": detailed_logs.get("llm_endpoints_used", []),
                "embed_endpoints_used": detailed_logs.get("embed_endpoints_used", []),
                "iterations": detailed_logs.get("iterations", 1),
                "iterations_completed": detailed_logs.get("iterations_completed", 1),
                "total_retries": detailed_logs.get("total_retries", 0),
                "status": detailed_logs.get("status", "unknown"),
                "individual_metrics": main_response_metrics,  # Fresh metrics for this run ONLY
                "brand_guidelines_metrics": brand_guidelines_metrics,
                "azure_ml_logs": azure_ml_logs_list,  # Azure ML endpoint logs for this audience
                "timestamp": datetime.utcnow().isoformat(),  # Current timestamp for this response
                "raw_logs_preview": str(detailed_logs)[:200] + "..." if detailed_logs else "No logs"
            }
            
            # Log Azure ML errors if present (for visibility)
            # Safely extract error details, handling both dict and non-dict items
            ml_errors = []
            for m in main_response_metrics:
                if isinstance(m, dict):
                    if m.get("rag_type") == "azure_ml_endpoint_failure":
                        ml_errors.append(m.get("error_details", ""))
            
            if ml_errors:
                logging.warning(f"Azure ML endpoint errors detected for {aud_name}: {ml_errors}")

        # Build comprehensive logs with fresh data (NO merging with database)
        results['llm_logs'] = json.dumps(comprehensive_llm_logs)

        # Prepare data for database update (using first audience for backward compatibility)
        # For multi-audience, we store responses as JSON in the existing columns
        db_reply_formatted = formatted_responses[0]['reply'] if len(formatted_responses) == 1 else json.dumps({
            r['audience_row_key']: r['reply'] for r in formatted_responses
        })
        db_reply_unformatted = formatted_responses[0]['reply_unformatted'] if len(formatted_responses) == 1 else json.dumps({
            r['audience_row_key']: r['reply_unformatted'] for r in formatted_responses
        })
        
        # Combine LLM URLs and logs
        all_llm_urls = [r['llm_url'] for r in formatted_responses if r['llm_url']]
        combined_llm_url = ", ".join(set(all_llm_urls))

        results['reply_unformatted'] = db_reply_unformatted
        results['reply_formatted'] = db_reply_formatted
        results['aoai_endpoint'] = combined_llm_url
        results['rag_type'] = execution_rag_type

        # ────────────────────────────────────────────────────────────────────
        # Slide rendering (white-paper style cards). Only runs when the task has
        # a RenderConfig in PromptTable; otherwise both columns stay None and the
        # normal reply is used. Parsing/rendering are in-process (no LLM/network)
        # so this adds no external round trip. Single-audience replies only - a
        # multi-audience reply is a JSON dict and has no single slide table.
        # Tab config + extracted section content. Hoisted so they are always
        # defined when the output is built, even if the block below is skipped
        # (multi-audience reply) or raises before assigning them.
        section_config = None
        section_list = None

        if isinstance(db_reply_formatted, str) and not db_reply_formatted.strip().startswith("{"):
            try:
                render_configs = get_render_configs(
                    params.get('task_type', ''), params.get('tasks', '')
                )
                # Diagnostic: pinpoint config-match vs reply-content issues.
                logging.info(
                    "[slide_render] config lookup task_type=%r tasks=%r -> "
                    "landscape=%s portrait=%s preamble=%s",
                    params.get('task_type', ''), params.get('tasks', ''),
                    bool(render_configs.get('landscape')),
                    bool(render_configs.get('portrait')),
                    bool(render_configs.get('preamble')),
                )
                # Slide parsing must see the clean reply, so render first.
                slide_renders = build_slide_renders(db_reply_formatted, render_configs)
                results['response_json_landscape'] = slide_renders.get('landscape')
                results['response_json_portrait'] = slide_renders.get('portrait')

                # Section splitting (named tabs) - config-driven via SectionConfig.
                # Fetched separately so a missing column never affects slide renders.
                # Parse the clean reply (before any preamble prepend), same as slides.
                # Content-driven: only sections whose anchors are found are emitted;
                # nothing matched -> frontend falls back to the normal reply.
                section_config = get_section_config(
                    params.get('task_type', ''), params.get('tasks', '')
                )
                section_list = build_sections(db_reply_formatted, section_config)
                if section_list:
                    results['response_section'] = json.dumps(section_list)
                    logging.info(
                        "[sections] extracted %d section(s): %s",
                        len(section_list), [s.get('key') for s in section_list],
                    )

                # Optional static intro copy, config-driven from PromptTable.
                # ResponsePreamble. When set for this Task/TileName, prepend it to
                # the start of the displayed response (edit text per card with no
                # code change). Done after slide parsing so the parser is unaffected.
                preamble = render_configs.get('preamble')
                is_followup_turn = bool(trimmed_conversation) and len(trimmed_conversation.strip()) > 0
                if preamble and not is_followup_turn:
                    db_reply_formatted = preamble + db_reply_formatted
                    results['reply_formatted'] = db_reply_formatted
                    # Keep API response consistent with DB/email by updating the
                    # single-audience formatted response used to build output.
                    if len(formatted_responses) == 1 and isinstance(formatted_responses[0], dict):
                        formatted_responses[0]['reply'] = db_reply_formatted
                    if section_list:
                        prepend_preamble_to_first_section(section_list, section_config, preamble)
                        results['response_section'] = json.dumps(section_list)
                elif preamble and is_followup_turn:
                    logging.info("[preamble] skipped on follow-up turn (chat history present)")
            except Exception as e:
                # Never let slide rendering / preamble break the main flow.
                logging.warning(f"Slide rendering skipped due to error: {e}")

        # Extract JTBD summary from first successful audience result
        for response_data in processed_results:
            jtbd = response_data.get("result", {}).get("jtbd_summary", "")
            if jtbd:
                results['jtbd_summary'] = jtbd
                break

        endtime = datetime.now(timezone.utc)

        # ════════════════════════════════════════════════════════════════════════
        # EARLY DB SAVE: Persist response immediately BEFORE follow-up generation
        # This prevents NULL responses in the backend table when timeout kills the
        # process during follow-up/similarities generation (which can take 30-60s).
        # Follow-ups and similarities will be added in a final DB update later.
        # ════════════════════════════════════════════════════════════════════════
        logging.info("Performing early DB save of main response (before follow-up generation)")
        early_save_result = _run_db_thread(
            update_ama_response,
            (params['row_key'], params['chat_session_id'], params['user_email'], results, 2),
            label="early_db_save",
            timeout=30
        )
        if not early_save_result["success"]:
            logging.error(f"Early DB save failed: {early_save_result.get('error')} - will retry in final save")

        # Generate follow-up questions using first audience's data
        # Time budget check: skip follow-up LLM call if insufficient time remains
        elapsed_so_far = time.time() - start_time_promptflow
        followup_time_budget = 60  # seconds needed for follow-up LLM + DB update + response build
        max_allowed_time = 230  # conservative gateway/APIM timeout limit
        
        if elapsed_so_far > (max_allowed_time - followup_time_budget):
            logging.warning(f"TIME BUDGET EXCEEDED for follow-up generation: {elapsed_so_far:.1f}s elapsed, only {max_allowed_time - elapsed_so_far:.1f}s remaining (need {followup_time_budget}s). Using fallback follow-ups.")
            flush_logs()
            generated_title = f"{params['task_type']} - {audiences_list[0]['audience_selected']}"
            followup_questions = [
                {"title": "Refine Response", "Question": "How can we improve this response to better address the audience needs?"},
                {"title": "Expand Details", "Question": "What additional details would strengthen this response?"},
                {"title": "Adjust Approach", "Question": "What alternative approach might resonate better with this audience?"}
            ]
            followup_llm_logs = json.dumps({"status": "skipped", "reason": "time_budget_exceeded", "elapsed_seconds": round(elapsed_so_far, 2)})
        else:
            logging.info(f"Generating follow-up questions ({elapsed_so_far:.1f}s elapsed, {max_allowed_time - elapsed_so_far:.1f}s remaining)")
            generated_title, followup_questions, followup_llm_logs = generate_followup_questions(
                query=query_with_critical_instructions,
                audiences_list=audiences_list, 
                formatted_responses=formatted_responses,
                task_type=params['task_type'],
                conversation=trimmed_conversation,
                prompt_version=params['prompt_version'],
                rag_type=execution_rag_type
            )
        # Merge followup logs into comprehensive logs (followup comes after main response)
        comprehensive_llm_logs["followup_generation"] = json.loads(followup_llm_logs) if isinstance(followup_llm_logs, str) else followup_llm_logs

        followup_questions = update_followups(followup_questions, is_multi_audience )

        results['llm_logs'] = json.dumps(comprehensive_llm_logs)
        results['followup_questions'] = followup_questions
        results['generated_title'] = generated_title

        # Generate similarities/differences for multi-audience
        similarities_differences = ""
        similarities_differences_metrics = {}
        if is_multi_audience:
            similarities_differences, similarities_differences_metrics = loop.run_until_complete(
                generate_similarities_differences(
                    query=query_with_critical_instructions,
                    responses_list=formatted_responses,
                    audiences_list=audiences_list
                )
            )
            comprehensive_llm_logs["similarities_differences"] = similarities_differences_metrics
            logging.info(f"Similarities/differences generation completed: {similarities_differences_metrics.get('comparison_success', False)}")

            results['llm_logs'] = json.dumps(comprehensive_llm_logs)
            results['response_comparison'] = similarities_differences
            results['rag_type'] = execution_rag_type

        # FINAL DB UPDATE: Add follow-ups, similarities, and comprehensive logs
        # The main response was already persisted in the early save above,
        # so even if this fails or times out, the user still sees the response.
        _run_db_thread(
            update_ama_response,
            (params['row_key'], params['chat_session_id'], params['user_email'], results, 1),
            label="final_db_save",
            timeout=30
        )

        # Build new response output
        # is_followup=True if user has previous conversation (asking follow-up question)
        output = _build_new_response_output(
            responses=formatted_responses,
            followup_questions=followup_questions,
            row_key=params['row_key'],
            chat_session_id=params['chat_session_id'],
            similarities_differences=similarities_differences,
            is_followup=bool(trimmed_conversation) and len(trimmed_conversation.strip()) > 0,
            slide_renders=build_slide_payload(
                results.get('response_json_landscape'),
                results.get('response_json_portrait')
            ),
            tab_config=section_config,
            section_items=section_list,
            form_values=params.get('form_values')
        )
        
        # Get audience names for email
        audience_names = ";".join([aud['audience_selected'] for aud in audiences_list])
        
        output['status'] = [i.get('status') for i in formatted_responses]
        output['status_percentage'] = round(sum([1 if status == "success" else 0 for status in output['status']])/len(output['status']),2) if len(output['status']) > 0 else 0
        elapsed_time_promptflow = time.time() - start_time_promptflow
        output["latency"] = round(elapsed_time_promptflow, 2)
        output['test_num'] = test_num
        output['llm_logs'] = comprehensive_llm_logs

        logging.info(f"Status : {output['status']}; Percentage : {output['status_percentage']}; Latency: {output['latency']}")

        email_enabled_for_card = is_email_notification_enabled(
            params.get('task_type', ''),
            params.get('tasks', '')
        )
        
        if not test_flag and has_valid_response(formatted_responses) and email_enabled_for_card:
            # Send email only if at least one raw LLM response_text is valid and card allows notifications.
            email_thread = threading.Thread(
                target=send_email,
                args=(params['user_email'], params['user_name'], params['query'], audience_names,
                    starttime, endtime, db_reply_formatted, params['no_of_iterations'], 
                    similarities_differences)
            )
            email_thread.start()
        elif not test_flag and not email_enabled_for_card:
            logging.info(
                f"[EMAIL SKIPPED] EmailNotificationEnabled=0 for "
                f"task_type='{params.get('task_type', '')}', tasks='{params.get('tasks', '')}'."
            )
        elif not test_flag:
            invalid_responses = [r.get('reply_unformatted', 'None')[:50] for r in formatted_responses]
            logging.warning(f"[EMAIL SKIPPED] All response_text values are None or invalid (raw samples: {invalid_responses}), not sending email to {params['user_email']}")

        return output, 200

    except Exception as e:
        # Sanitize error details for metrics while still logging full traceback
        exc_type = type(e)
        module = exc_type.__module__
        qualname = exc_type.__qualname__
        if module == "builtins":
            error_details = f"Error in promptflow: {qualname}: {e}"
        else:
            error_details = f"Error in promptflow: {module}.{qualname}: {e}"
        logging.exception(error_details, exc_info=True)

        # Build error response in new format
        error_responses = []
        if 'audiences_list' in locals() and params.get('audiences_list'):
            for audience in params['audiences_list']:
                error_responses.append({
                    "audience_row_key": audience.get('audience_row_key', ''),
                    "audience_id": audience.get('audience_id', ''),
                    "audience_selected": audience.get('audience_selected', ''),
                    "reply": "<p class='bot-response-paragraph'>Please try again!</p>",
                    "reply_unformatted": "Please try again!",
                    "llm_url": "",
                    "llm_error_message": str(e)
                })
                results['rag_type'] = execution_rag_type

            # Update response SYNCHRONOUSLY to ensure DB saves before returning
            # CRITICAL: In error scenarios, we MUST save the error state to database
            _run_db_thread(
                update_ama_response,
                (params['row_key'], params['chat_session_id'], params['user_email'], results, 0),
                label="error_db_save",
                timeout=30
            )
                
        else:
            # Fallback if params not available
            error_responses.append({
                "audience_row_key": "",
                "audience_id": "",
                "audience_selected": "",
                "reply": "<p class='bot-response-paragraph'>Please try again!</p>",
                "reply_unformatted": "Please try again!",
                "llm_url": "",
                "llm_error_message": str(e)
            })

        error_output = _build_new_response_output(
            responses=error_responses,
            followup_questions=[{"title": "", "Question": ""}] * 3,
            row_key=params.get('row_key', '') if 'params' in locals() else '',
            chat_session_id=params.get('chat_session_id', '') if 'params' in locals() else '',
            similarities_differences="",
            is_followup=bool(trimmed_conversation) and len(trimmed_conversation.strip()) > 0 if 'trimmed_conversation' in locals() else False
        )

        if 'params' in locals() and params.get('row_key'):
            results['llm_error_message'] = json.dumps({"error": str(e)})
            # Update response SYNCHRONOUSLY to ensure error is saved to database
            # CRITICAL: Must wait for database update before returning
            _run_db_thread(
                update_ama_response,
                (params['row_key'], params['chat_session_id'], params['user_email'], results, 0),
                label="final_error_db_save",
                timeout=30
            )

        error_output['status'] = ['Exception - failure']
        error_output['status_percentage'] = 0
        elapsed_time_promptflow = time.time() - start_time_promptflow
        error_output["latency"] = round(elapsed_time_promptflow, 2)
        error_output['test_num'] = test_num
        error_output['llm_logs'] = comprehensive_llm_logs

        logging.info(f"Status : {error_output['status']}; Percentage : {error_output['status_percentage']}; Latency: {error_output['latency']}")

        return error_output, 500
