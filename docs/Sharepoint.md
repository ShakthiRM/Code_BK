# Document Upload & Processing Flow

## System Overview

This document describes the complete workflow for the **Messaging Positioning Framework (MPF)** document processing pipeline. The system enables synchronized document validation and extraction with asynchronous SharePoint upload, delivering immediate feedback to users while processing documents in the background.

### Key Components
- **Web Application**: User interface for document selection and upload
- **Azure Function App**: Multi-stage backend for validation, extraction, and async upload
- **Azure Document Intelligence**: AI-powered document analysis and extraction (prebuilt-layout model)
- **Microsoft SharePoint**: Document storage with automatic user folder management
- **SQL Database**: DocumentUpload table tracking document lifecycle and metadata
- **Managed Identity**: Workload Identity Federation for secure SharePoint access

---

## Document Processing Workflow

### Validate & Extract API Flow

```mermaid
graph TD
    Start["User Upload<br/>POST /api/validate_and_extract<br/>file + user_email + doc_id"] -->|Binary Stream| Recv["Function Receives<br/>Request"]
    
    Recv --> Val["Phase 1: Input Validation<br/>────────────────────<br/>• File size max 30MB<br/>• Format check PDF/DOCX/etc<br/>• Not empty/corrupted<br/>• Page Counting<br/>• Characters Limit 30k"]
    
    Val --> ValOK{File Valid?}
    
    ValOK -->|No| Err1["HTTP 400/413/415<br/>Validation Error"]
    Err1 --> End1["Response Sent"]
    
    ValOK -->|Yes| Extract["Phase 2: Content Extraction<br/>────────────────────<br/>Document Intelligence<br/>prebuilt-layout Model<br/>├─ Markdown Response<br/>└─ HTML Formatting"]
    
    Extract --> DIOk{Extraction<br/>Success?}
    
    DIOk -->|Failed| Err2["HTTP 500<br/>Extraction Error"]
    Err2 --> End2["Response Sent"]
    
    DIOk -->|Success| Build["Build Response Object<br/>────────────────────<br/>doc_id: GUID<br/>file_name, file_size, type<br/>status: pending_upload<br/>extracted_data: {<br/>  sections: [...]<br/>}"]
    
    Build --> DBStore["Phase 2b: DB Record<br/>────────────────────<br/>INSERT DocumentUpload<br/>Status: pending_upload<br/>Timestamp: NOW"]
    
    DBStore --> DBOk{DB Insert<br/>Success?}
    
    DBOk -->|Failed| Err3["HTTP 500<br/>DB Error"]
    Err3 --> End3["Response Sent"]
    
    DBOk -->|Success| Return["HTTP 200 to User<br/>────────────────────<br/>success: true<br/>data: {doc_id, extracted_data}"]
    
    Return --> Async["ASYNC THREAD SPAWNS<br/>(Non-blocking)<br/>Background Processing"]
    
    Async --> TokenReq["Token Acquisition<br/>────────────────────<br/>1. Get UAMI Token<br/>2. Exchange for SPN Token<br/>   Workload Identity<br/>3. Acquire Graph Auth"]
    
    TokenReq --> TokenOk{Token<br/>Acquired?}
    
    TokenOk -->|Failed| AsyncErr1["Update DB<br/>Status: failed<br/>Log: Token Error"]
    AsyncErr1 --> AsyncEnd["Thread End"]
    
    TokenOk -->|Success| Download["Download Document<br/>────────────────────<br/>From temp storage<br/>Get file bytes"]
    
    Download --> Extract2["Extract User Folder<br/>────────────────────<br/>user_email:<br/>john.doe@company.com<br/>folder: john.doe"]
    
    Extract2 --> CheckFolder["Check SharePoint Folder<br/>────────────────────<br/>Path: /User Uploaded<br/>Documents/john.doe"]
    
    CheckFolder --> FolderExist{Folder<br/>Exists?}
    
    FolderExist -->|No| CreateFolder["Create Folder<br/>────────────────────<br/>POST /drives/.../children<br/>name: john.doe"]
    
    CreateFolder --> Upload["Upload Attempt"]
    FolderExist -->|Yes| Upload
    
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
    Up3 -->|Failed| AsyncErr2["Update DB<br/>Status: failed<br/>Log: Upload Failed<br/>After 3 retries"]
    AsyncErr2 --> AsyncEnd
    
    Metadata --> DBUpdate["Update DB Record<br/>────────────────────<br/>UPDATE DocumentUpload<br/>Status: success<br/>sharepoint_item_id: [id]<br/>sharepoint_web_url: [url]<br/>folder_path: [path]<br/>drive_id: [id]"]
    
    DBUpdate --> Log["Log Completion<br/>────────────────────<br/>ASYNC_UPLOAD Success<br/>doc_id: [GUID]<br/>item_id: [id]"]
    
    Log --> AsyncEnd
    
    End1 --> FinalEnd["FINAL END"]
    End2 --> FinalEnd
    End3 --> FinalEnd
    AsyncEnd --> FinalEnd
    
    
    classDef syncBlock fill:#e1f5ff,stroke:#0288d1,stroke-width:2px,color:#000
    classDef asyncBlock fill:#fff9c4,stroke:#f57f17,stroke-width:2px,color:#000
    classDef success fill:#c8e6c9,stroke:#2e7d32,stroke-width:2px,color:#000
    classDef error fill:#ffccbc,stroke:#d84315,stroke-width:2px,color:#000
    classDef decision fill:#ffe0b2,stroke:#e65100,stroke-width:2px,color:#000
    classDef start fill:#a5d6a7,stroke:#1b5e20,stroke-width:3px,color:#000
    
    class Start start
    class Val,Extract,Build,DBStore,Return syncBlock
    class TokenReq,Download,Extract2,CheckFolder,Retry1,Retry2,Retry3,Metadata,DBUpdate,Log asyncBlock
    class Err1,Err2,Err3,AsyncErr1,AsyncErr2 error
    class ValOK,DIOk,DBOk,TokenOk,FolderExist,Up1,Up2,Up3 decision
    class End1,End2,End3,AsyncEnd,FinalEnd success
```


