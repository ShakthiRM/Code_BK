# AI Messaging Assistant Azure Functions Constitution

## Core Principles

### I. Latency Optimization is a Primary Goal
Reduce request latency without degrading output quality, correctness, completeness, or relevance.
Preferred patterns: connection pooling (`utils/utils_connections.py` QueuePool), credential singleton reuse, metadata caching, async I/O, parallel execution via `ThreadPoolExecutor`, and request batching.
Forbidden patterns: per-request initialization of expensive resources, sequential execution of independent I/O tasks, redundant network or database calls, repeated authentication flows.

### II. Output Quality Must Never Be Degraded (NON-NEGOTIABLE)
Optimizations must not reduce prompt structure, context completeness, or LLM output relevance.
Changes to prompt templates (`templates/*.jinja`), context generation logic, retrieval pipeline stages (Query Fusion Retriever, JTBD summarization, reranking), brand guideline processing, or persona generation logic require careful review and explicit justification.
If an optimization risks reducing output quality, reject that change.

### III. Blueprint-First Architecture
Every new HTTP endpoint must be implemented in a dedicated `blueprints/bp_<feature>.py` module and registered in `function_app.py`.
Adding endpoint logic directly to `function_app.py` is prohibited.
Blueprint files must be self-contained: own imports, env var references, and endpoint logic.
Shared business logic, integrations, and helper utilities belong in `utils/`.
Reference: `docs/BlueprintPattern.md`.

### IV. Resource Reuse and Initialization Discipline
Database connections, Azure credentials, vector store clients, embedding models, and LLM clients must be initialized once and reused across invocations.
Any code that initializes these resources per request must be flagged and refactored.
Use `DefaultAzureCredential` as a singleton; use SQLAlchemy `QueuePool` via `utils/utils_connections.py` for SQL connections.

### V. Parallelize Independent Operations and Minimize Network Calls
Tasks that are independent and perform I/O must use `async` execution or `ThreadPoolExecutor` fan-out/fan-in patterns.
Eliminate redundant API calls by reusing previously fetched data within a request lifecycle.
Cache stable metadata (persona details, prompt table entries) where safe.
Batch requests to external services where supported.

## Engineering Constraints

### Technology Stack
- Runtime: Azure Functions Python v2 model (`function_app.py` + `blueprints/`).
- Language: Python; use snake_case for all functions, variables, and module names.
- Integrations: Azure OpenAI, Azure AI Search, Azure SQL, Azure Blob Storage, Azure Communication Email, Durable Functions.
- Route prefix: `api` (configured in `host.json`).
- Containerized deployment via Docker; CI/CD through Azure DevOps (`azure-pipelines.yml`).

### Security and Secrets
- Never expose secrets, tokens, or sensitive payloads in logs.
- Keep `local.settings.json` local only; never commit secrets.
- Authenticate using `az login` and `DefaultAzureCredential`; do not hard-code credentials.

### Documentation Maintenance
- Update relevant files under `docs/` when changing architecture, endpoints, or integration behavior.
- Add or update function docstrings when modifying or adding functions in `utils/` and `blueprints/`.
- Return structured HTTP error payloads with appropriate status codes from all endpoints.

## Development Workflow

### Adding a New Endpoint
1. Create `blueprints/bp_<feature>.py` with a `func.Blueprint()` instance.
2. Implement endpoint logic, env var references, and helpers inside the blueprint file.
3. Register the blueprint in `function_app.py` with `app.register_functions(bp_<feature>)`.
4. Add any new env vars to `local.settings.json` and provision corresponding Key Vault secrets for staging/production.

### Testing Requirements
- Framework: `pytest`; test files follow the `tests/test_*.py` naming pattern.
- `conftest.py` loads env vars from `local.settings.json` when present.
- Run focused tests for changed modules before broader suite runs: `pytest tests/test_<module>.py -q`.
- Mock or isolate external Azure dependencies for unit-level tests; document prerequisites for integration tests.

### CI/CD Branch Strategy
- `develop` branch → build and push container image.
- `staging` branch → deploy to staging slot.
- `main` branch → deploy to production slot.
- Pipeline: `azure-pipelines.yml`; see `docs/backendCICD.md` for full details.

### Code Review Checklist
Before approving any change, verify:
1. No redundant DB calls within a single request.
2. No repeated credential or client creation per request.
3. No unnecessary sequential execution of independent I/O tasks.
4. No avoidable LLM calls (e.g., full RAG pipeline where a direct call suffices).
5. No over-fetching or missing filters in data retrieval.
6. No missed caching opportunities for stable metadata.
7. No missing connection reuse opportunities (SQL, HTTP clients, Azure clients).

## Implementation Discipline

These guidelines reduce common coding mistakes and apply to all contributors and AI coding agents working in this repository.

> **Tradeoff**: These guidelines bias toward caution over speed. For trivial tasks, use judgment.

### Think Before Coding
State assumptions explicitly before implementing. If multiple interpretations exist, present them — do not pick one silently. If a simpler approach exists, say so and push back when warranted. If something is unclear, stop and ask.
In this project: before optimizing a prompt pipeline, retrieval step, or context generation path, explicitly state the assumed quality impact and confirm it does not violate Principle II above.

### Simplicity First
Write the minimum code that solves the problem. No features beyond what was asked. No abstractions for single-use code. No configurability that was not requested. No error handling for impossible scenarios.
If 200 lines could be 50, rewrite it. Ask: "Would a senior engineer say this is overcomplicated?" If yes, simplify.

### Surgical Changes
Touch only what you must. Do not improve adjacent code, comments, or formatting. Do not refactor code that is not broken. Match existing style even if you would do it differently. If you notice unrelated dead code, mention it — do not delete it.
When your changes create orphans (unused imports, variables, or functions), remove those orphans. Do not remove pre-existing dead code unless explicitly asked.
Every changed line must trace directly to the stated request.

### Goal-Driven Execution
Transform tasks into verifiable goals before starting:
- "Add validation" → "Write tests for invalid inputs, then make them pass."
- "Fix the bug" → "Write a test that reproduces it, then make it pass."
- "Optimize latency" → "Measure baseline latency, apply change, confirm improvement without quality regression."

For multi-step tasks, state a brief plan with explicit verification steps before executing.

## Governance

This constitution supersedes all other coding practices and style guides for this repository.
All pull requests and code reviews must verify compliance with the Core Principles, Engineering Constraints, and Implementation Discipline above.
Amendments require documentation of the change, justification, and an update to the Last Amended date.
For runtime development guidance, refer to `.github/copilot-instructions.md` and `Agents.md`.
Complexity must be justified; prefer the simplest implementation that satisfies latency and quality requirements.

**Version**: 1.1.0 | **Ratified**: 2026-06-02 | **Last Amended**: 2026-06-02
