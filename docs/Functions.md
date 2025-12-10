# API Functions Documentation

## Table of Contents

| # | Function | Method | Description |
|---|----------|--------|-------------|
| 1 | [fetch_all_prompts](#fetch_all_prompts) | `GET` | Retrieves and groups available prompt tiles with role-based access control |
| 2 | [get_audience_details](#get_audience_details) | `GET` | Retrieves and groups audience/persona data with hierarchical organization |
| 3 | [prompthistory](#prompthistory) | `POST` | Retrieves conversation history for specific chat sessions |
| 4 | [overall_feedback_sql](#overall_feedback_sql) | `POST` | Stores user session feedback and ratings in the database |
| 5 | [update_feedback_sql](#update_feedback_sql) | `POST` | Updates like/dislike feedback for AI responses with toggle functionality |
| 6 | [MyTask](#mytask) | `GET` | Retrieves user's chat session tasks with titles and audience information |
| 7 | [share_session_id_mapping](#share_session_id_mapping) | `POST` | Creates a mapping between share session ID and chat session |
| 8 | [share_session_history](#share_session_history) | `GET` | Retrieves shared conversation history for a given share session ID |
| 9 | [promptflow](#promptflow) | `POST` | Main AI processing endpoint that handles user queries and generates responses |
| 10 | [generate_followup_endpoint](#generate_followup_endpoint) | `POST` | Generates follow-up questions for an existing AI response |
| 11 | [health_check_critical](#health_check_critical) | `GET/POST` | Health check endpoint for critical functions |
| 12 | [impacttracker_tasks](#impacttracker_tasks) | `POST` | Retrieves impact tracker tasks for a specific user |
| 13 | [impacttracker_leaders](#impacttracker_leaders) | `POST` | Retrieves the list of leadership contacts for impact tracker |
| 14 | [impacttracker_update](#impacttracker_update) | `POST` | Submit impact tracker updates for completed tasks |

---

<a name="fetch_all_prompts"></a>
## 1. fetch_all_prompts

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
{"error": "SQL fetch failed: Connection timeout"

        }
```

---

<a name="get_audience_details"></a>
## 2. get_audience_details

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

<a name="prompthistory"></a>
## 3. prompthistory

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

<a name="overall_feedback_sql"></a>
## 4. overall_feedback_sql

### Overview
Stores user session feedback and ratings in the database. Captures user satisfaction data including textual feedback and numeric ratings for analytics and improvement purposes.

---

### Args| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | `string` | Yes | User's email address. |
| `session_feedback` | `string` | No | User's textual feedback about the session experience. |
| `feedback_rating` | `int` | No | Numeric rating for the session (e.g., 1-5 scale). |

---

### Request Body

**Method:** `POST`

**URL:** `/api/OverallFeedback`

**Headers:**
| Header | Required | Description |
|--------|----------|-------------|
| `x-functions-key` | Yes | Azure Function authentication key |
| `Content-Type` | Yes | `application/json` |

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

---

### Response Body
**HTTP 200 - Success**
**Content-Type:** `application/json`

```json
{
    "status": "success",
    "message": "Feedback inserted for User: <user_email>"
}
```
---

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

<a name="update_feedback_sql"></a>
## 5. update_feedback_sql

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

---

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

<a name="mytask"></a>
## 6. MyTask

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
'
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

<a name="share_session_id_mapping"></a>
## 7. share_session_id_mapping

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

<a name="share_session_history"></a>
## 8. share_session_history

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

<a name="promptflow"></a>
## 9. promptflow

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

---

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

<a name="generate_followup_endpoint"></a>
## 10. generate_followup_endpoint

### Overview

Generates follow-up questions for an existing AI response on-demand. This standalone endpoint allows the UI to request follow-ups without re-running the main promptflow, enabling asynchronous follow-up generation after the initial response has been delivered.

---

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

---

### Request Body

**Method:** `POST`

**URL:** `/api/generate_followup`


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

---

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

<a name="health_check_critical"></a>
## 11. health_check_critical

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

---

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

<a name="impacttracker_tasks"></a>
## 12. impacttracker_tasks

### Overview

Retrieves impact tracker tasks for a specific user. Returns a list of tasks associated with the user's email address for tracking and reporting business impact metrics.

---

### Args

| Parameter | Type | Required | Description |
|-----------|------|----------|-------------|
| `user_email` | string | Yes | User's email address to filter tasks |

---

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

---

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
    "count": 5,
    "message": "Impact tracker tasks retrieved successfully"
}
```

---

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
    "count": 2,
    "message": "Impact tracker tasks retrieved successfully"
}
```

---

<a name="impacttracker_leaders"></a>
## 13. impacttracker_leaders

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

<a name="impacttracker_update"></a>
## 14. impacttracker_update

### Overview

Submit impact tracker updates for completed tasks. Allows users to record the impact of their completed tasks including time saved, impact description, leadership notification, and categorization.

### Args

| Parameter | Type | Location | Required | Description |
|-----------|------|----------|----------|-------------|
| user_email | string | body | Yes | Email address of the user submitting the impact updates |
| task_submissions | array | body | Yes | Array of task submission objects containing task impact details |

**task_submissions array object structure:**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| task_id | string | Yes | Unique identifier of the task being updated |
| impact_description | string | Yes | Description of the impact or outcome of completing the task |
| leadership_notified | boolean | Yes | Whether leadership was notified about this task's impact |
| time_saved | number | No | Amount of time saved (in hours) by completing this task |
| impact_category | string | No | Category of the impact (e.g., "Efficiency", "Cost Savings", "Quality") |

### Request Body

**Endpoint:** `POST /api/impacttracker/update`


**Request Body Example:**

```json
{
    "user_email": "john.doe@microsoft.com",
    "task_submissions": [
        {
            "task_id": "task_001",
            "impact_description": "Automated report generation saved 2 hours of manual work",
            "leadership_notified": true,
            "time_saved": 2.5,
            "impact_category": "Efficiency"
        },
        {
            "task_id": "task_002",
            "impact_description": "Implemented new testing framework reducing bug rate by 30%",
            "leadership_notified": false,
            "time_saved": 4.0,
            "impact_category": "Quality"
        }
    ]
}
```

### Response Body

**Success Response (200 OK):**

```json
{
    "success": true,
    "submission_id": "sub_abc123def456",
    "submitted_at": "2024-01-15T14:30:00Z",
    "tasks_submitted": 2,
    "tasks_not_submitted": 0
}
```

### Exception

| Status Code | Error Type | Description |
|-------------|-----------|-------------|
| 400 | Bad Request | Missing required fields (user_email or task_submissions) or invalid task data |
| 500 | Internal Server Error | Database connection failure or query execution error |


### Example

**Request:**

```json
{
    "user_email": "john.doe@microsoft.com",
    "task_submissions": [
        {
            "task_id": "task_001",
            "impact_description": "Automated report generation saved 2 hours of manual work",
            "leadership_notified": true,
            "time_saved": 2.5,
            "impact_category": "Efficiency"
        }
    ]
}'
```

**Success Response:**

```json
{
    "success": true,
    "submission_id": "sub_abc123def456",
    "submitted_at": "2024-01-15T14:30:00Z",
    "tasks_submitted": 1,
    "tasks_not_submitted": 0
}
```
