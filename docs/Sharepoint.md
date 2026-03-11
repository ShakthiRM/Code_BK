# Document Upload & Processing Flow

## System Overview

This document describes the complete workflow for uploading documents to SharePoint and extracting structured content using Azure Document Intelligence within the Azure Functions application.

### Key Components
- **Web Application**: User interface for document selection and upload
- **Azure Function App**: Serverless backend for document handling and processing
- **Azure Document Intelligence**: AI-powered document analysis and extraction (prebuilt-layout model)
- **Microsoft SharePoint**: Document storage with automatic folder management
- **SQL Database**: DocumentUpload table for tracking uploads and metadata

---

## Phase 1: Document Upload Flow

```
┌─────────────────────────────────────────────────────────────────────┐
│                          WEB APPLICATION                            │
│                                                                     │
│             User selects document(s)                                │
└──────────────────────┬──────────────────────────────────────────────┘
                       │
                       │ HTTP POST: Binary file + metadata
                       │ (file_content, user_email, doc_id)
                       │
                       ▼
        ┌──────────────────────────────────────────┐
        │      AZURE FUNCTION APP                  │
        │   /api/upload_text_to_sharepoint         │
        └──────────────┬───────────────────────────┘
                       │
                       ▼
        ╔═════════════════════════════════════════════════════════╗
        ║  DOCUMENT VALIDATION STAGE                              ║
        ║  (Before SharePoint Upload)                             ║
        ╚═════════════════════════════════════════════════════════╝
                       │
        ┌──────────────┴──────────────┐
        │                             │
        ▼                             ▼
    ┌─────────────────────────┐  ┌──────────────────────────┐
    │  CHECK 1: FILE CONTENT  │  │  CHECK 2: PAGE COUNT     │
    │  (validate_file_...)    │  │  (validate_page_count)   │
    │                         │  │                          │
    │ ✓ File not empty        │  │ ✓ Use Document           │
    │ ✓ File not corrupted    │  │   Intelligence API       │
    │ ✓ Has readable content  │  │   (accurate page count)  │
    │ ✓ Character count check │  │                          │
    │ ✓ File size validation  │  │ ✓ All file types         │
    │ ✓ Format support check  │  │   (PDF, DOCX, TXT, IMG)  │
    │   (PDF, DOCX, Images,   │  │                          │
    │    Text, CSV, JSON)     │  │ ✓ Max limit: 10 pages    │
    │                         │  │ ✓ Returns immediately    │
    │ Returns:                │  │   on limit exceeded      │
    │ (is_valid, error_msg)   │  │                          │
    │                         │  │ Returns:                 │
    │                         │  │ {status, page_count,     │
    │                         │  │  error_details}          │
    └────────────┬────────────┘  └──────────────┬───────────┘
                 │                              │
                 └──────────────┬───────────────┘
                                │
                 ┌──────────────▼──────────────┐
                 │   ALL CHECKS PASSED        │
                 │   Continue to Upload       │
                 └──────────────┬──────────────┘
                       │
                       ▼
    ╔═════════════════════════════════════════╗
    ║  SHAREPOINT UPLOAD STAGE                ║
    ║  (With Automatic User Folder Mgmt)      ║
    ╚═════════════════════════════════════════╝
                       │
                       ▼
        ┌──────────────────────────────────────┐
        │  Extract user folder from email      │
        │  john.doe@company.com                │
        │  → john.doe (folder name)            │
        └──────────────┬──────────────────────┘
                       │
                       ▼
        ┌──────────────────────────────────────┐
        │  Check User Folder in SharePoint:    │
        │  /User Uploaded Documents/[username] │
        └──────────────┬──────────────────────┘
                       │
           ┌───────────┴────────────┐
           │                        │
           ▼                        ▼
    ┌──────────────┐         ┌─────────────────┐
    │ Folder       │         │ Folder          │
    │ EXISTS       │         │ DOES NOT EXIST  │
    │              │         │                 │
    │ Upload File →│         │ Create & Upload │
    └──────┬───────┘         └────────┬────────┘
           │                          │
           └──────────┬───────────────┘
                      │
                      ▼
        ┌──────────────────────────────────────┐
        │  Upload Document (Max 3 Retries)     │
        │  - Retry delay: 2 seconds            │
        └──────────────┬─────────────────────--┘
                       │
        ┌──────────────┘
        │
        ▼
    ┌────────────────────────────────────────┐
    │ ✓ UPLOAD SUCCESSFUL                    │
    │ Receive SharePoint Metadata:           │
    │ - item_id (File ID)                    │
    │ - name, size, webUrl                   │
    │ - createdDateTime, lastModifiedDateTime│
    └──────────────┬────────────────────────┘
                   │
                   ▼
    ╔════════════════════════════════════════╗
    ║   DATABASE UPDATE STAGE                ║
    ║   (DocumentUpload Table)               ║
    ╚════════════════════════════════════════╝
                   │
                   ▼
    ┌────────────────────────────────────────┐
    │ Insert/Update DocumentUpload record:   │
    │ ✓ DocId (document ID)                  │
    │ ✓ FileName                             │
    │ ✓ FileType                             │
    │ ✓ UserEmail                            │
    │ ✓ Status: 'success'/'failed'           │
    │ ✓ SharePoint Item ID                   │
    │ ✓ Folder Path                          │
    │ ✓ Drive ID                             │
    │ ✓ Web URL                              │
    │ ✓ File Size (bytes)                    │
    │ ✓ Timestamp                            │
    └──────────────┬─────────────────────────┘
                   │
                   ▼
    ┌────────────────────────────────────────┐
    │ Return Success Response (HTTP 200)     │
    │ with file metadata to user             │
    └──────────────┬─────────────────────────┘
                   │
                   ▼
    ═══════════════════════════════════════════════
                UPLOAD COMPLETE
    ═══════════════════════════════════════════════
```



