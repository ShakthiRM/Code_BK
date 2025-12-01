================================================================================
                    PROMPTFLOW FUNCTION - DETAILED FLOWCHART
================================================================================

START
  |
  |--- INPUT: HTTP Request with JSON body
  |    {query, audiences_list, chat_session_id, user_email, task_type, ...}
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ STEP 1: Extract & Validate Parameters                                      │
│ Function: extract_and_validate_parameters(req)                             │
│                                                                              │
│ INPUT:  HTTP request object                                                │
│ OUTPUT: params dictionary with all validated fields                        │
│         {row_key, query, audiences_list, chat_session_id, user_email,     │
│          user_name, task_type, prompt_version, ...}                       │
│                                                                              │
│ Validates: Required fields present, audience count (1-2), email format    │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  |--- If validation fails → Return ERROR 400 (Invalid Input)
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ STEP 2: Prepare Query                                                       │
│ Function: prepare_query(query, task_type, params)                           │
│                                                                              │
│ INPUT:  query string, task_type, params dict                               │
│ OUTPUT: expanded_query with task instructions added                        │
│                                                                              │
│ Actions: - Retrieve task_critical_instructions from database              │
│          - Append instructions to query                                    │
│          - Add blog/image content if applicable                            │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ STEP 3: Build Chat History                                                 │
│ Function: build_chat_history(chat_session_id, user_email, task_type, ...)  │
│                                                                              │
│ INPUT:  chat_session_id, user_email, task_type, blog_id, image_id         │
│ OUTPUT: chat_history list with previous conversation messages             │
│                                                                              │
│ Returns: List of {speaker, message, outputs} objects from database        │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ STEP 4: Format Conversation History                                        │
│ Function: format_conversation(history=chat_history)                        │
│                                                                              │
│ INPUT:  chat_history list                                                  │
│ OUTPUT: (formatted_conversation, trimmed_conversation)                     │
│         - Trimmed to stay within token limits                              │
│         - Formatted for AI context window                                  │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ STEP 5: Save Initial Request to Database                                   │
│ Function: insert_initial_response(task_type, params, trimmed_conversation) │
│                                                                              │
│ INPUT:  task_type, params dict, trimmed conversation                       │
│ OUTPUT: Database record created with status='WIP'                          │
│                                                                              │
│ Stored: user_email, query, audience_row_key, status, timestamp, etc.      │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ STEP 6: Check Request Type                                                 │
│ Function: is_multi_audience_request(params)                                │
│                                                                              │
│ INPUT:  params dict with audiences_list                                    │
│ OUTPUT: Boolean flag (is_multi_audience)                                   │
│                                                                              │
│ Decision: Count audiences in audiences_list                               │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  +─────────────────────────────────────────┬────────────────────────────────+
  |                                         |                                |
  V                                         V                                V
SINGLE AUDIENCE                    MULTI-AUDIENCE &                   MULTI-AUDIENCE &
(1 audience)                       NOT Unified                        Unified Message
                                   (2 audiences)                      (2 audiences)
|                                  |                                  |
|                                  |                                  |
V                                  V                                  V

═══════════════════════════════════════════════════════════════════════════════
PATH A: SINGLE AUDIENCE (1 audience selected)
═══════════════════════════════════════════════════════════════════════════════

