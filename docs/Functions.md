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
- `req` (func.HttpRequest): HTTP GET request containing:
  - `user_email` (query parameter): User's email address (converted to lowercase and trimmed)

### Returns (Output)
- `func.HttpResponse`: JSON response with grouped prompt tiles
  - Status Code: 200 (OK) - Success with prompt data
  - Status Code: 500 (Internal Server Error) - SQL query failure
  - Content-Type: application/json
  - Structure: Dictionary with TileName as key, array of prompt items as value

### Technical Overview
Retrieves prompt tiles from PromptTable in Azure SQL Database with role-based access control filtering. Queries UserAccessEmail table to get allowlist of authorized users. Applies two filtering rules:
1. "Blank Workbook" task hidden unless user in allowed_emails
2. "Image" task hidden unless user in user_email_image allowlist

Results grouped by TileName and returned as JSON with UTF-8 encoding (ensure_ascii=False) for international character support. Database connection closed in try-finally block.

### Business Overview
Core feature-gating mechanism for prompt UI. Enables personalized prompt discovery based on user role. Controls access to premium features (Blank Workbook, Image generation) through email-based allowlisting. Ensures end users only see prompts available to their permission level.

### Exceptions
- Database connectivity errors (pyodbc): HTTP 500 with error message
- Invalid SQL query: HTTP 500 with detailed error description

### Example

**Request: **
```
GET /api/fetch_prompts?user_email=
```

**Success Response (HTTP 200):**
```json
{
  "Marketing Workbook": [
    {
      "id": "prompt_001",
      "title": "Content Generation",
      "prompt": "<html>...</html>",
      "order": 1,
      "group": "Marketing"
    }
  ],
  "Development": [
    {
      "id": "prompt_002",
      "title": "Code Review",
      "prompt": "<html>...</html>",
      "order": 2,
      "group": "Development"
    }
  ]
}
```
**Error Response (HTTP 500):**

```json
{
  "error": "SQL fetch failed: Connection timeout"
}
````

----

## get_audience_details

### Args (Input)
- `req` (func.HttpRequest): HTTP GET request containing:
  - `user_email` (query parameter): User's email address (converted to lowercase and trimmed)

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

**Request:**

```
GET /api/get_audience_details?user_email=
```


**Success Response (HTTP 200):**
```json
[
    {
        "id": "aud_001",
        "title": "AI Sentiment",
        "description": "Audiences segmented by AI adoption sentiment",
        "subAudiences": [
            {
                "id": "sub_001",
                "title": "AI Optimist",
                "description": "Users with positive AI outlook",
                "order": 1
            },
            {
                "id": "sub_002",
                "title": "AI Neutral",
                "description": "Users with neutral AI stance",
                "order": 2
            }
        ]
    },
    {
        "id": "aud_002",
        "title": "Developers",
        "description": "Developer audience segmentation",
        "subAudiences": [...]
    }
]
```
**Error Response (HTTP 500):**
```json
{

    "error": "Failed to retrieve or process audience details.",
    "details": "Database connection failed"

}
```

---
## prompthistory

### Args (Input)
- `req` (func.HttpRequest): HTTP POST request with JSON body containing:
  - `parameters.user_email` (string): User's email address (required)
  - `parameters.chat_session_id` (string): Unique chat session identifier (required)

### Returns (Output)
- `func.HttpResponse`: JSON array of prompt history records
  - Status Code: 200 (OK) - Success with history data
  - Status Code: 400 (Bad Request) - Invalid JSON or missing required parameters
  - Status Code: 404 (Not Found) - No data found for session
  - Status Code: 500 (Internal Server Error) - Database or unexpected error
  - Content-Type: application/json

### Technical Overview
- Parses incoming request body as JSON with nested parameters object
- Extracts user_email and chat_session_id from parameters dictionary
- Validates user_email is not empty (returns HTTP 400 if missing)
- Calls get_prompt_history(user_email, chat_session_id) utility function to retrieve data
- Returns formatted conversation transcript from utility function result
- Encodes response as UTF-8 JSON (ensure_ascii=False) for international character support
- Implements granular error handling for JSON parsing, missing keys, missing data, database errors
- Logs successful completion with debug output of first 500 characters of response
- Comprehensive exception catching covers all error scenarios with appropriate HTTP status codes

### Business Overview
- Enables users to view their complete chat history and conversation context
- Supports multi-turn dialogue with persistent state tracking across sessions
- Used by UI to display conversation timeline and enable user reference to previous queries/responses
- Allows users to review response history, sources, and refinements
- Critical for maintaining conversational context across sessions and enabling context-aware follow-ups
- Supports audit trail and conversation recovery scenarios

### Exceptions
- JSON parsing error (json.JSONDecodeError): HTTP 400 with "Invalid JSON format in request body" message
- Missing parameter (KeyError): HTTP 400 with specific missing parameter name (user_email or chat_session_id)
- No data found (ValueError): HTTP 404 with error description
- Database error (pyodbc.Error): HTTP 500 with "Database query failed" message and details
- Unexpected error (Exception): HTTP 500 with "Something went wrong" message and exception details

### Example

**Request:**
```json
POST /api/prompthistory
{
    "parameters": {
        "user_email": "user@microsoft.com",
        "chat_session_id": "sess_12345"
    }
}
```
**Success Response (HTTP 200):**


```json
[
    {
        "timestamp": "2025-11-28T10:30:00Z",
        "user_query": "Generate marketing content",
        "assistant_response": "Here is marketing content...",
        "task_type": "Content Generation"
    },
    {
        "timestamp": "2025-11-28T10:35:00Z",
        "user_query": "Refine the tone",
        "assistant_response": "Updated content with refined tone..."
    }
]
```
**Error Response (HTTP 400):**

```json
{
    "error": "User email is required"
}
```
---

