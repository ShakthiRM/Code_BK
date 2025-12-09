- [fetch_all_prompts](#fetch_all_prompts)
- [get_audience_details](#get_audience_details)
- [prompthistory](#prompthistory)
- [overall_feedback_sql](#overall_feedback_sql)
- [update_feedback_sql](#update_feedback_sql)
- [MyTask](#mytask)
- [share_session_id_mapping](#share_session_id_mapping)
- [share_session_history](#share_session_history)
- [promptflow](#promptflow)
- [generate_followup_endpoint](#generate_followup_endpoint)
- [blog](#blog)
- [blogcontenthistory](#blogcontenthistory)
- [blogPreviewFiles](#blogpreviewfiles)
- [upload_images](#upload_images)
- [process_images](#process_images)
- [imageMyFiles](#imagemyfiles)
- [imagePreviewFiles](#imagepreviewfiles)
- [health_check_critical](#health_check_critical)
- [impacttracker_tasks](#impacttracker_tasks)
- [impacttracker_leaders](#impacttracker_leaders)
- [impacttracker_update](#impacttracker_update)
---
## fetch_all_prompts

### Args (Input)
- `req` (func.HttpRequest): HTTP GET request with query parameters
  - `user_email` (string, required): User's email address for access control filtering

### Returns (Output)
- `func.HttpResponse`: JSON response with grouped prompt tiles
  - Status Code: 200 (OK) - Success with prompt data
  - Status Code: 500 (Internal Server Error) - SQL query or connection failure
  - Content-Type: application/json
  - Structure: Dictionary with TileName as key, array of prompt items as value

### Technical Overview
- Extracts user_email from query parameters and normalizes (lowercase, trimmed)
- Establishes SQL connection using get_sql_connection() utility function
- Queries UserAccessEmail table to retrieve list of authorized users for feature access
- Queries PromptTable to retrieve all available prompts with columns: ID, TileName, Task, Prompt_HTML, Order, Group
- Applies role-based filtering rules: (1) "Blank Workbook" task hidden unless user in allowed_emails, (2) "Image" task hidden unless user in user_email_image allowlist
- Groups filtered results by TileName using Python dictionary
- Returns UTF-8 encoded JSON response (ensure_ascii=False) for international character support
- Properly closes database cursor and connection in try-except block

### Business Overview
- Core feature-gating mechanism for prompt UI interface
- Enables personalized prompt discovery based on user role and permissions
- Controls access to premium features (Blank Workbook, Image generation) through email-based allowlisting
- Ensures end users only see prompts available to their permission level
- Supports multi-audience prompt presentation grouped by category (TileName)

### Exceptions
- Database connectivity errors (pyodbc): HTTP 500 with error message
- Invalid SQL query: HTTP 500 with detailed error description
- Missing user_email parameter: Function will use empty string (no validation error)

### Example


**Success Response (HTTP 200):**
```json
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
    ],
    "Blank Workbook": [
        {
            "id": "prompt_003",
            "title": "Blank Workbook",
            "prompt": "<html><body>Blank workbook prompt...</body></html>",
            "order": 1,
            "group": "Advanced"
        }
    ]
}
```**Error Response (HTTP 500):**
```json
{
    "error": "SQL fetch failed: Connection timeout"
}
```
----
## get_audience_details

### Args (Input)
- `req` (func.HttpRequest): HTTP GET request with query parameters
  - `user_email` (string, required): User's email address for access control and Policy Insiders filtering

### Returns (Output)
- `func.HttpResponse`: JSON array of audience objects with nested subaudiences
  - Status Code: 200 (OK) - Success with audience data
  - Status Code: 500 (Internal Server Error) - Processing or database failure
  - Content-Type: application/json
  - Structure: Array of audience objects with id, title, description, and subAudiences array

### Technical Overview
- Fetches PersonaListGet table with 7 columns: AudienceType, CustomerType, SubAudience, RowKey, Audience_Description, audienceOrder, audience_id
- Converts SQL results to pandas DataFrame for efficient filtering and grouping
- Applies multi-condition filter logic using lambda functions: SMB audiences with "Overall" SubAudience, BDM audiences with "Overall" SubAudience, other audiences matching allowed_combinations dictionary
- Handles missing columns by initializing with empty strings
- Drops rows with null AudienceType or CustomerType values
- Groups results by AudienceType using pandas groupby()
- Sorts subaudiences numerically by audienceOrder field (with error handling for non-numeric values)
- Returns UTF-8 encoded JSON response (ensure_ascii=False)
- Properly closes database cursor and connection in finally block

### Business Overview
- Provides audience/persona segmentation for targeting prompts and responses
- Enables hierarchical organization of audiences (main categories with subcategories)
- Supports 11 audience types: AI Sentiment, BDM, Developers, Gaming, ITDM, iWorker, Microsoft 365 Consumer, Policy Insiders, Security Decision Maker, SMB, Windows Replacers
- Implements role-based access control restricting Policy Insiders to authorized email addresses
- Drives UI audience selector dropdown and determines response generation parameters
- Allows business to control which audience combinations are visible to users

### Exceptions
- Database connectivity errors (pyodbc): HTTP 500 with error details
- Audience filtering logic errors: HTTP 500 with exception traceback
- Numeric conversion failures: Warning logged, sorting skipped but continues execution

### Example
**Success Response (HTTP 200):**
```json
[
    {
        "id": "aud_001",
        "title": "SMB",
        "description": "Small and Medium Business audience",
        "subAudiences": [
            {
                "id": "subaud_001",
                "title": "Overall",
                "description": "General SMB audience"
            },
            {
                "id": "subaud_002",
                "title": "Retail",
                "description": "SMB Retail sub-audience"
            }
        ]
    },
    {
        "id": "aud_002",
        "title": "BDM",
        "description": "Business Decision Makers",
        "subAudiences": [
            {
                "id": "subaud_003",
                "title": "Overall",
                "description": "General BDM audience"
            }
        ]
    }
]
```**Error Response (HTTP 500):**
```json
{
    "error": "Failed to retrieve or process audience details.",
    "details": "Database connection failed"
}
```
---