---

## Comprehensive API Specification

### 1. Validate & Extract Document
**Endpoint**: `POST /api/validate_and_extract`

**Purpose**: Three-in-one operation: Synchronous validation, Document Intelligence extraction, and background SharePoint upload with database tracking.

#### Request Format
```http
POST /api/validate_and_extract HTTP/1.1
Content-Type: multipart/form-data

{
  "file_content": "<binary file data>",
  "user_email": "john.doe@company.com",
  "doc_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

#### Phase 1: Input Validation (First 100ms)
- **File Size Check**: Maximum 30MB enforced
- **File Type Validation**: Supports PDF, DOCX, XLSX, JPG, PNG
- **Content Check**: Validates file is not empty, corrupted, or unreadable
- **Page Counting**: If the Document is >10 pages it won't process
- **Character Limit**: If the Document is >30k characters it won't process

#### Phase 2: Content Extraction (2-5 seconds)
- **Azure Document Intelligence API**: Uses prebuilt-layout model
- **Hierarchical Parsing**: Extracts sections, subsections, paragraphs, tables
- **HTML Formatting**: Converts to Structured HTML Format


#### Phase 3: Async SharePoint Upload (Background, non-blocking)
After HTTP 200 response to user:
1. Spawn daemon thread (doesn't block main request)
2. Acquire Workload Identity Federation token
3. Extract user folder from email (john.doe@company.com → john.doe)
4. Check/create SharePoint folder: `/User Uploaded Documents/john.doe/`
5. Upload file with retry logic (3 attempts, 2-second delays)
6. Update database with final status (success/failed)



**Database Record**: Creates record with `status: pending_upload`. Async thread updates to `success` or `failed`

#### Error Responses

**HTTP 400 - Validation Error**
```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "File is empty, corrupted, or not readable"
  }
}
```

**HTTP 413 - File Too Large**
```json
{
  "success": false,
  "error": {
    "code": "FILE_TOO_LARGE",
    "message": "Document exceeds 30MB limit (26.5MB provided) or contains >10 pages"
  }
}
```

**HTTP 415 - Unsupported Format**
```json
{
  "success": false,
  "error": {
    "code": "UNSUPPORTED_FILE_TYPE",
    "message": "File format not supported. Supported: PDF, DOCX, XLSX, JPG, PNG"
  }
}
```

**HTTP 500 - Extraction Failed**
```json
{
  "success": false,
  "error": {
    "code": "EXTRACTION_FAILED",
    "message": "Document Intelligence API timeout or unexpected parsing error"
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
