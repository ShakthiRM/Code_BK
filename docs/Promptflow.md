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
    C0 -->|No| C0_FALLBACK["Switch to PATH B"]
    C0 -->|Yes| C1["Extract Audience Responses"]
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
    style B fill:#e1f5ff,stroke:#0078d4,stroke-width:2px
    style B_ERROR fill:#ffe8e8,stroke:#d13438,stroke-width:2px
  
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
**What:** User submits query via API with their selection  
**Function Used:** `extract_and_validate_parameters(req)`  
**Input:** HTTP request containing:
- User's query/question
- Selected audience(s)
- User email & name
- Chat session ID
- Task type (e.g., "Blog Review", "General")

**Output:** Validated parameters dictionary  
**Validation Checks:**
- All required fields present? ✓
- Valid audience count (1-2)? ✓
- Valid email format? ✓

**❌ If fails:** Return error 400 - "Missing required field"

---

### Step 2: Prepare the Query
**What:** Clean up and enhance the user's question  
**Function Used:** `prepare_query(query, task_type, params)`  
**Input:** Raw query, task type, parameters  
**Output:** Enhanced query with instructions

**Actions:**
- Retrieve task-specific instructions from database
- Append instructions to improve AI understanding
- Add blog content (if blog task selected)
- Add image descriptions (if image task selected)

**Why:** Helps AI understand context and intent better

---

### Step 3: Load Previous Conversation
**What:** Get previous messages in this conversation thread  
**Function Used:** `build_chat_history(chat_session_id, user_email, task_type, ...)`  
**Input:** Chat session ID, user email, task type  
**Output:** List of previous messages

**Why:** Provides context for AI to give consistent, relevant responses

---

### Step 4: Format Conversation History
**What:** Clean up and trim conversation to fit AI limits  
**Function Used:** `format_conversation(history=chat_history)`  
**Input:** Chat history list  
**Output:** Formatted and trimmed conversation

**Note:** Long conversations are trimmed to stay within AI token limits (prevents slowness)

---

### Step 5: Save Request to Database
**What:** Record that this request is being processed  
**Function Used:** `insert_initial_response(task_type, params, trimmed_conversation)`  
**Input:** Task type, parameters, conversation  
**Output:** Database record created with status = "WIP" (Work In Progress)

**Stored Information:**
- User email
- Query text
- Audiences selected
- Request timestamp
- Current status

**Why:** Tracks all requests for audit trail and enables progress monitoring

---

### Step 6: Decide Which Path to Follow
**What:** System checks how many audiences are selected  
**Function Used:** `is_multi_audience_request(params)`  
**Input:** Parameters with audiences list  
**Output:** Boolean flag indicating if multi-audience

**Decision Logic:**
- 1 audience selected? → **PATH A: Single Audience**
- 2 audiences selected? → Check if unified flag is set
  - Unified flag = YES → **PATH C: Unified Message**
  - Unified flag = NO → **PATH B: Multi-Audience**

---

## 🎯 PATH A: SINGLE AUDIENCE RESPONSE

**Scenario:** User selected 1 audience and wants response tailored to that audience  
**Time:** 15-30 seconds  
**Output:** 1 formatted response + 3 follow-up questions

---

### A1: Generate Response with AI
**What:** AI analyzes query and creates response for the selected audience  
**Function Used:** `run_marketingMessagesRAGSimple(audience_row_key, query, ...)`

**Input Parameters:**
- Audience row key (which audience?)
- Query (what are they asking?)
- Conversation history (context)
- Number of iterations (usually 1)
- Prompt version (which AI instructions?)
- Task type (blog, image, general?)

**Internal Process:**
1. **Get Audience Details** → `get_persona_details(audience_row_key)`
   - Retrieves audience tone/style (e.g., "technical", "executive", "casual")
   - Gets audience description for better understanding
   - Determines which knowledge base to search

2. **Create AI Prompt** → `initialize_prompt_simplify(audience_name, conversation, ...)`
   - Builds specific instructions for this audience
   - Includes conversation context
   - Adds brand guidelines

3. **Search Knowledge Base** → `_run_parallel_queries(index, metadata, query, ...)`
   - Searches company knowledge base for relevant information
   - Retrieves top matching documents
   - Returns list of results + metrics

