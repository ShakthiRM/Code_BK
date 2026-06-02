---
name: azfunc-developer
description: "This skill should be used when a developer needs to implement, extend, or review features in the Azure Functions backend. It provides expert knowledge of the blueprint-first architecture, constitution principles (latency optimization, output quality preservation, resource reuse, parallelization), the existing function catalogue (all endpoints across all blueprints), shared utilities, and the step-by-step workflow for planning and delivering a new endpoint or user story safely. USE FOR: adding new endpoints, implementing user stories, reviewing code for architecture compliance, refactoring for performance, debugging blueprint registration, understanding existing function behavior, checking constitution compliance. DO NOT USE FOR: general Azure infrastructure provisioning, CI/CD pipeline changes, or front-end development tasks."
---

# Azure Functions Backend Developer

## Overview

This skill enables accurate, constitution-compliant feature development for the AI Messaging Assistant Azure Functions backend. It covers the full delivery workflow — from understanding a user story through planning, implementing a blueprint endpoint, wiring shared utilities, writing tests, and verifying quality and latency compliance.

## Workflow: Delivering a Feature or User Story

Follow these steps in order for every new feature or change request.

### Step 1 — Understand the Request

Before writing any code, clarify and record:

1. **What** the feature does (HTTP verb, route, input params, expected response shape).
2. **Which domain** it belongs to — check `references/project-structure.md` for existing blueprints and utils.
3. **Data sources** — SQL tables (see `references/db-tables.md`), Blob Storage, Azure AI Search, or Azure OpenAI.
4. **Constitution compliance check** (mandatory):
   - Does this feature require LLM calls? If so, load `references/constitution-principles.md` and verify output quality is not reduced.
   - Does this feature query SQL? Confirm `get_sql_connection()` from `utils/utils_connections.py` is used — never `pyodbc.connect()` directly.
   - Are there independent I/O operations? Plan to parallelize with `ThreadPoolExecutor`.

### Step 2 — Plan Before Coding

State a brief plan with explicit verification steps before writing code:

```
Feature: <name>
Route:   POST /api/<route>
Blueprint file: blueprints/bp_<feature>.py
Utils needed: utils/utils_<x>.py  (reuse existing; create new only if no match)
New env vars: <list or "none">
DB tables touched: <list>
Parallelization opportunities: <list or "none">
LLM calls: <yes/no — if yes, confirm output quality preserved>
Tests: tests/test_<feature>.py
Docs to update: docs/<file>.md
```

Present this plan before implementing. Flag any constitution violations immediately.

### Step 3 — Implement the Blueprint

Follow the blueprint pattern exactly (see `references/blueprint-pattern.md`):

1. Create `blueprints/bp_<feature>.py`.
2. Declare a `func.Blueprint()` instance at module level.
3. Read env vars at module level (never inside the function body).
4. Use `get_sql_connection()` for SQL; `get_secure_credential()` for Azure auth.
5. Return structured JSON responses with appropriate status codes.
6. Log contextual info — never log secrets, tokens, or raw user payloads.
7. Register the blueprint in `function_app.py`.

```python
# blueprints/bp_<feature>.py
import azure.functions as func
import json, os, logging
from utils.utils_connections import get_sql_connection

bp_<feature> = func.Blueprint()

_TABLE = os.getenv("<TABLE_ENV_VAR>", "<default>")
_SCHEMA = os.getenv("ama_db_schema", "staging")

@bp_<feature>.function_name(name="<FunctionName>")
@bp_<feature>.route(route="<route>", methods=["POST"], auth_level=func.AuthLevel.FUNCTION)
def <function_name>(req: func.HttpRequest) -> func.HttpResponse:
    """Docstring: purpose, request shape, response shape, error codes."""
    try:
        body = req.get_json()
    except ValueError:
        return func.HttpResponse(json.dumps({"error": "Invalid JSON"}), status_code=400, mimetype="application/json")

    # validate inputs...
    # call utils...
    # return response
```

### Step 4 — Apply Performance Patterns

Check each item before marking implementation complete:

| Pattern | When Required | How |
|---|---|---|
| Pooled SQL connection | Any SQL query | `get_sql_connection()` from `utils/utils_connections.py` |
| Credential singleton | Any Azure auth | `get_secure_credential()` from `utils/utils_secure_azure_credential.py` |
| Parallel independent I/O | ≥2 unrelated DB/API calls | `ThreadPoolExecutor` fan-out/fan-in |
| Metadata caching | Stable data (personas, prompts) | Module-level dict with TTL or one-time load |
| Direct LLM call | Follow-up / non-RAG tasks | `llm.complete()` directly, skip RAG pipeline |

Never per-request initialize: `AzureOpenAI`, `AzureOpenAIEmbedding`, embedding models, `DefaultAzureCredential`, or SQLAlchemy engines.

### Step 5 — Write Tests

- Create `tests/test_<feature>.py` using `pytest`.
- Mock external Azure dependencies (`pyodbc`, OpenAI, Blob) at unit level.
- Include: happy path, missing required params (400), DB failure (500).
- Run focused test before broad suite: `pytest tests/test_<feature>.py -q`.

### Step 6 — Update Documentation

- Add the new endpoint to `docs/Functions.md` (table entry + section).
- Update `docs/Performance-Optimization.md` if a new latency pattern was applied.
- Add env vars to `local.settings.json` (local) and note Key Vault secrets needed for staging/production.

---

## Code Review Checklist

Before finalizing any change, verify every item:

- [ ] No `pyodbc.connect()` — only `get_sql_connection()` from the pool manager.
- [ ] No per-request `DefaultAzureCredential()` instantiation.
- [ ] No per-request LLM/embedding client creation.
- [ ] No sequential execution of independent I/O tasks.
- [ ] No redundant SQL queries within a single request lifecycle.
- [ ] No reduction in prompt context, retrieval stages, or persona logic.
- [ ] Blueprint registered in `function_app.py`.
- [ ] All env vars read at module level, with safe defaults.
- [ ] Structured JSON error responses with correct HTTP status codes.
- [ ] No secrets or raw payloads in logs.
- [ ] Docstring on the endpoint function covering request/response/errors.
- [ ] `docs/Functions.md` updated.

---

## Constitution Non-Negotiables

Load `references/constitution-principles.md` for full details. The two hardest constraints:

1. **Output quality must never be degraded.** Any change touching prompt templates (`templates/*.jinja`), the RAG pipeline (Query Fusion Retriever, JTBD summarization, reranking), persona generation, or context assembly requires explicit quality impact analysis before proceeding. If the change risks reducing LLM output quality, reject it.

2. **Expensive resources are initialized once.** Database connections, credentials, vector store clients, and LLM clients live at module level or in singleton managers — never inside request handlers.

---

## Bundled References

Load these files as needed:

- `references/constitution-principles.md` — Full constitution rules and forbidden patterns.
- `references/project-structure.md` — Blueprint and utils catalogue; what each module does.
- `references/blueprint-pattern.md` — Canonical blueprint file pattern with annotated example.
- `references/performance-patterns.md` — Performance optimization patterns with code examples.
- `references/db-tables.md` — Database table schemas and column descriptions.

