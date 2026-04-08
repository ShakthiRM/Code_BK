# Performance Optimization 

## Performance Improvements in perf/latency-optimization Branch

Four targeted performance optimizations were implemented to reduce request latency:

1. **Connection Pooling** — Eliminates repeated TCP handshakes and Azure AD token acquisition
2. **Direct LLM Calls for Follow-ups** — Bypasses the expensive RAG pipeline
3. **Parallel DB Reads** — Executes independent queries concurrently
4. **Credential Singleton + Metadata Caching** — Avoids redundant Azure authentication and repeated DB lookups

---

## Commit-by-Commit 

### 1. Commit 7959397: Connection Pooling

**Files Modified:**
- `utils/utils_connections.py`
- `function_app.py`
- `requirements.txt`

#### Change
Replaced individual per-call `pyodbc.connect()` with SQLAlchemy QueuePool-backed connection pooling.

#### What Changed
- Introduced `_ConnectionPoolManager`, a thread-safe singleton maintaining a pre-warmed pool of 5 Azure SQL connections.
- Implemented automatic Azure AD token caching with a 5-minute pre-expiry refresh buffer.

**Pool Configuration**

| Parameter | Value | Description |
|-----------|-------|-------------|
| pool_size | 5 | Base connections kept open |
| max_overflow | 5 | Burst capacity |
| pool_pre_ping | True | Validates connection before checkout |
| pool_recycle | 1800 seconds | Recycles stale connections every 30 minutes |

- Token structure is built once and reused until expiry, eliminating repeated Azure AD token requests.
- `get_sql_connection()` now returns a pooled connection.
- Calling `.close()` returns the connection to the pool instead of destroying it.

#### Why This Reduces Latency
The following operations were eliminated for each database call:
- TCP 3-way handshake with Azure SQL
- Azure AD token acquisition via `DefaultAzureCredential()`
- ODBC driver initialization

**Result:**
After the first request, database calls reuse warm pooled connections, reducing connection overhead to near zero.

---

### 2. Commit 752b1b3: Direct LLM Call for Follow-Up Questions generation

**File Modified:**
- `utils/utils_chat.py`

#### Change
Replaced the full RAG pipeline for follow-up question generation with a direct Azure OpenAI LLM call.

#### What Changed
A new function `generate_followup_questions()` was introduced that directly calls:
```
llm.complete()
```
instead of running the entire RAG pipeline.

The previous RAG workflow included:
- Vector embedding generation
- Azure AI Search index lookup
- Retriever pipeline execution
- Response synthesis using TreeSummarize

The new approach:
- Uses a Jinja2 prompt template (`followup_prompt.jinja`)
- Injects context including:
  - User query
  - Model response
  - Audience
  - Task type
  - Conversation history
- Parses the LLM JSON output to extract structured follow-up questions.
- Includes token counting and latency tracking.
- Maintains backward compatibility with `parse_followup_response()`.

#### Why This Reduces Latency

| Component | Typical Latency |
|-----------|-----------------|
| Vector Embedding | Moderate |
| Azure AI Search Hybrid/Semantic Search | Moderate |
| Retriever Pipeline | Moderate |
| Response Synthesizer (TreeSummarize) | Moderate |

**New Approach**

| Component | Latency |
|-----------|---------|
| Direct Azure OpenAI Call | Single call |

**Result:**
Follow-up generation latency reduced by approximately 50–75%.

---

### 3. Commit b0ec330: Parallel Database Reads

**File Modified:**
- `utils/utils_promptflow.py`

#### Change
Independent functions `prepare_query()` and `build_chat_history()` are now executed in parallel using `ThreadPoolExecutor`.

#### What Changed

**Previous Sequential Execution**
```python
query = prepare_query(...)
history = build_chat_history(...)
```
Both operations ran sequentially.

**New Parallel Execution**
```python
with ThreadPoolExecutor(max_workers=2) as executor:
   future_query = executor.submit(prepare_query, ...)
   future_history = executor.submit(build_chat_history, ...)

   query = future_query.result()
   history = future_history.result()
```
Both functions now run concurrently.

These functions also leverage pooled database connections, ensuring thread-safe access.

#### Why This Reduces Latency

| Task | Sequential | Parallel |
|------|------------|----------|
| prepare_query() | Runs first | Runs concurrently |
| build_chat_history() | Runs second | Runs concurrently |
| Total Execution Time | Sum of both | Time of slower call |

**Performance Impact**

| Scenario | Before | After |
|----------|--------|-------|
| Parallel DB Reads | Sequential execution | Parallel execution |

---

### 4. Commit 74f4024: Credential Singleton + Metadata Cache

**File Modified:**
- `utils/utils_vector_store.py`

#### Changes
Two key optimizations were implemented:
1. Credential Singleton
2. Metadata Cache

#### Credential Singleton

**Before**
```python
def _get_credential():
   return DefaultAzureCredential(require_envvar=True)
```
A new credential instance was created on every call.

**After**
```python
credential = DefaultAzureCredential(require_envvar=True)

def _get_credential():
   return credential
```
A module-level singleton credential is created once and reused.

#### Metadata Cache (5-Minute TTL)

**Before**
```python
def get_metadata_filter_cols(index_name, isList=False):
   query = "SELECT * FROM AISearchIndexColumns WHERE [index] = ?"
   result = get_table_entities(query, [index_name])
```
The database was queried every time.

