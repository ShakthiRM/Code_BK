# PROMPTFLOW FUNCTION - FLOWCHART

---

## 📖 What is Promptflow?

Promptflow is the core engine that processes user queries and generates AI-powered responses tailored to different audience segments. It can create responses for a single audience, multiple audiences, or blend multiple audiences into one unified message.

---

## Visual Flow Diagram

:::mermaid
graph TD
    A["User Request Arrives"] --> B["Validate Parameters"]
    B -->|❌ Invalid| B_ERROR["Error 400<br/>Missing Fields"]
    B -->|✅ Valid| C["Prepare Query<br/>Added Critical Instructions"]
    C --> D["Load Chat History"]
    D --> E["Format Conversation"]
    E --> F["Save to Database<br/>Status: WIP"]
    F --> G{"How Many Audiences?"}
    
    G -->|1 Audience| PATH_A["PATH A:<br/>Single Audience"]
    PATH_A --> A1["Generate Response"]
    A1 --> A2["Format Response"]

    G -->|2 Audiences| PATH_B["PATH B:<br/>Multi-Audience"]
    PATH_B --> B1["Generate Both Responses (Parallel)"]
    B1 --> B2["Format Both"]
    B2 --> B3["Compare Outputs"]

    G -->|2 Audiences + Unified Flag| PATH_C["PATH C:<br/>Unified Message"]
    PATH_C --> C0{"Previous Response?"}
    C0 -->|❌ Not Found| C0_FALLBACK["Switch to PATH B"]
    C0 -->|✅ Found| C1["Extract Audience Responses"]
    C1 --> C2["Get Audience Brands"]
    C2 --> C3["Generate Unified Message"]
    C3 --> C4["Format Unified"]

    A2 --> FOLLOWUPS["Generate Follow-ups"]
    B3 --> FOLLOWUPS
    C4 --> FOLLOWUPS
    
    FOLLOWUPS --> UPDATEDB["Update Database"]
    
    UPDATEDB --> A_OUTPUT["Final Output<br/>1 Response + Follow-ups"]
    UPDATEDB --> B_OUTPUT["Final Output<br/>2 Responses + Comparison + Follow-ups"]
    UPDATEDB --> C_OUTPUT["Final Output<br/>Unified Response + Follow-ups"]

    A_OUTPUT --> EMAIL["Send Email"]
    B_OUTPUT --> EMAIL
    C_OUTPUT --> EMAIL
    EMAIL --> DONE["Complete"]
    B_ERROR --> DONE
    C0_FALLBACK --> PATH_B

    style G fill:#fff4e1,stroke:#ff8c00,stroke-width:2px
    style C0 fill:#fff4e1,stroke:#ff8c00,stroke-width:2px
    style DONE fill:#e8f5e9,stroke:#107c10,stroke-width:2px
    style B fill:#fff4e1,stroke:#ff8c00,stroke-width:2px
    style B_ERROR fill:#ffe8e8,stroke:#d13438,stroke-width:2px
    style A fill:#e1f5ff,stroke:#0078d4,stroke-width:2px
:::

---

## Detailed Overview

## 🎯 Three Scenarios - How Promptflow Works

Depending on what the user needs, Promptflow follows one of three different paths:

1. **Single Audience Path** → Create response for 1 audience
2. **Multi-Audience Path** → Create responses for 2 audiences + comparison
3. **Unified Message Path** → Blend 2 audience perspectives into 1 message

---

## 🚀 COMMON INITIAL STEPS (All Paths Start Here)

These steps happen regardless of which path the request follows:

### Step 1: Request Arrives

User submits query via API with their selection with all parameters

**Function Used:** `extract_and_validate_parameters(req)`

Validates all parameters

**❌ If fails:** Return error 400 - "Missing required field"

### Step 2: Prepare the Query

Clean up and enhance the user's question by adding instructions

**Function Used:** `prepare_query(query, task_type, params)`

### Step 3: Load Previous Conversation

Get previous messages in this conversation thread

**Function Used:** `build_chat_history(chat_session_id, user_email, task_type, ...)`

### Step 4: Format Conversation History

Clean up and trim conversation to fit AI limits

**Function Used:** `format_conversation(history=chat_history)`

**Note:** Long conversations are trimmed to stay within AI token limits

### Step 5: Save Request to Database

Record the parameters in the database with status WIP

**Function Used:** `insert_initial_response(task_type, params, trimmed_conversation)`

**Stored Information:**
- User email
- Query text
- Audiences selected
- Request timestamp
- Current status

### Step 6: Decide Which Path to Follow

System checks how many audiences are selected

**Function Used:** `is_multi_audience_request(params)`