4. **Apply Brand Guidelines** → `apply_brand_guidelines(response_text)`
   - Refines response to match company voice
   - Ensures brand consistency
   - Adjusts tone if needed

**Output:** Formatted response + performance metrics

---

### A2: Format Response for Display
**What:** Convert AI response to professional HTML format  
**Functions Used:** `format_reply(response_text)` → `replace_format_reply(formatted_text)`

**Formatting Actions:**
- Clean up markdown syntax
- Convert to HTML
- Add CSS styling classes
- Make tables look professional
- Style lists and paragraphs
- Bold important text
- Add proper spacing

**Output:** Beautiful, formatted HTML response ready for display

---

### A3: Generate Follow-Up Questions
**What:** Create 3 suggested next questions for the user  
**Function Used:** `generate_followup_questions(query, audiences_list, formatted_responses, ...)`

**Input:**
- Original query
- Audiences list
- Generated response
- Task type
- Conversation history

**Output:**
- Generated title for this conversation (for chat breadcrumb)
- 3 follow-up questions
- LLM metrics

**Why:** Helps user continue conversation and explore topics deeper

---

### A4: Update Database
**What:** Save response and all details to database  
**Functions Used:** 
- `update_ama_response(row_key, chat_session_id, user_email, results, status_flag=1)`
- `upsert_prompt_title(chat_session_id, user_email, title)`

**Saved Information:**
- Response (formatted HTML)
- Response (plain text version)
- Follow-up questions (all 3)
- Generated title
- AI metrics (latency, tokens used, which model)
- Logs and error messages
- Status updated to "DONE"

**Also Saves:** Chat title to chat history table for navigation

---

### A5: Build Final Output
**What:** Package everything for the API response  
**Function Used:** `_build_new_response_output(responses, followup_questions, row_key, chat_session_id, ...)`

**Output Structure:**
```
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
  "llm_logs": { metrics and logs }
}
```

**Also Added:** Responsible AI disclaimer for transparency

---