## Phase 2: Document Reading & Extraction Flow

```
Document Available in SharePoint
         │
         ▼
    ┌─────────────────────────────┐
    │ User Requests:              │
    │ POST /api/read_document     │
    │ {                           │
    │   "item_id": "<id>",        │
    │   "drive_id": "<optional>"  │
    │ }                           │
    └──────────────┬──────────────┘
                   │
                   ▼
    ╔═════════════════════════════════════════╗
    ║  DOCUMENT DOWNLOAD & VALIDATION         ║
    ║  (From SharePoint)                      ║
    ╚═════════════════════════════════════════╝
                   │
                   ▼
    ┌──────────────────────────────────────┐
    │ Download file from SharePoint by     │
    │ item_id using Graph API              │
    │                                      │
    │ Result: File content (bytes)         │
    └──────────────┬───────────────────────┘
                   │
                   ▼
    ╔═════════════════════════════════════════╗
    ║  AZURE DOCUMENT INTELLIGENCE ANALYSIS  ║
    ║  Model: prebuilt-layout                ║
    ║  Formats: PDF, DOCX, XLSX, TXT, etc.   ║
    ╚═════════════════════════════════════════╝
                   │
                   ▼
    ┌──────────────────────────────────────────┐
    │ Hierarchical Section Parsing             │
    │                                          │
    │ Heading Roles (Document Intelligence):   │
    │ • sectionHeading (role) → Level 0       │
    │ • heading (role)        → Level 1       │
    │                                          │
    │ Organization Strategy:                  │
    │ ├─ sectionHeading elements create       │
    │ │  main sections (level 0)              │
    │ │                                       │
    │ ├─ heading elements create subsections  │
    │ │  under their parent section (level 1) │
    │ │                                       │
    │ ├─ Paragraphs grouped under current     │
    │ │  section in stack                     │
    │ │                                       │
    │ └─ Tables assigned to deepest section   │
    │    in stack                             │
    └──────────────┬──────────────────────────┘
                   │
                   ▼
    ┌──────────────────────────────────────────┐
    │ Extract Structured Elements              │
    │                                          │
    │ ✓ Paragraphs (content + role)           │
    │ ✓ Heading hierarchy (level 0, 1)        │
    │ ✓ Tables (rows & columns)               │
    │ ✓ Page count                            │
    │ ✓ Section/subsection counts             │
    └──────────────┬──────────────────────────┘
                   │
                   ▼
    ┌──────────────────────────────────────────┐
    │ Format JSON Response with:               │
    │ • HTML headlines (<h1>, <h2>, etc.)     │
    │ • Hierarchical subsections array        │
    │ • Content array for paragraphs          │
    │ • Tables array with rows data           │
    │ • Metadata (section/paragraph/table cnt) │
    └──────────────┬──────────────────────────┘
                   │
                   ▼
    ┌──────────────────────────────────────────┐
    │ Return Success Response (HTTP 200)       │
    │ with hierarchical structured content    │
    └──────────────┬──────────────────────────┘
                   │
                   ▼
    ═══════════════════════════════════════════════════════════════
                  DOCUMENT EXTRACTION COMPLETE
    ═══════════════════════════════════════════════════════════════
```


