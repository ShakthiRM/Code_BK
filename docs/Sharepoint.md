# Document Upload & Processing Flow

## System Overview

This document describes the complete workflow for the **Messaging Positioning Framework (MPF)** document processing pipeline. The system enables synchronized document validation and extraction with semi-blocking SharePoint upload, delivering extraction results to users while uploading documents in a background thread (with up to 30-second join wait).

### Key Components
- **Web Application**: User interface for document selection and upload
- **Azure Function App**: Multi-stage backend for validation, extraction, and upload
- **Azure Document Intelligence**: AI-powered OCR using prebuilt-layout model (Markdown output)
- **Azure OpenAI (GPT-4.1-mini)**: Structured extraction with dynamic Pydantic schemas
- **Microsoft SharePoint**: Document storage with automatic user folder management (implicit creation)
- **SQL Database**: DocumentUpload table tracking document lifecycle and metadata; PromptTable for schema configs
- **Managed Identity**: Workload Identity Federation for secure SharePoint access

---

## Document Processing Workflow

### Validate & Extract API Flow

```mermaid
graph TD
    Start["User Upload<br/>POST /api/validate_and_extract<br/>file + user_email + tile_name + prompt_id"] -->|Multipart Form| Recv["Function Receives<br/>Request"]
    
    Recv --> ParamVal["Parameter Validation<br/>────────────────────<br/>• file (required)<br/>• user_email (required)<br/>• tile_name (required)<br/>• prompt_id (required)"]
    
    ParamVal --> ParamOk{Params Valid?}
    
    ParamOk -->|No| Err0["HTTP 400<br/>VALIDATION_ERROR"]
    Err0 --> End0["Response Sent"]
    
    ParamOk -->|Yes| SchemaLoad["Load Schema Config<br/>────────────────────<br/>load_prompt_schema_config<br/>(tile_name, prompt_id)<br/>from PromptTable DB"]
    
    SchemaLoad --> SchemaOk{Schema<br/>Found?}
    
    SchemaOk -->|No| ErrSchema["HTTP 404<br/>SCHEMA_NOT_FOUND"]
    ErrSchema --> EndSchema["Response Sent"]
    
    SchemaOk -->|Yes| GenId["Generate doc_id<br/>────────────────────<br/>uuid.uuid4()<br/>INSERT DocumentUpload<br/>Status: initial"]
    
    GenId --> Val["Phase 1: Input Validation<br/>────────────────────<br/>• File size max 30MB<br/>• Format check PDF/DOCX<br/>• Page limit: 3 pages max<br/>• Character limit: 7,500 chars"]
    
    Val --> ValOK{File Valid?}
    
    ValOK -->|No| Err1["HTTP 400/413/415<br/>Validation Error"]
    Err1 --> End1["Response Sent"]
    
    ValOK -->|Yes| Extract["Phase 2: Content Extraction<br/>────────────────────<br/>Step 1: Document Intelligence<br/>  prebuilt-layout → Markdown<br/>Step 2: Jinja Template Render<br/>  mpf_extraction.jinja<br/>Step 3: GPT-4.1-mini Structured<br/>  Output w/ Dynamic Pydantic Schema"]
    
    Extract --> DIOk{Extraction<br/>Success?}
    
    DIOk -->|Failed| Err2["HTTP 400/413/415/500<br/>Extraction Error"]
    Err2 --> End2["Response Sent"]
    
    DIOk -->|Success| DBUpdate1["Phase 2b: DB Update<br/>────────────────────<br/>UPDATE DocumentUpload<br/>Status: pending_upload<br/>extraction_status: success"]
    
    DBUpdate1 --> ThreadStart["UPLOAD THREAD SPAWNS<br/>────────────────────<br/>threading.Thread(daemon=False)<br/>thread.start()<br/>thread.join(timeout=30)<br/>Semi-blocking: waits up to 30s"]
    
    ThreadStart --> Return["HTTP 200 to User<br/>────────────────────<br/>success: true<br/>values: {MPF flattened data}<br/>instanceCounts: {pillar: N}"]
    
    ThreadStart --> TokenReq["Token Acquisition<br/>────────────────────<br/>Workload Identity<br/>Federation Token"]
    
    TokenReq --> TokenOk{Token<br/>Acquired?}
    
    TokenOk -->|Failed| AsyncErr1["Update DB<br/>Status: failed<br/>upload_status: failed"]
    AsyncErr1 --> AsyncEnd["Thread End"]
    
    TokenOk -->|Success| BuildPath["Build Upload Path<br/>────────────────────<br/>user_email → user prefix<br/>john.doe@company.com<br/>→ john.doe<br/>Path: User Uploaded<br/>Documents/john.doe/"]
    
    BuildPath --> Upload["Upload with Retry<br/>────────────────────<br/>PUT file to SharePoint<br/>Implicit folder creation<br/>via nested path URL"]
    
    Upload --> Retry1["Attempt 1 of 3<br/>────────────────────<br/>PUT file content<br/>to SharePoint"]
    
    Retry1 --> Up1{Success?}
    
    Up1 -->|Success| Metadata["Capture Metadata<br/>FROM SharePoint<br/>────────────────────<br/>item_id<br/>webUrl<br/>createdDateTime<br/>size"]
    
    Up1 -->|Failed| Wait1["Wait 2 sec<br/>Attempt 2 of 3"]
    
    Wait1 --> Retry2["Attempt 2 of 3<br/>────────────────────<br/>PUT file content<br/>to SharePoint"]
    
    Retry2 --> Up2{Success?}
    
    Up2 -->|Success| Metadata
    Up2 -->|Failed| Wait2["Wait 2 sec<br/>Attempt 3 of 3"]
    
    Wait2 --> Retry3["Attempt 3 of 3<br/>────────────────────<br/>PUT file content<br/>to SharePoint"]
    
    Retry3 --> Up3{Success?}
    
    Up3 -->|Success| Metadata
    Up3 -->|Failed| AsyncErr2["Update DB<br/>Status: failed<br/>upload_status: failed<br/>After 3 retries"]
    AsyncErr2 --> AsyncEnd
    
    Metadata --> DBUpdate["Update DB Record<br/>────────────────────<br/>UPDATE DocumentUpload<br/>Status: success<br/>sharepoint_item_id: [id]<br/>sharepoint_web_url: [url]<br/>folder_path: [path]<br/>drive_id: [id]"]
    
    DBUpdate --> Log["Log Completion<br/>────────────────────<br/>ASYNC_UPLOAD Success<br/>doc_id: [GUID]<br/>item_id: [id]"]
    
    Log --> AsyncEnd
    
    End0 --> FinalEnd["FINAL END"]
    EndSchema --> FinalEnd
    End1 --> FinalEnd
    End2 --> FinalEnd
    AsyncEnd --> FinalEnd
    
    
    classDef syncBlock fill:#e1f5ff,stroke:#0288d1,stroke-width:2px,color:#000
    classDef asyncBlock fill:#fff9c4,stroke:#f57f17,stroke-width:2px,color:#000
    classDef success fill:#c8e6c9,stroke:#2e7d32,stroke-width:2px,color:#000
    classDef error fill:#ffccbc,stroke:#d84315,stroke-width:2px,color:#000
    classDef decision fill:#ffe0b2,stroke:#e65100,stroke-width:2px,color:#000
    classDef start fill:#a5d6a7,stroke:#1b5e20,stroke-width:3px,color:#000
    
    class Start start
    class ParamVal,SchemaLoad,GenId,Val,Extract,DBUpdate1,Return syncBlock
    class ThreadStart,TokenReq,BuildPath,Upload,Retry1,Retry2,Retry3,Metadata,DBUpdate,Log asyncBlock
    class Err0,ErrSchema,Err1,Err2,AsyncErr1,AsyncErr2 error
    class ParamOk,SchemaOk,ValOK,DIOk,TokenOk,Up1,Up2,Up3 decision
    class End0,EndSchema,End1,End2,AsyncEnd,FinalEnd success
```


