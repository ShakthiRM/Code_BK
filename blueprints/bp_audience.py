import azure.functions as func
import json
import logging
import os
import pandas as pd

from utils.utils_connections import get_sql_connection

bp_audience = func.Blueprint()

#SQL TABLES
allowed_subaudiences = os.getenv("allowed_subaudiences","allowed_subaudiences")
PersonaListGet=os.getenv("PersonaListGet", "PersonaListGet")
UserAccessEmail=os.getenv("UserAccessEmail","UserAccessEmail")

@bp_audience.function_name(name="get_audience_details")
@bp_audience.route(route="get_audience_details", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def get_audience_details(req: func.HttpRequest) -> func.HttpResponse:
    """
    Retrieves and groups audience/persona data with hierarchical organization and role-based access control.
    
    Args:
        req (func.HttpRequest): HTTP GET request object.
            - user_email (str, required): User's email address for access control and Policy Insiders filtering.
    
    Request:
        GET /api/get_audience_details?user_email=<user_email>
        Body: None
    
    Response:
        HTTP 200:
            [
                {
                    "id": "string",
                    "title": "string",
                    "description": "string",
                    "subAudiences": [
                        {"id": "string", "title": "string", "description": "string", "order": "int"}
                    ]
                }
            ]
    
    Error:
        HTTP 500: {"error": "Failed to retrieve or process audience details.", "details": "<error_message>"}
    """
    try:
        user_email = req.params.get("user_email", "").lower().strip()
        conn = get_sql_connection()
        cursor = conn.cursor()

        # Step 1: Query allowed emails
        sql_query_allowed_emails = f"SELECT user_email FROM {UserAccessEmail}"
        cursor.execute(sql_query_allowed_emails)
        rows_allowed_emails = cursor.fetchall()

        allowed_emails =[row[0].lower().strip() for row in rows_allowed_emails]
        columns_to_fetch = [
            "AudienceType",
            "CustomerType",
            "SubAudience",
            "RowKey",
            "Audience_Description",
            "audienceOrder",
            "audience_id"
        ]
        columns_str = ", ".join(columns_to_fetch)
        query = f"SELECT {columns_str} FROM {PersonaListGet}"
        logging.info(f"Executing SQL query: {query}")
        cursor.execute(query)
        rows = cursor.fetchall()
        column_names = [column[0] for column in cursor.description]
        data = [dict(zip(column_names, row)) for row in rows]
        logging.info(f"Fetched {len(data)} rows from {PersonaListGet}")
        df = pd.DataFrame(data)
        if 'SubAudience' not in df.columns:
            df['SubAudience'] = ""
        if 'Audience_Description' not in df.columns:
            df['Audience_Description'] = ""
        if 'audienceOrder' not in df.columns:
            df['audienceOrder'] = ""

        df = df.dropna(subset=["AudienceType", "CustomerType"])

        # allowed_combinations = {
        #     "AI Sentiment": ["AI Optimist", "AI Neutral", "AI Pessimist"],
        #     "BDM": ["BDM"],
        #     "Developers": ["Developers Overall", "AI Developer", "Developer Decision Maker", "Enterprise Developer", "ISV/SDC Developer"],
        #     "Gaming": ["General Gamers", "Xbox Gamers"],
        #     "Individual Buyers": ["Ambitious Iworker","Self-Employed Professional"],
        #     "ITDM": ["ITDM"],
        #     "iWorker":["iWorker"],
        #     "Microsoft 365 Consumer": ["Microsoft 365 Consumer"],
        #     "Policy Insiders": ["EU Total", "US Democrat", "US Republican", "US Total"],
        #     "Security Decision Maker": ["Security Decision Maker", "CISO", "C - 1", "Other C-Suite", "Risk and Privacy DM"],
        #     "SMB": ["SMB Overall", "Very Small Market", "Mid Market", "Upper Mid Market"],
        #     "Windows Replacers": ["Windows Replacers Overall", "Prosumers", "Gamers", "Creators"]
        # }
        try:
            allowed_combinations = json.loads(allowed_subaudiences)
        except json.JSONDecodeError as e:
            logging.error(f"Invalid JSON format for allowed_subaudiences: {str(e)}")
            allowed_combinations = {}

        filter_mask = df.apply(
            lambda row: (
                (
                    row["AudienceType"] == "SMB"
                    and row["CustomerType"] in allowed_combinations.get("SMB", [])
                    and row.get("SubAudience", "") == "Overall"
                )
                or (
                    row["AudienceType"] == "BDM"
                    and row.get("SubAudience", "") == "Overall"
                )
                or (
                    row["AudienceType"] in allowed_combinations
                    and row["CustomerType"] in allowed_combinations[row["AudienceType"]]
                    and row["AudienceType"] not in ["SMB", "BDM"]
                )
            ),
            axis=1
        )
        df = df[filter_mask]
        logging.info(f"Filtered DataFrame has {len(df)} rows after applying logic.")


        grouped_output = []
        for audience_type, group in df.groupby("AudienceType"):
                    
            if audience_type == "Policy Insiders" and user_email not in allowed_emails:
                continue 

            subaudiences = []
            if "audienceOrder" in group.columns:
                try:
                    group['audienceOrder'] = pd.to_numeric(group['audienceOrder'], errors='coerce')
                    group_sorted = group.sort_values(by="audienceOrder", ascending=True)
                except Exception as e:
                    logging.warning(f"Could not convert 'audienceOrder' to numeric for sorting: {e}")
                    group_sorted = group 
            else:
                group_sorted = group
            
            for _, row in group_sorted.iterrows():
                subaudiences.append({
                    "id": row.get("RowKey", ""),
                    "title": row.get("CustomerType", ""),
                    "description": row.get("Audience_Description", ""),
                    "order": row.get("audienceOrder", "")
                })

            audience_description = group["Audience_Description"].iloc[0] if "Audience_Description" in group.columns and not group["Audience_Description"].empty else ""
            audienceid = group["audience_id"].iloc[0] if "Audience_Description" in group.columns and not group["audience_id"].empty else ""
            audience_obj = {
                #"id": audience_type.lower().replace(" ", "-"),
                "id":audienceid,
                "title": audience_type,
                "description": audience_description,
                "subAudiences": subaudiences
            }
            grouped_output.append(audience_obj)
        
        grouped_output.sort(key=lambda x: x["title"].lower())
        logging.info(f"Generated grouped output for {len(grouped_output)} audience types.")

        return func.HttpResponse(
            json.dumps(grouped_output, ensure_ascii=False),
            mimetype="application/json",
            status_code=200
        )

    except Exception as e:
        logging.exception("An error occurred in get_audience_details:")
        return func.HttpResponse(
            json.dumps({"error": "Failed to retrieve or process audience details.", "details": str(e)}),
            mimetype="application/json",
            status_code=500
        )
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()
        logging.info("SQL connection and cursor closed.")
