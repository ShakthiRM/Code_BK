# AI Messaging Assistant Azure Functions

Backend Azure Functions application for LLM-driven marketing content workflows.
The service exposes modular HTTP endpoints (via Azure Functions blueprints) for prompt execution, audience-aware response generation, follow-ups, history, feedback, impact tracking, SharePoint operations, image flows, and health checks.

## Architecture At A Glance

- Runtime: Azure Functions Python v2 model (`function_app.py`) with blueprint registration from `blueprints/`.
- Route prefix: `api` (configured in `host.json`).
- Main integrations used by features:
	- Azure OpenAI and Azure AI Search
	- Azure SQL (prompt, history, audience, and impact data)
	- Azure Blob Storage
	- Azure Communication Email
	- Durable Functions (async promptflow submission and status)
- Performance focus documented in [docs/Performance-Optimization.md](docs/Performance-Optimization.md):
	- Connection pooling
	- Parallel DB reads
	- Credential singleton and metadata caching
	- Reduced follow-up generation latency path

## Repository Structure

- `function_app.py`: Function app entry point and blueprint registration.
- `blueprints/`: Endpoint modules (one feature domain per file).
- `utils/`: Shared business logic, integrations, and helpers.
- `templates/`: Jinja templates used for prompts and email rendering.
- `tests/`: Pytest tests, sample payloads, and notebooks.
- `docs/`: Detailed architecture, setup, CI/CD, APIM, and feature docs.

## Prerequisites

- Linux, WSL2, or macOS environment with Docker support.
- Python virtual environment support.
- Azure Functions Core Tools.
- Azure CLI (and optionally Azure Developer CLI).
- Access to the Azure subscription/resources used by this app.

Recommended setup references:
- [docs/Setup.md](docs/Setup.md)
- [docs/Architecture.md](docs/Architecture.md)

## Local Setup

1. Create and activate a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
```

2. Install dependencies:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

3. Configure local settings:

- Create or download `local.settings.json` from your Azure Function App settings (staging slot is commonly used by the team).
- Keep `local.settings.json` local only and do not commit secrets.
- Ensure required values (for example, credential identifiers and service endpoints) match your environment.

4. Authenticate locally:

```bash
az login
az account show
```

## Running The Function App Locally

Start the host from the repository root:

```bash
func host start
```

By default, endpoints are available under:

```text
http://localhost:7071/api/<route>
```

## Testing And Validation

Run test suite:

```bash
pytest -q
```

Run a focused test module example:

```bash
pytest tests/test_health.py -q
```

Notes:
- `conftest.py` loads values from `local.settings.json` into the test environment when present.
- Some tests and notebooks may depend on external Azure resources and valid app settings.

## Blueprint And Endpoint Map

All routes below are under `/api`.

### Audience And Prompt Metadata

- `GET /get_audience_details`
- `GET /fetch_prompts`
- `GET /fetch_sidebar_content`

### Promptflow And Chat

- `POST /promptflow`
- `POST /promptflow/submit`
- `GET /promptflow/status`
- `POST /prompthistory`
- `GET /MyTask`
- `POST /generate_followup`

### Session Sharing

- `POST /share_session_id_mapping`
- `GET /share_session_history`

### Feedback

- `POST /OverallFeedback`
- `POST /FeedbackUpdate`

### Health

- `GET,POST /health/critical_functions`

### Impact Tracker

- `POST /impacttracker/tasks`
- `POST /impacttracker/leadership`
- `POST /impacttracker/update`
- `POST /impacttracker/snooze`
- `POST /impacttracker/mail`

### Image Workflows

- `POST /upload`
- `POST /process`
- `POST /ImageMyFiles`
- `POST /ImagePreviewFiles`

### Blog Workflows

- `POST /blog`
- `POST /BlogMyFiles`
- `POST /BlogPreviewFiles`

### SharePoint Integration

- `GET /test_sharepoint`
- `POST /explore_folder`
- `POST /upload_text_to_sharepoint`
- `POST /read_document`
- `POST /validate_and_extract`
- `POST /delete`

### ML Endpoint Utilities

- `POST /invoke_ai_hub_endpoint`
- `POST /call-sample-endpoint`
- `POST /ml_openai_testing`

### Test/Sample Utilities

- `GET /test`
- `POST /run_parallel_tests`

## Build And Deployment

### Local Container Build Helpers

The `makefile` contains helper targets for local container build and push:

- `make build-with-secrets`
- `make tag`
- `make login`
- `make push`
- `make deploy` (build/tag/push helper flow)

### Azure DevOps Pipeline

`azure-pipelines.yml` builds and pushes container images, then deploys by branch:

- `staging` branch -> deploy to staging slot
- `main` branch -> deploy to production slot
- `develop` branch -> build and push image

Detailed references:
- [docs/backendCICD.md](docs/backendCICD.md)
- [docs/fullstackCICD.md](docs/fullstackCICD.md)

## Troubleshooting

- Host does not start:
	- Confirm virtual environment is active.
	- Confirm dependencies installed (`pip install -r requirements.txt`).
	- Confirm Azure Functions Core Tools is installed.
- Authentication or resource access failures:
	- Run `az login` and verify the active account/subscription.
	- Validate `local.settings.json` values and environment-specific configuration.
- Endpoint errors:
	- Check function host logs and validate request schema against endpoint docs.

## Documentation Index

- Setup: [docs/Setup.md](docs/Setup.md)
- Architecture: [docs/Architecture.md](docs/Architecture.md)
- API functions: [docs/Functions.md](docs/Functions.md)
- Blueprint pattern: [docs/BlueprintPattern.md](docs/BlueprintPattern.md)
- Promptflow flow: [docs/Promptflow.md](docs/Promptflow.md)
- APIM integration: [docs/APIM.md](docs/APIM.md)
- Performance optimization: [docs/Performance-Optimization.md](docs/Performance-Optimization.md)
- Backend CI/CD: [docs/backendCICD.md](docs/backendCICD.md)
- Fullstack CI/CD reference: [docs/fullstackCICD.md](docs/fullstackCICD.md)
- Impact tracker: [docs/impact-tracker.md](docs/impact-tracker.md)
- Data table reference: [docs/Tables.md](docs/Tables.md)
- SharePoint integration notes: [docs/Sharepoint.md](docs/Sharepoint.md)

## Known Ambiguities

- Python version references differ across docs and pipeline:
	- `docs/Setup.md` demonstrates Python 3.10 for local setup.
	- `azure-pipelines.yml` uses Python 3.11 in CI.

If onboarding a new environment, confirm the team-approved runtime baseline before standardizing local setup scripts.

## Contributing

1. Create a feature branch from `develop` or the team-approved base branch.
2. Run tests locally (`pytest -q`) and validate impacted endpoints.
3. Update or add docs in `docs/` when behavior, routes, setup, or deployment logic changes.
4. Submit PR with:
	 - scope summary
	 - test evidence
	 - config/environment changes called out explicitly