---

## Comprehensive API Specification

### 1. Validate & Extract Document
**Endpoint**: `POST /api/validate_and_extract`

**Purpose**: Multi-phase operation: Input validation, dynamic schema loading, Document Intelligence OCR, LLM-based structured extraction (GPT-4.1-mini), and semi-blocking SharePoint upload with database tracking.

#### Request Format
```http
POST /api/validate_and_extract HTTP/1.1
Content-Type: multipart/form-data

{
  "file": "<binary file data>",
  "user_email": "john.doe@company.com",
  "tile_name":"Optimize"
  "prompt_id":"10"
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | binary | Yes | The document file (multipart upload) |
| `user_email` | string | Yes | User's email address |
| `tile_name` | string | Yes | Tile name to load schema config from DB |
| `prompt_id` | string | Yes | Prompt ID to load schema config from DB |

> **Note**: `doc_id` is auto-generated server-side via `uuid.uuid4()`, not supplied by the client.

#### Phase 0: Parameter & Schema Validation
- Validates all required form fields (`file`, `user_email`, `tile_name`, `prompt_id`)
- Loads extraction schema from DB via `load_prompt_schema_config(tile_name, prompt_id)`
- Returns HTTP 404 (`SCHEMA_NOT_FOUND`) if schema is missing

#### Phase 1: Input Validation
- **File Size Check**: Maximum 30MB enforced
- **File Type Validation**: Supports PDF, DOCX only
- **Page Limit**: Maximum 3 pages (rejects documents with more)
- **Character Limit**: Maximum 7,500 characters after OCR extraction

#### Phase 2: Content Extraction (Multi-step)
1. **Azure Document Intelligence OCR**: Uses `prebuilt-layout` model to convert document to Markdown
2. **Jinja Template Rendering**: Renders extracted Markdown into `mpf_extraction.jinja` prompt template
3. **GPT-4.1-mini Structured Extraction**: Calls LLM with a dynamically-built Pydantic schema (`MPFExtractionSchema`) derived from the DB schema config. Uses `response_format` for guaranteed structured output.

#### Phase 3: SharePoint Upload (Semi-blocking thread)
After extraction succeeds:
1. DB status updated to `pending_upload`
2. Spawns a non-daemon thread (`daemon=False`)
3. **Main thread waits up to 30 seconds** via `thread.join(timeout=30)` — this is semi-blocking, not fully async
4. If upload completes within 30s, response returns after upload finishes
5. If upload exceeds 30s, response returns immediately and thread continues in background
6. Thread acquires Workload Identity Federation token
7. Builds user folder path from email prefix (john.doe@company.com → `User Uploaded Documents/john.doe/`)
8. Uploads file via Graph API PUT with implicit folder creation (3 attempts, 2-second delays)
9. Updates DB with final status (`success` or `failed`)

#### Success Response (HTTP 200)
```json
{
  "success": true,
  "values": {
    "MPF001": "Unique Value Proposition statement...",
    "MPF002": "Tagline/Headline...",
    "MPF003": "Medium copy block...",
    "MPF004": "Long copy block...",
    "pillar_0_name": "Pillar Name",
    "pillar_0_description": "Pillar Description",
    "pillar_0_tagline": "Pillar Tagline",
    "MPF005": [{"company": "Competitor", "positioning": "...", "ms_wins": "..."}],
    "MPF006": "Additional context..."
  },
  "instanceCounts": {
    "pillar": 3
  }
}
```

**Database Record**: Creates record with `status: pending_upload` after extraction. Upload thread updates to `success` or `failed`.

#### Error Responses

**HTTP 400 - Validation Error**
```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "File is required"
  }
}
```

**HTTP 404 - Schema Not Found**
```json
{
  "success": false,
  "error": {
    "code": "SCHEMA_NOT_FOUND",
    "message": "Schema not found in DB"
  }
}
```

**HTTP 413 - File Too Large / Too Long**
```json
{
  "success": false,
  "error": {
    "code": "FILE_TOO_LARGE",
    "message": "Document too long (5 pages), Max allowed (3 pages)."
  }
}
```

**HTTP 415 - Unsupported Format**
```json
{
  "success": false,
  "error": {
    "code": "UNSUPPORTED_FILE_TYPE",
    "message": "File format '.pptx' is not supported. Supported formats: PDF, DOCX"
  }
}
```

**HTTP 500 - Internal Server Error**
```json
{
  "success": false,
  "error": {
    "code": "INTERNAL_SERVER_ERROR",
    "message": "Unexpected error description"
  }
}
```


### 2. Read Document
**Endpoint**: `POST /api/read_document`

**Purpose**: Download document from SharePoint and extract full hierarchical content using Document Intelligence.

#### Request Format
```json
{
  "item_id": "3def123abc456",
  "drive_id": "b!e4d3zzzzzz" 
}
```

#### Processing Steps
1. Validate item_id exists in SharePoint
2. Download file content via Graph API
3. Analyze with Document Intelligence prebuilt-layout model
4. Build hierarchical JSON with HTML formatting
5. Return structured sections with metadata

#### Success Response (HTTP 200)
```json
{
  "status": "success",
  "file_name": "document.pdf",
  "file_size": 256480,
  "extraction_method": "document_intelligence",
  "Response": {
    "sections": [
      {
        "headline": "<h1>Main Section</h1>",
        "content": ["<p>Text content...</p>"],
        "subsections": [
          {
            "headline": "<h2>Subsection</h2>",
            "content": ["<p>More content...</p>"],
            "subsections": []
          }
        ]
      }
    ]
  }
}
```

---

### 3. Test SharePoint Access
**Endpoint**: `GET /api/test_sharepoint`

**Purpose**: Verify Workload Identity Federation connectivity, managed identity permissions, and SharePoint accessibility.

#### Success Response (HTTP 200)
```json
{
  "status": "success",
  "site_root": {
    "id": "site-id-123",
    "name": "Messaging Positioning Framework",
    "webUrl": "https://company.sharepoint.com/sites/mpf"
  },
  "drive": {
    "id": "b!drive-id-456",
    "name": "Documents",
    "owner": "Organization Admin"
  },
  "root_items_count": 5,
  "root_items": [
    {
      "id": "item-id",
      "name": "User Uploaded Documents",
      "type": "folder",
      "created": "2026-03-01T10:00:00Z",
      "modified": "2026-03-17T14:30:00Z"
    }
  ]
}
```

---

### 4. Explore SharePoint Folder
**Endpoint**: `POST /api/explore_folder`

**Purpose**: List and browse files/folders in SharePoint with detailed metadata.

#### Request Format
```json
{
  "folder_path": "/User Uploaded Documents/john.doe",
  "drive_id": "optional_custom_drive"
}
```

#### Success Response (HTTP 200)
```json
{
  "status": "success",
  "folder_name": "john.doe",
  "total_items": 12,
  "file_count": 8,
  "folder_count": 4,
  "files": [
    {
      "id": "file-id-001",
      "name": "annual-report.pdf",
      "size": 256480,
      "created": "2026-03-15T09:30:00Z",
      "modified": "2026-03-17T14:45:30Z",
      "webUrl": "https://company.sharepoint.com/sites/mpf/..."
    }
  ],
  "folders": [
    {
      "id": "folder-id-001",
      "name": "Q1-Reports",
      "created": "2026-03-01T10:00:00Z",
      "modified": "2026-03-17T10:00:00Z",
      "webUrl": "https://company.sharepoint.com/sites/mpf/..."
    }
  ]
}
```

---

### 5. Upload File to SharePoint
**Endpoint**: `POST /api/upload_text_to_sharepoint`

**Purpose**: Synchronous file upload to SharePoint with database tracking. Unlike `validate_and_extract`, this endpoint does **not** perform content extraction — it only uploads and records metadata.

#### Request Format
```http
POST /api/upload_text_to_sharepoint HTTP/1.1
Content-Type: multipart/form-data

