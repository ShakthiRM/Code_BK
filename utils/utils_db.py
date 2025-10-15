
from utils.utils_connections import get_sql_connection
import logging
import os

ama_user_task_sp = os.getenv("ama_user_task_sp", "GetAMAUserTasks_Staging")
get_ama_leaders_sp = os.getenv("get_ama_leaders_sp","staging.GetAMALeaders")

GAI_Responses= os.getenv("GAI_Responses", "GAI_Responses")

def get_impact_tracker_tasks(user_email):
    
    conn = get_sql_connection()
    cursor = conn.cursor()

    sp_name = ama_user_task_sp
    sql_query = f"EXEC dbo.{sp_name} ?"

    logging.info(f"Executing SQL SP - {sp_name} for user_email: {user_email}")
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

    sp_name = get_ama_leaders_sp
    sql_query = f"EXEC {sp_name}"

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

    columns_to_fetch = [
        "user_email",
    ]
    columns_str = ", ".join(columns_to_fetch)
    query = f"""
        SELECT DISTINCT {columns_str}
        FROM {GAI_Responses}
    """ 

    cursor.execute(query)
    rows = cursor.fetchall()

    column_names = [column[0] for column in cursor.description]

    data = [dict(zip(column_names, row)) for row in rows]

    return data
