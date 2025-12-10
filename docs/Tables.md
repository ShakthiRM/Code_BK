# AMA Backend Data Tables –  Overview


This document provides a consolidated reference of all database tables used in the AMA application, covering their purpose, stored data, and functional relevance.  
Each table section offers a clear and concise description to support development, maintenance, and audit activities.

---

# Table of Contents

| Section | Description |
|---------|-------------|
| [PromptTable](#prompttable) | Stores all prompts used in AMA, defining task instructions and behaviors. |
| [UserAccessEmail](#useraccessemail) | Contains email IDs of users permitted to access AMA features. |
| [PersonaListGet](#personalistget) | Maintains persona definitions, audiences, and sub-audiences used in AMA. |
| [AI Search Index Columns](#ai-search-index-columns) | Holds search index names and the corresponding column mappings. |
| [Prompt History Title](#prompt-history-title) | Stores conversation titles for the History feature in AMA. |
| [Share Chat Session Mapping](#share-chat-session-mapping) | Maps chat sessions to generated Share IDs for Teams/Outlook sharing. |
| [AMA Impact Form Snooze](#ama-impact-form-snooze) | Logs user snooze actions and their active snooze periods. |
| [Impact Tracker](#impact-tracker) | Captures business impact metrics like cost/time savings and approvals. |
| [AMA Leadership List](#ama-leadership-list) | Stores leadership contacts and department details for AMA. |
| [GAI Responses](#gai-responses) | Central repository storing user queries, responses, metadata, and insights. |

---

# PromptTable

The Prompt Table maintains all prompts used by the AMA application, including the task definition and required instructions for each prompt.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| id | int | Unique identifier for the prompt. |
| task | nvarchar | Name or type of the task associated with the prompt. |
| instructions | nvarchar | Detailed instructions for the model on how to handle the prompt. |
| created_on | datetime | Timestamp when the prompt was created. |
| updated_on | datetime | Timestamp when the prompt was last updated. |

---

# UserAccessEmail

The User Access Email table stores the list of user email IDs for the AMA application. Only users in this table are granted access to perform the Blank Workbook and Blog Review tasks.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| id | int | Unique identifier for the record. |
| user_email | nvarchar(255) | Email address of the user granted access. |
| role | nvarchar | Role of the user in the AMA application. |
| created_on | datetime | Record creation timestamp. |
| updated_on | datetime | Last update timestamp. |

---

# PersonaListGet

The Persona List Get table stores all audience and sub-audience definitions used by the AMA application. It includes each persona, its description, and the index for each audience.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| persona_id | nvarchar | Unique identifier for the persona. |
| persona_name | nvarchar | Name of the persona. |
| description | nvarchar | Description of the persona and audience. |
| audience_index | nvarchar | Index linking to the audience category. |
| created_on | datetime | Timestamp when the persona record was created. |

---

# AI Search Index Columns

The AI Search Index Columns table stores each search index along with the list of column names used within that index.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| index_name | nvarchar | Name of the AI Search index. |
| column_name | nvarchar | Name of the column included in the index. |
| data_type | nvarchar | Data type of the column. |
| is_searchable | bit | Indicates if the column is searchable. |

---

# Prompt History Title

The Prompt History Title table stores the title assigned to each user conversation in AMA. This is displayed in the History feature in AMA.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| id | int | Unique identifier for the history record. |
| chat_session_id | nvarchar | Chat session identifier. |
| title | nvarchar | Title assigned to the conversation. |
| created_on | datetime | Timestamp when the history record was created. |

---

# Share Chat Session Mapping

The Share Chat Session Mapping table stores the mapping between a chat session and its generated share ID whenever a user clicks the Share option. The Share ID is used when sharing the response to Teams or Outlook.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| share_id | nvarchar | Unique identifier generated when sharing a chat. |
| chat_session_id | nvarchar | Identifier of the chat session being shared. |
| created_on | datetime | Timestamp when the share record was created. |
| shared_by | nvarchar | Email or user ID of the user who shared the chat. |

---

# AMA Impact Form Snooze

This table logs every instance when a user snoozes AMA impact notifications, capturing when the snooze was initiated and when it will automatically expire. It helps track user-specific snooze actions along with their provided reason.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| id | int | Unique identifier for each snooze record. |
| user_email | nvarchar(255) | Email address of the user who initiated the snooze. |
| snoozer_start | datetime | Timestamp indicating when the user clicked the snooze button. |
| snooze_end | datetime | Automatically calculated end time — 7 days after snooze start. |
| reason | nvarchar(500) | User-provided reason for initiating the snooze. |

---

# Impact Tracker

The Impact Tracker table captures and measures the business value generated from user activities, including cost savings, time savings, and overall impact. It maintains detailed records of tasks, audiences, approvals, and impact metrics to support reporting and leadership insights.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| id | int | Unique identifier for each impact record. |
| impact_group_id | nvarchar | Identifier linking the record to a specific impact group or category. |
| user_email | nvarchar | Email address of the user associated with the impact entry. |
| tasks | nvarchar | Description of the tasks performed. |
| task_type | nvarchar | Type or category of the task. |
| audience_selected | nvarchar | Target audience related to the task. |
| task_date | date | Date on which the task was completed. |
| impact_updated_on | date | Date when impact details were last updated. |
| business_impact | nvarchar | Summary of business value delivered. |
| cost_avoidance | nvarchar | Cost savings achieved. |
| time_saving | nvarchar | Estimated time saved. |
| marketing_leadership_email | nvarchar | Email of the reviewing marketing leader. |
| marketing_leadership_name | nvarchar | Name of the marketing leader associated. |

---

# AMA Leadership List

The AMALeadershipList table stores the list of leaders associated with AMA, including their department and contact details.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| leader_name | varchar | Full name of the leader. |
| leader_email | varchar | Official email address of the leader. |
| leader_dept | varchar | Department or functional unit of the leader. |
| updated_by | varchar | User who last updated the record. |
| updated_on | datetime | Timestamp of last update. |
| active | bit | Indicates if the leader is active (1) or inactive (0). |

---

# GAI Responses

The GAI Responses table acts as the centralized repository for all conversational activity within the AMA application. It records each user query, the generated responses, associated metadata, model behavior, and follow-up insights.

| Column Name | Data Type | Description |
|-------------|-----------|-------------|
| PartitionKey | nvarchar | Logical partition identifier for Azure Table row grouping. |
| RowKey | nvarchar | Unique row identifier within the partition. |
| ChatSessionID | nvarchar | Identifier for the chat session. |
| MessageTestingFile | nvarchar | Reference to the testing file used. |
| audience_row_key | nvarchar | Row key linked to the selected audience. |
| audience_selected | nvarchar | Stores the selected audience type or category. |
| conversation | nvarchar | Full conversation text. |
| current_msg_intent | nvarchar | Detected intent of the current message. |
| end_time | nvarchar | End timestamp of the workflow or conversation. |
| model_selected | nvarchar | Name of the model used for the response. |
| no_of_iterations | tinyint | Number of processing or retry attempts. |
| query | nvarchar | User's query or prompt. |
| reply_formatted | nvarchar | Final formatted response. |
| reply_unformatted | nvarchar | Raw unformatted response. |
| retriever_final | nvarchar | Final retrieved context or documents used. |
| search_intents | nvarchar | Search-related intents identified. |
| start_time | nvarchar | Start timestamp of the workflow. |
| status | nvarchar | Current processing status of the record. |
| tasks | nvarchar | List of tasks or steps executed. |
| task_type | nvarchar | Type/category of the task. |
| user_email | nvarchar | Email address of the user initiating the request. |
| Feedback | nvarchar | User-provided feedback. |
| Followup_Question1 | nvarchar | First follow-up question generated. |
| Followup_Question2 | nvarchar | Second follow-up question generated. |
| Followup_Question3 | nvarchar | Third follow-up question generated. |
| Followup_Title1 | nvarchar | Title for follow-up question 1. |
| Followup_Title2 | nvarchar | Title for follow-up question 2. |
| Followup_Title3 | nvarchar | Title for follow-up question 3. |
| audience_id | nvarchar | Identifier mapped to the selected audience. |
| blog_id | varchar | Identifier referencing the associated blog entry. |
| image_id | varchar | Identifier referencing the linked image. |
| llm_error_message | nvarchar | Captures any error message from the LLM. |
| llm_url | nvarchar | URL endpoint used for LLM execution. |
| llm_logs | nvarchar | Detailed logs from the LLM execution flow. |
| response_comparison | nvarchar | Comparison text between multiple generated responses. |
| similarities_differences | nvarchar | Summary of similarities and differences in responses. |


##PromptTable

The Prompt Table maintains all prompts used by the AMA application, including the task definition and required instructions for each prompt. 

| Column Name                   | Data Type         | Description                                                                                                                   |
|-------------------------------|-------------------|-------------------------------------------------------------------------------------------------------------------------------|
| TaskID                        | int               | Task ID for Create/Optimize                                                                                                   |
| TileName                      | nvarchar(200)     | Create/Optimize                                                                                                               |
| Task                          | nvarchar(200)     | Name of the Task                                                                                                              |
| Prompt                        | nvarchar(max)     | Prompt used for the Task                                                                                                      |
| Prompt_HTML                   | nvarchar(max)     | HTML Format of the Prompt. Used when front-end formatting changes are required; Prompt will be in HTML format.                |
| TimeDate                      | datetime          | TimeDate when the prompt is added                                                                                             |
| Order                         | tinyint           | Order of the Task to be displayed in the application                                                                          |
| ID                            | int               | Unique ID                                                                                                                     |
| Group                         | varchar(30)       | To which group each task belongs to                                                                                           |
| Task_Critical_Instructions    | varchar(max)      | Critical instructions to be followed for each task       

##UserAccessEmail   

The User Access Email table stores the list of user email IDs for the AMA application. Only users in this table are granted access to perform the Blank Workbook and Blog Review tasks.

| Column Name     | Data Type        | Description                                           |
|-----------------|------------------|-------------------------------------------------------|
| ID              | int              | Unique ID                                             |
| user_email      | nvarchar(255)    | Email of the user to be granted access               |
| user_name       | nvarchar(255)    | Name of the user to be granted access                |
| user_group      | varchar(50)      | Group the user belongs to (Dev/User)                 |
| user_team       | varchar(100)     | Team the user belongs to                             |
| updated_by      | varchar(100)     | Updated by developer name                            |
| updated_on      | datetime         | Updated timestamp                                     |
| access_status   | bit              | 1 or 0 to indicate active or inactive access         |

## PersonaListGet

The Persona List Get table stores all audience and sub-audience definitions used by the AMA application. It includes each persona, its description, and the index for each audiences.

| Column Name             | Data Type         | Description                                                                 |
|-------------------------|-------------------|-----------------------------------------------------------------------------|
| PartitionKey            | nvarchar(50)      | Same GUID for all audiences                                                 |
| Rowkey                  | nvarchar(50)      | Unique RowKey for each persona                                              |
| AudienceType            | nvarchar(50)      | Audience category (e.g., AI Sentiment, Developers)                          |
| CreatedBy               | nvarchar(50)      | Created by developer name                                                   |
| CustomPersona           | bit               | Custom persona flag                                                         |
| CustomerType            | nvarchar(100)     | Persona inside Audience Type (e.g., AI Optimist, AI Pessimist, AI Neutral)  |
| Description             | nvarchar(1050)    | Detailed audience description                                               |
| FileIdentifier          | nvarchar(100)     | File identifier                                                             |
| FiltersUsed             | nvarchar(50)      | Filters used                                                                |
| Image                   | nvarchar(50)      | Image used for each persona                                                 |
| Other                   | nvarchar(1500)    | Additional audience description                                             |
| Perception              | float             | Perception score                                                            |
| Segment                 | navrachar(100)    | Segment each audience falls into                                            |
| Selected                | nvarchar(50)      | True/False flag                                                             |
| Sub Audience            | nvarchar(50)      | Sub category of audience                                                    |
| Summary                 | nvarchar(max)     | Summary of each persona                                                     |
| SurveyQuestionaries     | nvarchar(500)     | Survey questionnaires                                                       |
| SysTemp                 | nvarchar(150)     | System temp                                                                 |
| audience_name_formatted | nvarchar(100)     | Formatted audience name                                                     |
| index                   | nvarchar(50)      | Index used in AI Search Index                                               |
| metadata_string         | nvarchar(50)      | Metadata string                                                             |
| odata                   | nvarchar(1700)    | OData filter for selecting persona in AI Search Index                       |
| DecisionMaking          | nvarchar(50)      | Decision-making attribute                                                   |
| OrgSize                 | nvarchar(50)      | Organization size                                                           |
| Revenue                 | nvarchar(50)      | Revenue category                                                            |
| Audience_Description    | nvarchar(400)     | Audience description                                                        |
| Summary_Backend         | nvarchar(max)     | Summary from survey data (excluding open-ended responses)                   |
| Summary_Backend_2       | nvarchar(max)     | Additional summarized data                                                  |
| Summary_Backend_3       | nvarchar(max)     | Additional summarized data                                                  |
| audienceOrder           | tinyint           | Display order of persona inside each audience                               |
| deployment              | nvarchar(50)      | Deployment info                                                             |
| model                   | nvarchar(50)      | Model info                                                                  |
| audience_id             | nvarchar(50)      | Unique ID for each audience  

## AI Search Index Columns

The AI Search Index Columns table stores each search index along with the list of column names used within that index.

| Column Name   | Data Type       | Description                                       |
|---------------|------------------|---------------------------------------------------|
| PartitionKey  | nvarchar(50)     | PartitionKey to match with Persona List Table     |
| RowKey        | tinyint          | Unique ID for each index                          |
| column        | nvarchar(100)    | Columns to be used for that index                 |
| index         | nvarchar(50)     | Index name                                        |
                                            
##Prompt History Title

The Prompt History Title table stores the title assigned to each user conversation in AMA. This will be dispalyed in the History feature in AMA.

| Column Name    | Data Type        | Description                                                                        |
|----------------|-------------------|------------------------------------------------------------------------------------|
| ChatSessionID  | nvarchar(100)     | Unique ID for a particular user session (when they click Create/Optimize)         |
| UserEmail      | nvarchar(200)     | Email ID of the user                                                               |
| Title          | nvarchar(300)     | Consolidated title of all responses in the session for My Task History display     |
| TimeDate       | datetime          | DateTime when the record was created                                               |

## Share Chat Session Mapping

The Share Chat Session Mapping table stores the mapping between a chat session and its generated share ID whenever a user clicks the Share option. Share ID will be used while sharing the repsonse to Teams or to Outlook.


| Column Name       | Data Type        | Description                                                                                         |
|-------------------|-------------------|-----------------------------------------------------------------------------------------------------|
| ShareSessionID     | nvarchar(255)     | Unique ID generated when the user clicks **Share** for a response.                                  |
| ChatSessionID      | nvarchar(255)     | Chat session identifier of the response being shared.                                               |
| Rowkey             | varchar(255)      | Unique RowKey of the response.                                                                      |
| user_email         | nvarchar(255)     | Email address of the user performing the share action.                                              |
| Timestamp          | datetime          | Date and time when the share action was recorded.                                                   |
| audience_row_key   | nvarchar(500)     | RowKey(s) of the persona(s) selected for the response. For multiple personas, values are comma-separated. |

## AMA Impact Form Snooze

This table logs every instance when a user snoozes AMA impact notifications, capturing when the snooze was initiated and when it will automatically expire. It helps track user-specific snooze actions along with the provided reason for pausing notifications.

| Column Name     | Data Type        | Description                                                                                 |
|-----------------|------------------|---------------------------------------------------------------------------------------------|
| id              | int              | Unique identifier for each snooze record.                                                   |
| user_email      | nvarchar(255)    | Email address of the user who initiated the snooze.                                         |
| snoozer_start   | datetime         | Timestamp indicating when the user clicked the snooze button.                               |
| snooze_end      | datetime         | Automatically calculated end time — 7 days after the snooze start.                          |
| reason          | nvarchar(500)    | User-provided reason for initiating the snooze.   

## Impact Tracker

The Impact Tracker table captures and measures the business value generated from user activities, including cost savings, time savings, and overall impact. It maintains detailed records of tasks, audiences, approvals, and impact metrics to support reporting and leadership insights.

| Column Name                 | Data Type | Description |
|-----------------------------|-----------|-------------|
| id                          | int       | Unique Id for each impact record. |
| impact_group_id             | nvarchar  | Identifier linking the record to a specific impact group or category. |
| user_email                  | nvarchar  | Email address of the user submitting the Impact. |
| tasks                       | nvarchar  | Task selected by user (Create/Optimize) |
| task_type                   | nvarchar  | Task Type selected by user (Headline/Tagline/Messaging..) |
| audience_selected           | nvarchar  | Audience selected for the audience |
| task_date                   | date      | Date on which the task was completed. |
| impact_updated_on           | date      | Date when the impact details were last updated. |
| business_impact             | nvarchar  | Business Impact submitted by the user |
| cost_avoidance              | nvarchar  | Cost savings or cost avoidance achieved through the task. |
| time_saving                 | nvarchar  | Estimated time saved with AMA |
| marketing_leadership_email  | nvarchar  | Email ID of the approving or reviewing marketing leader. |
| marketing_leadership_name   | nvarchar  | Name of the marketing leader associated with the impact review. |


## AMA Leadership List

The AMALeadershipList table stores the list of leaders associated with the AMA , including their department and contact details.

| Column Name   | Data Type | Description |
|----------------|-----------|-------------|
| leader_name    | varchar   | Name of the leader in the AMA leadership directory. |
| leader_email   | varchar   | Official email address of the leader. |
| leader_dept    | varchar   | Department or functional unit the leader belongs to. |
| updated_by     | varchar   | User who last updated the leader's information. |
| updated_on     | datetime  | Timestamp indicating when the record was last updated. |
| active         | bit       | Indicates whether the leader is currently active (1) or inactive (0). |


## GAI Responses 

The GAI Responses table acts as the centralized repository for all conversational activity within the AMA application. It records each user query, the generated responses, associated metadata, model behavior, and follow-up insights

| Column Name               | Data Type   | Description |
|---------------------------|-------------|-------------|
| PartitionKey              | nvarchar    | Logical partition identifier for Azure Table row grouping. |
| RowKey                    | nvarchar    | Unique identifier for each responses |
| ChatSessionID            | nvarchar    | Unique ID for a particular user session (when they click Create/Optimize)  |
| MessageTestingFile        | nvarchar    | Reference to the testing file used for message evaluation. |
| audience_row_key          | nvarchar    | Unique RowKey for each persona   |
| audience_selected         | nvarchar    | Stores the selected audience type or category. |
| conversation              | nvarchar    | Initial Response of a ChatSession |
| current_msg_intent        | nvarchar    | Detected intent of the current message. |
| end_time                  | nvarchar    | Time when the response was recorded |
| model_selected            | nvarchar    | Open AI used for the response. |
| no_of_iterations          | tinyint     | Number of Iterations Open AI call happend |
| query                     | nvarchar    | User's query  |
| reply_formatted           | nvarchar    | Final formatted response from AMA |
| reply_unformatted         | nvarchar    | Raw unformatted response generated by llm |
| retriever_final           | nvarchar    | Final retrieved context or documents used in RAG. |
| search_intents            | nvarchar    | Search-related intents identified during processing. |
| start_time                | nvarchar    | Start time when user query is sent to llm processing. |
| status                    | nvarchar    | Status of the response (WIP or Done) |
| tasks                     | nvarchar    | Task selected by user (Create/Optimize) |
| task_type                 | nvarchar    | Task Type selected by user (Headline/Tagline/Messaging..) |
| user_email                | nvarchar    | Email address of the user |
| Feedback                  | nvarchar    | User-provided feedback on the response. |
| Followup_Question1        | nvarchar    | After each responses 3 followup questions will be generated. First Followup question |
| Followup_Question2        | nvarchar    | After each responses 3 followup questions will be generated. Second  Followup question |
| Followup_Question3        | nvarchar    | After each responses 3 followup questions will be generated. Third Followup question|
| Followup_Title1           | nvarchar    | Follow up 1 question's Title |
| Followup_Title2           | nvarchar    | Follow up 2 question's Title |
| Followup_Title3           | nvarchar    | Follow up 3 question's Title |
| audience_id               | nvarchar    | Selected audience's Id |
| blog_id                   | varchar     | Uploaded Blog's unique Id |
| image_id                  | varchar     | Uploaded Images Id |
| llm_error_message         | nvarchar    | Captures any error message generated by the LLM. |
| llm_url                   | nvarchar    | URL endpoint used for LLM request execution. |
| llm_logs                  | nvarchar    | Detailed logs from the LLM execution flow. |
| response_comparison       | nvarchar    | Comparison text for multi audience |
| similarities_differences  | nvarchar    | similarities and differences in responsesfor multi audience |