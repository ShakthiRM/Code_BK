
from utils.utils_connections import get_sql_connection
import logging
import os
from datetime import datetime, timezone
from typing import List, Dict, Optional
from utils.utils_openai import get_task_config
import json
from utils.utils_disclaimer import add_responsible_ai_disclaimer, add_disclaimer_to_similarities_differences
from utils.utils_sections import build_tabs
from utils.utils_response_audience_title import split_semicolon_values, build_audience_title, should_store_audience_title

"""
Utils Database Module
=====================

This module provides database operations for the AI Messaging Assistant.

Overview:
    - Manages CRUD operations for chat responses in Azure SQL Database
    - Handles prompt history and session management
    - Supports impact tracker functionality for usage metrics
    - Provides standardized response builders for API outputs

Functions:
    - get_persona_details: Retrieve persona configuration from database
    - get_impact_tracker_tasks: Get user's impact tracker tasks
    - get_ama_usage: Get AMA usage summary statistics
    - get_impact_leadership: Get leadership leaderboard data
    - get_unique_ama_users: Get unique AMA users for mailing
    - get_table_entities: Execute SQL query and return results as dicts
    - update_response_failed: Update response status to failed
    - insert_initial_response: Insert initial WIP response record
    - update_ama_response: Update response with results and followups
    - update_followup_error: Update database on followup generation failure
    - update_followup_questions: Update followup questions separately
    - upsert_prompt_title: Insert or update prompt history title
    - update_impact_tracker: Submit impact tracker entries
    - snooze_impact_tracker: Snooze impact form for user
    - _build_response_output: Build standardized API response
    - _build_new_response_output: Build multi-audience response output
    - get_prompt_history: Get full chat history for a session
    - get_share_session_history: Get shared session history
    - get_task_critical_instructions: Get critical instructions for task type

Dependencies:
    - utils_connections: SQL connection management
    - utils_openai: Task configuration
    - utils_disclaimer: Responsible AI disclaimers
"""

db_schema = os.getenv("ama_db_schema", "staging")

GAI_Responses= os.getenv("GAI_Responses", "GAI_Responses")
PromptHistoryTitle = os.getenv("PromptHistoryTitle", "PromptHistoryTitle")
PersonaListGet=os.getenv("PersonaListGet", "PersonaListGet")
DEFAULT_PARTITION_KEY = os.getenv("DEFAULT_PARTITION_KEY", "c837d785-89ac-51d0-a16e-27c9b2d7u3e0")
PromptTable=os.getenv("PromptTable","PromptTable")
ShareChatSessionMapping=os.getenv("ShareChatSessionMapping","ShareChatSessionMapping")


def _normalize_json_value(value):
    """Serialize dict/list payloads before storing them in SQL."""
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return value


def get_persona_details(persona_row_key):
    """
    Retrieve persona configuration details from the database.

    Args:
        persona_row_key (str): Unique row key for the persona.

    Returns:
        dict: Persona entity dictionary, or None if not found.
    """
    query = f"SELECT * FROM {PersonaListGet} WHERE RowKey = ?"
    result = get_table_entities(query, [persona_row_key])

    if result:
        return result[0]
    else:
        return None
    

def get_impact_tracker_tasks(user_email):
    """
    Get impact tracker tasks for a specific user.

    Args:
        user_email (str): Email address of the user.

    Returns:
        list: List of task dictionaries for the user.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    
    sql_query = f"EXEC {db_schema}.GetAMAUserTasks ?"

    logging.info(f"Executing {sql_query} for user_email: {user_email}")
    cursor.execute(sql_query, (user_email,))

        
    rows = cursor.fetchall()
    column_names = [column[0] for column in cursor.description]
        

    data = [dict(zip(column_names, row)) for row in rows]

    if cursor:
            cursor.close()
    if conn:
        conn.close()

    return data


def get_impact_submission_summary(user_email):
    """
    Get impact submission summary for a specific user.

    Args:
        user_email (str): Email address of the user.

    Returns:
        list: List of summary dictionaries for the user.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    sql_query = f"EXEC {db_schema}.spGetImpactTasksSummary ?"

    logging.info(f"Executing {sql_query} for user_email: {user_email}")
    cursor.execute(sql_query, (user_email,))

    rows = cursor.fetchall()
    column_names = [column[0] for column in cursor.description]

    data = [dict(zip(column_names, row)) for row in rows]

    if cursor:
        cursor.close()
    if conn:
        conn.close()

    return data


def get_ama_usage():
    """
    Get AMA usage summary statistics.

    Args:
        None

    Returns:
        list: List of usage summary dictionaries with datetime values as ISO strings.

    Raises:
        Exception: If database query fails.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    
    sql_query = f"EXEC {db_schema}.GetAMAUsageSummary"

    logging.info(f"Executing {sql_query}")
    
    try:
        cursor.execute(sql_query)
        
        rows = cursor.fetchall()
        column_names = [column[0] for column in cursor.description]
        
        # Convert rows to dictionaries, handling datetime objects
        data = []
        for row in rows:
            row_dict = {}
            for col_name, value in zip(column_names, row):
                # Convert datetime objects to strings to avoid ODBC type issues
                if hasattr(value, 'isoformat'):  # datetime object
                    row_dict[col_name] = value.isoformat()
                else:
                    row_dict[col_name] = value
            data.append(row_dict)
        
        return data
        
    except Exception as e:
        logging.error(f"Error executing {sql_query}: {e}")
        raise e
    
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def get_impact_leadership():
    """
    Get AMA leadership leaderboard data.

    Args:
        None

    Returns:
        list: List of leader dictionaries with ranking data.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    sql_query = f"EXEC {db_schema}.GetAMALeaders"

    logging.info(f"{sql_query}")
    cursor.execute(sql_query)

        
    rows = cursor.fetchall()
    column_names = [column[0] for column in cursor.description]
        

    data = [dict(zip(column_names, row)) for row in rows]

    if cursor:
            cursor.close()
    if conn:
        conn.close()

    return data


def get_unique_ama_users():
    """
    Get list of unique AMA users for email notifications.

    Args:
        None

    Returns:
        list: List of user dictionaries with email information.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()
    
    query = f"EXEC {db_schema}.[GetAMAUsersForMail]" 

    cursor.execute(query)
    rows = cursor.fetchall()

    column_names = [column[0] for column in cursor.description]

    data = [dict(zip(column_names, row)) for row in rows]

    return data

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


def get_previous_rag_type(chat_session_id, user_email):
    """
    Retrieve the most recent non-empty RAG_TYPE for a chat session.
    Used by unified message generation to inherit RAG_TYPE from the prior multi-audience turn.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"SELECT TOP 1 RAG_TYPE FROM {GAI_Responses} "
            f"WHERE ChatSessionID = ? AND user_email = ? AND RAG_TYPE IS NOT NULL AND RAG_TYPE != '' "
            f"ORDER BY start_time DESC",
            (chat_session_id, user_email)
        )
        row = cursor.fetchone()
        return row[0] if row else ""
    except Exception as e:
        logging.warning(f"Could not fetch previous RAG_TYPE: {e}")
        return ""
    finally:
        cursor.close()
        conn.close()


def update_response_failed(response_unformatted, retriever_type, rag_type, aoai_endpoint, llm_error, no_of_iterations, row_key):
    """
    Update a response record to FAILED status in the database.

    Args:
        response_unformatted (str): Unformatted error response text.
        retriever_type (str): Type of retriever used.
        aoai_endpoint (str): Azure OpenAI endpoint URL.
        llm_error (str): Error message from LLM.
        no_of_iterations (int): Number of iterations attempted.
        row_key (str): Database row key identifier.

    Returns:
        None
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    update_failed = f"""
        UPDATE {GAI_Responses}
        SET
            reply_unformatted = ?,
            reply_formatted = ?,
            status = 'FAILED',
            end_time = ?,
            retriever_final = ?,
            RAG_TYPE = ?,
            no_of_iterations = ?,
            llm_url = ?,
            llm_logs = ?
        WHERE RowKey = ?
    """

    cursor.execute(update_failed, (
        response_unformatted,
        response_unformatted,
        datetime.now(timezone.utc),
        retriever_type,
        rag_type,
        no_of_iterations,
        aoai_endpoint,
        llm_error,
        row_key
    ))
    conn.commit()

    cursor.close()
    conn.close()

def insert_initial_response(task_type, params, trimmed_conversation, instance_id=None):
    """
    Insert initial WIP response record into the database.

    Args:
        task_type (str): Type of task (e.g., "Blog Review & Refine", "Image").
        params (dict): Request parameters including audiences, user info, query.
        trimmed_conversation (str): Trimmed conversation history.
        instance_id (str, optional): Durable Functions orchestration instance ID.

    Returns:
        None
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    # Extract audience info from audiences_list
    audiences_list = params.get('audiences_list', [])
    
    # Concatenate audience data for database storage (backward compatibility)
    audience_row_keys = ";".join([aud.get('audience_row_key', '') for aud in audiences_list])
    audience_selected_names = ";".join([aud.get('audience_selected', '') for aud in audiences_list])
    audience_ids = ";".join([aud.get('audience_id', '') for aud in audiences_list])

    base_fields = [
        "Partitionkey", "RowKey", "ChatSessionID", "user_email", "model_selected", "audience_row_key",
        "query", "conversation", "search_intents", "current_msg_intent",
        "start_time", "status", "feedback", "task_type", "audience_selected", "tasks", "audience_id", "instance_id"
    ]

    model_selected, _ = get_task_config(task='response')

    base_values = [
        DEFAULT_PARTITION_KEY, params['row_key'], params['chat_session_id'], params['user_email'],
        params.get('model_selected', model_selected), audience_row_keys, params['query'], trimmed_conversation,
        '', '', datetime.now(timezone.utc), 'WIP', params['feedback'], params['task_type'],
        audience_selected_names, params['tasks'], audience_ids, instance_id
    ]

    prompt_id = params.get('prompt_id')
    form_values = _normalize_json_value(params.get('form_values'))

    if prompt_id is not None:
        base_fields.append("prompt_id")
        base_values.append(prompt_id)

    if form_values is not None:
        base_fields.append("form_values")
        base_values.append(form_values)

    if task_type == "Blog Review & Refine" and params.get('blog_id'):
        base_fields.append("blog_id")
        base_values.append(params['blog_id'])
    elif task_type == "Image" and params.get('image_id'):
        base_fields.append("image_id")
        img_id = ",".join(params['image_id']) if isinstance(params['image_id'], list) else params['image_id']
        base_values.append(img_id)

    placeholders = ', '.join(['?' for _ in base_values])
    fields_str = ', '.join(base_fields)

    # MERGE/UPSERT: handles both sync path (no pre-existing row) and
    # async Submit/Status path (row pre-created by insert_submit_row)
    # When instance_id is None (sync path), exclude it from the UPDATE
    # so we never overwrite the value already stored by insert_submit_row.
    skip_on_update = {'RowKey'}
    if instance_id is None:
        skip_on_update.add('instance_id')
    update_fields = [f for f in base_fields if f not in skip_on_update]
    update_sets = ', '.join([f'{field} = ?' for field in update_fields])
    update_values = [v for f, v in zip(base_fields, base_values) if f not in skip_on_update]

    merge_query = f"""
        MERGE INTO {GAI_Responses} WITH (HOLDLOCK) AS target
        USING (SELECT ? AS RowKey) AS source
        ON target.RowKey = source.RowKey
        WHEN MATCHED THEN
            UPDATE SET {update_sets}
        WHEN NOT MATCHED THEN
            INSERT ({fields_str})
            VALUES ({placeholders});
    """

    merge_params = [params['row_key']] + update_values + list(base_values)
    cursor.execute(merge_query, tuple(merge_params))
    conn.commit()

    cursor.close()
    conn.close()

