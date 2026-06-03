# AGENTS.md

This file provides guidance to AI coding agents working with code in this repository.

## Repository Overview

**AI Messaging Assistant Azure Functions** is a backend service for LLM-driven marketing content generation workflows.

The service is used by internal teams to generate audience-specific messaging, run prompt workflows, manage feedback and history, and support impact-tracking and related integrations.

Primary engineering objective:
- Reduce latency while preserving or improving output quality.
- Reject optimizations that degrade correctness, completeness, or relevance.

## Project Structure

- `function_app.py` — Azure Functions app entrypoint; registers blueprint modules.
- `blueprints/` — HTTP endpoint modules grouped by feature domain.
- `utils/` — Shared business logic, data access, vector/RAG, and helper utilities.
- `templates/` — Jinja templates for prompts and email payloads.
- `tests/` — Pytest modules, notebooks, and sample payload files.
- `docs/` — Setup, architecture, API, CI/CD, performance, and integration documentation.
- `models/` — Model asset utilities and downloaded model directory content.
- `scripts/` — Utility scripts (startup/preload and related automation).

## Build & Development Commands

```bash
# Install dependencies
python -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt

# Build the project
docker build --tag gai-audience-assistant-azfunc .
# or use make helper targets listed below

# Run all tests
pytest -q

# Run unit tests only
# No dedicated unit-test split is standardized in this repo.
# Run focused modules directly, for example:
pytest tests/test_health.py -q

# Run the application locally
func host start

# Lint / format check
# No repository-wide lint/format command is currently standardized.

# Type checking
# No repository-wide type-check command is currently standardized.

# Optional local container helper flow
make build-with-secrets
make tag
make login
make push
make deploy
```

**Language/Runtime Version**:
- Python Azure Functions (v2 programming model).
- Local setup docs reference Python 3.10.
- CI pipeline currently uses Python 3.11 for build jobs.

## Code Conventions

### Blueprint-First Endpoint Pattern

Implement new HTTP features in `blueprints/bp_<feature>.py` and register them in `function_app.py`.
Avoid adding endpoint logic directly into `function_app.py`.

```python
import azure.functions as func

bp_example = func.Blueprint()

@bp_example.function_name("example_endpoint")
@bp_example.route(route="example_endpoint", methods=["GET"], auth_level=func.AuthLevel.FUNCTION)
def example_endpoint(req: func.HttpRequest) -> func.HttpResponse:
    return func.HttpResponse("ok")

# In function_app.py:
# from blueprints.bp_example import bp_example
# app.register_functions(bp_example)
```

### Error Handling

- Return clear HTTP status codes and structured JSON errors for endpoint failures.
- Log contextual failure details without exposing secrets, tokens, or sensitive payloads.
- Guard external calls (SQL, search, LLM, storage) and fail safely with actionable messages.
- Preserve response quality checks when optimizing latency-sensitive logic.

### Naming Conventions

- Use module names like `bp_<feature>.py` for blueprint files.
- Keep function names descriptive and aligned to route intent.
- Keep utility names explicit (`prepare_*`, `build_*`, `generate_*`, `update_*`).
- Use snake_case consistently for Python symbols.

### Testing

- Framework: `pytest`.
- Test naming: `tests/test_*.py` pattern.
- Environment loading: `conftest.py` hydrates env vars from `local.settings.json` when present.
- Prefer focused tests for changed utilities/endpoints before broad runs.
- Mock or isolate external dependencies where practical; when integration behavior is required, document environment prerequisites.

## Domain Context

- Audience Assistant (AMA): Internal workflow for marketing message generation and related content tasks.
- Promptflow: Core request-processing pipeline supporting single audience, multi-audience, and unified response paths.
- Impact Tracker: Feature set capturing business impact, cost avoidance, and time savings submissions.
- RAG pipeline: Retrieval and synthesis flow combining AI search content with LLM prompting.

## Anti-Patterns (Do NOT Do These)

- Do NOT optimize latency by reducing output quality, context completeness, or semantic correctness.
- Do NOT create repeated expensive initializations (credentials, DB connections, vector store clients) per request when reuse is possible.
- Do NOT run independent I/O tasks sequentially when safe parallelization is available.
- Do NOT introduce redundant external network or database calls without clear justification.
- Do NOT add new endpoints directly to `function_app.py` when a blueprint module can be used.

## Environment

- Platform: Linux (primary development environment in this workspace); docs also cover WSL2 workflow.
- Default shell: Bash.
- Local configuration depends on `local.settings.json` and Azure authentication (`az login`).
- Route prefix is `api` and function timeout/retry behavior is configured in `host.json`.
- CI/CD branch behavior is defined in `azure-pipelines.yml`:
  - `staging` -> staging slot deploy
  - `main` -> production deploy
  - `develop` -> build and push image

## Source References

- `README.md`
- `function_app.py`
- `makefile`
- `conftest.py`
- `.github/instructions/Instructions and Rules.instructions.md`
- `docs/BlueprintPattern.md`
- `docs/Functions.md`
- `docs/Performance-Optimization.md`
- `docs/backendCICD.md`