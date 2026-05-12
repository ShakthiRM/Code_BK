import azure.functions as func
import json
import logging
import os

from utils.utils_connections import get_sql_connection

bp_prompt = func.Blueprint()

#SQL TABLES
UserAccessEmail=os.getenv("UserAccessEmail","UserAccessEmail")
PromptTable=os.getenv("PromptTable","PromptTable")


def _parse_email_list(raw_value) -> list:
    """Parse a JSON array string of emails into a normalized lowercase list."""
    try:
        return [e.strip().lower() for e in json.loads(raw_value or "[]") if isinstance(e, str) and e.strip()]
    except (json.JSONDecodeError, TypeError):
        return []


@bp_prompt.function_name(name="FetchPrompts")
@bp_prompt.route(route="fetch_prompts", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def fetch_all_prompts(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves and groups available prompt tiles with role-based access control.
    
    Args:
        req (func.HttpRequest): HTTP GET request object.
            Query Parameters:
                - user_email (str, required): User's email address for access control filtering.
    
    Request:
        Method: GET
        URL: /api/fetch_prompts?user_email=<user_email>
        
    Response:
        Success (HTTP 200):
        {
            "Marketing Workbook": [
                {
                    "id": "prompt_001",
                    "title": "Content Generation",
                    "prompt": "<html><body>Prompt content...</body></html>",
                    "order": 1,
                    "group": "Marketing"
                }
            ],
            "Development": [
                {
                    "id": "prompt_002", 
                    "title": "Code Review",
                    "prompt": "<html><body>Prompt content...</body></html>",
                    "order": 2,
                    "group": "Development"
                }
            ]
        }
        
        Error (HTTP 500):
        {
            "error": "SQL fetch failed: Connection timeout"
        }
    """
    try:
        user_email = req.params.get("user_email", "").lower().strip()
        conn = get_sql_connection()
        cursor = conn.cursor()

        # Step 1: Query allowed emails
        sql_query_allowed_emails = f"SELECT user_email FROM {UserAccessEmail}"
        cursor.execute(sql_query_allowed_emails)
        rows_allowed_emails = cursor.fetchall()
        allowed_emails = [row[0].lower().strip() for row in rows_allowed_emails]    
        sql_query = f"SELECT ID, TileName, Task, Prompt_HTML, [Order],[Group], PromptSchema, [Badge], [Subtitle], [allowed_users], [restricted_users] FROM [{PromptTable}]"
        cursor.execute(sql_query)
        columns = [col[0] for col in cursor.description]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        # user_email_blog = [
        #     "v-sabirami@microsoft.com",
        #     "v-pgatiyala@microsoft.com",
        #     "v-senallappa@microsoft.com",
        #     "v-arymittal@microsoft.com",
        #     "v-jshubham@microsoft.com",
        #     "v-sanjuyadav@microsoft.com",
        #     "v-mkarthika@microsoft.com",
        #     "v-kmosha@microsoft.com",
        #     "v-kmosha@microsoft.com",
        #     "Romani.Patel@microsoft.com",
        #     "ropate@microsoft.com",
        #     "v-shaikso@microsoft.com",
        #     "v-bikkasanir@microsoft.com",
        #     "v-rishavraj@microsoft.com",
        #     "v-harithash@microsoft.com",
        #     "v-dharsans@microsoft.com"
        # ]
        user_email_image = [
            "v-sabirami@microsoft.com",
            "v-pgatiyala@microsoft.com",
            "v-senallappa@microsoft.com",
            "v-arymittal@microsoft.com",
            "v-jshubham@microsoft.com",
            "v-sanjuyadav@microsoft.com",
            "v-mkarthika@microsoft.com",
            "v-kmosha@microsoft.com",
        ]

        # Step 3: Format results
        grouped_result = {}
        for row in rows:
            task_name = row["Task"].strip()
            tile = row["TileName"]
            if task_name == "Blank Workbook" and user_email not in allowed_emails:
                continue
            # if task_name == "Blog Review & Refine" and user_email not in user_email_blog:
            #     continue
            if task_name == "Image" and user_email not in user_email_image:
                continue
           
            # Parse PromptSchema JSON if present
            prompt_schema = None
            if row.get("PromptSchema"):
                try:
                    prompt_schema = json.loads(row["PromptSchema"])
                except (json.JSONDecodeError, TypeError):
                    prompt_schema = None

            prompt_value = row["Prompt_HTML"]
            badge_value = row.get("Badge")

            # Handle role-based access control
            allowed_users = _parse_email_list(row.get("allowed_users"))
            restricted_users = _parse_email_list(row.get("restricted_users"))
            
            if not user_email.startswith("v-"):
                if allowed_users and user_email not in allowed_users:
                    badge_value, prompt_value, prompt_schema = "coming_soon", "<p>Coming soon</p>", None

                if restricted_users and user_email in restricted_users:
                    badge_value, prompt_value, prompt_schema = "coming_soon", "<p>Coming soon</p>", None

            item = {
                "id": row["ID"],
                "title": row["Task"],
                "prompt": prompt_value,
                "order": row["Order"],
                "group": row["Group"],
                "badge": badge_value,
                "subtitle": row.get("Subtitle"),
                "prompt_schema": prompt_schema
            }

            if tile not in grouped_result:
                grouped_result[tile] = []
            grouped_result[tile].append(item)

        # Step 4: Clean up and return
        cursor.close()
        conn.close()

        return func.HttpResponse(
            json.dumps(grouped_result, ensure_ascii=False),
            status_code=200,
            mimetype="application/json"
        )

    except Exception as e:
        logging.error(f"SQL fetch error: {str(e)}")
        return func.HttpResponse(
            json.dumps({"error": f"SQL fetch failed: {str(e)}"}),
            status_code=500,
            mimetype="application/json"
        )