┌─────────────────────────────────────────────────────────────────────────────┐
│ A1: Run Marketing Message RAG for Single Audience                          │
│ Function: run_marketingMessagesRAGSimple(audience_row_key, query, ...)     │
│                                                                              │
│ INPUT:  audience_row_key, query, conversation, no_of_iterations,          │
│         prompt_version, task_type                                          │
│                                                                              │
│ INTERNAL FUNCTIONS CALLED:                                                 │
│  - get_persona_details(audience_row_key)                                  │
│    OUTPUT: {index_name, metadata_string, persona_odata_filter,             │
│             audience_name, audience_description_frontend, etc.}            │
│                                                                              │
│  - initialize_prompt_simplify(audience_name, conversation, ...)           │
│    OUTPUT: qa_prompt (prompt template for AI)                              │
│                                                                              │
│  - _run_parallel_queries(index, metadata, query, iterations, ...)         │
│    OUTPUT: {responses_list, all_metrics, error_message}                   │
│                                                                              │
│  - apply_brand_guidelines(response_text)                                  │
│    OUTPUT: {refined_text, brand_guidelines_metrics}                        │
│                                                                              │
│ OUTPUT: {reply: formatted_response, llm_logs: metrics, ...}               │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ A2: Format Response                                                         │
│ Function: format_reply(response_text)                                      │
│           replace_format_reply(formatted_text)                             │
│                                                                              │
│ INPUT:  response_text from AI                                              │
│ OUTPUT: HTML formatted response with CSS classes                           │
│                                                                              │
│ Actions: - Clean markdown syntax                                           │
│          - Convert to HTML                                                 │
│          - Add CSS styling classes                                         │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ A3: Generate Follow-Up Questions                                           │
│ Function: generate_followup_questions(query, audiences_list,               │
│           formatted_responses, task_type, conversation, prompt_version)    │
│                                                                              │
│ INPUT:  query, audiences_list, formatted_responses, task_type,             │
│         conversation, prompt_version                                       │
│                                                                              │
│ OUTPUT: {generated_title, followup_questions[3], followup_llm_logs}       │
│         - Always returns 3 follow-up questions                             │
│         - Generates title for chat breadcrumb                              │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ A4: Update Database with Response                                          │
│ Function: update_ama_response(row_key, chat_session_id, user_email,        │
│           results, status_flag=1)                                          │
│                                                                              │
│ INPUT:  row_key, chat_session_id, user_email, results dict,                │
│         status_flag (1=DONE, 0=FAILED)                                     │
│                                                                              │
│ UPDATES: reply_unformatted, reply_formatted, llm_logs, followup_questions, │
│          generated_title, response_comparison, end_time, status            │
│                                                                              │
│ ALSO CALLS: upsert_prompt_title(chat_session_id, user_email, title)       │
│                                                                              │
│ OUTPUT: Database records updated                                           │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ A5: Build Output Response                                                  │
│ Function: _build_new_response_output(responses, followup_questions,         │
│           row_key, chat_session_id, similarities_differences)              │
│                                                                              │
│ INPUT:  responses list, followup_questions, row_key, chat_session_id       │
│ OUTPUT: {row_key, chat_session_id, responses, followup_questions,          │
│          similarities_differences, status, latency, llm_logs}              │
│                                                                              │
│ Adds: Responsible AI disclaimer to responses                               │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ A6: Send Email Notification (Async - Non-blocking)                         │
│ Function: send_email(user_email, user_name, query, audience_names,         │
│           starttime, endtime, response, iterations, comparison)            │
│                                                                              │
│ INPUT:  user_email, user_name, query, audiences, times, response          │
│ OUTPUT: Email sent to user (background thread)                             │
│                                                                              │
│ Includes: Query, audiences, response summary, completion time             │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ A7: Return Final Output                                                     │
│ OUTPUT: HTTP 200 with JSON response                                        │
│ {                                                                            │
│   "status": "success",                                                      │
│   "responses": [{audience, reply, reply_unformatted, ...}],               │
│   "followup_questions": [3 questions],                                     │
│   "generated_title": "Session Title",                                      │
│   "latency": 25.4 seconds,                                                 │
│   "llm_logs": {comprehensive metrics}                                      │
│ }                                                                            │
└─────────────────────────────────────────────────────────────────────────────┘


═══════════════════════════════════════════════════════════════════════════════
PATH B: MULTI-AUDIENCE (2 audiences, NOT unified)
═══════════════════════════════════════════════════════════════════════════════