## Validation Functions Overview

### 1. validate_file_has_content()
**Purpose**: Pre-validation to ensure files are not corrupted, empty, or too large

**Supported Formats**:
- **PDF Files**: Extracts text from all pages, validates content not empty
- **DOCX Files**: Extracts paragraphs and table text, checks for readable content
- **Image Files** (JPG, PNG, GIF, BMP, WEBP, TIFF): Validates image dimensions are valid
- **Text Files** (TXT, CSV, JSON, XML, MD, LOG): Decodes and validates not empty
- **Unknown File Types**: Checks minimum file size (>= 10 bytes)

**Validation Checks**:
```python
validate_file_has_content(file_bytes, file_name, max_pages=10)
Returns: (is_valid: bool, error_message: str | None)
```

**Character Count Validation**:
- Estimates page count: ~1300 characters = 1 page
- Formula: `max(1, text_length // 1300)`
- Rejects files exceeding max_pages × 1300 characters
- Provides clear error: "Document exceeds 10-page limit (estimated X pages)"

---

### 2. validate_page_count()
**Purpose**: Enforce strict page limits before uploading to SharePoint

**Implementation Strategy**:
- **Text Files** (TXT, CSV, JSON, XML, MD, LOG):
  - Estimates page count locally (fast, <100ms)
  - No API calls needed
  - Uses same character-based estimation as validate_file_has_content()

- **PDF, DOCX, Image Files**:
  - Uses Azure Document Intelligence API
  - Gets ACTUAL page count (accurate, 2-5 seconds)
  - Returns immediately if limit exceeded (efficient)

**Function Signature**:
```python
validate_page_count(file_bytes, file_name, max_pages=10)
Returns: {
    "status": "valid" | "invalid" | "error",
    "page_count": <pages>,
    "max_pages": 10,
    "error": "<error_message>",
    "file_name": "<name>"
}
```

**Return Examples**:

Valid file:
```json
{
    "status": "valid",
    "page_count": 5,
    "max_pages": 10,
    "file_name": "document.pdf"
}
```

Over limit:
```json
{
    "status": "invalid",
    "error_type": "page_limit_exceeded",
    "error": "Document has 12 pages, exceeds limit of 10. Please reduce...",
    "page_count": 12,
    "max_pages": 10,
    "file_name": "document.pdf"
}
```

---

## API Endpoints

### 1. Upload Document
**Endpoint**: `POST /api/upload_text_to_sharepoint`

**Purpose**: Upload a document to SharePoint with automatic validation and user folder management.

