# README Update Workflow Reference

Use this reference to collect facts and keep root README.md synchronized with the repository.

## Primary source map

- Root docs and config:
  - README.md
  - Agents.md
  - requirements.txt
  - host.json
  - function_app.py
  - makefile
- Documentation under docs:
  - docs/README.md
  - docs/Setup.md
  - docs/Architecture.md
  - docs/Functions.md
  - docs/BlueprintPattern.md
  - docs/APIM.md
  - docs/Promptflow.md
  - docs/Performance-Optimization.md
  - docs/backendCICD.md
  - docs/fullstackCICD.md
  - docs/Sharepoint.md
  - docs/Tables.md
  - docs/impact-tracker.md
- Implementation surface:
  - blueprints/*.py
  - templates/*.jinja
  - tests/

## Extraction checklist

1. Capture project purpose and scope
	- Confirm service goal and top-level responsibilities.
2. Capture runtime and dependency prerequisites
	- Python version, virtual environment, required services, and local emulator dependencies.
3. Capture local run commands
	- Prefer commands that match makefile or existing operational docs.
4. Capture test commands
	- Confirm default test path and any special integration or notebook test caveats.
5. Capture endpoint and blueprint mapping
	- Build a concise endpoint and module inventory from blueprints.
6. Capture architecture highlights
	- Summarize Azure Functions, storage, search, database, and AI integration points.
7. Capture deployment and CI and CD notes
	- Summarize available pipeline docs and release flow.
8. Capture troubleshooting guidance
	- Include common setup failures and where to inspect logs.

## Validation checklist

1. Confirm every command in README exists and runs with documented prerequisites.
2. Confirm every referenced file exists in the repo.
3. Confirm section headers are descriptive and non-generic.
4. Confirm README does not duplicate long docs verbatim; link to docs for deep details.
5. Confirm README focuses on onboarding and daily operation.
6. Confirm no TODO, placeholder, or sample language remains.

## Conflict handling

1. Prefer implementation and active config over prose docs.
2. Prefer newer specialized docs over generic older summaries.
3. If conflict cannot be resolved, include a short Known ambiguity note and link the conflicting files.