def insert_submit_row(row_key, chat_session_id, user_email, instance_id, task_type, query, prompt_id=None, form_values=None):
    """
    Insert a minimal ACCEPTED row when a submit request is received.
    Creates the row before the durable orchestration runs so the status
    endpoint can find the job immediately.

    Args:
        row_key (str): Unique row key for this request.
        chat_session_id (str): Chat session identifier.
        user_email (str): User email address.
        instance_id (str): Durable Functions orchestration instance ID.
        task_type (str): Type of task.
        query (str): User's query text.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()
    try:
        insert_fields = [
            "Partitionkey", "RowKey", "ChatSessionID", "user_email",
            "instance_id", "status", "start_time", "task_type", "query"
        ]
        insert_values = [
            DEFAULT_PARTITION_KEY, row_key, chat_session_id, user_email,
            instance_id, 'ACCEPTED', datetime.now(timezone.utc), task_type, query
        ]

        if prompt_id is not None:
            insert_fields.append("prompt_id")
            insert_values.append(prompt_id)

        form_values = _normalize_json_value(form_values)
        if form_values is not None:
            insert_fields.append("form_values")
            insert_values.append(form_values)

        placeholders = ', '.join(['?' for _ in insert_values])
        fields_str = ', '.join(insert_fields)

        merge_query = f"""
            MERGE {GAI_Responses} AS target
            USING (SELECT ? AS RowKey) AS source
            ON target.RowKey = source.RowKey
            WHEN NOT MATCHED THEN
                INSERT ({fields_str})
                VALUES ({placeholders});
        """
        cursor.execute(merge_query, (row_key, *insert_values))
        conn.commit()
    finally:
        cursor.close()
        conn.close()


def get_job_status(chat_session_id, row_key):
    """
    Look up the instance_id and current status for a submitted job.

    Args:
        chat_session_id (str): Chat session identifier.
        row_key (str): Database row key identifier.

    Returns:
        dict: {"instance_id": str, "status": str} or None if not found.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"SELECT instance_id, status FROM {GAI_Responses} "
            f"WHERE ChatSessionID = ? AND RowKey = ?",
            (chat_session_id, row_key)
        )
        row = cursor.fetchone()
        if row:
            return {"instance_id": row[0], "status": row[1]}
        return None
    finally:
        cursor.close()
        conn.close()


def get_completed_job_response(chat_session_id, row_key):
    """
    Read the full completed response from DB for the status endpoint fallback.

    Used when durable output is unavailable (expired / not yet persisted)
    but the DB row already has the response data.

    Returns the same shape as _format_status_response so the caller can
    drop it straight into the API response, or None when the row has no
    usable reply yet.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            f"""SELECT reply_formatted, reply_unformatted,
                       audience_row_key, audience_selected, audience_id,
                       audience_title,
                       response_comparison,
                       Followup_Title1, Followup_Question1,
                       Followup_Title2, Followup_Question2,
                       Followup_Title3, Followup_Question3,
                       Feedback,
                       response_json_landscape, response_json_portrait, response_Section,
                       tasks, task_type, form_values
                FROM {GAI_Responses}
                WHERE ChatSessionID = ? AND RowKey = ?""",
            (chat_session_id, row_key)
        )
        row = cursor.fetchone()
        if not row:
            return None

        (reply_formatted, reply_unformatted,
         audience_row_key_str, audience_selected_str, audience_id_str,
         audience_title_str,
         response_comparison,
         ft1, fq1, ft2, fq2, ft3, fq3,
         feedback_value,
         response_json_landscape, response_json_portrait, response_section_value,
         tasks_value, task_type_value, form_values_value) = row

        # No reply yet — the DB write hasn't committed the response columns
        if not reply_formatted:
            return None

        # --- Parse audiences ---
        aud_keys = [k.strip() for k in (audience_row_key_str or "").split(";") if k.strip()]
        aud_names = [n.strip() for n in (audience_selected_str or "").split(";") if n.strip()]
        aud_ids = [i.strip() for i in (audience_id_str or "").split(";") if i.strip()]
        aud_titles = split_semicolon_values(audience_title_str or "")

        # --- Build responses list (mirrors get_prompt_history logic) ---
        responses = []
        try:
            if reply_formatted.strip().startswith("{"):
                reply_dict = json.loads(reply_formatted)
                reply_unf_dict = json.loads(reply_unformatted) if reply_unformatted else {}
                feedback_dict = json.loads(feedback_value) if feedback_value and feedback_value.strip().startswith("{") else {}
                for idx, ak in enumerate(aud_keys):
                    audience_name = aud_names[idx] if idx < len(aud_names) else ""
                    derived_title = aud_titles[idx] if idx < len(aud_titles) else build_audience_title("", audience_name)
                    responses.append({
                        "audience_row_key": ak,
                        "audience_selected": audience_name,
                        "audience_title": derived_title,
                        "reply": reply_dict.get(ak, ""),
                        "reply_unformatted": reply_unf_dict.get(ak, ""),
                        "feedback": feedback_dict.get(ak, "") if feedback_dict else ""
                    })
            else:
                audience_name = ";".join(aud_names) if len(aud_names) > 1 else (aud_names[0] if aud_names else "")
                derived_title = audience_title_str or build_audience_title("", audience_name)
                responses.append({
                    "audience_row_key": ";".join(aud_keys) if len(aud_keys) > 1 else (aud_keys[0] if aud_keys else ""),
                    "audience_selected": audience_name,
                    "audience_title": derived_title,
                    "reply": reply_formatted or "",
                    "reply_unformatted": reply_unformatted or "",
                    "feedback": feedback_value if isinstance(feedback_value, str) else ""
                })
        except (json.JSONDecodeError, TypeError, AttributeError) as e:
            logging.warning(f"[get_completed_job_response] JSON parse fallback: {e}")
            audience_name = aud_names[0] if aud_names else ""
            derived_title = aud_titles[0] if aud_titles else build_audience_title("", audience_name)
            responses.append({
                "audience_row_key": aud_keys[0] if aud_keys else "",
                "audience_selected": audience_name,
                "audience_title": derived_title,
                "reply": reply_formatted or "",
                "reply_unformatted": reply_unformatted or "",
                "feedback": feedback_value if isinstance(feedback_value, str) else ""
            })

        # Add Responsible AI disclaimer (same as _build_new_response_output)
        frontend_responses = [add_responsible_ai_disclaimer(r) for r in responses]
        frontend_sim_diff = add_disclaimer_to_similarities_differences(response_comparison)

        # Build followup_questions list
        followup_questions = []
        for title, question in [(ft1, fq1), (ft2, fq2), (ft3, fq3)]:
            followup_questions.append({"title": title or "", "Question": question or ""})

        result = {
            "row_key": row_key,
            "chat_session_id": chat_session_id,
            "responses": frontend_responses,
            "similarities_differences": frontend_sim_diff,
            "followup_questions": followup_questions
        }
        # Slide renders feed the template tabs only (no longer emitted at root).
        slide_renders = build_slide_payload(response_json_landscape, response_json_portrait)
        # Per-response tabs[] (config-driven). Mutates frontend_responses in place,
        # which is the same list referenced by result["responses"].
        tab_config = get_section_config(task_type_value, tasks_value or "")
        _attach_tabs(
            frontend_responses,
            tab_config=tab_config,
            section_items=response_section_value,
            slide_renders=slide_renders,
            form_values=_coerce_form_values(form_values_value),
        )
        return result
    finally:
        cursor.close()
        conn.close()


def update_ama_response(row_key, chat_session_id, user_email, results, status_flag=None):
    """
    Update response record with results, followups, and status.

    Args:
        row_key (str): Database row key identifier.
        chat_session_id (str): Chat session identifier.
        user_email (str): User email for title table.
        results (dict): Results containing reply, followups, metrics.
        status_flag (int, optional): 0=FAILED, 1=DONE, 2=WIP. Defaults to None.

    Returns:
        None
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    status_options = ['FAILED', 'DONE', 'WIP']
    status = "FAILED" if status_flag is None else status_options[status_flag]

    # Log the replacement of llm_logs with fresh response data to verify no old data is preserved
    llm_logs_data = results.get('llm_logs', "")
    logging.info(f"Replacing llm_logs for RowKey {row_key} with fresh response data. Status={status}")
    
    # CRITICAL: Validate that llm_logs being written contains ONLY current individual_metrics, no old data
    if llm_logs_data:
        try:
            logs_json = json.loads(llm_logs_data) if isinstance(llm_logs_data, str) else llm_logs_data
            if isinstance(logs_json, dict):
                individual_metrics = logs_json.get("individual_metrics", [])
                if individual_metrics:
                    # Check if any metrics have old timestamps
                    stale_count = 0
                    for iteration_metrics in individual_metrics:
                        if isinstance(iteration_metrics, list):
                            for metric in iteration_metrics:
                                if isinstance(metric, dict) and 'timestamp' in metric:
                                    try:
                                        metric_time = datetime.fromisoformat(metric['timestamp'].replace('+00:00', ''))
                                        age_seconds = (datetime.utcnow() - metric_time).total_seconds()
                                        if age_seconds > 7200:  # Older than 2 hours
                                            stale_count += 1
                                            logging.error(f"STALE METRIC DETECTED in update_ama_response! Timestamp: {metric['timestamp']}, Age: {age_seconds}s - This indicates old data is being stored!")
                                    except:
                                        pass
                    
                    if stale_count > 0:
                        logging.error(f"CRITICAL ISSUE: Attempting to store {stale_count} stale metrics with old timestamps. This will cause old logs to appear in database!")
                    else:
                        logging.info(f"Verified: individual_metrics contains ONLY fresh timestamps - safe to update database")
        except Exception as e:
            logging.warning(f"Could not validate individual_metrics timestamps: {e}")
    
    update_query = f"""
        UPDATE {GAI_Responses}
        SET
            reply_unformatted = ?,
            reply_formatted = ?,
            retriever_final = ?,
            RAG_TYPE = ?,
            MessageTestingFile = ?,
            no_of_iterations = ?,
            llm_url = ?,
            llm_logs = ?,
            end_time = ?,
            status = ?,
            llm_error_message = ?,
            Followup_Title1 = ?, Followup_Question1 = ?,
            Followup_Title2 = ?, Followup_Question2 = ?,
            Followup_Title3 = ?, Followup_Question3 = ?,
            response_comparison = ?,
            JTBD_Summary = ?,
            response_json_landscape = ?,
            response_json_portrait = ?,
            response_Section = ?,
            audience_title = ?
        WHERE RowKey = ?
    """

    followup_questions = results.get('followup_questions',[ {"title": "", "Question": ""} for i in range(3)])

    rag_type_to_save = results.get('rag_type',"")
    logging.info(f"Database Update: Saving rag_type='{rag_type_to_save}' for RowKey={row_key}")

    cursor.execute(update_query, (
        results.get('reply_unformatted',""),
        results.get('reply_formatted',""),
        results.get('retriever_type',""),
        rag_type_to_save,
        results.get('mt_filename',""),
        results.get('no_of_iterations',""),
        results.get('aoai_endpoint',""),
        results.get('llm_logs',""),
        datetime.now(timezone.utc),
        status,
        results.get('llm_error_message',""),
        followup_questions[0].get("title",""),
        followup_questions[0].get("Question",""),
        followup_questions[1].get("title",""),
        followup_questions[1].get("Question",""),
        followup_questions[2].get("title",""),
        followup_questions[2].get("Question",""),
        results.get('response_comparison',""),
        results.get('jtbd_summary',""),
        results.get('response_json_landscape'),
        results.get('response_json_portrait'),
        results.get('response_section'),
        results.get('audience_title', ""),
        row_key
    ))
    conn.commit()

    upsert_prompt_title(cursor, conn, chat_session_id, user_email, results.get('generated_title', ""))

    cursor.close()
    conn.close()

