<!-- SPECKIT START -->
For additional context about technologies to be used, project structure,
shell commands, and other important information, read the current plan
<!-- SPECKIT END -->

# Copilot Instructions

## Project Overview

AI Messaging Assistant Azure Functions is a backend service for LLM-driven marketing content generation workflows.
The system exposes modular Azure Function endpoints (blueprints) for promptflow orchestration, chat history, feedback capture, impact tracking, SharePoint and image workflows, and supporting utilities.

Primary project objective: reduce latency without degrading output quality, correctness, completeness, or relevance.

## Build & Test

- Install dependencies:
	- `python -m venv .venv`
	- `source .venv/bin/activate`
	- `pip install --upgrade pip`
	- `pip install -r requirements.txt`
- Run app locally: `func host start`
- Build container: `docker build --tag gai-audience-assistant-azfunc .`
- Run tests: `pytest -q`
- Focused test example: `pytest tests/test_health.py -q`
- Optional local container helper flow:
	- `make build-with-secrets`
	- `make tag`
	- `make login`
	- `make push`
	- `make deploy`
- Lint/format and type-check: no repository-wide standardized commands currently defined.

## Code Style

- Use Python snake_case for functions, variables, and modules.
- Keep endpoint logic modular in blueprint files (`blueprints/bp_<feature>.py`).
- Keep utility naming explicit (`prepare_*`, `build_*`, `generate_*`, `update_*`).
- Return structured HTTP error payloads with appropriate status codes.
- Avoid exposing secrets, tokens, or sensitive payloads in logs.

## Patterns to Follow

When creating new HTTP features, follow the Azure Functions blueprint pattern documented in `docs/BlueprintPattern.md` and reflected in `function_app.py`:

- Add new endpoint handlers in a dedicated `blueprints/bp_<feature>.py` module.
- Register the blueprint in `function_app.py`.
- Keep reusable integration logic in `utils/`.

Prefer latency-safe architecture patterns:

- Reuse expensive resources (credentials, DB connections, clients).
- Cache stable metadata where safe.
- Parallelize independent I/O operations.
- Minimize redundant network and database calls.

## Do NOT

- Do NOT optimize latency by reducing output quality or context completeness.
- Do NOT repeatedly initialize expensive dependencies per request when reuse is possible.
- Do NOT execute independent I/O tasks sequentially when safe parallelization is available.
- Do NOT add new endpoints directly to `function_app.py` when blueprint modules are appropriate.
- Do NOT manually add `azure-functions-worker` to `requirements.txt`.
- Do NOT introduce repeated authentication flows — reuse cached credentials.
- Do NOT make redundant database calls within a single request lifecycle.
- Do NOT add unnecessary network round trips when previously fetched data can be reused.

## Engineering Principles

These principles are **non-negotiable constraints** for all code generation and review in this project.
Full details: `.github/instructions/Instructions and Rules.instructions.md`

### 1. Latency Optimization is a Primary Goal
- Prefer low-latency implementations with parallel execution for independent tasks.
- Preferred patterns: connection pooling, caching, async I/O, parallel execution, request batching.
- Avoid: repeated authentication, redundant DB calls, unnecessary network round trips, sequential execution of independent tasks.

### 2. Output Quality Must Never Be Degraded
- Optimizations must not compromise prompt structure, context completeness, or model output relevance.
- Changes to LLM prompts, retrieval pipelines, context generation, persona logic, or marketing content generation require careful review.
- If an optimization risks reducing output quality, **reject that change**.

### 3. Prefer Architectural Optimizations Over Algorithmic Shortcuts
- Reduce latency via caching, parallel execution, resource reuse, connection pooling, request batching, and pipeline simplification.
- Do not reduce computation at the cost of quality or correctness.

### 4. Avoid Repeated Initialization of Expensive Resources
- Database connections, Azure credentials, vector stores, embedding models, and LLM clients must be cached, pooled, initialized once, and reused.
- Flag any code that initializes these resources per request.

### 5. Minimize External Network Calls
- Eliminate redundant API calls; reuse previously fetched data.
- Cache stable metadata; batch requests where possible.

### 6. Parallelize Independent Operations
- Tasks that do not depend on each other and perform I/O must use `async` execution, `ThreadPoolExecutor`, or fan-out/fan-in orchestration.

### 7. Measure Performance Impact
- When proposing changes, evaluate: expected latency impact, network call reduction, CPU and memory impact.
- Include before/after latency expectations where possible.

### 8. Keep Documentation Up To Date
- Update relevant files under `docs/` when changing architecture, endpoints, or integration behavior.
- Add or update function docstrings when modifying or adding functions in `utils/` and `blueprints/`.

## Azure Functions Specific Guidelines

This system uses Azure Functions (Python), Azure OpenAI, Azure SQL, Azure AI Search, and Blob Storage.

- Account for cold start behavior when designing initialization logic.
- Respect concurrency limits and scaling characteristics.
- Reuse connections across invocations — avoid designs that increase cold start time or repeated initialization overhead.

## Code Review Expectations

When reviewing code, check for:

1. Redundant DB calls within a single request.
2. Repeated credential or client creation per request.
3. Unnecessary sequential execution of independent I/O tasks.
4. Avoidable LLM calls (e.g. full RAG pipeline where a direct LLM call suffices).
5. Inefficient data retrieval (over-fetching, missing filters).
6. Missing caching opportunities for stable metadata.
7. Connection reuse opportunities (SQL, HTTP clients, Azure clients).

## Acceptable Performance Optimizations

The following are explicitly acceptable and encouraged:

- Connection pooling (SQLAlchemy `QueuePool` via `utils/utils_connections.py`)
- Credential singleton usage (`DefaultAzureCredential` initialized once)
- Metadata caching (persona details, prompt table entries)
- Parallel database reads (`ThreadPoolExecutor`)
- Direct LLM calls for follow-up questions (bypassing RAG pipeline)
- Eliminating redundant embeddings or search calls
- Request batching where supported

## Changes That Require Caution

Carefully evaluate any changes involving:

- Prompt templates (`templates/*.jinja`) — changes must preserve semantic correctness and context completeness.
- Context generation logic — must not reduce information available to the LLM.
- Retrieval pipeline stages — Query Fusion Retriever, JTBD summarization, and reranking steps must not be removed without explicit justification.
- Brand guideline processing — must remain intact.
- Persona generation logic — tone and audience-specific behavior must be preserved.

## Testing Guidelines

- Use `pytest` for test execution.
- Name tests with the `tests/test_*.py` pattern.
- Prefer focused test runs for impacted modules before broader runs.
- Use `local.settings.json`-driven environment variables loaded by `conftest.py` when running tests locally.
- Mock or isolate external Azure dependencies when unit-level behavior is being validated; document prerequisites for integration-level scenarios.

## Key References

- `README.md`
- `function_app.py`
- `makefile`
- `conftest.py`
- `.github/instructions/Instructions and Rules.instructions.md`
- `.github/copilot-review-instructions.md`
- `docs/BlueprintPattern.md`
- `docs/Functions.md`
- `docs/Performance-Optimization.md`
- `docs/backendCICD.md`

## Known Ambiguity

- Python runtime differs across sources:
	- `docs/Setup.md` references Python 3.10 for local setup.
	- `azure-pipelines.yml` uses Python 3.11 in CI.