{
  "file": "<binary file data>",
  "user_email": "john.doe@company.com"
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `file` | binary | Yes | The file to upload (multipart) |
| `user_email` | string | Yes | User's email address |

> **Note**: `doc_id` is auto-generated server-side via `uuid.uuid4()`.

#### Processing Steps
1. Validate file and `user_email` are present
2. Generate `doc_id`, create initial DB record (`INSERT DocumentUpload`)
3. Acquire Workload Identity Federation (or Managed Identity) token
4. Upload file to SharePoint via `upload_file()` with user subfolder and retry logic
5. Update DB record with SharePoint metadata on success (or `failed` status on error)
6. Return upload result synchronously

#### Success Response (HTTP 200)
```json
{
  "success": true,
  "data": {
    "doc_id": "550e8400-e29b-41d4-a716-446655440000",
    "fileName": "annual-report.pdf",
    "contentType": "application/pdf",
    "sizeBytes": 256480,
    "CreatedTime": "2026-03-17T14:30:00Z"
  }
}
```

#### Error Responses

**HTTP 400 - Validation Error**
```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "user_email required"
  }
}
```

**HTTP 500 - Upload Failed**
```json
{
  "success": false,
  "error": {
    "code": "UPLOAD_FAILED",
    "message": "SharePoint upload error details"
  }
}
```

---

### 6. Delete Document
**Endpoint**: `POST /api/delete`

**Purpose**: Delete a document from SharePoint and mark it as deleted in the database. Includes ownership verification.

#### Request Format
```json
{
  "parameters": {
    "user_email": "john.doe@company.com",
    "file_name": "annual-report.pdf"
  }
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `parameters.user_email` | string | Yes | Email of the document owner |
| `parameters.file_name` | string | Yes | Name of the file to delete |

#### Processing Steps
1. Validate `user_email` and `file_name` are present
2. Query `DocumentUpload` table to find the record
3. Verify ownership (`UserEmail` must match `user_email`)
4. Acquire Workload Identity Federation token
5. Delete file from SharePoint via Graph API
6. Mark record as deleted in `DocumentUpload` table and insert into `DocumentDelete` table

#### Success Response (HTTP 200)
```json
{
  "status": "success",
  "message": "Document deleted"
}
```

#### Error Responses

**HTTP 400 - Missing Parameters**
```json
{
  "error": "Missing parameters: user_email, file_name"
}
```

**HTTP 404 - Document Not Found**
```json
{
  "error": "Document not found"
}
```

**HTTP 403 - Unauthorized**
```json
{
  "error": "Unauthorized"
}
```

---
