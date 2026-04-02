import azure.functions as func
import json
import logging
import os

from utils.utils_connections import get_sql_connection

bp_sidebar = func.Blueprint()

db_schema = os.getenv("ama_db_schema", "staging")


@bp_sidebar.function_name(name="FetchSidebarContent")
@bp_sidebar.route(route="fetch_sidebar_content", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def fetch_sidebar_content(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves dynamic sidebar content for the Explore AMA panel.
    
    Sections: carousel, tryItOut, whatsNew — all served from SidebarContent table.
    Only active items (IsActive = 1) are returned, ordered by Section and DisplayOrder.

    Request:
        GET /api/fetch_sidebar_content?user_email=<user_email>

    Response:
        Success (HTTP 200):
        {
            "carousel": [ { "id": "...", "title": "...", "description": "...", "gradientType": "...", "promptType": "...", "promptId": 1, "order": 1 } ],
            "tryItOut": [ { "id": "...", "title": "...", "description": "...", "promptType": "...", "promptId": 3, "order": 1 } ],
            "whatsNew": [ { "id": "...", "text": "...", "category": "new", "order": 1 } ]
        }

        Error (HTTP 400): {"error": "user_email is required"}
        Error (HTTP 500): {"error": "SQL fetch failed: ..."}
    """
    try:
        user_email = req.params.get("user_email", "").lower().strip()
        if not user_email:
            return func.HttpResponse(
                json.dumps({"error": "user_email is required"}),
                status_code=400,
                mimetype="application/json"
            )

        allowed_schemas = {"staging", "prod"}
        if db_schema not in allowed_schemas:
            logging.error(f"Invalid db_schema: {db_schema}")
            return func.HttpResponse(
                json.dumps({"error": "Invalid database schema"}),
                status_code=400,
                mimetype="application/json"
            )

        conn = get_sql_connection()
        cursor = conn.cursor()

        sql_query = (
            f"SELECT ID, Section, ItemID, Title, Description, PromptType, "
            f"PromptID, GradientType, Category, DisplayOrder "
            f"FROM [{db_schema}].SidebarContent WHERE IsActive = 1 "
            f"ORDER BY Section, DisplayOrder"
        )
        cursor.execute(sql_query)
        rows = cursor.fetchall()

        grouped_result = {}
        for row in rows:
            section = row[1]  # Section
            item_id = row[2]  # ItemID
            title = row[3]    # Title
            description = row[4]  # Description
            prompt_type = row[5]  # PromptType
            prompt_id = row[6]    # PromptID
            gradient_type = row[7]  # GradientType
            category = row[8]      # Category
            display_order = row[9]  # DisplayOrder

            if section == "carousel":
                item = {
                    "id": item_id,
                    "title": title,
                    "description": description,
                    "gradientType": gradient_type,
                    "promptType": prompt_type,
                    "promptId": prompt_id,
                    "order": display_order
                }
            elif section == "tryItOut":
                item = {
                    "id": item_id,
                    "title": title,
                    "description": description,
                    "promptType": prompt_type,
                    "promptId": prompt_id,
                    "order": display_order
                }
            elif section == "whatsNew":
                item = {
                    "id": item_id,
                    "text": title,
                    "category": category,
                    "order": display_order
                }
            else:
                continue

            if section not in grouped_result:
                grouped_result[section] = []
            grouped_result[section].append(item)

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
