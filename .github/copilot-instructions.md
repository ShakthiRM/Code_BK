<!-- SPECKIT START -->
For additional context about technologies to be used, project structure,
shell commands, and other important information, read the current plan
<!-- SPECKIT END -->

# Copilot Instructions

## Project Overview

GAI Audience Assistant Azure Functions is a backend service for LLM-driven marketing content generation workflows.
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
- `docs/BlueprintPattern.md`
- `docs/Functions.md`
- `docs/Performance-Optimization.md`
- `docs/backendCICD.md`

## Known Ambiguity

- Python runtime differs across sources:
	- `docs/Setup.md` references Python 3.10 for local setup.
	- `azure-pipelines.yml` uses Python 3.11 in CI.
