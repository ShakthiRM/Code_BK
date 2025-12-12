# PROMPTFLOW FUNCTION - FLOWCHART

---

## What is Promptflow?

Promptflow is the core engine that processes user queries and generates AI-powered responses tailored to different audience segments. It can create responses for a single audience, multiple audiences, or blend multiple audiences into one unified message.

---

## Table of Contents

| Section | Description |
|---------|-------------|
| [Visual Flow Diagram](#visual-flow-diagram) | Mermaid flowchart showing all three paths and decision points |
| [Three Scenarios](#three-scenarios---how-promptflow-works) | Overview of single, multi, and unified audience paths |
| [Initial Setup](#initial-setup-all-paths-start-here) | Common 6 steps all requests go through before routing |
| [PATH A: Single Audience](#path-a-single-audience-response) | Detailed process for generating response for 1 audience |
| [PATH B: Multi-Audience](#path-b-multi-audience-response) | Detailed process for generating responses for 2 audiences + comparison |
| [PATH C: Unified Message](#path-c-unified-message) | Detailed process for blending 2 audiences into 1 response |
| [Error Handling](#error-handling) | Common error scenarios and user-facing messages |
| [Quick Comparison](#quick-comparison-table) | Side-by-side feature comparison of all three paths |
| [Summary](#summary) | High-level overview of Promptflow capabilities |

---

## Visual Flow Diagram

:::mermaid
graph TD
    A["User Request Arrives"] --> B["Validate Parameters"]
    B -->|Invalid| B_ERROR["Error 400<br/>Missing Fields"]
    B -->|Valid| C["Prepare Query<br/>Added Critical Instructions"]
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
    C0 -->|Not Found| C0_FALLBACK["Switch to PATH B"]
    C0 -->|Found| C1["Extract Audience Responses"]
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
    linkStyle 1 stroke:#d13438,stroke-width:2px,color:#d13438
    linkStyle 2 stroke:#107c10,stroke-width:2px,color:#107c10
    linkStyle 16 stroke:#d13438,stroke-width:2px,color:#d13438
    linkStyle 17 stroke:#107c10,stroke-width:2px,color:#107c10
:::

---

## Detailed Overview

## Three Scenarios - How Promptflow Works

Depending on what the user needs, Promptflow follows one of three different paths:

1. **Single Audience Path** → Create response for 1 audience
2. **Multi-Audience Path** → Create responses for 2 audiences + comparison
3. **Unified Message Path** → Blend 2 audience perspectives into 1 message

---

## INITIAL SETUP (All Paths Start Here)

Every request goes through these 6 setup steps before choosing a path:

| Step | What Happens | Key Function |
|------|-------------|--------------|
| **1. Validate** | Check all required info is provided | `extract_and_validate_parameters()` |
| **2. Prepare** | Enhance query with instructions | `prepare_query()` |
| **3. Load History** | Get previous conversation messages | `build_chat_history()` |
| **4. Format History** | Clean up conversation to fit AI limits | `format_conversation()` |
| **5. Save Status** | Record request in database (status: WIP) | `insert_initial_response()` |
| **6. Route Decision** | Decide which PATH based on audience count | Check audience count + unified flag |

**If validation fails** → Return error 400 and stop

---

## PATH A: Single Audience Response

**Input:** User selects 1 audience  
**Output:** Create 1 tailored response + 3 follow-up questions  

### Process:

| Step | Action | Key Function |
|------|--------|--------------|
| **A1** | Generate AI response for audience | `run_marketingMessagesRAGSimple()` |
| **A2** | Format to HTML | `format_reply()` |
| **A3** | Create 3 follow-up questions | `generate_followup_questions()` |
| **A4** | Save to database (status: DONE) | `update_ama_response()` |
| **A5** | Package response JSON | `_build_new_response_output()` |
| **A6** | Send email notification | `send_email()` |
| **A7** | Return to user | HTTP 200 + JSON |

**Output for User:**
```json
{
  "status": "success",
  "responses": [1 response],
  "followup_questions": [3 questions],
  "latency": "23.5 seconds"
}
```

---

## PATH B: Multi-Audience Response

**Input:** User selects 2 audiences (no unified flag)  
**Output:** Create 2 responses + comparison table + 3 follow-up questions  

### Process:

| Step | Action | Key Function |
|------|--------|--------------|
| **B1** | Generate responses for BOTH audiences at same time | `run_multi_audience_queries()` |
| **B2** | Format both to HTML | `format_multi_audience_responses()` |
| **B3** | Create comparison table (similarities & differences) | `generate_similarities_differences()` |
| **B4** | Create 3 follow-up questions | `generate_followup_questions()` |
| **B5** | Save to database (status: DONE) | `update_ama_response()` |
| **B6** | Package response JSON | `_build_new_response_output()` |
| **B7** | Send email notification | `send_email()` |
| **B8** | Return to user | HTTP 200 + JSON |

**Output for User:**
```json
{
  "status": "success",
  "responses": [2 responses],
  "similarities_differences": "<comparison table>",
  "followup_questions": [3 questions],
  "latency": "32.1 seconds"
}
```

---

## PATH C: Unified Message

**Input:** User selects 2 audiences + unified flag  
**Output:** Blend both audiences into 1 response + 3 follow-up questions  

### Process:

| Step | Action | Key Function |
|------|--------|--------------|
| **C1** | Find previous multi-audience response | Search chat history |
| **C2** | Extract both audience responses | Parse JSON responses |
| **C3** | Get audience details (tone, brand guidelines) | `get_persona_details()` |
| **C4** | Generate unified message (speaks to both) | `generate_unified_message()` |
| **C5** | Format to HTML | `format_reply()` |
| **C6** | Create 3 follow-up questions | `generate_followup_questions_unified()` |
| **C7** | Save to database (status: DONE) | `update_ama_response()` |
| **C8** | Package response JSON | `_build_new_response_output()` |
| **C9** | Send email notification | `send_email()` |
| **C10** | Return to user | HTTP 200 + JSON |

**Example Unified Message:**
- Audience A needs: "APIs and technical specs"
- Audience B needs: "ROI and business value"
- **Output:** "Solution provides technical capabilities (for Developers) AND strategic business value (for Executives)"

**Output for User:**
```json
{
  "status": "success",
  "responses": [1 unified response for both audiences],
  "followup_questions": [3 questions],
  "latency": "38.2 seconds"
}
```

**Fallback:** If no previous response found → switches to PATH B automatically

---

## ERROR HANDLING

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

## QUICK COMPARISON TABLE

| Feature | PATH A | PATH B | PATH C |
|---------|--------|--------|--------|
| **Audiences** | 1 | 2 | 2 |
| **Responses Generated** | 1 | 2 | 1 (unified) |
| **Comparison Table?** | No | Yes | No |
| **Follow-up Questions** | 3 | 3 | 3 |
| **Use Case** | Single perspective | Multiple perspectives | Blended perspective |
| **Best For** | Targeted messaging | Audience research | Single communication |

---

## Summary

**Promptflow handles 3 scenarios:**

1. **Single Audience** → Response for 1 audience
2. **Multi-Audience** → Responses for 2 audiences + comparison
3. **Unified Message** → 1 message blending both audiences

**All requests are logged, tracked, and monitored** for quality and performance.

---