# FetchPrompts Function Documentation

**Function Name:** `fetch_all_prompts`  
**Route:** `/api/fetch_prompts`  
**HTTP Method:** GET  
**Authentication:** FUNCTION level (API key required)  
**Azure Function Name:** `FetchPrompts`

---

## Overview

The `fetch_all_prompts` function is an Azure HTTP-triggered function that retrieves all available prompt templates grouped by tile/category for the authenticated user. It implements role-based access control (RBAC) to restrict certain prompts to authorized users only.

This endpoint serves as the primary data source for populating the prompt selection interface in the UI, enabling users to browse and select from available prompts based on their permissions.

---

## Technical Overview

### Architecture & Flow

1. **Request Reception**
   - HTTP GET request received with `user_email` query parameter
   - User email normalized (lowercase, trimmed whitespace)

2. **Access Control Layer**
   - Query `UserAccessEmail` table to build allowlist of authorized emails
   - Load list of authorized users for "Image" tasks (hardcoded)

3. **Data Retrieval**
   - Query `PromptTable` to fetch all prompt records
   - Columns retrieved: ID, TileName, Task, Prompt_HTML, Order, Group

4. **Access Control Filtering**
   - Filter "Blank Workbook" prompts to authorized users only
   - Filter "Image" prompts to predefined user list
   - Allow all other prompts for all users

5. **Data Transformation**
   - Group prompts by TileName
   - Build nested dictionary structure: `{TileName: [prompts]}`

6. **Response Generation**
   - Serialize grouped prompts to JSON (UTF-8 encoded)
   - Return with 200 status and application/json mimetype

### Database Schema

**Tables Used:**
- `UserAccessEmail`: Contains allowed user email addresses
  - Column: `user_email` (string)

- `PromptTable`: Contains prompt templates
  - Columns:
    - `ID` (int): Unique prompt identifier
    - `TileName` (string): UI tile/category name
    - `Task` (string): Prompt task type (e.g., "Blog Review & Refine", "Image", "Blank Workbook")
    - `Prompt_HTML` (string): HTML-formatted prompt content
    - `Order` (int): Display order within tile
    - `Group` (string): Logical grouping identifier

### Access Control Rules

| Task Type | Restriction | Rule |
|-----------|-------------|------|
| "Blank Workbook" | Restricted | Only shown to users in `UserAccessEmail` table |
| "Image" | Restricted | Only shown to hardcoded list of 8 users |
| All Others | Unrestricted | Shown to all users |

### Configuration

- Environment variables used:
  - `UserAccessEmail`: Table name for allowed emails (default: "UserAccessEmail")
  - `PromptTable`: Table name for prompts (default: "PromptTable")

---

## Business Overview

### Purpose

The function enables content managers and administrators to:
- Publish prompt templates for various business tasks
- Control which users have access to specific features
- Organize prompts into logical categories (tiles) for better UX
- Support A/B testing and feature rollout via user allowlists

### Use Cases

1. **Prompt Discovery**: Users browse available prompts when opening the application
2. **Feature Gating**: Restrict experimental features (Image processing) to beta testers
3. **Role-Based Access**: Limit administrative functions to authorized personnel
4. **Multi-Tenant Support**: Different user groups see different prompt sets

### Business Logic

- **Blank Workbook Access**: Controlled rollout to prevent overwhelming new users
- **Image Processing**: Limited to specific power users for feature validation
- **Tile-Based Organization**: Mirrors business process workflows (e.g., Content Creation, Administrative, Analytics)
- **Flexible Ordering**: Allows UI to display prompts in priority order

---

## Args (Input)

### HTTP Request Parameters

| Parameter | Type | Required | Format | Description |
|-----------|------|----------|--------|-------------|
| `user_email` | string | No | email format | User email address; used for access control filtering. Normalized to lowercase. If missing, treated as empty string. |

### Example Request

---

## Returns (Output)

### Success Response (HTTP 200)

**Content-Type:** `application/json`

**Body Schema:**

```json
{
  "tile_name_string": [
    {
      "id": "integer",
      "title": "string (prompt task name)",
      "prompt": "string (HTML content)",
      "order": "integer",
      "group": "string"
    }
  ]
}