┌─────────────────────────────────────────────────────────────────────────────┐
│ B1: Run Parallel Queries for Each Audience                                 │
│ Function: run_multi_audience_queries(audiences_list, query, conversation,  │
│           no_of_iterations, prompt_version)                                │
│                                                                              │
│ INPUT:  audiences_list [2 audiences], query, conversation,                 │
│         no_of_iterations, prompt_version                                   │
│                                                                              │
│ INTERNAL FUNCTIONS (run in parallel):                                      │
│  For each audience:                                                         │
│  - run_marketingMessagesRAGSimple(audience_row_key, ...)                   │
│    OUTPUT: response for that audience                                       │
│                                                                              │
│ OUTPUT: {processed_results: [response_A, response_B], error_message: ""}   │
│         - Both responses generated simultaneously                           │
│         - Faster than sequential                                            │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ B2: Format Multi-Audience Responses                                        │
│ Function: format_multi_audience_responses(processed_results,               │
│           is_multi_audience=True)                                          │
│                                                                              │
│ INPUT:  processed_results list, is_multi_audience flag                     │
│ OUTPUT: formatted_responses list with both responses formatted             │
│                                                                              │
│ For each response:                                                           │
│  - format_reply(response)                                                   │
│  - replace_format_reply(formatted)                                         │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ B3: Generate Similarities & Differences                                    │
│ Function: generate_similarities_differences(query, responses_list,         │
│           audiences_list)                                                  │
│                                                                              │
│ INPUT:  query, formatted_responses, audiences_list                         │
│ OUTPUT: {similarities_differences_html, metrics}                            │
│         - Comparison table showing similarities/differences                 │
│         - Side-by-side analysis                                             │
│                                                                              │
│ Returns: HTML formatted comparison with CSS classes                        │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ B4: Generate Follow-Up Questions                                           │
│ Function: generate_followup_questions(query, audiences_list,               │
│           formatted_responses, task_type, conversation, prompt_version)    │
│                                                                              │
│ INPUT:  query, audiences_list [2], formatted_responses, task_type          │
│ OUTPUT: {generated_title, followup_questions[3], followup_llm_logs}       │
│                                                                              │
│ ALSO CALLS: update_followups(followup_questions, is_multi_audience=True)  │
│             - Updates follow-ups based on multi-audience context           │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ B5: Update Database with All Results                                       │
│ Function: update_ama_response(row_key, chat_session_id, user_email,        │
│           results, status_flag=1)                                          │
│                                                                              │
│ INPUT:  row_key, chat_session_id, user_email, results containing           │
│         both responses, comparison, followup_questions                     │
│                                                                              │
│ UPDATES: - reply_formatted (JSON with both responses)                      │
│          - reply_unformatted (JSON with both unformatted)                  │
│          - response_comparison (HTML comparison table)                     │
│          - followup_questions (all 3)                                      │
│          - generated_title                                                 │
│          - llm_logs (comprehensive metrics)                                │
│          - status = 'DONE'                                                 │
│                                                                              │
│ ALSO CALLS: upsert_prompt_title(chat_session_id, user_email, title)       │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ B6: Build Output Response                                                  │
│ Function: _build_new_response_output(formatted_responses, followup_questions,
│           row_key, chat_session_id, similarities_differences_html)         │
│                                                                              │
│ INPUT:  responses [2], followup_questions, row_key, chat_session_id,       │
│         similarities_differences HTML                                      │
│                                                                              │
│ OUTPUT: {row_key, chat_session_id, responses [2],                          │
│         followup_questions [3], similarities_differences, status,          │
│         status_percentage, latency, llm_logs}                              │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ B7: Send Email Notification (Async)                                        │
│ Function: send_email(user_email, user_name, query, audience_names,         │
│           starttime, endtime, responses_formatted, iterations,             │
│           similarities_differences)                                        │
│                                                                              │
│ OUTPUT: Email sent to user with all outputs                                │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ B8: Return Final Output                                                     │
│ OUTPUT: HTTP 200 with JSON                                                 │
│ {                                                                            │
│   "status": "success",                                                      │
│   "responses": [{audience_A_response}, {audience_B_response}],             │
│   "followup_questions": [3 questions],                                     │
│   "similarities_differences": "<table>...</table>",                        │
│   "generated_title": "Session Title",                                      │
│   "latency": 35.2 seconds,                                                 │
│   "llm_logs": {comprehensive metrics}                                      │
│ }                                                                            │
└─────────────────────────────────────────────────────────────────────────────┘


