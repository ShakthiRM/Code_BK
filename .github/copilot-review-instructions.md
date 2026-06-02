# PR Review Guidelines

This file defines Copilot PR review behavior for the AI Messaging Assistant Azure Functions project.
Primary engineering objective: **reduce latency without degrading output quality, correctness, or completeness.**

---

## Always Check

### Security and Data Safety
- All SQL queries use parameterized inputs — no string concatenation into queries.
- No secrets, tokens, API keys, or sensitive payloads are written to logs.
- No PII (email, name, phone, user ID) appears in log statements or error responses.
- External API calls to Azure OpenAI, Azure AI Search, and Azure SQL have timeout and retry configuration.

### Performance and Latency
- `DefaultAzureCredential()` and `pyodbc.connect()` are not instantiated per request — use the `_ConnectionPoolManager` singleton from `utils/utils_connections.py`.
- LLM clients, vector store clients, and embedding models are initialized once and reused — not created inside request handlers.
- Independent I/O tasks (e.g. DB reads, API calls) are parallelized using `ThreadPoolExecutor` or `asyncio` rather than run sequentially.
- Follow-up question generation uses the direct LLM path (`generate_followup_questions()`) — not the full RAG pipeline — unless explicitly justified.
- Metadata lookups that are stable across requests (persona details, prompt table entries) are cached rather than re-fetched per call.

### Output Quality and Prompt Integrity
- Changes to prompt templates (`templates/*.jinja`), context assembly, persona logic, or RAG pipeline stages must preserve semantic correctness and context completeness.
- JTBD summarization categories (situation, motivations, pain points, preferences, proof points) must not be removed or reduced.
- Fallback follow-up questions ("Refine Response", "Expand Details", "Adjust Approach") are only used when the time budget check triggers — they must not replace LLM-generated questions by default.
- Unified message path (PATH C) must fall back to PATH B on error — not silently return an empty or partial response.

### Blueprint and Code Structure
- New HTTP endpoints are implemented in `blueprints/bp_<feature>.py` — not added directly to `function_app.py`.
- New blueprint modules are registered in `function_app.py` via `app.register_functions(bp_<feature>)`.
- Reusable business logic lives in `utils/` — not duplicated across blueprint files.
- New environment variables are added to `local.settings.json` and documented alongside the change.

### Error Handling
- Error responses return structured JSON: `{"status": "error", "error": "<type>", "details": "<message>"}`.
- HTTP 400 is used for missing or invalid request fields; HTTP 500 for unexpected internal errors.
- Exceptions in background threads (email send, async DB save) are caught and logged — they must not crash the main request handler.
- Durable orchestration failures set DB status to `FAILED` and surface `{"success": false, "status": "failed"}` to the status endpoint.

### Testing
- New blueprint modules and utility functions have corresponding test files under `tests/test_*.py`.
- Tests that depend on Azure SQL, Azure OpenAI, or Azure AI Search mock or isolate those dependencies unless explicitly marked as integration tests.
- `conftest.py` is the source of environment variable loading from `local.settings.json` — tests must not hardcode credentials or connection strings.

---

## Never Flag
- Code formatting (handled by automated formatters).
- Comment style preferences.
- Variable naming in test files.
- Import ordering.
- Use of `snake_case` for Python symbols — this is the project convention.
- Presence of `az login` or `DefaultAzureCredential` in local setup scripts — expected for local auth.