def update_followup_error(row_key, error_message, followup_llm_logs=None):
    """
    Update database when follow-up generation fails.
    Saves error details to llm_logs in the followup_generation section.

    Args:
        row_key: Database row key identifier
        error_message: Error message string
        followup_llm_logs: Optional error logs dictionary

    Raises:
        ValueError: If RowKey doesn't exist in database
    """
    import json

    conn = get_sql_connection()
    cursor = conn.cursor()

    # Check if RowKey exists and read existing llm_logs
    select_query = f"SELECT llm_logs FROM {GAI_Responses} WHERE RowKey = ?"
    cursor.execute(select_query, (row_key,))
    row = cursor.fetchone()

    if not row:
        cursor.close()
        conn.close()
        raise ValueError(f"RowKey '{row_key}' not found in database")

    # Parse existing logs - ONLY preserve followup_generation, discard main_response
    # This prevents old response data from being retained when updating followup errors
    try:
        parsed = json.loads(row[0]) if row[0] else {}
        # Only preserve followup_generation if it exists, discard main_response to avoid appending old logs
        existing_logs = {"followup_generation": parsed.get("followup_generation", {})}
    except json.JSONDecodeError:
        logging.warning(f"Existing llm_logs for RowKey {row_key} is not valid JSON. Creating fresh structure.")
        existing_logs = {"followup_generation": {}}

    # Add error to followup_generation section with FRESH data (avoid appending old logs)
    # This ensures followup error logs don't contain residual data from previous followup attempts
    error_log_entry = followup_llm_logs or {
        "status": "error",
        "error_message": str(error_message),
        "timestamp": datetime.utcnow().isoformat()
    }
    
    # Ensure existing_logs has the proper structure
    if not isinstance(existing_logs, dict):
        existing_logs = {"followup_generation": {}}
    
    # REPLACE followup_generation with fresh error data (not appending old data)
    existing_logs["followup_generation"] = error_log_entry

    # Update database with error logs
    update_query = f"""
        UPDATE {GAI_Responses}
        SET llm_logs = ?
        WHERE RowKey = ?
    """

    cursor.execute(update_query, (json.dumps(existing_logs), row_key))
    conn.commit()

    cursor.close()
    conn.close()

    logging.info(f"Follow-up error saved for RowKey: {row_key}")


def update_followup_questions(row_key, chat_session_id, user_email, followup_questions, generated_title, followup_llm_logs=None):
    """
    Update follow-up questions and logs for an existing response.
    This function is used by the standalone /generate_followup endpoint.

    Args:
        row_key: Database row key identifier
        chat_session_id: Chat session identifier
        user_email: User email for title table
        followup_questions: List of 3 follow-up question dictionaries
        generated_title: Title for the prompt history
        followup_llm_logs: Optional followup generation logs (JSON string or dict) to merge into existing llm_logs
    """
    import json

    conn = get_sql_connection()
    cursor = conn.cursor()

    # Ensure we have exactly 3 follow-up questions
    while len(followup_questions) < 3:
        followup_questions.append({"title": "", "Question": ""})

    # Check if RowKey exists in database
    check_query = f"SELECT COUNT(*) FROM {GAI_Responses} WHERE RowKey = ?"
    cursor.execute(check_query, (row_key,))
    row_exists = cursor.fetchone()[0]

    if row_exists == 0:
        cursor.close()
        conn.close()
        raise ValueError(f"RowKey '{row_key}' not found in database. Cannot update follow-up questions for non-existent response.")

    # If followup_llm_logs is provided, read existing logs and update ONLY followup section
    # IMPORTANT: We DO NOT preserve old main_response data to prevent appending old logs
    updated_llm_logs = None
    if followup_llm_logs is not None:
        try:
            # Read existing llm_logs from database
            select_query = f"SELECT llm_logs FROM {GAI_Responses} WHERE RowKey = ?"
            cursor.execute(select_query, (row_key,))
            row = cursor.fetchone()

            if row and row[0]:
                # Parse existing logs - ONLY preserve followup_generation, discard old main_response
                try:
                    parsed = json.loads(row[0]) if isinstance(row[0], str) else row[0]
                    # Only preserve followup_generation if it exists, discard main_response to avoid appending old logs
                    existing_logs = {"followup_generation": parsed.get("followup_generation", {})}
                except json.JSONDecodeError:
                    logging.warning(f"Existing llm_logs for RowKey {row_key} is not valid JSON. Creating fresh structure.")
                    existing_logs = {"followup_generation": {}}
            else:
                # No existing logs, create new structure
                logging.info(f"No existing llm_logs for RowKey {row_key}. Creating new structure.")
                existing_logs = {"followup_generation": {}}

            # Parse followup_llm_logs if it's a string
            if isinstance(followup_llm_logs, str):
                try:
                    followup_logs_parsed = json.loads(followup_llm_logs)
                except json.JSONDecodeError:
                    logging.error(f"followup_llm_logs is not valid JSON: {followup_llm_logs}")
                    followup_logs_parsed = {"error": "Invalid JSON", "raw": followup_llm_logs}
            else:
                followup_logs_parsed = followup_llm_logs

            # Update the followup_generation section with FRESH data (avoid appending old logs)
            # This ensures followup logs don't contain residual data from previous followup attempts
            if not isinstance(existing_logs, dict):
                existing_logs = {"followup_generation": {}}
            
            # REPLACE followup_generation with fresh data - do NOT merge with previous followup attempts
            existing_logs["followup_generation"] = followup_logs_parsed

            # Convert back to JSON string
            updated_llm_logs = json.dumps(existing_logs)
            logging.info(f"Updated llm_logs with followup generation logs for RowKey: {row_key}. Old main_response data cleared to prevent log appending.")

        except Exception as e:
            logging.error(f"Error updating llm_logs for RowKey {row_key}: {e}")
            # Don't fail the entire operation if log update fails
            updated_llm_logs = None

    # Build UPDATE query based on whether we have logs to update
    if updated_llm_logs is not None:
        update_query = f"""
            UPDATE {GAI_Responses}
            SET
                Followup_Title1 = ?, Followup_Question1 = ?,
                Followup_Title2 = ?, Followup_Question2 = ?,
                Followup_Title3 = ?, Followup_Question3 = ?,
                llm_logs = ?
            WHERE RowKey = ?
        """
        cursor.execute(update_query, (
            followup_questions[0]["title"],
            followup_questions[0]["Question"],
            followup_questions[1]["title"],
            followup_questions[1]["Question"],
            followup_questions[2]["title"],
            followup_questions[2]["Question"],
            updated_llm_logs,
            row_key
        ))
    else:
        # Original behavior - only update follow-up questions
        update_query = f"""
            UPDATE {GAI_Responses}
            SET
                Followup_Title1 = ?, Followup_Question1 = ?,
                Followup_Title2 = ?, Followup_Question2 = ?,
                Followup_Title3 = ?, Followup_Question3 = ?
            WHERE RowKey = ?
        """
        cursor.execute(update_query, (
            followup_questions[0]["title"],
            followup_questions[0]["Question"],
            followup_questions[1]["title"],
            followup_questions[1]["Question"],
            followup_questions[2]["title"],
            followup_questions[2]["Question"],
            row_key
        ))

    conn.commit()

    # Update prompt title
    upsert_prompt_title(cursor, conn, chat_session_id, user_email, generated_title)

    cursor.close()
    conn.close()

    logging.info(f"Follow-up questions updated for RowKey: {row_key}")