**Key Features**:
- Validates file content (non-empty)
- Checks page count (max 10 pages)
- Automatically creates user-specific folders
- Implements retry logic (3 attempts, 2-second delay)
- Stores metadata in DocumentUpload table

**Returns**: File metadata including SharePoint item ID, folder path, and upload status.

---

### 2. Read Document
**Endpoint**: `POST /api/read_document`

**Purpose**: Download a document from SharePoint and extract hierarchical structured content using Azure Document Intelligence.

**Key Features**:
- Uses prebuilt-layout model for intelligent analysis
- Extracts sections, subsections, paragraphs, and tables
- Returns hierarchical JSON with HTML-formatted headlines
- Implements fallback extraction (python-docx, PyPDF2, pandas, text decode)
- Provides detailed metadata (section count, paragraph count, table count)

**Returns**: Fully structured document content with document intelligence analysis results.

---

### 3. Test SharePoint Access
**Endpoint**: `GET /api/test_sharepoint_access`

**Purpose**: Verify SharePoint connectivity and authentication using managed identity or workload identity federation.

**Key Features**:
- Tests Workload Identity Federation (if SPN configured)
- Falls back to direct UAMI authentication
- Verifies drive accessibility
- Lists root folder items

**Returns**: Site information, drive details, and list of root folder items.

---

### 4. Explore SharePoint Documents
**Endpoint**: `POST /api/explore_sharepoint_documents`

**Purpose**: List and explore documents in SharePoint folders with detailed metadata.

**Key Features**:
- Browse folder hierarchies
- Retrieve file metadata (size, created date, modified date, web URL)
- Separate files from folders
- Identify documents available for reading/extraction

**Returns**: Folder contents with file counts and detailed metadata for each item.

---

## Limitations

- **Excel & CSV**: Not supported by Azure Document Intelligence
- **Section Wise**: If sections are not identified properly, data may be lost.

---

## Data Flow Diagram

```
WEB APP
   │
   ├─→ [File Upload Endpoint]
   │
   ▼
AZURE FUNCTIONS
   │
   ├─→ [Validation Layer]
   │   ├─ Empty file check
   │   └─ Page count validation
   │
   ├─→ [SharePoint Upload]
   │   ├─ Folder management
   │   ├─ Retry logic
   │   └─ Metadata capture
   │
   ├─→ [Database Update]
   │   └─ Record creation/update
   │
   └─→ [Response to Web App]
       └─ Upload confirmation

LATER: USER REQUESTS DOCUMENT READING
   │
   ├─→ [Read Document Endpoint]
   │
   ▼
AZURE FUNCTIONS
   │
   ├─→ [Download from SharePoint]
   │
   ├─→ [Document Intelligence Analysis]
   │   ├─ PDF/DOCX parsing
   │   ├─ Section extraction
   │   ├─ Hierarchy building
   │   └─ Table extraction
   │
   ├─→ [Fallback if needed]
   │   ├─ Format-specific extraction
   │   └─ Basic text conversion
   │
   ├─→ [JSON Response Formatting]
   │   ├─ HTML headlines
   │   ├─ Hierarchical structure
   │   └─ Metadata
   │
   └─→ [Response to Web App]
       └─ Structured document content
```

---

## Key System Characteristics

1. **Upload Phase**: Document validation → SharePoint upload with retry logic → Database record creation
2. **Reading Phase**: Download → Intelligent extraction (Document Intelligence) → Structured JSON response
3. **Fallback Strategy**: If Document Intelligence fails, system automatically attempts format-specific extraction
4. **Error Handling**: Descriptive error messages with HTTP status codes indicating failure type
5. **Scalability**: Leverages Azure managed services (Document Intelligence, SharePoint Graph API, SQL)
6. **Automation**: User-specific folder creation, automatic retry logic, extraction method selection

The hierarchical section extraction enables downstream processing to understand document structure for features like smart summarization, question-answering, content-based categorization, and impact analysis.