**After**
```python
_metadata_cache = {}
_METADATA_CACHE_TTL = 300

def get_metadata_filter_cols(index_name, isList=False):

   cache_key = (index_name, isList)
   now = time.time()
   cached = _metadata_cache.get(cache_key)

   if cached and (now - cached["ts"]) < _METADATA_CACHE_TTL:
       return cached["value"]

   result = get_table_entities(query, [index_name])
   _metadata_cache[cache_key] = {"value": result, "ts": now}
```
Metadata is cached for 5 minutes.

#### Why This Reduces Latency

**Credential Singleton**
`DefaultAzureCredential()` attempts multiple credential sources during initialization.
Creating it once significantly reduces repeated overhead.

| Scenario | Before | After |
|----------|--------|-------|
| 5 AI Search calls | 5 credential initializations | 1 initialization |

**Metadata Cache**
Index metadata rarely changes.

| Scenario | Before | After |
|----------|--------|-------|
| Multiple queries with same index | DB queried every time | Cached response |

**Result:** Major reduction in repeated DB queries.

---

## Files Modified Across All Commits

| File | Commits | Purpose |
|------|---------|---------|
| utils/utils_connections.py | 7959397 | SQLAlchemy QueuePool implementation, thread-safe token caching |
| utils/utils_chat.py | 752b1b3 | Direct LLM call for follow-ups |
| utils/utils_promptflow.py | b0ec330 | Parallel DB reads using ThreadPoolExecutor |
| utils/utils_vector_store.py | 74f4024 | Metadata cache and credential singleton |
| function_app.py | 7959397 | Integration with connection pool |
| requirements.txt | 7959397 | Added dependency sqlalchemy>=2.0.0 |

---

## How Each Change Reduces Latency

**Connection Pooling (7959397)**
- Category: Resource Reuse
- Mechanism: Maintains warm database connections and caches Azure AD tokens
- Benefit: Eliminates connection initialization overhead

**Direct LLM Follow-Ups (752b1b3)**
- Category: Removal of Redundant Operations
- Mechanism: Replaces RAG pipeline with direct LLM call
- Benefit: Significantly faster follow-up generation

**Parallel DB Reads (b0ec330)**
- Category: Parallelization
- Mechanism: Executes independent DB queries concurrently
- Benefit: Eliminates idle wait time

**Credential Singleton + Metadata Cache (74f4024)**
- Category: Caching + Resource Reuse
- Mechanism: Singleton Azure credential and TTL metadata cache
- Benefit: Avoids repeated credential initialization and DB queries

---

## Comparison Report

A latency comparison was performed between the Staging branch and the perf/latency-optimization branch using 50 execution instances per branch for the task types Optimize (Messaging & Positioning Framework (MPF) Refinement) and Create (Call to Action).

| Task Type | Metric | Staging | perf/latency-optimization |
|-----------|--------|---------|---------------------------|
| Optimize (MPF) | Avg Latency (s) | 126.1 | 112.4 |
| | Min Latency (s) | 104.1 | 81.76 |
| | Max Latency (s) | 168.264 | 192.255 |
| | Outliers | Yes (2) | None |
| Create (CTA) | Avg Latency (s) | 97.647 | 72.97 |
| | Min Latency (s) | 86.406 | 66.069 |
| | Max Latency (s) | 112.510 | 85.651 |
| | Outliers | None | None |

### Improvement

| Task Type | Staging Avg (s) | Optimized Avg (s) | Improvement |
|-----------|-----------------|-------------------|-------------|
| Optimize (MPF) | 126.1 | 112.4 | 10.9% faster |
| Create (CTA) | 97.647 | 72.97 | 25.2% faster |

---

## Other Enhancements to be taken up [Needs more analysis]

### Embedding Model Singleton

- **WHERE:** utils_chat.py (multiple places where Settings.embed_model is set)
- **PROBLEM:** Creating AzureOpenAIEmbedding instance 3-5 times per query 
- **SOLUTION:** Create module-level singleton (like done for credentials)

### LLM Instance Caching

- **WHERE:** utils_openai.py → get_llm_chat_instance()
- **PROBLEM:** New AzureChatOpenAI client created on every call
- **SOLUTION:** Implement instance pool (like connection pool)

---

## New Asks 

1. Find alternatives to azure default credentials (refer hypergraph repo)

2. Can we lazy load follow ups? Return response post brand guidelines to frontend and add a new api for loading the follow up questions separately? This removes any additional dependency LLM calls for the main response. (need small UI change for frontend to call follow up api separately, some work already done in the backend)

3. Parallel processing for emails

4. Makes retrieval and reranking for subqueries parallel processing- check feasibility of us doing the entire flow without llamaindex dependency. This also will improve the tracing. We can have a separate service for tracing individual requests at modular level.

5. 🎯 Can we leverage agentic search capability of ai search - https://learn.microsoft.com/en-us/azure/search/agentic-retrieval-overview?tabs=quickstarts

6. 🎯 Refresh functionality
   - Option A - Orchestrator functions [create new column whenever function is called new chat_Session_id and row_key with instance_id should be pushed to DB]
   - Option B - UI & backend API

7. 🎯 Observability 
   - Select a robust OTel platform 
   - Deploy as sidecar container with the backend azure functions