def upsert_prompt_title(cursor, conn, chat_session_id, user_email, title):
    """
    Insert or update prompt history title for a chat session.

    Args:
        cursor: Database cursor object.
        conn: Database connection object.
        chat_session_id (str): Chat session identifier.
        user_email (str): User email address.
        title (str): Generated title for the prompt.

    Returns:
        None
    """
    upsert_query = f"""
        MERGE {PromptHistoryTitle} AS target
        USING (SELECT ? AS ChatSessionID) AS source
        ON (target.ChatSessionID = source.ChatSessionID)
        WHEN MATCHED THEN
            UPDATE SET
                UserEmail = ?,
                Title = ?,
                TimeDate = ?
        WHEN NOT MATCHED THEN
            INSERT (ChatSessionID, UserEmail, Title, TimeDate)
            VALUES (?, ?, ?, ?);
    """

    current_timestamp = datetime.now(timezone.utc)
    cursor.execute(upsert_query, (
        chat_session_id, user_email, title, current_timestamp,
        chat_session_id, user_email, title, current_timestamp
    ))
    conn.commit()
    logging.info(f"Title generated and upserted to PromptTile: {title}")



def update_impact_tracker(user_email, task_submissions):
    """
    Submit impact tracker entries for a user.

    Args:
        user_email (str): User email address.
        task_submissions (list): List of task submission dictionaries.

    Returns:
        tuple: (submission_results dict, inserted_uuid, impact_updated_on datetime)

    Raises:
        Exception: If database operation fails.
    """
    submission_results = {
        "success": [],
        "failed": []
    }

    inserted_uuid = None
    impact_updated_on = datetime.now()
    conn = None
    cursor = None

    try:
        for submission in task_submissions:
            impact_group_id = submission.get('impact_group_id')
            tasks = submission.get('tasks')
            task_type = submission.get('task_type')
            audience_selected = submission.get('audience_selected')
            task_date = submission.get('task_date')
            business_impact = submission.get('business_impact')
            cost_avoidance = submission.get('cost_avoidance')
            time_saving = submission.get('time_saving')
            marketing_leadership_email = submission.get('marketing_leadership_email')

            try:
                conn = get_sql_connection()
                cursor = conn.cursor()

                
                sql_query = f"EXEC {db_schema}.AddAMAImpactTracker ?, ?, ?,?, ?, ?,?, ?, ?,?, ?"
                cursor.execute(sql_query,
                    (impact_group_id,
                     user_email,
                     tasks, task_type,
                     audience_selected,
                     task_date,
                     impact_updated_on,
                     business_impact,
                     cost_avoidance,
                     time_saving,
                     marketing_leadership_email)
                )

                row = cursor.fetchone()
                inserted_uuid = row[0] if row else None

                conn.commit()
                submission_results["success"].append(impact_group_id)
                logging.info(f"Record inserted successfully. UUID: {inserted_uuid}")
                logging.info(f"Impact Tracker Updated Successfully for impact_group_id - {impact_group_id}")

            except Exception as e:
                submission_results["failed"].append(impact_group_id)
                logging.error(f"Record insertion unsuccessful for impact_group_id - {impact_group_id}. Error - {e}")

            finally:
                if cursor:
                    cursor.close()
                if conn:
                    conn.close()

    except Exception as e:
        logging.error(f"Error in update_impact_tracker: {e}")
        raise

    return submission_results, inserted_uuid, impact_updated_on


def snooze_impact_tracker(user_email, snooze_days, reason):
    """
    Snooze impact tracker form for a user.

    Args:
        user_email: User's email address
        snooze_days: Number of days to snooze
        reason: Reason for snoozing

    Returns:
        datetime: Snooze until timestamp
    """
    conn = None
    cursor = None

    try:
        conn = get_sql_connection()
        cursor = conn.cursor()

        sql_query = f"EXEC {db_schema}.SnoozeImpactForm ?, ?, ?"
        cursor.execute(sql_query, (user_email, snooze_days, reason))

        conn.commit()
        logging.info("Snooze record added/updated successfully.")

        from datetime import timedelta
        snooze_until = datetime.now() + timedelta(days=snooze_days)

        return snooze_until

    except Exception as e:
        logging.error(f"Error in snooze_impact_tracker: {e}")
        raise

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def _build_response_output(
    reply: str,
    reply_unformatted: str,
    followup_questions: list,
    row_key: str,
    chat_session_id: str,
    llm_url: str = None,
    llm_logs: str = None,
    status: str = None,
    retriever_type: str = "MarketingMessageSimplify"
) -> dict:
    """
    Build standardized output response for promptflow function.

    This function creates a consistent JSON structure for all API responses,
    whether success, LLM error, or exception cases.

    Args:
        reply: The formatted reply text to return to user
        reply_unformatted: The unformatted reply text
        followup_questions: List of followup question dictionaries
        row_key: Database row key identifier
        chat_session_id: Chat session identifier
        llm_url: Optional LLM endpoint URL used
        llm_logs: message /  metrics from  LLM logs (JSON string)
        status: Optional status field (e.g., "Failed") - only included if provided
        retriever_type: Retriever type used (default: "MarketingMessageSimplify")

    Returns:
        Dictionary with standardized response structure for API output
    """
    output = {
        "current_msg_intent": "",
        "reply": reply,
        "reply_unformatted": reply_unformatted,
        "followup_questions": followup_questions,
        "search_intents": "",
        "selected_retriever": retriever_type,
        "source_docs": "[]",
        "source_docs_all": '{"retrieved_memory": []}',
        "source_ids": [],
        "row_key": row_key,
        "chat_session_id": chat_session_id,
        "llm_url": llm_url,
        "llm_logs": llm_logs
    }

    # Add status only if provided (for error cases)
    if status:
        output["status"] = status

    return output


def _build_new_response_output(
    responses: list,
    followup_questions: list,
    row_key: str,
    chat_session_id: str,
    similarities_differences: str = "",
    is_followup: bool = False,
    slide_renders: dict = None,
    tab_config=None,
    section_items=None,
    form_values: dict = None
) -> dict:
    """
    Build the response output for frontend.
    Adds Responsible AI disclaimer to responses for frontend display only.
    Skips disclaimer for follow_up task responses.
    """
    # Skip disclaimer for follow-up tasks
    if is_followup:
        frontend_responses = responses
        frontend_similarities_differences = similarities_differences
    else:
        # Add disclaimer to responses for frontend display only
        frontend_responses = [add_responsible_ai_disclaimer(response) for response in responses]
        # Add disclaimer to similarities/differences for frontend display only
        frontend_similarities_differences = add_disclaimer_to_similarities_differences(similarities_differences)
   
    # Attach the per-response, contract-shaped tabs[] strip (per audience).
    _attach_tabs(
        frontend_responses,
        tab_config=tab_config,
        section_items=section_items,
        slide_renders=slide_renders,
        form_values=form_values,
    )

    output = {
        "row_key": row_key,
        "chat_session_id": chat_session_id,
        "responses": frontend_responses,
        "similarities_differences": frontend_similarities_differences,
        "followup_questions": followup_questions
    }

    return output


