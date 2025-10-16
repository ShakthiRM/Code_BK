
from utils.utils_connections import get_sql_connection
import logging
import os
from datetime import datetime, timezone
from utils.utils_openai import model_selected

db_schema = os.getenv("ama_db_schema", "staging")

GAI_Responses= os.getenv("GAI_Responses", "GAI_Responses")
PromptHistoryTitle = os.getenv("PromptHistoryTitle", "PromptHistoryTitle")
PersonaListGet=os.getenv("PersonaListGet", "PersonaListGet")
DEFAULT_PARTITION_KEY = os.getenv("DEFAULT_PARTITION_KEY", "c837d785-89ac-51d0-a16e-27c9b2d7u3e0")


def get_persona_details(persona_row_key):
    query = f"SELECT * FROM {PersonaListGet} WHERE RowKey = ?"
    result = get_table_entities(query, [persona_row_key])

    if result:
        return result[0]
    else:
        return None
    

def get_impact_tracker_tasks(user_email):
    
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


def get_impact_leadership():
    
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
          
    conn = get_sql_connection()
    cursor = conn.cursor()
    
    query = "EXEC {db_schema}.[GetAMAUsersForMail]" 

    cursor.execute(query)
    rows = cursor.fetchall()

    column_names = [column[0] for column in cursor.description]

    data = [dict(zip(column_names, row)) for row in rows]

    return data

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


def update_response_failed(response_unformatted, retriever_type, aoai_endpoint, llm_error, no_of_iterations, row_key):
    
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
        no_of_iterations,
        aoai_endpoint,
        llm_error,
        row_key
    ))
    conn.commit()

    cursor.close()
    conn.close()

def insert_initial_response(task_type, params, trimmed_conversation):

    conn = get_sql_connection()
    cursor = conn.cursor()

    base_fields = [
        "Partitionkey", "RowKey", "ChatSessionID", "user_email", "model_selected", "audience_row_key",
        "query", "conversation", "search_intents", "current_msg_intent",
        "start_time", "status", "feedback", "task_type", "audience_selected", "tasks", "audience_id"
    ]

    base_values = [
        DEFAULT_PARTITION_KEY, params['row_key'], params['chat_session_id'], params['user_email'],
        model_selected, params['audience_row_key'], params['query'], trimmed_conversation,
        '', '', datetime.now(timezone.utc), 'WIP', params['feedback'], params['task_type'],
        params['audience_selected'], params['tasks'], params['audience_id']
    ]

    if task_type == "Blog Review & Refine" and params.get('blog_id'):
        base_fields.append("blog_id")
        base_values.append(params['blog_id'])
    elif task_type == "Image" and params.get('image_id'):
        base_fields.append("image_id")
        img_id = ",".join(params['image_id']) if isinstance(params['image_id'], list) else params['image_id']
        base_values.append(img_id)

    placeholders = ', '.join(['?' for _ in base_values])
    fields_str = ', '.join(base_fields)

    insert_query = f"""
        INSERT INTO {GAI_Responses} ({fields_str})
        VALUES ({placeholders})
    """

    cursor.execute(insert_query, tuple(base_values))
    conn.commit()

    cursor.close()
    conn.close()

def update_final_response(row_key, chat_session_id, user_email, results):

    conn = get_sql_connection()
    cursor = conn.cursor()

    update_query = f"""
        UPDATE {GAI_Responses}
        SET
            reply_unformatted = ?,
            reply_formatted = ?,
            retriever_final = ?,
            MessageTestingFile = ?,
            no_of_iterations = ?,
            llm_url = ?,
            llm_logs = ?,
            end_time = ?,
            status = 'DONE',
            Followup_Title1 = ?, Followup_Question1 = ?,
            Followup_Title2 = ?, Followup_Question2 = ?,
            Followup_Title3 = ?, Followup_Question3 = ?
        WHERE RowKey = ?
    """

    cursor.execute(update_query, (
        results['reply_unformatted'],
        results['reply_formatted'],
        results['retriever_type'],
        results['mt_filename'],
        results['no_of_iterations'],
        results['aoai_endpoint'],
        results['llm_logs'],
        datetime.now(timezone.utc),
        results['followup_questions'][0]["title"],
        results['followup_questions'][0]["Question"],
        results['followup_questions'][1]["title"],
        results['followup_questions'][1]["Question"],
        results['followup_questions'][2]["title"],
        results['followup_questions'][2]["Question"],
        row_key
    ))
    conn.commit()

    upsert_prompt_title(cursor, conn, chat_session_id, user_email, results['generated_title'])

    cursor.close()
    conn.close()


def update_response_error(aoai_endpoint,llm_logs, error_message, row_key):

    conn = get_sql_connection()
    cursor = conn.cursor()

    update_error_query = f"""
        UPDATE {GAI_Responses}
        SET
            reply_formatted = ?,
            reply_unformatted = ?,
            end_time = ?,
            status = 'FAILED',
            llm_url = ?,
            llm_logs = ?,
            llm_error_message = ?
        WHERE RowKey = ?
    """

    cursor.execute(update_error_query, (
        "Please try again!",
        "Please try again!",
        datetime.now(timezone.utc),
        aoai_endpoint,
        llm_logs,
        str(error_message),
        row_key
    ))
    conn.commit()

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

    # Parse existing logs and merge error into followup_generation section
    try:
        existing_logs = json.loads(row[0]) if row[0] else {"main_response": {}}
    except json.JSONDecodeError:
        logging.warning(f"Existing llm_logs for RowKey {row_key} is not valid JSON. Creating new structure.")
        existing_logs = {"main_response": {}}

    # Add error to followup_generation section
    existing_logs["followup_generation"] = followup_llm_logs or {
        "status": "error",
        "error_message": str(error_message),
        "timestamp": datetime.utcnow().isoformat()
    }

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

    # If followup_llm_logs is provided, read existing logs and merge
    updated_llm_logs = None
    if followup_llm_logs is not None:
        try:
            # Read existing llm_logs from database
            select_query = f"SELECT llm_logs FROM {GAI_Responses} WHERE RowKey = ?"
            cursor.execute(select_query, (row_key,))
            row = cursor.fetchone()

            if row and row[0]:
                # Parse existing logs
                try:
                    existing_logs = json.loads(row[0]) if isinstance(row[0], str) else row[0]
                except json.JSONDecodeError:
                    logging.warning(f"Existing llm_logs for RowKey {row_key} is not valid JSON. Creating new structure.")
                    existing_logs = {"main_response": {}, "followup_generation": {}}
            else:
                # No existing logs, create new structure
                logging.info(f"No existing llm_logs for RowKey {row_key}. Creating new structure.")
                existing_logs = {"main_response": {}, "followup_generation": {}}

            # Parse followup_llm_logs if it's a string
            if isinstance(followup_llm_logs, str):
                try:
                    followup_logs_parsed = json.loads(followup_llm_logs)
                except json.JSONDecodeError:
                    logging.error(f"followup_llm_logs is not valid JSON: {followup_llm_logs}")
                    followup_logs_parsed = {"error": "Invalid JSON", "raw": followup_llm_logs}
            else:
                followup_logs_parsed = followup_llm_logs

            # Update the followup_generation section
            existing_logs["followup_generation"] = followup_logs_parsed

            # Convert back to JSON string
            updated_llm_logs = json.dumps(existing_logs)
            logging.info(f"Updated llm_logs with followup generation logs for RowKey: {row_key}")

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