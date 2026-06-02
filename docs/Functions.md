# API Functions Documentation

> This reference documents all HTTP and timer-trigger endpoints exposed by the **GAI Audience Assistant** Azure Functions service. Functions are grouped by feature domain and blueprint module. Each entry covers the HTTP method, URL, request/response schema, and error codes.
>
> **Authentication**: All HTTP endpoints require an `x-functions-key` header unless explicitly marked as **anonymous**. Timer-triggered functions execute automatically on their configured schedule.

## Table of Contents

| # | Function | Method | Description |
|---|----------|--------|-------------|
| **Prompts & Audience** | | | |
| 1 | [FetchPrompts](#fetchprompts) | `GET` | Retrieves and groups available prompt tiles with role-based access control |
| 2 | [get_audience_details](#get_audience_details) | `GET` | Retrieves and groups audience/persona data with hierarchical organization |
| **Chat History** | | | |
| 3 | [prompthistory](#prompthistory) | `POST` | Retrieves conversation history for specific chat sessions |
| **Feedback** | | | |
| 4 | [overall_feedback_sql](#overall_feedback_sql) | `POST` | Stores user session feedback and ratings in the database |
| 5 | [update_feedback_sql](#update_feedback_sql) | `POST` | Updates like/dislike feedback for AI responses with toggle functionality |
| **Sessions & Sharing** | | | |
| 6 | [MyTask](#mytask) | `GET` | Retrieves user's chat session tasks with titles and audience information |
| 7 | [share_session_id_mapping](#share_session_id_mapping) | `POST` | Creates a mapping between share session ID and chat session |
| 8 | [share_session_history](#share_session_history) | `GET` | Retrieves shared conversation history for a given share session ID |
| **Promptflow (Core)** | | | |
| 9 | [promptflow](#promptflow) | `POST` | Main AI processing endpoint that handles user queries and generates responses |
| 10 | [generate_followup](#generate_followup) | `POST` | Generates follow-up questions for an existing AI response |
| **Health** | | | |
| 11 | [health_check_critical](#health_check_critical) | `GET/POST` | Health check endpoint for critical functions |
| 12 | [health_check_timer](#health_check_timer) | Timer | Hourly timer trigger that runs the critical health checks automatically |
| **Impact Tracker** | | | |
| 13 | [impacttracker_tasks](#impacttracker_tasks) | `POST` | Retrieves impact tracker tasks and summary metrics for a specific user |
| 14 | [impacttracker_leaders](#impacttracker_leaders) | `POST` | Retrieves the list of leadership contacts for impact tracker |
| 15 | [impacttracker_update](#impacttracker_update) | `POST` | Submit impact tracker updates for completed tasks |
| 16 | [impacttracker_snooze](#impacttracker_snooze) | `POST` | Snoozes the impact tracker submission modal for a given number of days |
| 17 | [impacttracker_mail](#impacttracker_mail) | `POST` | Manually triggers impact tracker reminder emails |
| 18 | [impacttracker_mail_trigger](#impacttracker_mail_trigger) | Timer | Weekly timer trigger (Fridays 09:00 UTC) that sends impact tracker reminder emails |
| **Sidebar** | | | |
| 19 | [FetchSidebarContent](#fetchsidebarcontent) | `GET` | Retrieves dynamic sidebar content (carousel, tryItOut, whatsNew sections) |
| **Blog** | | | |
| 20 | [Blog](#blog) | `POST` | Uploads a blog document file to Blob Storage and records metadata in SQL |
| 21 | [BlogMyFiles](#blogmyfiles) | `POST` | Lists all blog files uploaded by a user |
| 22 | [BlogPreviewFiles](#blogpreviewfiles) | `POST` | Returns a time-limited SAS URL to preview a specific blog file |
| **Image** | | | |
| 23 | [ValidateAndExtractImages](#validateandextractimages) | `POST` | Validates an uploaded image and extracts structured metadata via vision LLM |
| 24 | [UploadImages](#uploadimages) | `POST` | Uploads one or more images to Blob Storage and records metadata in SQL |
| 25 | [ProcessImages](#processimages) | `POST` | Asynchronously processes uploaded images via AI pipeline |
| 26 | [ImageMyFiles](#imagemyfiles) | `POST` | Lists all image files uploaded by a user |
| 27 | [ImagePreviewFiles](#imagepreviewfiles) | `POST` | Returns a time-limited SAS URL to preview a specific image file |
| **SharePoint** | | | |
| 28 | [TestSharePointAccess](#testsharepointaccess) | `GET` | Tests SharePoint Graph API connectivity using Managed Identity |
| 29 | [ExploreSharePointFolder](#exploresharepointfolder) | `POST` | Lists files and folders in a SharePoint directory |
| 30 | [UploadTextToSharePoint](#uploadtexttosharepoint) | `POST` | Uploads a file to SharePoint and records metadata in SQL |
| 31 | [ReadSharePointDocument](#readsharepointdocument) | `POST` | Extracts structured text content from a SharePoint document |
| 32 | [ValidateAndExtract](#validateandextract) | `POST` | Validates and extracts schema-driven content from an uploaded document |
| 33 | [DeleteDocument](#deletedocument) | `POST` | Deletes a document from SharePoint and marks it deleted in SQL |
| **Promptflow (Async)** | | | |
| 34 | [promptflow_submit](#promptflow_submit) | `POST` | Submits a promptflow job for async durable processing; returns immediately with row_key |
| 35 | [promptflow_status](#promptflow_status) | `GET` | Polls the status of a submitted promptflow job by chat_session_id + row_key |
| **ML / Testing** | | | |
| 36 | [InvokeAIHubEndpoint](#invokeaihubendpoint) | `POST` | Invokes an Azure ML Online Endpoint (Promptflow deployment) via Managed Identity |
| 37 | [CallSampleEndpoint](#callsampleendpoint) | `POST` | Sends N parallel requests to a sample Azure ML endpoint for load testing |
| 38 | [ml_openai_testing](#ml_openai_testing) | `POST` | Sends parallel requests to an Azure OpenAI endpoint for load testing |
| 39 | [RunParallelTests](#runparalleltests) | `POST` | Runs N parallel promptflow end-to-end tests and uploads results to Blob Storage |

---

**Prompts & Audience** · `bp_prompt.py`, `bp_audience.py`
> Prompt tile retrieval and audience/persona data with role-based access control.

---

## FetchPrompts

> **Azure Function name**: `FetchPrompts` | **Python function**: `fetch_all_prompts` | **Blueprint**: `bp_prompt.py`

### Overview
Retrieves and groups available prompt tiles from the database with role-based access control. Returns prompts organized by tile name, with certain prompts restricted to authorized users only.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address used for access control filtering. Determines visibility of restricted prompts. |


### Request

**Method:** `GET`

**URL:** `/api/fetch_prompts`

**Query Parameters:**
| Parameter | Required | Description |
|-----------|----------|-------------|
| `user_email` | Yes | User's email address |

**Body:** None


### Response

#### Success Response (HTTP 200)

**Content-Type:** `application/json`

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
    ]
}
```
#### Error Response (HTTP 500):
```json
{
    "error": "SQL fetch failed: Connection timeout"
}
```

---

## get_audience_details

### Overview

Retrieves and groups audience/persona data with hierarchical organization and role-based access control. Returns audiences organized by type with nested sub-audiences, filtering "Policy Insiders" based on user authorization.

### Args
  

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address for access control and Policy Insiders filtering. |
 

### Request Body
 
**Method:** `GET`

**URL:** `/api/get_audience_details?user_email=<user_email>`

**Body:** None

### Response Body
**HTTP 200 - Success**

**Content-Type:** `application/json`
```json
[
    {
        "id": "string",
        "title": "string",
        "description": "string",
        "subAudiences": [
            {
                "id": "string",
                "title": "string",
                "description": "string",
                "order": "int"
            }
        ]
    }
]
```

**Error Response (HTTP 500):**
 
```json

{
    "error": "Failed to retrieve or process audience details.",
    "details": "<error_message>"
}

```
 

Example:

```json
[
    {
        "id": "ai-sentiment-001",
        "title": "AI Sentiment",
        "description": "Audiences segmented by AI adoption sentiment",
        "subAudiences": [
            {
                "id": "row_001",
                "title": "AI Optimist",
                "description": "Users with positive AI outlook",
                "order": 1
            },
            {
                "id": "row_002",
                "title": "AI Neutral",
                "description": "Users with neutral AI stance",
                "order": 2
            }
        ]
    },
    {
        "id": "developers-001",
        "title": "Developers",
        "description": "Developer audience segmentation",
        "subAudiences": [
            {
                "id": "row_004",
                "title": "AI Developer",
                "description": "Developers focused on AI/ML",
                "order": 1
            }
        ]
    }
]
```

---

**Chat History** · `bp_chat.py`
> Session message history retrieval.

---

## prompthistory

### Overview

Retrieves conversation history for specific chat sessions. Returns all messages, responses, timestamps, and metadata for a user's chat session(s).  

### Args
 

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address. |
| `chat_session_id` | `string` | No | Specific chat session ID to retrieve history for. If not provided, returns all sessions. |

### Request Body
**Method:** `POST`

**URL:** `/api/prompthistory`


**Body:**

```json

{

    "parameters": {
        "user_email": "string",
        "chat_session_id": "string"
    }
}

```
### Response Body
**HTTP 200 - Success**
**Content-Type:** `application/json`
```json
[
    {
        "chat_session_id": "string",
        "row_key": "string",
        "user_query": "string",
        "response": "string",
        "timestamp": "string",
        "audience_selected": "string",
        "task_type": "string"
    }
]
```
### Exception
  

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing user_email, invalid JSON format, or missing required parameters |
| 404 | Not Found | No data found for the specified user/session |
| 500 | Internal Server Error | Database query failure or unexpected exception |
  

### Example
  
**Request:**

```bash
"parameters": {
    "user_email": "john_123@microsoft.com",
    "chat_session_id": "session_12345"
}


```

**Response:**

```json
[
    {
        "chat_session_id": "session_12345",
        "row_key": "response_001",
        "user_query": "What are the latest AI trends?",
        "response": "<p>Based on current research, the latest AI trends include...</p>",
        "timestamp": "2024-12-03T10:30:00Z",
        "audience_selected": "AI Developer",
        "task_type": "Information Retrieval"
    },
    {
        "chat_session_id": "session_12345",
        "row_key": "response_002",
        "user_query": "Tell me more about machine learning",
        "response": "<p>Machine learning is a subset of AI that...</p>",
        "timestamp": "2024-12-03T10:35:00Z",
        "audience_selected": "AI Developer",
        "task_type": "Educational Content"

    }
]

```
---

**Feedback** · `bp_feedback.py`
> Session-level ratings and per-response like/dislike feedback.

---

## overall_feedback_sql

### Overview
Stores user session feedback and ratings in the database. Captures user satisfaction data including textual feedback and numeric ratings for analytics and improvement purposes.


### Args
| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address. |
| `session_feedback` | `string` | No | User's textual feedback about the session experience. |
| `feedback_rating` | `int` | No | Numeric rating for the session (e.g., 1-5 scale). |


### Request Body

**Method:** `POST`

**URL:** `/api/OverallFeedback`


**Body:**
```json
{
    "parameters": {
        "user_email": "string",
        "session_feedback": "string",
        "feedback_rating": int
    }
}
```

### Response Body
**HTTP 200 - Success**
**Content-Type:** `application/json`

```json
{
    "status": "success",
    "message": "Feedback inserted for User: <user_email>"
}
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing required user_email parameter |
| 500 | Internal Server Error | Database insertion failure or unexpected exception |


### Example
**Request:**
```json
{
    "parameters": 
    {
        "user_email": "john.doe@microsoft.com",
        "session_feedback": "Great experience with the AI assistant. Very helpful responses!",
        "feedback_rating": 5
    }
}
```

**Response:**
```json
{
    "status": "success",
    "message": "Feedback inserted for User: john.doe@microsoft.com"
}
```

---

## update_feedback_sql

### Overview
Updates like/dislike feedback for AI responses with toggle functionality and multi-audience support. Supports single audience, multi-audience (single key), and combined audience feedback scenarios.


### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `chat_session_id` | `string` | Yes | The chat session identifier. |
| `row_key` | `string` | Yes | The unique row key of the response to update. |
| `feedback` | `string` | Yes | Feedback value - "like" or "dislike". Toggling the same value clears the feedback. |
| `audience_row_key` | `string` | No | Audience identifier for multi-audience responses. Required for multi-audience scenarios. |


### Request Body

**Method:** `POST`

**URL:** `/api/FeedbackUpdate`


**Body:**
```json
{
    "parameters": {
        "chat_session_id": "string",
        "row_key": "string",
        "feedback": "string",
        "audience_row_key": "string"
    }
}
```


### Response Body

**HTTP 200 - Success**

**Content-Type:** `text/plain`

```text
Successfully updated feedback for RowKey=<row_key>, ChatSessionID=<chat_session_id>, audience_row_key=<audience_row_key>
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing required parameters or invalid audience_row_key |
| 404 | Not Found | No record found with the specified RowKey/ChatSessionID |
| 500 | Internal Server Error | Database update failure or unexpected exception |

### Example

**Request (Single Audience):**
```json
{
    "parameters": 
    {
        "chat_session_id": "session_12345",
        "row_key": "response_001",
        "feedback": "like"
    }
}
```

**Request (Multi-Audience):**
```json
{
    "parameters": {
        "chat_session_id": "session_12345",
        "row_key": "response_001",
        "feedback": "like",
        "audience_row_key": "aud_001"
    }
}
```

**Response:**
```text
Successfully updated feedback for RowKey=response_001, ChatSessionID=session_12345, audience_row_key=aud_001
```

---

**Sessions & Sharing** · `bp_chat.py`
> Chat session task lists and shareable conversation links.

---

## MyTask

### Overview
Retrieves a list of user's chat session tasks with titles and audience information. Returns all chat sessions for a user sorted by most recent first, with combined title and audience information.


### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address to filter tasks. |



### Request Body
**Method:** `GET`

**URL:** `/api/MyTask?user_email=<user_email>`

**Body:** None


### Response Body

**HTTP 200 - Success**

**Content-Type:** `application/json`

```json
[
    {
        "chat_session_id": "string",
        "title": "string",
        "time_date": "string"
    }
]
```



### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing required user_email query parameter |
| 500 | Internal Server Error | Database query failure or unexpected exception |



### Example

**Response:**
```json
[
    {
        "chat_session_id": "session_12345",
        "title": "AI Trends Analysis - AI Developer",
        "time_date": "2024-12-03T10:30:00"
    },
    {
        "chat_session_id": "session_12346",
        "title": "Marketing Strategy - BDM",
        "time_date": "2024-12-02T15:45:00"
    }
]
```

---

## share_session_id_mapping

### Overview
Creates a mapping between share session ID and chat session for enabling conversation sharing. Allows users to share their chat conversations with others by creating a shareable link that maps to the original session.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address. |
| `share_session_id` | `string` | Yes | Unique identifier for the shared session (generated by client). |
| `chat_session_id` | `string` | Yes | Original chat session identifier to share. |
| `row_key` | `string` | Yes | Row key up to which conversation should be shared. |
| `audience_row_key` | `string` | No | Audience identifier for multi-audience responses. |



### Request Body

**Method:** `POST`

**URL:** `/api/share_session_id_mapping`

**Body:**
```json
{
    "parameters": {
        "user_email": "string",
        "share_session_id": "string",
        "chat_session_id": "string",
        "row_key": "string",
        "audience_row_key": "string"
    }
}
```



### Response Body

**HTTP 200 - Success**

**Content-Type:** `application/json`

```json
{
    "status": "success",
    "message": "Share session ID <share_session_id> mapped to chat session ID <chat_session_id> for user <user_email>."
}
```


### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Invalid JSON format or missing required parameters |
| 500 | Internal Server Error | Database query failure or unexpected exception |


### Example

**Request:**
```json
{
    "parameters": {
        "user_email": "john.doe@microsoft.com",
        "share_session_id": "share_abc123",
        "chat_session_id": "session_12345",
        "row_key": "response_003",
        "audience_row_key": "aud_001"
    }
}
```

**Response:**
```json
{
    "status": "success",
    "message": "Share session ID share_abc123 mapped to chat session ID session_12345 for user john.doe@microsoft.com."
}
```

---

## share_session_history

### Overview
Retrieves shared conversation history for a given share session ID. Returns the conversation messages that were shared via the share_session_id_mapping endpoint, allowing recipients to view shared chat sessions.


### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `share_session_id` | `string` | Yes | The unique share session identifier. |


### Request Body

**Method:** `GET`

**URL:** `/api/share_session_history?share_session_id=<share_session_id>`

**Body:** None

### Response Body

**HTTP 200 - Success**

**Content-Type:** `application/json`

```json
[
    {
        "row_key": "string",
        "user_query": "string",
        "response": "string",
        "timestamp": "string",
        "audience_selected": "string",
        "task_type": "string"
    }
]
```


### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing required share_session_id query parameter |
| 404 | Not Found | No audience_row_key found for the specified share_session_id |
| 500 | Internal Server Error | Database query failure or unexpected exception |



### Example

**Request:**
```bash
curl -X GET "https://<function-app>.azurewebsites.net/api/share_session_history?share_session_id=share_abc123" \
  -H "x-functions-key: <your-function-key>"
```

**Response:**
```json
[
    {
        "row_key": "response_001",
        "user_query": "What are the latest AI trends?",
        "response": "<p>Based on current research, the latest AI trends include...</p>",
        "timestamp": "2024-12-03T10:30:00Z",
        "audience_selected": "AI Developer",
        "task_type": "Information Retrieval"
    },
    {
        "row_key": "response_002",
        "user_query": "Tell me more about machine learning",
        "response": "<p>Machine learning is a subset of AI that...</p>",
        "timestamp": "2024-12-03T10:35:00Z",
        "audience_selected": "AI Developer",
        "task_type": "Educational Content"
    }
]
```

---

**Promptflow (Core)** · `bp_promptflow.py`, `bp_followup.py`
> Primary LLM generation pipeline and follow-up question synthesis.

---

## promptflow

### Overview
Main AI processing endpoint that handles user queries and generates audience-specific responses. Uses Azure OpenAI to generate tailored content based on the selected audience, task type, and conversation context.


### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address. |
| `chat_session_id` | `string` | Yes | Unique chat session identifier. |
| `query` | `string` | Yes | User's question or prompt. |
| `audience_selected` | `string` | Yes | Target audience name (e.g., "AI Developer", "BDM"). |
| `audience_row_key` | `string` | Yes | Audience identifier from database. |
| `task_type` | `string` | Yes | Type of task (e.g., "Content Generation", "Information Retrieval"). |
| `conversation` | `string` | No | Previous conversation context for multi-turn conversations. |
| `prompt_version` | `int` | No | Version of prompt template to use (default: 1). |


### Request Body

**Method:** `POST`

**URL:** `/api/promptflow`

**Body:**
```json
{
    "parameters": {
        "user_email": "string",
        "chat_session_id": "string",
        "query": "string",
        "audience_selected": "string",
        "audience_row_key": "string",
        "task_type": "string",
        "conversation": "string",
        "prompt_version": int
    }
}
```


### Response Body

**HTTP 200 - Success**

**Content-Type:** `application/json`

```json
{
    "status": "success",
    "row_key": "string",
    "chat_session_id": "string",
    "reply": "string",
    "reply_unformatted": "string",
    "audience_selected": "string",
    "generated_title": "string",
    "followup_questions": ["string"]
}
```


### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Invalid JSON format, missing required parameters, or invalid parameter values |
| 500 | Internal Server Error | LLM generation failure, database error, or unexpected exception |

**Error Responses:**

**HTTP 400/500:**
```json
{
    "status": "error",
    "error": "<error_description>",
    "details": "<error_message>"
}
```


### Example

**Request:**
```json
{
    "parameters": {
        "user_email": "john.doe@microsoft.com",
        "chat_session_id": "session_12345",
        "query": "What are the key messaging strategies for AI products?",
        "audience_selected": "AI Developer",
        "audience_row_key": "aud_001",
        "task_type": "Content Generation",
        "conversation": "",
        "prompt_version": 1
    }
}
```

**Response:**
```json
{
    "status": "success",
    "row_key": "response_001",
    "chat_session_id": "session_12345",
    "reply": "<p><strong>Key Messaging Strategies for AI Products</strong></p><p>When targeting AI Developers...</p>",
    "reply_unformatted": "Key Messaging Strategies for AI Products\n\nWhen targeting AI Developers...",
    "audience_selected": "AI Developer",
    "generated_title": "AI Product Messaging Strategies",
    "followup_questions": [
        "What specific AI use cases resonate most with developers?",
        "How should we address concerns about AI ethics in messaging?",
        "What technical proof points are most compelling?"
    ]
}
```

---

## generate_followup

> **Azure Function name**: `generate_followup` | **Blueprint**: `bp_followup.py`

### Overview

Generates follow-up questions for an existing AI response on-demand. This standalone endpoint allows the UI to request follow-ups without re-running the main promptflow, enabling asynchronous follow-up generation after the initial response has been delivered.


### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `row_key` | string | Yes | Unique row key of the response to generate follow-ups for |
| `chat_session_id` | string | Yes | Chat session identifier |
| `user_email` | string | Yes | User's email address |
| `query` | string | Yes | Original user query |
| `response_unformatted` | string | Yes | Unformatted AI response text |
| `audience_selected` | string | Yes | Target audience name |
| `task_type` | string | Yes | Type of task (e.g., "Content Generation") |
| `conversation` | string | No | Previous conversation context |
| `audience_row_key` | string | Yes | Audience identifier from database |
| `prompt_version` | int | No | Version of prompt template (default: 1) |


### Request Body

**Method:** `POST`

**URL:** `/api/generate_followup`

> This endpoint is called asynchronously after promptflow to avoid blocking the initial response.


**Body:**
```json
{
    "parameters": {
        "row_key": "string",
        "chat_session_id": "string",
        "user_email": "string",
        "query": "string",
        "response_unformatted": "string",
        "audience_selected": "string",
        "task_type": "string",
        "conversation": "string",
        "audience_row_key": "string",
        "prompt_version": 1
    }
}
```

### Response Body

**HTTP 200 - Success**

**Content-Type:** `application/json`

```json
{
    "status": "success",
    "row_key": "string",
    "chat_session_id": "string",
    "generated_title": "string",
    "followup_questions": ["string"],
    "llm_logs": {}
}
```


### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing required fields, invalid JSON format, or missing parameters |
| 500 | Internal Server Error | RowKey not found, follow-up generation failure, or unexpected exception |

### Example

**Request:**
```json
{
    "parameters": {
        "row_key": "response_001",
        "chat_session_id": "session_12345",
        "user_email": "john.doe@microsoft.com",
        "query": "What are the key messaging strategies for AI products?",
        "response_unformatted": "Key Messaging Strategies for AI Products\n\nWhen targeting AI Developers, focus on technical capabilities...",
        "audience_selected": "AI Developer",
        "task_type": "Content Generation",
        "conversation": "",
        "audience_row_key": "aud_001",
        "prompt_version": 1
    }
}
```

**Response:**
```json
{
    "status": "success",
    "row_key": "response_001",
    "chat_session_id": "session_12345",
    "generated_title": "AI Product Messaging Strategies",
    "followup_questions": [
        "What specific AI use cases resonate most with developers?",
        "How should we address concerns about AI ethics in messaging?",
        "What technical proof points are most compelling?"
    ],
    "llm_logs": {
        "model": "gpt-4",
        "tokens_used": 350,
        "latency_ms": 1200
    }
}
```

---

**Health** · `bp_health.py`
> Manual and scheduled health checks for critical system components.

---

## health_check_critical

### Overview

 Health check endpoint for critical functions: promptflow and generate_followup.

    Tests:
    1. Database connectivity with latency tracking
    2. All Azure OpenAI instances (LLM + embedding models)
    3. Promptflow: End-to-end RAG pipeline
    4. Generate followup: Follow-up question generation

    Returns comprehensive status report and sends email to configured recipients.



### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| None | - | - | This endpoint requires no parameters |


### Request Body

**Method:** `GET` or `POST`

**URL:** `/api/health/critical_functions`



**Body:** None


### Response Body

**HTTP 200 - Healthy**

**Content-Type:** `application/json`

```json
{
    "overall_status": "healthy",
    "trigger": "manual",
    "timestamp": "2024-12-03T10:30:00Z",
    "checks": {
        "database": {
            "status": "healthy",
            "latency_ms": 45.2
        },
        "azure_openai": {
            "status": "healthy",
            "instances": [
                {"endpoint": "https://aoai-instance-1.openai.azure.com", "status": "healthy"},
                {"endpoint": "https://aoai-instance-2.openai.azure.com", "status": "healthy"}
            ]
        },
        "promptflow": {
            "status": "healthy",
            "latency_ms": 2500.5
        },
        "generate_followup": {
            "status": "healthy",
            "latency_ms": 1200.3
        }
    }
}
```

**HTTP 503 - Unhealthy**

**Content-Type:** `application/json`

```json
{
    "overall_status": "unhealthy",
    "trigger": "manual",
    "timestamp": "2024-12-03T10:30:00Z",
    "checks": {
        "database": {
            "status": "unhealthy",
            "error": "Connection timeout after 30 seconds"
        },
        "azure_openai": {
            "status": "healthy",
            "instances": []
        },
        "promptflow": {
            "status": "unhealthy",
            "error": "LLM generation failed: Rate limit exceeded"
        },
        "generate_followup": {
            "status": "healthy",
            "latency_ms": 1200.3
        }
    }
}
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 503 | Service Unavailable | One or more critical components failed health check |


### Example

**Request:**
```bash
curl -X GET "https://<function-app>.azurewebsites.net/api/health/critical_functions" \
  -H "x-functions-key: <your-function-key>"
```

**Response (Healthy):**
```json
{
    "overall_status": "healthy",
    "trigger": "manual",
    "timestamp": "2024-12-03T10:30:00Z",
    "checks": {
        "database": {
            "status": "healthy",
            "latency_ms": 45.2
        },
        "azure_openai": {
            "status": "healthy",
            "instances": [
                {"endpoint": "https://aoai-eastus.openai.azure.com", "status": "healthy", "latency_ms": 320.1},
                {"endpoint": "https://aoai-westus.openai.azure.com", "status": "healthy", "latency_ms": 285.7}
            ]
        },
        "promptflow": {
            "status": "healthy",
            "latency_ms": 2500.5,
            "test_query": "Health check test query"
        },
        "generate_followup": {
            "status": "healthy",
            "latency_ms": 1200.3
        }
    },
    "email_sent": true
}
```

---

## health_check_timer

> **Azure Function name**: `health_check_timer` | **Blueprint**: `bp_health.py` | **Trigger type**: Timer

### Overview

Hourly timer trigger that automatically runs the same critical health checks as `health_check_critical`. Can be disabled via the `RUN_HEALTH_CHECK` environment variable.

### Schedule

| Field | Value | Description |
|-------|-------|-------------|
| **CRON expression** | `0 0 * * * *` | Every hour at minute 0 |
| **run_on_startup** | `false` | Does not run when the host starts |
| **Controlled by** | `RUN_HEALTH_CHECK` env var | Set to `1` (default) to enable, any other value to disable |

### Behavior

- Reads `RUN_HEALTH_CHECK` environment variable (default `1`).
- If disabled, logs a skip message and returns immediately.
- Otherwise runs the full critical health check suite (database, Azure OpenAI, promptflow, generate_followup).
- Logs execution timestamp at INFO level on each run.

---

**Impact Tracker** · `bp_impact.py`
> Submission, reporting, snooze, and reminder workflows for the impact tracking feature.

---

## impacttracker_tasks

> **Azure Function name**: `impacttracker_tasks` | **Blueprint**: `bp_impact.py`

### Overview

Retrieves impact tracker tasks and a summary of submission metrics for a specific user. Returns the full task list plus aggregated stats: tasks completed, impact submitted, cost avoidance, and time savings.


### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address to filter tasks |



### Request Body

**Method:** `POST`

**URL:** `/api/impacttracker/tasks`

**Headers:**
| Header | Required | Description |
|--------|----------|-------------|
| `x-functions-key` | Yes | Azure Function authentication key |
| `Content-Type` | Yes | `application/json` |

**Body:**
```json
{
    "parameters": {
        "user_email": "string"
    }
}
```


### Response Body

**HTTP 200 - Success**

**Content-Type:** `application/json`

```json
{
    "success": true,
    "data": [
        {
            "task_id": "string",
            "task_name": "string",
            "task_description": "string",
            "created_date": "string",
            "status": "string"
        }
    ],
    "summary": {
        "total_tasks_completed": 5,
        "impact_submitted": 3,
        "impact_yet_to_submit": 2,
        "total_cost_avoidance": "$100K",
        "total_time_saving": "3 Weeks"
    },
    "message": "Impact tracker tasks retrieved successfully"
}
```


### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing required user_email parameter |
| 500 | Internal Server Error | Database query failure or unexpected exception |

**Error Responses:**

**HTTP 400:**
```json
{
    "error": "User email is required"
}
```

**HTTP 500:**
```json
{
    "error": "Something went wrong.",
    "details": "<error_message>"
}
```



### Example

**Request:**
```json
{
    "parameters": {
        "user_email": "john.doe@microsoft.com"
    }
}
```

**Response:**
```json
{
    "success": true,
    "data": [
        {
            "task_id": "task_001",
            "task_name": "Q4 Marketing Campaign Analysis",
            "task_description": "Analyze impact of AI-generated content on campaign performance",
            "created_date": "2024-12-01T09:00:00Z",
            "status": "pending"
        },
        {
            "task_id": "task_002",
            "task_name": "Developer Engagement Report",
            "task_description": "Track developer engagement metrics from AI assistant usage",
            "created_date": "2024-12-02T14:30:00Z",
            "status": "completed"
        }
    ],
    "summary": {
        "total_tasks_completed": 2,
        "impact_submitted": 1,
        "impact_yet_to_submit": 1,
        "total_cost_avoidance": "$50K",
        "total_time_saving": "1 Weeks"
    },
    "message": "Impact tracker tasks retrieved successfully"
}
```

---

## impacttracker_leaders

### Overview

Retrieves the list of leadership contacts for impact tracker submissions. Returns all available leaders that users can select when submitting their impact reports.



### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| None | - | - | This endpoint requires no parameters |



### Request Body

**Method:** `POST`

**URL:** `/api/impacttracker/leadership`


**Body:**
```json
{}
```
or
```json
{
    "parameters": {}
}
```



### Response Body

**HTTP 200 - Success**

**Content-Type:** `application/json`

```json
{
    "success": true,
    "data": [
        {
            "leader_id": "string",
            "leader_name": "string",
            "leader_email": "string",
            "department": "string"
        }
    ],
    "count": 3,
    "message": "Leadership list for Impact tracker retrieved successfully"
}
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 500 | Internal Server Error | Database query failure or unexpected exception |

### Example

**Response:**
```json
{
    "success": true,
    "data": [
        {
            "leader_id": "leader_001",
            "leader_name": "Jane Smith",
            "leader_email": "jane.smith@microsoft.com",
            "department": "Marketing"
        },
        {
            "leader_id": "leader_002",
            "leader_name": "John Johnson",
            "leader_email": "john.johnson@microsoft.com",
            "department": "Engineering"
        },
        {
            "leader_id": "leader_003",
            "leader_name": "Emily Davis",
            "leader_email": "emily.davis@microsoft.com",
            "department": "Product"
        }
    ],
    "count": 3,
    "message": "Leadership list for Impact tracker retrieved successfully"
}
```

---

## impacttracker_update

> **Azure Function name**: `impacttracker_update` | **Blueprint**: `bp_impact.py`

### Overview

Submits impact tracker feedback and task submissions for a user. Records the measurable impact of completed tasks including impact description and leadership attribution.

### Args

| Parameter | Type | Location | Required | Description |
|-----------|------|----------|----------|-------------|
| `user_email` | string | `parameters` | Yes | Email address of the user submitting the impact updates |
| `task_submissions` | array | `parameters` | Yes | Array of task submission objects containing task impact details |

**task_submissions array object structure:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `task_id` | string | Yes | Unique identifier of the task being updated |
| `impact_description` | string | Yes | Description of the impact or outcome of completing the task |
| `leader_id` | string | No | ID of the leadership contact to attribute this impact to (from `impacttracker/leadership`) |

### Request Body

**Method:** `POST`

**URL:** `/api/impacttracker/update`

**Headers:**
| Header | Required | Description |
|--------|----------|-------------|
| `x-functions-key` | Yes | Azure Function authentication key |
| `Content-Type` | Yes | `application/json` |

```json
{
    "parameters": {
        "user_email": "string",
        "task_submissions": [
            {
                "task_id": "string",
                "impact_description": "string",
                "leader_id": "string"
            }
        ]
    }
}
```

### Response Body

**HTTP 200 - Success:**

```json
{
    "success": true,
    "data": {
        "submission_id": "string",
        "submitted_at": "string",
        "tasks_submitted": 1,
        "tasks_not_submitted": 0
    },
    "message": "Impact feedback submitted successfully"
}
```

### Exception

| Status Code | Error Type | Description |
|-------------|-----------|-------------|
| 400 | Bad Request | Missing required `user_email` parameter |
| 500 | Internal Server Error | All task submissions failed, database error, or unexpected exception |

**Error Responses:**

**HTTP 400:**
```json
{
    "error": "User email is required"
}
```

**HTTP 500:**
```json
{
    "error": "Failed to submit impact"
}
```
or
```json
{
    "error": "Something went wrong.",
    "details": "<error_message>"
}
```

### Example

**Request:**

```json
{
    "parameters": {
        "user_email": "john.doe@microsoft.com",
        "task_submissions": [
            {
                "task_id": "task_001",
                "impact_description": "Automated report generation saved 2 hours of manual work",
                "leader_id": "leader_001"
            }
        ]
    }
}
```

**Response:**

```json
{
    "success": true,
    "data": {
        "submission_id": "sub_abc123def456",
        "submitted_at": "2024-01-15T14:30:00Z",
        "tasks_submitted": 1,
        "tasks_not_submitted": 0
    },
    "message": "Impact feedback submitted successfully"
}
```

---

## impacttracker_snooze

> **Azure Function name**: `impacttracker_snooze` | **Blueprint**: `bp_impact.py`

### Overview

Snoozes the impact tracker submission modal for a specific user for a given number of days. The snooze expiry date is stored and returned so the UI can suppress the modal until that date.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address |
| `snooze_days` | int | Yes | Number of days to snooze the modal |
| `snooze_reason` | string | No | Optional reason for snoozing |

### Request Body

**Method:** `POST`

**URL:** `/api/impacttracker/snooze`

**Headers:**
| Header | Required | Description |
|--------|----------|-------------|
| `x-functions-key` | Yes | Azure Function authentication key |
| `Content-Type` | Yes | `application/json` |

```json
{
    "parameters": {
        "user_email": "string",
        "snooze_days": 7,
        "snooze_reason": "string"
    }
}
```

### Response Body

**HTTP 200 - Success:**

```json
{
    "success": true,
    "data": {
        "snooze_until": "2024-12-10T00:00:00Z"
    },
    "message": "Modal snoozed for 7 days"
}
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing `user_email` or non-numeric `snooze_days` |
| 500 | Internal Server Error | Database update failure or unexpected exception |

### Example

**Request:**
```json
{
    "parameters": {
        "user_email": "john.doe@microsoft.com",
        "snooze_days": 7,
        "snooze_reason": "Out of office"
    }
}
```

**Response:**
```json
{
    "success": true,
    "data": {
        "snooze_until": "2024-12-10T00:00:00Z"
    },
    "message": "Modal snoozed for 7 days"
}
```

---

## impacttracker_mail

> **Azure Function name**: `impacttracker_mail` | **Blueprint**: `bp_impact.py`

### Overview

Manually triggers impact tracker reminder emails. If `user_email` is provided, sends only to that user. If omitted, sends to all unique AMA users. Returns per-user send results with a `207 Multi-Status` when some emails fail.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | No | Target user email. If omitted, emails all unique AMA users. |

### Request Body

**Method:** `POST`

**URL:** `/api/impacttracker/mail`

**Headers:**
| Header | Required | Description |
|--------|----------|-------------|
| `x-functions-key` | Yes | Azure Function authentication key |
| `Content-Type` | Yes | `application/json` |

```json
{
    "parameters": {
        "user_email": "string"
    }
}
```

### Response Body

**HTTP 200 - All emails sent successfully:**

Returns the per-user send results array from `process_impact_tracker_emails`.

**HTTP 207 - Partial success (some emails failed):**

Returns the same structure with individual failure details.

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 500 | Internal Server Error | Unexpected exception during email processing |

---

## impacttracker_mail_trigger

> **Azure Function name**: `impacttracker_mail_trigger` | **Blueprint**: `bp_impact.py` | **Trigger type**: Timer

### Overview

Weekly timer trigger that automatically sends impact tracker reminder emails to all unique AMA users every Friday at 09:00 UTC. Can be disabled by setting the `trigger_impact_intercept` environment variable to `0`.

### Schedule

| Field | Value | Description |
|-------|-------|-------------|
| **CRON expression** | `0 0 9 * * 5` | Every Friday at 09:00:00 UTC |
| **run_on_startup** | `false` | Does not run when the host starts |
| **Controlled by** | `trigger_impact_intercept` env var | Set to `1` to enable, `0` to disable |

### Behavior

- Calls `get_unique_ama_users()` to retrieve all AMA users.
- Calls `process_impact_tracker_emails(unique_users)` to send reminder emails.
- Logs the UTC timestamp and per-user email results on each execution.
- If `trigger_impact_intercept` is `0`, logs skip message and returns without sending.

---

**Sidebar** · `bp_sidebar.py`
> Dynamic sidebar content for the Explore AMA panel.

---

## FetchSidebarContent

> **Azure Function name**: `FetchSidebarContent` | **Blueprint**: `bp_sidebar.py`

### Overview

Retrieves dynamic sidebar content for the Explore AMA panel. Returns only active items (`IsActive = 1`) grouped by section, ordered by `DisplayOrder`. Sections served: `carousel`, `tryItOut`, `whatsNew`.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address (required for access validation) |

### Request Body

**Method:** `GET`

**URL:** `/api/fetch_sidebar_content?user_email=<user_email>`

**Body:** None

### Response Body

**HTTP 200 - Success:**

**Content-Type:** `application/json`

```json
{
    "carousel": [
        {
            "id": "string",
            "title": "string",
            "description": "string",
            "gradientType": "string",
            "promptType": "string",
            "promptId": 1,
            "order": 1
        }
    ],
    "tryItOut": [
        {
            "id": "string",
            "title": "string",
            "description": "string",
            "promptType": "string",
            "promptId": 3,
            "order": 1
        }
    ],
    "whatsNew": [
        {
            "id": "string",
            "text": "string",
            "category": "new",
            "order": 1
        }
    ]
}
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing `user_email` query parameter or invalid `ama_db_schema` env var |
| 500 | Internal Server Error | SQL fetch failure or unexpected exception |

**Error Responses:**

**HTTP 400:**
```json
{ "error": "user_email is required" }
```
or
```json
{ "error": "Invalid database schema" }
```

**HTTP 500:**
```json
{ "error": "SQL fetch failed: <error_message>" }
```

### Example

**Request:**
```bash
curl -X GET "https://<function-app>.azurewebsites.net/api/fetch_sidebar_content?user_email=john.doe@microsoft.com" \
  -H "x-functions-key: <your-function-key>"
```

**Response:**
```json
{
    "carousel": [
        {
            "id": "item_001",
            "title": "AI Content Generator",
            "description": "Generate audience-specific content with one click",
            "gradientType": "blue",
            "promptType": "content",
            "promptId": 1,
            "order": 1
        }
    ],
    "tryItOut": [
        {
            "id": "item_002",
            "title": "Try Audience Messaging",
            "description": "Test a quick audience message generation",
            "promptType": "message",
            "promptId": 3,
            "order": 1
        }
    ],
    "whatsNew": [
        {
            "id": "item_003",
            "text": "Multi-audience mode now available",
            "category": "new",
            "order": 1
        }
    ]
}
```

---

**Blog** · `bp_blog.py`
> Blog document upload, file listing, and SAS preview URL generation.

---

## Blog

> **Azure Function name**: `Blog` | **Blueprint**: `bp_blog.py`

### Overview

Uploads a blog document file to Blob Storage (`capdevdmssecurestorage / ama-blog-content`) and records metadata in SQL. Triggers AI-based status processing via `blog_status_update` after upload.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `file` | file | Yes | Document file to upload (multipart form field) |
| `blog_id` | string | Yes | Unique identifier for the blog entry |
| `user_email` | string | Yes | User's email address |

### Request Body

**Method:** `POST`

**URL:** `/api/blog`

**Content-Type:** `multipart/form-data`

| Form Field | Type | Required | Description |
|------------|------|----------|-------------|
| `file` | file | Yes | Document file to upload |
| `blog_id` | string | Yes | Blog entry identifier |
| `user_email` | string | Yes | User email address |

### Response Body

**HTTP 200 - Success:**

```json
{
    "status": "Success",
    "message": "..."
}
```

**HTTP 400 - Processing error or missing fields:**

```text
"No file uploaded. Please select a file to upload."
"No file selected."
"Missing required fields: blog_id, user_email"
"Uploaded file is empty."
```

**HTTP 500 - Internal error:**

```text
"Error: <exception_message>"
```

---

## BlogMyFiles

> **Azure Function name**: `BlogMyFiles` | **Blueprint**: `bp_blog.py`

### Overview

Lists all blog files previously uploaded by a user, ordered by most recent upload time.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address |

### Request Body

**Method:** `POST`

**URL:** `/api/BlogMyFiles`

**Content-Type:** `application/json`

```json
{
    "parameters": {
        "user_email": "string"
    }
}
```

### Response Body

**HTTP 200 - Success:**

```json
[
    {
        "blog_id": "string",
        "file_name": "string",
        "modified_time": "2024-12-01T09:00:00"
    }
]
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing `user_email` or invalid JSON |
| 500 | Internal Server Error | Database query failure |

---

## BlogPreviewFiles

> **Azure Function name**: `BlogPreviewFiles` | **Blueprint**: `bp_blog.py`

### Overview

Returns time-limited SAS URLs (2-hour expiry) for all files under a specific blog entry for a user, enabling secure in-browser preview from Blob Storage (`ama-blog-content`).

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address |
| `blog_id` | string | Yes | Blog entry identifier to preview |

### Request Body

**Method:** `POST`

**URL:** `/api/BlogPreviewFiles`

**Content-Type:** `application/json`

```json
{
    "parameters": {
        "user_email": "string",
        "blog_id": "string"
    }
}
```

### Response Body

**HTTP 200 - Success:**

```json
[
    {
        "blog_id": "string",
        "file_name": "string",
        "file_link": "https://capdevdmssecurestorage.blob.core.windows.net/ama-blog-content/<blob_name>?<sas_token>",
        "expiry_time": "2024-12-01T11:00:00+00:00",
        "modified_time": "2024-12-01T09:00:00"
    }
]
```

`file_link` is `null` if SAS generation fails for a particular file.

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing `user_email` or invalid JSON |
| 500 | Internal Server Error | Database query failure |

---

**Image** · `bp_image.py`
> Image upload, AI vision extraction, processing, file listing, and SAS preview URL generation.

---

## ValidateAndExtractImages

> **Azure Function name**: `ValidateAndExtractImages` | **Blueprint**: `bp_image.py`

### Overview

Single-image endpoint. Validates an uploaded image (size, extension, blank/corrupt check), extracts structured metadata via a vision LLM call, logs to the `DocUpload` SQL table, and asynchronously uploads the original to SharePoint. Only the first image is processed; additional files in the multipart body are ignored.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `images` | file | Yes | Image file (first file in the `images` multipart field is used) |
| `user_email` | string | Yes | User's email address |

### Request Body

**Method:** `POST`

**URL:** `/api/validate_and_extract_images`

**Content-Type:** `multipart/form-data`

| Form Field | Type | Required | Description |
|------------|------|----------|-------------|
| `images` | file(s) | Yes | Image file(s); only the first is processed |
| `user_email` | string | Yes | User email address |

### Response Body

**HTTP 200 - Success:**

```json
{
    "success": true,
    "data": {
        "fileMetadata": {
            "docId": "string",
            "fileName": "string",
            "contentType": "string",
            "sizeBytes": 12345,
            "width": 1920,
            "height": 1080
        },
        "optionLabel": "Option 1",
        "copyText": "string",
        "imageVisualPosition": "string",
        "uiElements": "string",
        "layoutStructure": "string"
    },
    "error": null
}
```

**HTTP 400/413/415/422/500 - Failure:**

```json
{
    "success": false,
    "data": null,
    "error": {
        "code": "VALIDATION_ERROR | FILE_TOO_LARGE | UNSUPPORTED_FILE_TYPE | INVALID_IMAGE_CONTENT | IMAGE_ANALYSIS_FAILED | INTERNAL_SERVER_ERROR | DOCUPLOAD_CREATE_FAILED",
        "message": "string",
        "docId": "string or null"
    }
}
```

### Exception

| HTTP Status | Error Code | Description |
|-------------|------------|-------------|
| 400 | `VALIDATION_ERROR` | Missing image or user_email |
| 413 | `FILE_TOO_LARGE` | File exceeds size limit |
| 415 | `UNSUPPORTED_FILE_TYPE` | Unsupported file format |
| 422 | `INVALID_IMAGE_CONTENT` | Blank, corrupted, or unreadable image |
| 422 | `IMAGE_ANALYSIS_FAILED` | LLM extraction produced no usable output |
| 500 | `INTERNAL_SERVER_ERROR` | Unexpected server error |

---

## UploadImages

> **Azure Function name**: `UploadImages` | **Blueprint**: `bp_image.py`

### Overview

Uploads one or more images to Blob Storage (`capdevdmssecurestorage / ama-image-content`) and records metadata for each in the `ImageContent` SQL table. The number of `image_id` fields must match the number of uploaded image files.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `images` | file(s) | Yes | Image files (multipart `images` field; can repeat) |
| `image_id` | string(s) | Yes | One `image_id` per image (repeating form field), same count as files |
| `user_email` | string | Yes | User's email address |

### Request Body

**Method:** `POST`

**URL:** `/api/upload`

**Content-Type:** `multipart/form-data`

| Form Field | Type | Required | Description |
|------------|------|----------|-------------|
| `images` | file | Yes | One or more image files |
| `image_id` | string | Yes | One per file; order must match images order |
| `user_email` | string | Yes | User email address |

### Response Body

**HTTP 200 - Success:**

```json
[
    {
        "image_id": "string",
        "file_type": ".png",
        "status": "Success"
    }
]
```

**HTTP 400 - Missing/mismatched fields:**

```text
"Missing or mismatched required fields: user_email, image_id"
```

**HTTP 500 - Unexpected error:**

```text
"Error: <exception_message>"
```

---

## ProcessImages

> **Azure Function name**: `ProcessImages` | **Blueprint**: `bp_image.py`

### Overview

Asynchronously processes one or more previously uploaded images through the AI image processing pipeline. Accepts either a single `image_id` string or a list of image IDs. All images are processed concurrently with a 5-minute timeout.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address |
| `image_id` | string or array | Yes | Single image ID or array of image IDs to process |

### Request Body

**Method:** `POST`

**URL:** `/api/process`

**Content-Type:** `application/json`

```json
{
    "parameters": {
        "user_email": "string",
        "image_id": "string"
    }
}
```

or with multiple images:

```json
{
    "parameters": {
        "user_email": "string",
        "image_id": ["img_001", "img_002"]
    }
}
```

### Response Body

**HTTP 200 - Success (array of per-image results):**

```json
[
    { "status": "Success", "image_id": "img_001" },
    { "status": "Error", "image_id": "img_002" }
]
```

**HTTP 400 - Validation error:**

```json
{ "error": "Missing required field: user_email" }
```

**HTTP 408 - Timeout:**

```json
{ "error": "Processing timed out" }
```

**HTTP 500 - Internal error:**

```json
[{ "status": "Error", "image_id": "system" }]
```

---

## ImageMyFiles

> **Azure Function name**: `ImageMyFiles` | **Blueprint**: `bp_image.py`

### Overview

Lists all image files previously uploaded by a user, ordered by most recent upload time.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address |

### Request Body

**Method:** `POST`

**URL:** `/api/ImageMyFiles`

**Content-Type:** `application/json`

```json
{
    "parameters": {
        "user_email": "string"
    }
}
```

### Response Body

**HTTP 200 - Success:**

```json
[
    {
        "image_id": "string",
        "file_name": "string",
        "modified_time": "2024-12-01T09:00:00"
    }
]
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing `user_email` or invalid JSON |
| 500 | Internal Server Error | Database query failure |

---

## ImagePreviewFiles

> **Azure Function name**: `ImagePreviewFiles` | **Blueprint**: `bp_image.py`

### Overview

Returns a time-limited SAS URL (2-hour expiry) for a specific image file belonging to a user, enabling secure in-browser preview from Blob Storage (`ama-image-content`). Returns the first matching record.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address |
| `image_id` | string | Yes | Image identifier to preview |

### Request Body

**Method:** `POST`

**URL:** `/api/ImagePreviewFiles`

**Content-Type:** `application/json`

```json
{
    "parameters": {
        "user_email": "string",
        "image_id": "string"
    }
}
```

### Response Body

**HTTP 200 - Success (first match or empty object):**

```json
{
    "image_id": "string",
    "file_name": "string",
    "file_link": "https://capdevdmssecurestorage.blob.core.windows.net/ama-image-content/<blob_name>?<sas_token>",
    "expiry_time": "2024-12-01T11:00:00+00:00",
    "modified_time": "2024-12-01T09:00:00"
}
```

Returns `{}` if no matching record is found. `file_link` is `null` if SAS generation fails.

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing `user_email` or invalid JSON |
| 500 | Internal Server Error | Database query failure |

---

**SharePoint** · `bp_sharepoint.py`
> SharePoint folder exploration, document upload/read/delete, and schema-driven extraction.

---

## TestSharePointAccess

> **Azure Function name**: `TestSharePointAccess` | **Blueprint**: `bp_sharepoint.py`

### Overview

Tests SharePoint Graph API connectivity using Azure Managed Identity (or Workload Identity Federation if SPN is configured). Useful for diagnosing authentication and permissions issues.

### Args

None required.

### Request Body

**Method:** `GET`

**URL:** `/api/test_sharepoint`

**Body:** None

### Response Body

**HTTP 200 - Success:**

```json
{
    "status": "success",
    "message": "..."
}
```

**HTTP 500 - Failure:**

```json
{
    "status": "error",
    "error": "..."
}
```

---

## ExploreSharePointFolder

> **Azure Function name**: `ExploreSharePointFolder` | **Blueprint**: `bp_sharepoint.py`

### Overview

Lists all files and sub-folders in a SharePoint directory. If no `folder_path` is provided, lists the root drive. Returns file count and details for each item found.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `folder_path` | string | No | SharePoint folder path to explore; defaults to root |
| `drive_id` | string | No | Custom drive ID; if omitted, uses the site's default drive |

### Request Body

**Method:** `POST`

**URL:** `/api/explore_folder`

**Content-Type:** `application/json`

```json
{
    "folder_path": "string",
    "drive_id": "string"
}
```

### Response Body

**HTTP 200 - Success:**

```json
{
    "status": "success",
    "file_count": 3,
    "files": [...]
}
```

**HTTP 404 - Folder not found:**

```json
{
    "status": "error",
    "error": "Folder not found"
}
```

**HTTP 500 - Unexpected error:**

```json
{
    "status": "error",
    "error": "..."
}
```

---

## UploadTextToSharePoint

> **Azure Function name**: `UploadTextToSharePoint` | **Blueprint**: `bp_sharepoint.py`

### Overview

Uploads a file to SharePoint (overwriting if it already exists) and creates an upload record in the `DocUpload` SQL table. Uses Workload Identity Federation if SPN is configured, otherwise falls back to Managed Identity.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `file` | file | Yes | File to upload (multipart form field) |
| `user_email` | string | Yes | User's email address |

### Request Body

**Method:** `POST`

**URL:** `/api/upload_text_to_sharepoint`

**Content-Type:** `multipart/form-data`

| Form Field | Type | Required | Description |
|------------|------|----------|-------------|
| `file` | file | Yes | Document file |
| `user_email` | string | Yes | User email address |

### Response Body

**HTTP 200 - Success:**

```json
{
    "success": true,
    "data": {
        "doc_id": "string",
        "fileName": "string",
        "contentType": "application/pdf",
        "sizeBytes": 12345,
        "CreatedTime": "2024-12-01T09:00:00Z"
    }
}
```

**HTTP 400/500 - Failure:**

```json
{
    "success": false,
    "error": {
        "code": "VALIDATION_ERROR | UPLOAD_FAILED | INTERNAL_SERVER_ERROR",
        "message": "string"
    }
}
```

---

## ReadSharePointDocument

> **Azure Function name**: `ReadSharePointDocument` | **Blueprint**: `bp_sharepoint.py`

### Overview

Reads and extracts structured text content from a SharePoint document using MarkItDown with Azure Document Intelligence. Requires the SharePoint item ID (obtained from `ExploreSharePointFolder`).

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `item_id` | string | Yes | SharePoint item ID of the document to read |
| `drive_id` | string | No | Custom drive ID; defaults to site's default drive |

### Request Body

**Method:** `POST`

**URL:** `/api/read_document`

**Content-Type:** `application/json`

```json
{
    "item_id": "string",
    "drive_id": "string"
}
```

### Response Body

**HTTP 200 - Success:**

Returns the extraction result from `extract_text_from_document`, which includes structured Markdown text of the document.

**HTTP 400 - Missing item_id:**

```json
{
    "success": false,
    "error": { "code": "VALIDATION_ERROR", "message": "item_id required" }
}
```

**HTTP 404 - Document not found / HTTP 422 - Extraction failed / HTTP 500 - Internal error:**

```json
{
    "success": false,
    "error": { "code": "DOCUMENT_NOT_FOUND | EXTRACTION_FAILED | INTERNAL_SERVER_ERROR", "message": "string" }
}
```

---

## ValidateAndExtract

> **Azure Function name**: `ValidateAndExtract` | **Blueprint**: `bp_sharepoint.py`

### Overview

Validates an uploaded document and extracts schema-driven structured content using a vision/text LLM. The extraction schema is looked up from the database using `tile_name` and `prompt_id`. After extraction, the file is asynchronously uploaded to SharePoint and the `DocUpload` record is updated.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `file` | file | Yes | Document file to validate and extract |
| `user_email` | string | Yes | User's email address |
| `tile_name` | string | Yes | Name of the tile; used to load extraction schema from DB |
| `prompt_id` | string | Yes | Prompt ID; combined with `tile_name` to load schema |

### Request Body

**Method:** `POST`

**URL:** `/api/validate_and_extract`

**Content-Type:** `multipart/form-data`

| Form Field | Type | Required | Description |
|------------|------|----------|-------------|
| `file` | file | Yes | Document to validate and extract |
| `user_email` | string | Yes | User email |
| `tile_name` | string | Yes | Tile name for schema lookup |
| `prompt_id` | string | Yes | Prompt ID for schema lookup |

### Response Body

**HTTP 200 - Success:**

Returns the extraction result object from `validate_and_extract_content`.

**HTTP 400/413/415 - Validation failure:**

```json
{
    "success": false,
    "error": { "code": "VALIDATION_ERROR | FILE_TOO_LARGE | UNSUPPORTED_FILE_TYPE", "message": "string" }
}
```

**HTTP 404 - Schema not found:**

```json
{
    "success": false,
    "error": { "code": "SCHEMA_NOT_FOUND", "message": "Schema not found in DB" }
}
```

**HTTP 500 - Internal error:**

```json
{
    "success": false,
    "error": { "code": "INTERNAL_SERVER_ERROR", "message": "string" }
}
```

---

## DeleteDocument

> **Azure Function name**: `DeleteDocument` | **Blueprint**: `bp_sharepoint.py`

### Overview

Deletes a document from SharePoint and marks it as deleted in the `DocUpload` SQL table. Only the document owner (matched by `user_email`) can delete their own files.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address (must match the document owner) |
| `file_name` | string | Yes | File name of the document to delete |

### Request Body

**Method:** `POST`

**URL:** `/api/delete`

**Content-Type:** `application/json`

```json
{
    "parameters": {
        "user_email": "string",
        "file_name": "string"
    }
}
```

### Response Body

**HTTP 200 - Success:**

```json
{ "status": "success", "message": "Document deleted" }
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Missing `user_email` or `file_name` |
| 403 | Forbidden | `user_email` does not match document owner |
| 404 | Not Found | Document not found in `DocUpload` table |
| 500 | Internal Server Error | SharePoint deletion or SQL update failure |

---

**Promptflow (Async)** · `bp_promptflow.py`
> Durable submit-and-poll pattern for asynchronous promptflow execution.

---

## promptflow_submit

> **Azure Function name**: `promptflow_submit` | **Blueprint**: `bp_promptflow.py` | **Requires**: Azure Durable Functions

### Overview

Submit-and-poll async alternative to the synchronous `promptflow` endpoint. Starts a Durable orchestration and inserts an ACCEPTED row in the database, then returns immediately with `chat_session_id` and `row_key`. The client polls `promptflow_status` to retrieve the result.

### Args

Same parameters as [`promptflow`](#promptflow).

### Request Body

**Method:** `POST`

**URL:** `/api/promptflow/submit`

**Content-Type:** `application/json`

```json
{
    "parameters": {
        "user_email": "string",
        "chat_session_id": "string",
        "row_key": "string",
        "query": "string",
        "audience_selected": "string",
        "audience_row_key": "string",
        "task_type": "string",
        "conversation": "string",
        "prompt_version": 1
    }
}
```

### Response Body

**HTTP 202 - Accepted:**

```json
{
    "success": true,
    "status": "accepted",
    "chat_session_id": "string",
    "row_key": "string"
}
```

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 400 | Bad Request | Invalid JSON, missing `parameters`, missing `chat_session_id` or `row_key` |
| 500 | Internal Server Error | Orchestration start failure or DB insertion error |

---

## promptflow_status

> **Azure Function name**: `promptflow_status` | **Blueprint**: `bp_promptflow.py` | **Requires**: Azure Durable Functions

### Overview

Polls the status of a job submitted via `promptflow_submit`. Uses `chat_session_id` + `row_key` to look up the job in the database and checks durable orchestration status. Returns `202 processing` while running, `200 completed` with full data on success, or `200 failed` on error.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `chat_session_id` | string | Yes | Chat session ID returned by `promptflow_submit` |
| `row_key` | string | Yes | Row key returned by `promptflow_submit` |

### Request Body

**Method:** `GET`

**URL:** `/api/promptflow/status?chat_session_id=<id>&row_key=<key>`

**Body:** None

### Response Body

**HTTP 202 - Still processing:**

```json
{ "success": true, "status": "processing", "stage": "ACTIVITY_RUNNING" }
```

**HTTP 200 - Completed:**

```json
{
    "success": true,
    "status": "completed",
    "data": { ... }
}
```

**HTTP 200 - Failed:**

```json
{ "success": false, "status": "failed", "error": "GenerationFailed", "message": "Content generation failed" }
```

**HTTP 400 - Missing params:**

```json
{ "success": false, "error": "MissingParameters", "message": "chat_session_id and row_key are required" }
```

**HTTP 404 - Not found:**

```json
{ "success": false, "error": "NotFound", "message": "Job not found or expired" }
```

---

**ML / Testing** · `bp_mlendpoint.py`, `bp_testing.py`
> Azure ML endpoint proxy and parallel load-testing utilities.

---

## InvokeAIHubEndpoint

> **Azure Function name**: `InvokeAIHubEndpoint` | **Blueprint**: `bp_mlendpoint.py` | **Auth**: None (no `auth_level` set — anonymous access)

### Overview

Proxies a JSON request body to an Azure ML Online Endpoint (Promptflow deployment) using Managed Identity authentication. The endpoint URL and deployment name are read from environment variables `AML_ENDPOINT_URL` and `AML_DEPLOYMENT_NAME`.

### Args

Any JSON body accepted by the target AML endpoint.

### Request Body

**Method:** `POST`

**URL:** `/api/invoke_ai_hub_endpoint`

**Content-Type:** `application/json`

Any valid JSON payload accepted by the configured AML endpoint.

### Response Body

Passes through the AML endpoint response body and status code verbatim.

### Exception

| HTTP Status | Error Type | Description |
|-------------|------------|-------------|
| 500 | Internal Server Error | Missing env config (`AML_ENDPOINT_URL`/`AML_DEPLOYMENT_NAME`) or authentication failure |

> **Note:** This endpoint has no Azure Function authentication key (`auth_level` is not set to `FUNCTION`). Ensure network-level access controls are in place.

---

## CallSampleEndpoint

> **Azure Function name**: `CallSampleEndpoint` | **Blueprint**: `bp_mlendpoint.py`

### Overview

Sends `parallel_calls` concurrent requests to a sample Azure ML endpoint using a thread pool. Designed for load testing and parallel invocation benchmarks against ML endpoints.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `parallel_calls` | int | No | Number of concurrent requests (default: 10) |
| `endpoint_url` | string | No | AML endpoint URL; falls back to `SAMPLE_ENDPOINT_URL` env var |
| `deployment_name` | string | No | Deployment name; falls back to `SAMPLE_DEPLOYMENT_NAME` env var |

### Request Body

**Method:** `POST`

**URL:** `/api/call-sample-endpoint`

**Content-Type:** `application/json`

```json
{
    "parallel_calls": 10,
    "endpoint_url": "string",
    "deployment_name": "string"
}
```

### Response Body

**HTTP 200 - Success:**

```json
{
    "request_1": { ... },
    "request_2": { ... }
}
```

**HTTP 500 - Error:**

```json
{ "status": "error", "message": "Endpoint configuration missing" }
```

---

## ml_openai_testing

> **Azure Function name**: `ml_openai_testing` | **Blueprint**: `bp_mlendpoint.py`

### Overview

Sends `parallel_calls` concurrent requests to an Azure OpenAI / ML endpoint for latency and correctness benchmarking. Uses `concurrent.futures.as_completed` to collect results as they arrive.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `endpoint_url` | string | No | Target endpoint URL; falls back to `OPENAI_TEST__ENDPOINT_URL` env var |
| `deployment_name` | string | No | Deployment name; falls back to `OPENAI_TEST_DEPLOYMENT_NAME` env var |
| `parallel_calls` | int | No | Number of concurrent requests (default: 1) |

### Request Body

**Method:** `POST`

**URL:** `/api/ml_openai_testing`

**Content-Type:** `application/json`

```json
{
    "endpoint_url": "string",
    "deployment_name": "string",
    "parallel_calls": 5
}
```

### Response Body

**HTTP 200 - Success:**

```json
{
    "request_1": { ... },
    "request_2": { ... }
}
```

**HTTP 500 - Error:**

```json
{ "status": "error", "message": "string" }
```

---

## RunParallelTests

> **Azure Function name**: `RunParallelTests` | **Blueprint**: `bp_testing.py` | **Auth**: No key required

### Overview

Runs `total_tests` end-to-end promptflow calls concurrently using a thread pool of `num_workers` workers. Collects per-run latency, status, and output. Uploads the full result JSON to Blob Storage (`ama-parallel-testing`) and returns a summary with success/failure/partial-success breakdowns and latency percentiles.

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `total_tests` | int | Yes | Total number of test runs to execute |
| `num_workers` | int | Yes | Maximum number of concurrent workers |
| `base_payload` | object | No | Custom promptflow request body; defaults to `TEST_PROMPTFLOW_PARAMS` from `tests/test_data.py` |

### Request Body

**Method:** `POST`

**URL:** `/api/run_parallel_tests`

**Content-Type:** `application/json`

```json
{
    "total_tests": 5,
    "num_workers": 3,
    "base_payload": { }
}
```

### Response Body

**HTTP 200 - Success:**

```json
{
    "file_name": "20241203103000",
    "execution_latency": 45.23,
    "workers_info": "Starting 5 parallel tests with 3 workers...",
    "total_tests": 5,
    "successes": 4,
    "failures": 1,
    "success_rate": 80.0,
    "average_latency_for_success": { ... },
    "average_latency_for_partial": { ... },
    "average_latency_for_failure": { ... },
    "average_latency_for_failure_exceptions": { ... },
    "results": [ ... ]
}
```

> The result JSON is also uploaded to Blob Storage container `ama-parallel-testing` with the timestamp as the filename. 