def get_prompt_history(user_email, chat_session_id):
    """
    Get full chat history for a user's session.

    Args:
        user_email (str): User email address.
        chat_session_id (str): Chat session identifier.

    Returns:
        dict: Structured output with task_type, tasks, audiences, chat_history.

    Raises:
        ValueError: If no history found for the session.
    """
    conn = get_sql_connection()
    cursor = conn.cursor()

    try:
        columns_to_fetch = [
            "RowKey",
            "start_time",
            "audience_selected",
            "audience_title",
            "query",
            "reply_formatted",
            "reply_unformatted",
            "status",
            "tasks",
            "task_type",
            "audience_row_key",
            "audience_id",
            "blog_id",
            "image_id",
            "response_comparison",
            "Feedback",
            "prompt_id",
            "form_values",
            "response_json_landscape",
            "response_json_portrait",
            "response_Section"
        ]
        columns_str = ", ".join(columns_to_fetch)
        sql_query = f"SELECT {columns_str} FROM {GAI_Responses} WHERE user_email = ? AND ChatSessionID = ? ORDER BY start_time ASC"

        logging.info(f"Executing SQL query on {GAI_Responses} for user_email: {user_email} AND ChatSessionID: {chat_session_id}")
        cursor.execute(sql_query, user_email, chat_session_id)

        rows = cursor.fetchall()
        if not rows:
            raise ValueError(f"No prompt history found for user_email: {user_email} and chat_session_id: {chat_session_id}")

        column_names = [column[0] for column in cursor.description]
        first_row_dict = dict(zip(column_names, rows[0]))

        status = first_row_dict["status"]
        audience_row_keys = first_row_dict["audience_row_key"]
        task_type = first_row_dict["task_type"]
        include_audience_title = should_store_audience_title(task_type)
        section_config = get_section_config(task_type, first_row_dict.get("tasks", "") or "")
        audience_selected_names = first_row_dict["audience_selected"]
        audience_title_names = first_row_dict.get("audience_title")
        audience_ids = first_row_dict["audience_id"]
        tasks = first_row_dict["tasks"]
        prompt_id = first_row_dict.get("prompt_id")
        blog_id = first_row_dict["blog_id"]
        image_id = first_row_dict["image_id"]

        # Parse semicolon-separated audience data
        audience_row_key_list = [k.strip() for k in (audience_row_keys or "").split(";") if k.strip()]
        audience_selected_list = [n.strip() for n in (audience_selected_names or "").split(";") if n.strip()]
        audience_title_list = [n.strip() for n in (audience_title_names or "").split(";") if n.strip()]
        audience_id_list = [i.strip() for i in (audience_ids or "").split(";") if i.strip()]

        if not audience_row_key_list:
            audience_row_key_list = [audience_row_keys or ""]
        if not audience_selected_list:
            audience_selected_list = [audience_selected_names or ""]
        if not audience_title_list:
            audience_title_list = [audience_title_names or ""]
        if not audience_id_list:
            audience_id_list = [audience_ids or ""]

        # Build audiences list
        audiences = []
        max_len = max(
            len(audience_row_key_list),
            len(audience_selected_list),
            len(audience_title_list),
            len(audience_id_list),
        )
        for idx in range(max_len):
            audience_selected_value = audience_selected_list[idx] if idx < len(audience_selected_list) else ""
            audience_title_value = audience_title_list[idx] if idx < len(audience_title_list) else ""
            audience_entry = {
                "audience_row_key": audience_row_key_list[idx] if idx < len(audience_row_key_list) else "",
                "audience_id": audience_id_list[idx] if idx < len(audience_id_list) else "",
                "audience_selected": audience_selected_value,
            }
            if include_audience_title:
                audience_entry["audience_title"] = audience_title_value or build_audience_title("", audience_selected_value)
            audiences.append(audience_entry)

        # Build chat history
        chat_history = []
        for row in rows:
            row_dict = dict(zip(column_names, row))

            # Skip incomplete rows (ACCEPTED/WIP with no response yet).
            # This prevents the disclaimer from being prepended to an empty reply,
            # which would show a "Thank you" note with no actual content.
            row_status = row_dict.get("status", "")
            if row_status in ("ACCEPTED", "WIP") and not row_dict["reply_formatted"]:
                logging.info(f"Skipping incomplete row RowKey={row_dict['RowKey']} (status={row_status}, no reply yet)")
                continue

            reply_formatted = row_dict["reply_formatted"]
            reply_unformatted = row_dict["reply_unformatted"]
            feedback_value = row_dict.get("Feedback")
            similarities_differences = row_dict.get("response_comparison")

            responses = []
            is_multi_audience = False

            try:
                # CASE 3: Multi-audience JSON formatted reply
                if reply_formatted and reply_formatted.strip().startswith("{"):
                    reply_dict = json.loads(reply_formatted)
                    reply_unformatted_dict = json.loads(reply_unformatted) if reply_unformatted else {}
                    feedback_dict = json.loads(feedback_value) if feedback_value and feedback_value.strip().startswith("{") else {}
                    is_multi_audience = True

                    # Create one response per audience
                    for audience in audiences:
                        aud_row_key = audience["audience_row_key"]
                        aud_id = audience["audience_id"]
                        response_entry = {
                            "audience_row_key": aud_row_key,
                            "audience_selected": audience.get("audience_selected", ""),
                            "reply": reply_dict.get(aud_row_key, ""),
                            "reply_unformatted": reply_unformatted_dict.get(aud_row_key, ""),
                            "feedback": feedback_dict.get(aud_row_key, "") if feedback_dict else ""
                        }
                        if include_audience_title:
                            response_entry["audience_title"] = audience.get("audience_title", "")
                        responses.append(response_entry)

                # CASE 1 & 2: Non-JSON replies
                else:
                    # Extract semicolon-separated audience_row_keys from this row
                    aud_keys_raw = row_dict.get("audience_row_key", "")
                    aud_keys = [k.strip() for k in aud_keys_raw.split(";") if k.strip()]

                    # CASE 1: Multi-audience but single reply 
                    if len(aud_keys) > 1:
                        combined_audience_name = ";".join([a.get("audience_selected", "") for a in audiences if a.get("audience_selected")])
                        combined_audience_title = ";".join([a.get("audience_title", "") for a in audiences if a.get("audience_title")])
                        case1_response = {
                            "audience_row_key": ";".join(aud_keys),
                            "audience_selected": combined_audience_name,
                            "reply": reply_formatted or "",
                            "reply_unformatted": reply_unformatted or "",
                            "feedback": feedback_value if isinstance(feedback_value, str) else ""
                        }
                        if include_audience_title:
                            case1_response["audience_title"] = combined_audience_title or build_audience_title("", combined_audience_name)
                        responses.append(case1_response)
                    # CASE 2: Single audience reply → normal
                    else:
                        audience_name = audiences[0].get("audience_selected", "") if audiences else ""
                        audience_title = audiences[0].get("audience_title", "") if audiences else ""
                        case2_response = {
                            "audience_row_key": aud_keys[0] if aud_keys else "",
                            "audience_selected": audience_name,
                            "reply": reply_formatted or "",
                            "reply_unformatted": reply_unformatted or "",
                            "feedback": feedback_value if isinstance(feedback_value, str) else ""
                        }
                        if include_audience_title:
                            case2_response["audience_title"] = audience_title or build_audience_title("", audience_name)
                        responses.append(case2_response)

            except (json.JSONDecodeError, TypeError, AttributeError) as e:
                logging.warning(f"Failed to parse reply/feedback JSON, using fallback: {e}")
                feedback_val = feedback_value if isinstance(feedback_value, str) else ""
                fallback_response = {
                    "audience_row_key": audiences[0]["audience_row_key"] if audiences else "",
                    "audience_selected": audiences[0].get("audience_selected", "") if audiences else "",
                    "reply": reply_formatted or "",
                    "reply_unformatted": reply_unformatted or "",
                    "feedback": feedback_val
                }
                if include_audience_title:
                    fallback_response["audience_title"] = audiences[0].get("audience_title", "") if audiences else ""
                responses.append(fallback_response)

            # Add disclaimer to responses for frontend display only
            frontend_responses = [add_responsible_ai_disclaimer(response) for response in responses]
            
            # Add disclaimer to similarities/differences for frontend display only
            frontend_similarities_differences = add_disclaimer_to_similarities_differences(similarities_differences)

            chat_entry = {
                "row_key": row_dict["RowKey"],
                "start_time": row_dict["start_time"],
                "query": row_dict["query"],
                "responses": frontend_responses,
                "similarities_differences": frontend_similarities_differences if (is_multi_audience and len(audiences) > 1) else None,
                "form_values": None
            }
            if row_dict.get("form_values"):
                try:
                    chat_entry["form_values"] = json.loads(row_dict["form_values"])
                    # If form_values has data, remove query field entirely
                    del chat_entry["query"]
                except json.JSONDecodeError:
                    logging.warning(f"Malformed JSON in form_values for RowKey={row_dict['RowKey']}")
            # Slide renders feed the template tabs only (no longer emitted at chat-entry level).
            slide_renders = build_slide_payload(
                row_dict.get("response_json_landscape"),
                row_dict.get("response_json_portrait")
            )
            _attach_tabs(
                frontend_responses,
                tab_config=section_config,
                section_items=row_dict.get("response_Section"),
                slide_renders=slide_renders,
                form_values=_coerce_form_values(row_dict.get("form_values")),
            )
            chat_history.append(chat_entry)

        # Final structured output
        final_output = {
            "task_type": task_type,
            "tasks": tasks,
            "status": status,
            "prompt_id": prompt_id,
            "audiences": audiences,
            "chat_history": chat_history
        }

        if task_type == "Blog Review & Refine" and blog_id:
            final_output["blog_id"] = blog_id
        elif task_type == "Image" and image_id:
            final_output["image_id"] = image_id.split(",") if isinstance(image_id, str) else image_id

        return final_output

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        logging.info("SQL connection and cursor closed for get_prompt_history function.")