**Decision Logic:**
- 1 audience selected? → **PATH A: Single Audience**
- 2 audiences selected? → Check if unified flag is set
  - Unified flag = YES → **PATH C: Unified Message**
  - Unified flag = NO → **PATH B: Multi-Audience**

---

## 🎯 PATH A: SINGLE AUDIENCE RESPONSE

**Scenario:** User selected 1 audience and wants response tailored to that audience

**Output:** 1 formatted response + 3 follow-up questions

### A1: Generate Response with AI

AI analyzes query and creates response for the selected audience

**Function Used:** `run_marketingMessagesRAGSimple(audience_row_key, query, ...)`

**Input Parameters:**
- Audience row key (which audience?)
- Query (what are they asking?)
- Conversation history (context)
- Number of iterations (usually 1)
- Task type (blog, image, general?)

**Internal Process:**

**Functions Used:**
- `get_persona_details(audience_row_key)`
  - Retrieves audience details
- `initialize_prompt_simplify(audience_name, conversation, ...)`
  - Adds instructions for this audience
  - Includes conversation context
  - Adds brand guidelines
- `_run_parallel_queries(index, metadata, query, ...)`
  - Searches audience knowledge base for relevant information
  - Retrieves top matching documents
- `apply_brand_guidelines(response_text)`
  - Refines response to match guidelines

### A2: Format Response for Display

Convert AI response to professional HTML format

**Functions Used:** `format_reply(response_text)` → `replace_format_reply(formatted_text)`

### A3: Generate Follow-Up Questions

Create 3 suggested next questions for the user

**Function Used:** `generate_followup_questions(query, audiences_list, formatted_responses, ...)`

### A4: Update Database

Save response and all details to database with status DONE

**Functions Used:**
- `update_ama_response(row_key, chat_session_id, user_email, results, status_flag=1)`
- `upsert_prompt_title(chat_session_id, user_email, title)`

### A5: Build Final Output

Package everything for the API response

**Function Used:** `_build_new_response_output(responses, followup_questions, row_key, chat_session_id, ...)`

**Output Structure:**

```json
{
  "status": "success",
  "responses": [
    {
      "audience": "Selected Audience Name",
      "reply": "<p>HTML formatted response...</p>",
      "reply_unformatted": "Plain text version",
      "feedback": ""
    }
  ],
  "followup_questions": [
    {"title": "Question 1", "question": "What about...?"},
    {"title": "Question 2", "question": "How would...?"},
    {"title": "Question 3", "question": "Can we explore...?"}
  ],
  "generated_title": "Session Title",
  "latency": 23.5,
  "llm_logs": { "metrics": "and logs" }
}
```

**Also Added:** Responsible AI disclaimer for transparency

### A6: Send Email Notification (Background)

Email user confirming response is ready

**Function Used:** `send_email(user_email, user_name, query, audience_names, ...)`

**Email Includes:**
- Original query
- Which audience was used
- Response summary

### A7: Return to User

HTTP 200 (Success)

---

## 🎯 PATH B: MULTI-AUDIENCE RESPONSE

**Scenario:** User selected 2 audiences and wants responses for both + comparison

**Output:** 2 responses + comparison table + 3 follow-up questions

### B1: Generate Responses for Both Audiences (PARALLEL)

AI creates 2 responses simultaneously - one for each audience

**Function Used:** `run_multi_audience_queries(audiences_list, query, conversation, ...)`

**Internal Process:** Same as PATH A for both audiences

**Output:**
- Response for Audience 1
- Response for Audience 2

### B2: Format Both Responses

Convert both AI responses to professional HTML

**Function Used:** `format_multi_audience_responses(processed_results, is_multi_audience=True)`

**Actions:** Same as PATH A Step 2, but done for both responses

### B3: Compare Responses

Show similarities and differences between the 2 responses

**Function Used:** `generate_similarities_differences(query, responses_list, audiences_list)`

**Comparison Analysis:**
- What's the same between responses?
- What's different?
- Which points are unique to each audience?
- What insights can we draw?

**Output:**
- HTML comparison table showing side-by-side analysis
- Similarities highlighted
- Differences highlighted
- Professional formatting with CSS classes

**Why:** Helps business users understand different audience perspectives

### B4: Generate Follow-Up Questions

Create 3 follow-up questions for multi-audience context

**Functions Used:**
- `generate_followup_questions(query, audiences_list, formatted_responses, ...)`
- `update_followups(followup_questions, is_multi_audience=True)`

**Special for Multi-Audience:**
- Follow-ups consider both audiences
- Questions may prompt comparison exploration
- Questions tailored to multi-audience insights

### B5: Update Database with All Results

Same as PATH A

### B6: Build Final Output

Package everything for API response

**Function Used:** `_build_new_response_output(formatted_responses, followup_questions, ...)`

**Output Structure:**