### A6: Send Email Notification (Background)
**What:** Email user confirming response is ready  
**Function Used:** `send_email(user_email, user_name, query, audience_names, ...)`  
**Runs:** In background (non-blocking, doesn't delay response)

**Email Includes:**
- Original query
- Which audience was used
- Response summary
- How long it took
- Link to view full response

---

### A7: Return to User
**Response:** HTTP 200 (Success)  
**Data:** JSON with response, follow-ups, metrics

---

## 🎯 PATH B: MULTI-AUDIENCE RESPONSE

**Scenario:** User selected 2 audiences and wants responses for both + comparison  
**Time:** 20-45 seconds  
**Output:** 2 responses + comparison table + 3 follow-up questions

---

### B1: Generate Responses for Both Audiences (PARALLEL)
**What:** AI creates 2 responses simultaneously - one for each audience  
**Function Used:** `run_multi_audience_queries(audiences_list, query, conversation, ...)`

**Process:**
- Both queries run at the same time (faster than one-after-another)
- Each gets tailored response with its audience tone
- Both queries use same question but different perspectives

**Internal:** Calls `run_marketingMessagesRAGSimple()` for each audience (same as Path A)

**Output:** 
- Response for Audience 1
- Response for Audience 2
- Both with metrics

**Advantage:** Parallel execution = often faster than single audience!

---

### B2: Format Both Responses
**What:** Convert both AI responses to professional HTML  
**Function Used:** `format_multi_audience_responses(processed_results, is_multi_audience=True)`

**Actions:** (Same as Path A Step 2, but done for both responses)
- Clean markdown for Response 1
- Convert to HTML for Response 1
- Clean markdown for Response 2
- Convert to HTML for Response 2

**Output:** 2 beautifully formatted responses

---

### B3: Compare Responses
**What:** Show similarities and differences between the 2 responses  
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

---

### B4: Generate Follow-Up Questions
**What:** Create 3 follow-up questions for multi-audience context  
**Functions Used:** 
- `generate_followup_questions(query, audiences_list, formatted_responses, ...)`
- `update_followups(followup_questions, is_multi_audience=True)`

**Special for Multi-Audience:**
- Follow-ups consider both audiences
- Questions may prompt comparison exploration
- Questions tailored to multi-audience insights

**Output:** 3 follow-up questions + generated title

---

### B5: Update Database with All Results
**What:** Save 2 responses, comparison, follow-ups to database  
**Functions Used:**
- `update_ama_response(row_key, chat_session_id, user_email, results, status_flag=1)`
- `upsert_prompt_title(chat_session_id, user_email, title)`

**Saved:**
- Response 1 (HTML + plain text)
- Response 2 (HTML + plain text)
- Comparison table (HTML)
- All 3 follow-up questions
- Generated title
- Metrics for both responses
- Status = "DONE"

---

### B6: Build Final Output
**What:** Package everything for API response  
**Function Used:** `_build_new_response_output(formatted_responses, followup_questions, ...)`

**Output Structure:**
```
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
  "followup_questions": [3 questions],
  "generated_title": "Session Title",
  "latency": 32.1,
  "llm_logs": { metrics }
}
```

---

### B7: Send Email Notification
**What:** Email user with both responses  
**Function Used:** `send_email(...)`

**Email Includes:**
- Query
- Both audiences
- Both responses
- Comparison summary
- How long it took

---

### B8: Return to User
**Response:** HTTP 200 (Success)  
**Data:** JSON with 2 responses, comparison, follow-ups

---

## 🎯 PATH C: UNIFIED MESSAGE

**Scenario:** User wants 1 message that works for BOTH audiences (blend of perspectives)  
**Time:** 25-50 seconds  
**Output:** 1 unified response + 3 follow-up questions

**Example:**
- Audience A (Developers): "Needs APIs and technical specs"
- Audience B (Executives): "Needs ROI and strategic impact"
- **Unified Message:** "Solution provides technical capabilities (Developers ✓) and strategic business value (Executives ✓)"

---

### C1: Find Previous Response
**What:** Search chat history for most recent multi-audience response  
**Function:** Internal search in chat_history

**Search Logic:**
- Look through previous messages in REVERSE order (newest first)
- Find first item with 'outputs' key (means it has responses)
- Extract that response

**Output:** Previous response object or NULL (not found)

**Decision:**
- **Found?** → Continue to C2
- **Not Found?** → ⚠️ Fallback to PATH B (Multi-Audience)

---

### C2: Extract Both Audience Responses
**What:** Pull out the individual responses for each audience  
**Input:** Previous response object

**Process:**
- Try to parse as JSON (responses stored as JSON)
- Extract Audience 1 response
- Extract Audience 2 response
- If JSON parsing fails → use fallback approach

**Output:** 2 individual audience responses as text

---

### C3: Get Brand Details for Both Audiences
**What:** Retrieve tone, style, and brand guidelines for each audience  
**Functions Used:**
- `get_persona_details(audience_1_key)`
- `get_persona_details(audience_2_key)`

**Retrieves:**
- Audience 1 tone & style
- Audience 2 tone & style
- Brand guidelines
- Writing standards for each

**Why:** AI needs to know how to blend the tones appropriately

---

### C4: Generate Unified Message
**What:** AI creates ONE message that speaks to both audiences  
**Function Used:** `generate_unified_message(query, audience_1_key, audience_2_key, audience_1_response, audience_2_response, ...)`

**AI Process:**
- Reads both previous responses
- Identifies key points from each
- Blends perspectives into cohesive message
- Maintains shared tone
- Ensures both audiences' concerns addressed
- Applies brand voice

**Output:**
- Unified response text
- Performance metrics (latency, tokens, which AI model)

**Result:** Single message that satisfies both audiences

---

### C5: Format Unified Response
**What:** Convert to professional HTML  
**Functions Used:** `format_reply(unified_response)` → `replace_format_reply(formatted)`

**Output:** Beautiful, formatted HTML response

---

### C6: Generate Follow-Up Questions
**What:** Create 3 follow-ups for unified context  
**Function Used:** `generate_followup_questions_unified(query, unified_response, task_type, unified_audience_names)`

**Input:**
- Original query
- Unified response
- Task type
- Both audience names

**Output:**
- 3 follow-up questions tailored to unified context
- Generated title

---

### C7: Update Database
**What:** Save unified response and all details  
**Functions Used:**
- `update_ama_response(row_key, chat_session_id, user_email, results, status_flag=1)`
- `upsert_prompt_title(chat_session_id, user_email, title)`

**Saved:**
- Unified response (HTML)
- Unified response (plain text)
- Audience keys (semicolon-separated: Aud1;Aud2)
- Audience names (semicolon-separated: AudName1;AudName2)
- Follow-up questions (all 3)
- Generated title
- Metrics
- **Comparison table:** NULL (not used for unified)
- Status = "DONE"

---

### C8: Build Final Output
**What:** Package for API response  
**Function Used:** `_build_new_response_output([unified_response], followup_questions, row_key, chat_session_id, similarities_differences="")`

**Output Structure:**
```
{
  "status": "success",
  "responses": [
    {
      "audience": "Audience 1;Audience 2",
      "reply": "<p>Unified message...</p>",
      "reply_unformatted": "Plain text"
    }
  ],
  "similarities_differences": "",  // Empty for unified
  "followup_questions": [3 questions],
  "generated_title": "Session Title",
  "latency": 38.2,
  "llm_logs": { metrics }
}
```

**Note:** Single response (not 2), no comparison table

---

### C9: Send Email Notification
**What:** Email user with unified response  
**Function Used:** `send_email(...)`

**Email Includes:**
- Query
- Both audiences (unified for)
- Unified response
- How long it took

---

### C10: Return to User
**Response:** HTTP 200 (Success)  
**Data:** JSON with 1 unified response, follow-ups

---

## ⚠️ ERROR HANDLING

What happens when something goes wrong:

### Error 1: Input Validation Fails
**When:** User forgets required field or invalid format  
**System Action:** Reject immediately  
**User Sees:** HTTP 400 - "Missing required field: [field name]"

---

### Error 2: Unified Message - No Previous Response
**When:** User requests unified message but no previous multi-audience response exists  
**System Action:** Automatically switch to PATH B (Multi-Audience)  
**User Sees:** Two separate responses (still useful, just not unified)

---

### Error 3: AI Model Times Out
**When:** AI takes too long or fails to respond  
**System Action:** Retry automatically
- Attempt 1 fails → wait 2 seconds → retry
- Attempt 2 fails → wait 5 seconds → retry
- Attempt 3 fails → return error to user

**User Sees:** Error message or partial response if all retries fail

---

### Error 4: Comparison Fails
**When:** Generating similarities/differences has an error  
**System Action:** Skip comparison, return responses anyway  
**User Sees:** Individual responses work fine (no comparison table, but responses still present)

---

### Error 5: General System Error
**When:** Unexpected problem in any step  
**System Action:**
- Log error with details
- Update database status to "FAILED"
- Return error response

**User Sees:** HTTP 500 - "Something went wrong. Please try again."

---

## 📊 QUICK COMPARISON TABLE

| Feature | PATH A | PATH B | PATH C |
|---------|--------|--------|--------|
| **Audiences** | 1 | 2 | 2 |
| **Responses Generated** | 1 | 2 | 1 (unified) |
| **Comparison Table?** | No | Yes | No |
| **Follow-up Questions** | 3 | 3 | 3 |
| **Time** | 15-30s | 20-45s | 25-50s |
| **Use Case** | Single perspective | Multiple perspectives | Blended perspective |
| **Best For** | Targeted messaging | Audience research | Single communication |

---

## 📈 METRICS COLLECTED

For every request, Promptflow tracks:

**Performance Metrics:**
- How long the request took (latency)
- Which AI model was used
- How many tokens were used (cost indicator)
- How many retries happened
- Success/failure status

**Quality Metrics:**
- Brand guidelines applied? Yes/No
- All audiences processed? Yes/No
- Comparison generated? Yes/No
- Error messages if any

**All metrics stored in database** for analysis and reporting

---

## 🎓 Summary

**Promptflow handles 3 scenarios:**

1. **Single Audience** → Response for 1 audience
2. **Multi-Audience** → Responses for 2 audiences + comparison
3. **Unified Message** → 1 message blending both audiences

**Every path follows these steps:**
1. Validate input
2. Prepare query
3. Load chat history
4. Format history
5. Save to database
6. Choose path
7. Generate response(s)
8. Format response(s)
9. Generate follow-ups
10. Update database
11. Build output
12. Send email
13. Return to user

**All requests are logged, tracked, and monitored** for quality and performance.

---