═══════════════════════════════════════════════════════════════════════════════
PATH C: UNIFIED MESSAGE (2 audiences, unified flag = 1)
═══════════════════════════════════════════════════════════════════════════════

┌─────────────────────────────────────────────────────────────────────────────┐
│ C1: Find Previous Multi-Audience Response                                  │
│ Function: (internal search in chat_history)                                │
│                                                                              │
│ INPUT:  chat_history list                                                  │
│ OUTPUT: previous_response object or NULL                                   │
│                                                                              │
│ Search: Iterate through chat_history in REVERSE order                      │
│         Find first item with 'outputs' key                                 │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  |--- DECISION: Previous Response Found?
  |
  +────────────────────┬
  |                    |                            
  V                    V                            
 YES                   NO
  |                    |
  |                    └──> FALLBACK to PATH B (Multi-Audience)
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C2: Parse Previous Audience Responses                                      │
│                                                                              │
│ INPUT:  previous_response object                                           │
│ OUTPUT: audience_1_response, audience_2_response (strings)                 │
│                                                                              │
│ TRY:  Parse as JSON (if responses stored as JSON)                          │
│       audience_1_response = response_json[audience_1_key]                  │
│       audience_2_response = response_json[audience_2_key]                  │
│                                                                              │
│ CATCH: If JSON parsing fails                                               │
│        Use previous_response['reply'] for both (fallback)                  │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C3: Get Persona/Brand Details for Both Audiences                           │
│ Function: get_persona_details(audience_1_key)                              │
│           get_persona_details(audience_2_key)                              │
│                                                                              │
│ INPUT:  audience_1_key, audience_2_key                                     │
│ OUTPUT: {persona_entity, index_name, metadata_string, persona_odata_filter,
│          audience_name, audience_description_frontend,                     │
│          audience_description_backend}                                     │
│                                                                              │
│ Returns: Personality/tone for each audience                                │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C4: Generate Unified Message                                               │
│ Function: generate_unified_message(query, audience_1_key, audience_2_key,  │
│           audience_1_name, audience_2_name, audience_1_response,          │
│           audience_2_response, audience_1_description_frontend,            │
│           audience_2_description_frontend, prompt_version)                 │
│                                                                              │
│ INPUT:  Both audiences' keys, names, responses, descriptions,              │
│         prompt version                                                     │
│                                                                              │
│ OUTPUT: {unified_response, unified_metrics}                                │
│         - Single message addressing both audiences                         │
│         - Blended tone                                                      │
│         - LLM metrics (latency, tokens, endpoint)                          │
│                                                                              │
│ INTERNAL: Calls LLM with special prompt to create unified message          │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C5: Format Unified Response                                                │
│ Function: format_reply(unified_response)                                   │
│           replace_format_reply(formatted)                                  │
│                                                                              │
│ INPUT:  unified_response from C4                                           │
│ OUTPUT: HTML formatted unified response                                    │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C6: Generate Follow-Up Questions for Unified Message                       │
│ Function: generate_followup_questions_unified(query, unified_response,     │
│           task_type, unified_audience_names)                               │
│                                                                              │
│ INPUT:  query, unified_response, task_type,                                │
│         unified_audience_names (e.g., "Audience A;Audience B")             │
│                                                                              │
│ OUTPUT: {generated_title, followup_questions[3], followup_llm_logs}       │
│         - Follow-ups tailored to unified context                           │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C7: Update Database with Unified Result                                    │
│ Function: update_ama_response(row_key, chat_session_id, user_email,        │
│           results, status_flag=1)                                          │
│                                                                              │
│ INPUT:  row_key, chat_session_id, user_email, results with unified         │
│         response, followup_questions                                       │
│                                                                              │
│ UPDATES: - reply_formatted (unified HTML)                                  │
│          - reply_unformatted (unified plain text)                          │
│          - audience_row_key (semicolon-separated: A1;A2)                   │
│          - audience_selected (semicolon-separated: AudA;AudB)              │
│          - followup_questions [3]                                          │
│          - generated_title                                                 │
│          - response_comparison = NULL (no comparison for unified)          │
│          - status = 'DONE'                                                 │
│                                                                              │
│ ALSO CALLS: upsert_prompt_title(chat_session_id, user_email, title)       │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C8: Build Output Response                                                  │
│ Function: _build_new_response_output([unified_response], followup_questions,
│           row_key, chat_session_id, similarities_differences="")           │
│                                                                              │
│ INPUT:  unified_response (as single-item list), followup_questions,        │
│         row_key, chat_session_id, empty similarities_differences           │
│                                                                              │
│ OUTPUT: {row_key, chat_session_id, responses: [unified_response],         │
│         followup_questions [3], similarities_differences: "",              │
│         status, status_percentage, latency, llm_logs}                      │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C9: Send Email Notification (Async)                                        │
│ Function: send_email(user_email, user_name, query,                         │
│           unified_audience_names, starttime, endtime,                      │
│           formatted_unified, iterations, "")                               │
│                                                                              │
│ OUTPUT: Email sent to user with unified response                           │
└─────────────────────────────────────────────────────────────────────────────┘
  |
  V