def get_share_session_history(share_session_id, audience_row_key):
    """
    Get chat history for a shared session.

    Args:
        share_session_id (str): Shared session identifier.
        audience_row_key (str): Audience row key for filtering.

    Returns:
        dict: Structured output with task_type, tasks, audiences, chat_history.

    Raises:
        ValueError: If no history found for the share session.
    """
    import json
    conn = get_sql_connection()
    cursor = conn.cursor()

    try:
        columns_to_fetch = [
            "RowKey", "ChatSessionID", "start_time", "audience_selected", "query",
            "audience_title",
            "reply_formatted", "reply_unformatted", "tasks", "task_type",
            "audience_row_key", "audience_id", "blog_id", "image_id",
            "response_comparison", "Feedback", "prompt_id", "form_values",
            "response_json_landscape", "response_json_portrait", "response_Section"
        ]
        columns_str = ", ".join(columns_to_fetch)

        # ✅ Fetch all records linked to this share_session_id (like old code)
        sql_query = f"""
            SELECT {columns_str}
            FROM {GAI_Responses}
            WHERE RowKey IN (
                SELECT RowKey
                FROM {ShareChatSessionMapping}
                WHERE ShareSessionID = ?
            )
            ORDER BY start_time ASC
        """
        cursor.execute(sql_query, (share_session_id,))
        rows = cursor.fetchall()

        if not rows:
            raise ValueError(f"No share session history found for share_session_id: {share_session_id}")

        column_names = [col[0] for col in cursor.description]

        # ✅ Collect all distinct task-level metadata across all rows
        task_type = None
        tasks = None
        prompt_id = None
        blog_id = None
        image_id = None
        all_audiences = {}

        # --- Aggregate all audiences from all rows ---
        for row in rows:
            row_dict = dict(zip(column_names, row))
            task_type = task_type or row_dict.get("task_type")
            tasks = tasks or row_dict.get("tasks")
            prompt_id = prompt_id or row_dict.get("prompt_id")
            blog_id = blog_id or row_dict.get("blog_id")
            image_id = image_id or row_dict.get("image_id")

            audience_row_keys = row_dict.get("audience_row_key", "")
            audience_selected_names = row_dict.get("audience_selected", "")
            audience_titles = row_dict.get("audience_title", "")
            audience_ids = row_dict.get("audience_id", "")

            audience_row_key_list = [k.strip() for k in (audience_row_keys or "").split(";") if k.strip()]
            audience_selected_list = [n.strip() for n in (audience_selected_names or "").split(";") if n.strip()]
            audience_title_list = [n.strip() for n in (audience_titles or "").split(";") if n.strip()]
            audience_id_list = [i.strip() for i in (audience_ids or "").split(";") if i.strip()]

            max_len = max(
                len(audience_row_key_list),
                len(audience_selected_list),
                len(audience_title_list),
                len(audience_id_list),
            )
            for idx in range(max_len):
                ark = audience_row_key_list[idx] if idx < len(audience_row_key_list) else ""
                if ark and ark not in all_audiences:
                    audience_selected_value = audience_selected_list[idx] if idx < len(audience_selected_list) else ""
                    audience_title_value = audience_title_list[idx] if idx < len(audience_title_list) else ""
                    all_audiences[ark] = {
                        "audience_row_key": ark,
                        "audience_id": audience_id_list[idx] if idx < len(audience_id_list) else "",
                        "audience_selected": audience_selected_value,
                        "audience_title": audience_title_value or build_audience_title("", audience_selected_value)
                    }

        # ✅ Convert audience dict → list
        audiences = list(all_audiences.values())
        include_audience_title = should_store_audience_title(task_type)
        if not include_audience_title:
            for audience in audiences:
                audience.pop("audience_title", None)
        section_config = get_section_config(task_type, (tasks or ""))

        # ✅ Build full chat history for all rows
        chat_history = []
        for row in rows:
            row_dict = dict(zip(column_names, row))
            reply_formatted = row_dict["reply_formatted"]
            reply_unformatted = row_dict["reply_unformatted"]
            feedback_value = row_dict.get("Feedback")
            similarities_differences = row_dict.get("response_comparison")

            responses = []
            is_multi_audience = False

            try:
                # CASE 3: Multi-audience JSON formatted reply
                if reply_formatted and reply_formatted.strip().startswith("{"):
                    reply_dict = json.loads(reply_formatted)
                    reply_unformatted_dict = json.loads(reply_unformatted) if reply_unformatted else {}
                    feedback_dict = json.loads(feedback_value) if feedback_value and feedback_value.strip().startswith("{") else {}
                    is_multi_audience = True

                    for audience in audiences:
                        aud_row_key = audience["audience_row_key"]
                        response_entry = {
                            "audience_row_key": aud_row_key,
                            "audience_selected": audience.get("audience_selected", ""),
                            "reply": reply_dict.get(aud_row_key, ""),
                            "reply_unformatted": reply_unformatted_dict.get(aud_row_key, ""),
                            "feedback": feedback_dict.get(aud_row_key, "") if feedback_dict else ""
                        }
                        if include_audience_title:
                            response_entry["audience_title"] = audience.get("audience_title", "")
                        responses.append(response_entry)

                # CASE 1 & 2: Non-JSON replies
                else:
                    aud_keys_raw = row_dict.get("audience_row_key", "")
                    aud_keys = [k.strip() for k in aud_keys_raw.split(";") if k.strip()]

                    if len(aud_keys) > 1:
                        combined_audience_name = ";".join([a.get("audience_selected", "") for a in audiences if a.get("audience_selected")])
                        combined_audience_title = ";".join([a.get("audience_title", "") for a in audiences if a.get("audience_title")])
                        case1_response = {
                            "audience_row_key": ";".join(aud_keys),
                            "audience_selected": combined_audience_name,
                            "reply": reply_formatted or "",
                            "reply_unformatted": reply_unformatted or "",
                            "feedback": feedback_value if isinstance(feedback_value, str) else ""
                        }
                        if include_audience_title:
                            case1_response["audience_title"] = combined_audience_title or build_audience_title("", combined_audience_name)
                        responses.append(case1_response)
                    else:
                        audience_name = audiences[0].get("audience_selected", "") if audiences else ""
                        audience_title = audiences[0].get("audience_title", "") if audiences else ""
                        case2_response = {
                            "audience_row_key": aud_keys[0] if aud_keys else "",
                            "audience_selected": audience_name,
                            "reply": reply_formatted or "",
                            "reply_unformatted": reply_unformatted or "",
                            "feedback": feedback_value if isinstance(feedback_value, str) else ""
                        }
                        if include_audience_title:
                            case2_response["audience_title"] = audience_title or build_audience_title("", audience_name)
                        responses.append(case2_response)

            except (json.JSONDecodeError, TypeError, AttributeError) as e:
                logging.warning(f"Failed to parse reply/feedback JSON, fallback used: {e}")
                feedback_val = feedback_value if isinstance(feedback_value, str) else ""
                fallback_response = {
                    "audience_row_key": audiences[0]["audience_row_key"] if audiences else "",
                    "audience_selected": audiences[0].get("audience_selected", "") if audiences else "",
                    "reply": reply_formatted or "",
                    "reply_unformatted": reply_unformatted or "",
                    "feedback": feedback_val
                }
                if include_audience_title:
                    fallback_response["audience_title"] = audiences[0].get("audience_title", "") if audiences else ""
                responses.append(fallback_response)

            # Add disclaimer to responses for frontend display only
            frontend_responses = [add_responsible_ai_disclaimer(response) for response in responses]
            
            # Add disclaimer to similarities/differences for frontend display only
            frontend_similarities_differences = add_disclaimer_to_similarities_differences(similarities_differences)

            chat_entry = {
                "row_key": row_dict["RowKey"],
                "chat_session_id": row_dict.get("ChatSessionID"),
                "start_time": row_dict["start_time"],
                "query": row_dict["query"],
                "responses": frontend_responses,
                "similarities_differences": frontend_similarities_differences if (is_multi_audience and len(audiences) > 1) else None,
                "form_values": None
            }
            if row_dict.get("form_values"):
                try:
                    chat_entry["form_values"] = json.loads(row_dict["form_values"])
                    del chat_entry["query"]
                except json.JSONDecodeError:
                    logging.warning(f"Malformed JSON in form_values for RowKey={row_dict['RowKey']}")
            # Slide renders feed the template tabs only (no longer emitted at chat-entry level).
            slide_renders = build_slide_payload(
                row_dict.get("response_json_landscape"),
                row_dict.get("response_json_portrait")
            )
            _attach_tabs(
                frontend_responses,
                tab_config=section_config,
                section_items=row_dict.get("response_Section"),
                slide_renders=slide_renders,
                form_values=_coerce_form_values(row_dict.get("form_values")),
            )
            chat_history.append(chat_entry)

        # ✅ Final structured output
        final_output = {
            "task_type": task_type,
            "tasks": tasks,
            "prompt_id": prompt_id,
            "audiences": audiences,
            "chat_history": chat_history
        }

        if task_type == "Blog Review & Refine" and blog_id:
            final_output["blog_id"] = blog_id
        elif task_type == "Image" and image_id:
            final_output["image_id"] = image_id.split(",") if isinstance(image_id, str) else image_id

        return final_output

    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        logging.info("SQL connection and cursor closed for get_share_session_history.")