```json
{
  "status": "success",
  "responses": [
    {
      "audience": "Audience 1 Name",
      "reply": "<p>Audience 1 response...</p>",
      "reply_unformatted": "Plain text"
    },
    {
      "audience": "Audience 2 Name",
      "reply": "<p>Audience 2 response...</p>",
      "reply_unformatted": "Plain text"
    }
  ],
  "similarities_differences": "<table>Comparison...</table>",
  "followup_questions": [3, "questions"],
  "generated_title": "Session Title",
  "latency": 32.1,
  "llm_logs": { "metrics": "..." }
}
```

### B7: Send Email Notification

Same as PATH A but includes:
- Both audiences
- Both responses
- Comparison, similarity and differences

### B8: Return to User

**Response:** HTTP 200 (Success)

**Data:** JSON with 2 responses, comparison, follow-ups

---

## 🎯 PATH C: UNIFIED MESSAGE

**Scenario:** User wants 1 message that works for BOTH audiences (blend of perspectives)

**Output:** 1 unified response + 3 follow-up questions

**Example:**
- Audience A (Developers): "Needs APIs and technical specs"
- Audience B (Executives): "Needs ROI and strategic impact"
- **Unified Message:** "Solution provides technical capabilities (Developers ✓) and strategic business value (Executives ✓)"

### C1: Find Previous Response

Search chat history for most recent multi-audience response

**Decision:**
- **Found?** → Continue to C2
- **Not Found?** → ⚠️ Fallback to PATH B (Multi-Audience)

### C2: Extract Both Audience Responses

Pull out the individual responses for each audience

**Process:**
- Try to parse as JSON (responses stored as JSON)
- Extract Audience 1 response
- Extract Audience 2 response
- If JSON parsing fails → use fallback approach

**Output:** 2 individual audience responses as text

### C3: Get Details for Both Audiences

Retrieve tone, style, and brand guidelines for each audience

**Functions Used:**
- `get_persona_details(audience_1_key)`
- `get_persona_details(audience_2_key)`

### C4: Generate Unified Message

AI creates ONE message that speaks to both audiences

**Function Used:** `generate_unified_message(query, audience_1_key, audience_2_key, audience_1_response, audience_2_response, ...)`

**Output:** Unified response text

**Result:** Single message that satisfies both audiences

### C5: Format Unified Response

Convert to professional HTML

**Functions Used:** `format_reply(unified_response)` → `replace_format_reply(formatted)`

**Output:** Formatted HTML response

### C6: Generate Follow-Up Questions

Same as PATH A

### C7: Update Database

Same as PATH A

### C8: Build Final Output

Package for API response

**Function Used:** `_build_new_response_output([unified_response], followup_questions, row_key, chat_session_id, similarities_differences="")`

**Output Structure:**

```json
{
  "status": "success",
  "responses": [
    {
      "audience": "Audience 1;Audience 2",
      "reply": "<p>Unified message...</p>",
      "reply_unformatted": "Plain text"
    }
  ],
  "similarities_differences": "",
  "followup_questions": [3, "questions"],
  "generated_title": "Session Title",
  "latency": 38.2,
  "llm_logs": { "metrics": "..." }
}
```

### C9: Send Email Notification

Same as PATH A

### C10: Return to User

**Response:** HTTP 200 (Success)

---

## ⚠️ ERROR HANDLING

What happens when something goes wrong:

**Cause:** Missing or invalid required fields

**User Sees:** HTTP 400 – "Missing required field: <field name>"

---

**Cause:** Unified message requested but no previous multi-audience response exists

**User Sees:** Two separate audience responses (not unified)

---

**Cause:** AI model timeout after multiple retries

**User Sees:** Error message or partial output if retries fail

---

**Cause:** Similarities/differences comparison failed

**User Sees:** Individual audience responses only (no comparison table)

---

**Cause:** Unexpected internal system error

**User Sees:** HTTP 500 – "Something went wrong. Please try again."

---

## 📊 QUICK COMPARISON TABLE

| Feature | PATH A | PATH B | PATH C |
|---------|--------|--------|--------|
| **Audiences** | 1 | 2 | 2 |
| **Responses Generated** | 1 | 2 | 1 (unified) |
| **Comparison Table?** | No | Yes | No |
| **Follow-up Questions** | 3 | 3 | 3 |
| **Use Case** | Single perspective | Multiple perspectives | Blended perspective |
| **Best For** | Targeted messaging | Audience research | Single communication |

---

## 🎓 Summary

**Promptflow handles 3 scenarios:**

1. **Single Audience** → Response for 1 audience
2. **Multi-Audience** → Responses for 2 audiences + comparison
3. **Unified Message** → 1 message blending both audiences

**All requests are logged, tracked, and monitored** for quality and performance.

---