┌─────────────────────────────────────────────────────────────────────────────┐
│ C10: Return Final Output                                                    │
│ OUTPUT: HTTP 200 with JSON                                                 │
│ {                                                                            │
│   "status": "success",                                                      │
│   "responses": [{unified_response}],  # Single response!                   │
│   "followup_questions": [3 questions],                                     │
│   "similarities_differences": "",  # Empty for unified                     │
│   "generated_title": "Session Title",                                      │
│   "latency": 40.5 seconds,                                                 │
│   "llm_logs": {comprehensive metrics}                                      │
│ }                                                                            │
└─────────────────────────────────────────────────────────────────────────────┘


═══════════════════════════════════════════════════════════════════════════════
ERROR HANDLING PATHS
═══════════════════════════════════════════════════════════════════════════════

ERROR PATH 1: Validation Fails
  INPUT ERROR → extract_and_validate_parameters() throws exception
  ACTION: Return HTTP 400
  OUTPUT: {"error": "Missing required field: query"}

ERROR PATH 2: Unified Message - Previous Response Not Found (C1)
  CONDITION: chat_history search returns NULL
  ACTION: Automatically fallback to PATH B (Multi-Audience)
  OUTPUT: Two separate responses instead of unified

ERROR PATH 3: LLM Call Fails (in any RAG query)
  ACTION: Retry up to 3 times with exponential backoff
          - Attempt 1 fails → wait 2 seconds → retry
          - Attempt 2 fails → wait 5 seconds → retry
          - Attempt 3 fails → return error response
  OUTPUT: HTTP 500 with error message

ERROR PATH 4: Comparison Generation Fails (B3)
  ACTION: Skip comparison, continue with other steps
  OUTPUT: Individual responses returned (without comparison table)

ERROR PATH 5: General Exception
  ACTION: Catch in outer try-except
          Log error details
          Update database with status='FAILED'
          Return error response
  OUTPUT: HTTP 500 with error details


═══════════════════════════════════════════════════════════════════════════════
SUMMARY TABLE: INPUTS & OUTPUTS BY PATH
═══════════════════════════════════════════════════════════════════════════════

PATH A (SINGLE AUDIENCE):
├─ INPUT:  1 audience, query
├─ PROCESS: Run AI once, format, generate follow-ups
├─ OUTPUT: 1 response + 3 follow-up questions
└─ TIME: 15-30 seconds

PATH B (MULTI-AUDIENCE):
├─ INPUT:  2 audiences, query
├─ PROCESS: Run AI twice (parallel), format both, compare, generate follow-ups
├─ OUTPUT: 2 responses + comparison table + 3 follow-up questions
└─ TIME: 20-45 seconds

PATH C (UNIFIED MESSAGE):
├─ INPUT:  2 audiences, query, unified_flag=1, previous responses in history
├─ PROCESS: Find previous response, blend into unified, format, generate follow-ups
├─ OUTPUT: 1 unified response + 3 follow-up questions (no comparison)
└─ TIME: 25-50 seconds


================================================================================
                              END OF FLOWCHART
================================================================================