def get_task_critical_instructions(tile_name, id):
    """
    Get critical instructions for a specific prompt tile.

    Args:
        tile_name (str): Name of the prompt tile.
        id (str): ID/prompt_id for the prompt tile.

    Returns:
        str: Critical instructions text, or empty string if not found.
    """
    logging.info(f"Fetching task_critical_instructions for tile_name: {tile_name}, id: {id}")

    try:
        conn = get_sql_connection()  
        cursor = conn.cursor()

        sql_query = f"""
            SELECT TOP 1 Task_Critical_Instructions
            FROM {PromptTable}
            WHERE TileName = ? AND ID = ?
        """
        cursor.execute(sql_query, (tile_name, id))
        row = cursor.fetchone()

        if row and row[0]:
            logging.info(f"Fetched task_critical_instructions for tile_name: {tile_name}, id: {id}")
            return row[0]
        else:
            logging.info(f"No task_critical_instructions found for tile_name: {tile_name}, id: {id}")
            return ""
    except Exception as e:
        logging.error(f"Error fetching task_critical_instructions: {e}")
        return ""
    finally:
        cursor.close()
        conn.close()


def get_render_configs(task_type, tile_name=""):
    """
    Fetch the slide RenderConfig templates and ResponsePreamble for a card.

    A non-empty RenderConfig is the on/off switch for that orientation. When
    ``tile_name`` is given it is paired with ``task_type`` (case-insensitive) to
    select the exact PromptTable row, so Create/Optimize tiles of the same Task
    don't collide; empty falls back to Task-only. ``ResponsePreamble`` (read in
    the same query) is optional intro copy callers prepend to the response.

    Args:
        task_type (str): Task name (PromptTable.Task).
        tile_name (str): Tile / variant (PromptTable.TileName), optional.

    Returns:
        dict: ``{"landscape": ..., "portrait": ..., "preamble": ...}`` with
              ``None`` for any absent value.
    """
    configs = {"landscape": None, "portrait": None, "preamble": None}
    conn = None
    cursor = None
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        if tile_name:
            sql_query = f"""
                SELECT TOP 1 RenderConfig_landscape, RenderConfig_portrait, ResponsePreamble
                FROM {PromptTable}
                WHERE Task = ? AND LOWER(TileName) = LOWER(?)
            """
            sql_args = (task_type, tile_name)
        else:
            sql_query = f"""
                SELECT TOP 1 RenderConfig_landscape, RenderConfig_portrait, ResponsePreamble
                FROM {PromptTable}
                WHERE Task = ?
            """
            sql_args = (task_type,)
        cursor.execute(sql_query, sql_args)
        row = cursor.fetchone()
        if row:
            configs["landscape"] = row[0] if row[0] and str(row[0]).strip() else None
            configs["portrait"] = row[1] if row[1] and str(row[1]).strip() else None
            configs["preamble"] = row[2] if row[2] and str(row[2]).strip() else None
    except Exception as e:
        # Non-fatal: missing columns / row simply means no slide rendering.
        logging.warning(
            f"Could not fetch RenderConfig for task_type='{task_type}', "
            f"tile_name='{tile_name}': {e}"
        )
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
    return configs


def get_section_config(task_type, tile_name=""):
    """
    Fetch the SectionConfig JSON for a card from PromptTable.

    A non-empty SectionConfig is the on/off switch for splitting reply_formatted
    into named section tabs for that Task. When ``tile_name`` is given it is
    paired with ``task_type`` (case-insensitive); empty falls back to Task-only.

    Args:
        task_type (str): Task name (PromptTable.Task).
        tile_name (str): Tile / variant (PromptTable.TileName), optional.

    Returns:
        str | None: Raw SectionConfig JSON string, or ``None`` when absent or on
        any error (kept non-fatal so reads stay safe even before the column
        exists). Parsing is handled in ``utils_sections``.
    """
    conn = None
    cursor = None
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        if tile_name:
            sql_query = f"SELECT TOP 1 SectionConfig FROM {PromptTable} WHERE Task = ? AND LOWER(TileName) = LOWER(?)"
            sql_args = (task_type, tile_name)
        else:
            sql_query = f"SELECT TOP 1 SectionConfig FROM {PromptTable} WHERE Task = ?"
            sql_args = (task_type,)
        cursor.execute(sql_query, sql_args)
        row = cursor.fetchone()
        if row and row[0] and str(row[0]).strip():
            return row[0]
    except Exception as e:
        logging.warning(
            f"Could not fetch SectionConfig for task_type='{task_type}', "
            f"tile_name='{tile_name}': {e}"
        )
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
    return None


def is_email_notification_enabled(task_type, tile_name=""):
    """
    Check whether email notification is enabled for a PromptTable card.

    The lookup is card-specific when ``tile_name`` is provided (Task + TileName,
    case-insensitive). If ``tile_name`` is empty, it falls back to Task-only.
    Any lookup/column error defaults to True so existing behavior is preserved.

    Args:
        task_type (str): Task name (PromptTable.Task).
        tile_name (str): Tile / variant (PromptTable.TileName), optional.

    Returns:
        bool: True when email notification should be sent, otherwise False.
    """
    conn = None
    cursor = None
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()

        if tile_name:
            sql_query = f"""
                SELECT TOP 1 EmailNotificationEnabled
                FROM {PromptTable}
                WHERE Task = ? AND LOWER(TileName) = LOWER(?)
            """
            sql_args = (task_type, tile_name)
        else:
            sql_query = f"""
                SELECT TOP 1 EmailNotificationEnabled
                FROM {PromptTable}
                WHERE Task = ?
            """
            sql_args = (task_type,)

        cursor.execute(sql_query, sql_args)
        row = cursor.fetchone()

        if not row or row[0] is None:
            return True

        return bool(row[0])
    except Exception as e:
        # Non-fatal: preserve current behavior if column is not deployed yet
        # or row lookup fails for any reason.
        logging.warning(
            f"Could not fetch EmailNotificationEnabled for task_type='{task_type}', "
            f"tile_name='{tile_name}': {e}. Defaulting to enabled."
        )
        return True
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def build_slide_payload(response_json_landscape, response_json_portrait):
    """
    Build the ``slide_renders`` payload, including only orientations present.

    Args:
        response_json_landscape (str | None): Stored landscape render HTML.
        response_json_portrait (str | None): Stored portrait render HTML.

    Returns:
        dict: e.g. ``{"landscape": "<html>"}`` - empty when neither exists, in
        which case the frontend shows only the normal ``reply_formatted``.
    """
    payload = {}
    if response_json_landscape:
        payload["landscape"] = response_json_landscape
    if response_json_portrait:
        payload["portrait"] = response_json_portrait
    return payload


def _coerce_form_values(value):
    """Return form_values as a dict (parsing a JSON string), else None."""
    if not value:
        return None
    if isinstance(value, dict):
        return value or None
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            return None
        return parsed if isinstance(parsed, dict) and parsed else None
    return None


def _attach_tabs(responses, tab_config=None, section_items=None,
                 slide_renders=None, form_values=None):
    """
    Attach a contract-shaped ``tabs[]`` to each response (per audience).

    Config-driven section/template/form tabs only apply to a single-audience
    response (section content + renders are per-row, not per-audience); a
    multi-audience entry gets the default Insights (+ Brief) strip per audience.
    Always emitted by every builder so live, restored and shared views match.
    """
    if not responses:
        return responses
    multi = len(responses) > 1
    for resp in responses:
        reply_present = bool(resp.get("reply"))
        if multi:
            resp["tabs"] = build_tabs(
                None, slide_renders=None, form_values=form_values,
                reply_present=reply_present,
            )
        else:
            resp["tabs"] = build_tabs(
                tab_config, section_items=section_items,
                slide_renders=slide_renders, form_values=form_values,
                reply_present=reply_present,
            )
    return responses


# ============================================================================
# Sharepoint UPLOAD MANAGEMENT FUNCTIONS
# ============================================================================

DOC_UPLOAD_SCHEMA = os.getenv("ama_db_schema")
DOC_UPLOAD_TABLE = os.getenv("DOC_UPLOAD_TABLE", "DocUpload")
DOC_DELETE_TABLE = os.getenv("DOC_DELETE_TABLE", "DocDelete")


def get_curr_time():
    """Get current UTC datetime"""
    return datetime.now(timezone.utc)



def insert_upload_record(
    doc_id: str,
    user_email: str,
    file_name: str,
    file_type: str,
    created_time: Optional[str] = None,
    status_code: Optional[int] = None
) -> bool:
    """
    Insert new upload record in DocumentUpload table with Status='pending'
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        # Use provided created_time if available, otherwise use current time
        insert_created_time = created_time if created_time else get_curr_time()
        
        if status_code:
            query = f"""
            INSERT INTO {DOC_UPLOAD_SCHEMA}.{DOC_UPLOAD_TABLE} (
                DocId, FileName, FileType, UserEmail, Status, StatusCode,
                ExtractionStatus, UploadStatus, CreatedTime
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
            cursor.execute(query, (
                doc_id, file_name, file_type, user_email,
                'pending', status_code,
                'pending', 'pending', insert_created_time
            ))
        else:
            query = f"""
            INSERT INTO {DOC_UPLOAD_SCHEMA}.{DOC_UPLOAD_TABLE} (
                DocId, FileName, FileType, UserEmail, Status,
                ExtractionStatus, UploadStatus, CreatedTime
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """
            cursor.execute(query, (
                doc_id, file_name, file_type, user_email,
                'pending',
                'pending', 'pending', insert_created_time
            ))
        
        rows_inserted = cursor.rowcount
        conn.commit()
        
        logging.info(f"[SUCCESS] Inserted upload record: file_name={file_name}, user_email={user_email}, rows_inserted={rows_inserted}")
        
        cursor.close()
        conn.close()
        
        return True
        
    except Exception as e:
        logging.error(f"[ERROR] Failed to insert upload record: {str(e)}", exc_info=True)
        raise


def update_upload_status(
    doc_id: str,
    user_email: str,
    status: str,
    file_name: Optional[str] = None,
    created_time: Optional[str] = None,
    sharepoint_item_id: Optional[str] = None,
    sharepoint_folder_path: Optional[str] = None,
    sharepoint_drive_id: Optional[str] = None,
    sharepoint_web_url: Optional[str] = None,
    file_size_bytes: Optional[int] = None,
    error_message: Optional[str] = None,
    status_code: Optional[int] = None,
    extraction_status: Optional[str] = None,
    extraction_status_code: Optional[int] = None,
    upload_status: Optional[str] = None,
    upload_status_code: Optional[int] = None,
) -> bool:
    """
    Update upload status in DocumentUpload table
    """
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        # Build dynamic update query
        updates = ["Status = ?"]
        params = [status]
        
        if file_name:
            updates.append("FileName = ?")
            params.append(file_name)
   
        if created_time:
            updates.append("CreatedTime = ?")
            params.append(created_time)
        
        if sharepoint_item_id:
            updates.append("SharepointItemId = ?")
            params.append(sharepoint_item_id)
            
        if sharepoint_folder_path:
            updates.append("SharepointFolderPath = ?")
            params.append(sharepoint_folder_path)
            
        if sharepoint_drive_id:
            updates.append("SharepointDriveId = ?")
            params.append(sharepoint_drive_id)
            
        if sharepoint_web_url:
            updates.append("SharepointWebUrl = ?")
            params.append(sharepoint_web_url)
            
        if file_size_bytes:
            updates.append("FileSizeBytes = ?")
            params.append(file_size_bytes)
            
        if error_message:
            updates.append("ErrorMessage = ?")
            params.append(error_message)
        
        if status_code:
            updates.append("StatusCode = ?")
            params.append(status_code)
        
        if extraction_status:
            updates.append("ExtractionStatus = ?")
            params.append(extraction_status)
        
        if extraction_status_code is not None:
            updates.append("ExtractionStatusCode = ?")
            params.append(extraction_status_code)
        
        if upload_status:
            updates.append("UploadStatus = ?")
            params.append(upload_status)
        
        if upload_status_code is not None:
            updates.append("UploadStatusCode = ?")
            params.append(upload_status_code)
        
        # Add where clause - map doc_id parameter to DocId column
        params.append(doc_id)
        params.append(user_email)
        
        update_clause = ", ".join(updates)
        query = f"UPDATE {DOC_UPLOAD_SCHEMA}.{DOC_UPLOAD_TABLE} SET {update_clause} WHERE DocId = ? AND UserEmail = ?"
        
        cursor.execute(query, params)
        rows_affected = cursor.rowcount
        
        if rows_affected == 0:
            logging.warning(f"[WARNING] No rows updated for doc_id={doc_id}, user_email={user_email}. Record may not exist.")
        
        conn.commit()
        
        logging.info(f"[SUCCESS] Updated upload status: doc_id={doc_id}, status={status}, rows_affected={rows_affected}")
        
        cursor.close()
        conn.close()
        
        return True
        
    except Exception as e:
        logging.error(f"[ERROR] Failed to update upload status: {str(e)}", exc_info=True)
        raise


def get_upload_record(doc_id: str = None, file_name: str = None, user_email: str = None) -> Optional[Dict]:
    """
    Get upload record by doc_id and user_email, or by file_name and user_email
    """
    try:
        # Must have user_email
        if not user_email:
            logging.error("Missing required parameter: user_email")
            return None
        
        # Use doc_id if provided, otherwise use file_name
        if not doc_id and not file_name:
            logging.error("Missing lookup key: either doc_id or file_name required")
            return None
        
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        # Build query based on what lookup key is provided
        if doc_id:
            query = f"""
            SELECT 
                DocId, FileName, FileType, UserEmail,
                SharepointFolderPath, SharepointItemId, SharepointDriveId,
                SharepointWebUrl, FileSizeBytes, Status, ErrorMessage, CreatedTime
            FROM {DOC_UPLOAD_SCHEMA}.{DOC_UPLOAD_TABLE}
            WHERE DocId = ? AND UserEmail = ?
            """
            cursor.execute(query, (doc_id, user_email))
        else:
            # Look up by file_name if doc_id not provided
            query = f"""
            SELECT 
                DocId, FileName, FileType, UserEmail,
                SharepointFolderPath, SharepointItemId, SharepointDriveId,
                SharepointWebUrl, FileSizeBytes, Status, ErrorMessage, CreatedTime
            FROM {DOC_UPLOAD_SCHEMA}.{DOC_UPLOAD_TABLE}
            WHERE FileName = ? AND UserEmail = ?
            """
            cursor.execute(query, (file_name, user_email))
        
        row = cursor.fetchone()
        
        if not row:
            return None
        
        # Map to dictionary
        columns = [desc[0] for desc in cursor.description]
        record = dict(zip(columns, row))
        
        cursor.close()
        conn.close()
        
        return record
        
    except Exception as e:
        logging.error(f"[ERROR] Failed to get upload record: {str(e)}", exc_info=True)
        return None


def mark_upload_deleted(
    doc_id: str = None,
    file_name: str = None,
    user_email: str = None
) -> bool:
    """
    Mark upload as deleted and create audit trail record
    """
    try:
        # Must have user_email
        if not user_email:
            raise ValueError("Missing required parameter: user_email")
        
        # Need either doc_id or file_name for lookup
        if not doc_id and not file_name:
            raise ValueError("Missing lookup key: either doc_id or file_name required")
        
        conn = get_sql_connection()
        cursor = conn.cursor()
        
        curr_time = get_curr_time()
        
        # Get original upload record
        upload_record = get_upload_record(doc_id=doc_id, file_name=file_name, user_email=user_email)
        if not upload_record:
            raise ValueError(f"Upload record not found")
        
        # Get the actual doc_id from the record
        actual_doc_id = upload_record.get('DocId')
        
        # Insert into DocumentDelete (audit table)
        delete_query = f"""
        INSERT INTO {DOC_UPLOAD_SCHEMA}.{DOC_DELETE_TABLE} (
            File_Name, UserEmail, SharepointItemId,
            OriginalCreatedTime, DeletedTime, Status
        ) VALUES (?, ?, ?, ?, ?, ?)
        """
        
        cursor.execute(delete_query, (
            upload_record.get('FileName'),
            user_email,
            upload_record.get('SharepointItemId'),
            upload_record.get('CreatedTime'),
            curr_time,
            'deleted'
        ))
        
        # Mark upload as deleted in DocumentUpload table using DocId
        update_query = f"""
        UPDATE {DOC_UPLOAD_SCHEMA}.{DOC_UPLOAD_TABLE}
        SET Status = ?, UpdatedTime = ?
        WHERE DocId = ? AND UserEmail = ?
        """
        
        cursor.execute(update_query, ('deleted', curr_time, actual_doc_id, user_email))
        
        conn.commit()
        cursor.close()
        conn.close()
        
        logging.info(f"[SUCCESS] Marked upload as deleted: doc_id={actual_doc_id}, user_email={user_email}")
        return True
        
    except Exception as e:
        logging.error(f"[ERROR] Failed to mark upload deleted: {str(e)}", exc_info=True)
        raise

def load_prompt_schema_config(tile_name: str, prompt_id: str) -> dict:
    conn = None
    cursor = None
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        prompt_table = os.environ.get("PromptTable", "PromptTable_Staging")
        query = f"SELECT PromptSchema FROM [dbo].[{prompt_table}] WHERE ID = ? AND TileName = ?"
        
        cursor.execute(query, (prompt_id, tile_name))
        result = cursor.fetchone()
        
        if result and result[0]:
            config = json.loads(result[0])
            if isinstance(config, dict):
                return config
            if isinstance(config, list) and config:
                return config[0]
        return {}
    except Exception as e:
        logging.error(f"DB Error: {str(e)}")
        return {}
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def load_prompt_metadata(tile_name: str, prompt_id: str) -> dict:
    """
    Load prompt metadata for a tile/prompt pair.

    Returns a dict with:
      - schema_config: PromptSchema parsed as dict
      - task: Prompt task name from PromptTable(_Staging)
    """
    conn = None
    cursor = None
    try:
        conn = get_sql_connection()
        cursor = conn.cursor()
        prompt_table = os.environ.get("PromptTable", "PromptTable_Staging")
        query = f"SELECT PromptSchema, Task FROM [dbo].[{prompt_table}] WHERE ID = ? AND TileName = ?"

        cursor.execute(query, (prompt_id, tile_name))
        result = cursor.fetchone()

        if not result:
            return {"schema_config": {}, "task": ""}

        raw_schema, task = result[0], result[1]
        parsed_schema = {}
        if raw_schema:
            config = json.loads(raw_schema)
            if isinstance(config, dict):
                parsed_schema = config
            elif isinstance(config, list) and config:
                parsed_schema = config[0]

        return {
            "schema_config": parsed_schema,
            "task": (task or "")
        }
    except Exception as e:
        logging.error(f"DB Error (load_prompt_metadata): {str(e)}")
        return {"schema_config": {}, "task": ""}
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()


def load_prompt_task(tile_name: str, prompt_id: str) -> str:
    """Convenience helper to load only task name for prompt routing."""
    metadata = load_prompt_metadata(tile_name=tile_name, prompt_id=prompt_id)
    return metadata.get("task", "")