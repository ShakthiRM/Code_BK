# Spec Kit Workflow

This document describes how to use [Spec Kit](https://github.com/github/spec-kit) in this repository to drive feature development from natural language description through specification, planning, task generation, and implementation.

Spec Kit is already initialized in this project. See [`.specify/init-options.json`](../.specify/init-options.json) for the active version and configuration.

---

## Table of Contents

| Step | Command | Purpose |
|------|---------|---------|
| [1. Install uv](#1-install-uv) | — | Package manager for Python tooling |
| [2. Refresh shell](#2-refresh-shell) | — | Activate NVM and updated PATH |
| [3. Install Specify CLI](#3-install-specify-cli) | `uv tool install` | Install the Spec Kit CLI |
| [4. Initialize project](#4-initialize-project) | `specify init --here` | Scaffold `.specify/` structure |
| [5. Constitution](#5-constitution) | `/speckit.constitution` | Set project-wide principles |
| [6. Specify](#6-specify) | `/speckit.specify` | Write feature specification |
| [7. Clarify](#7-clarify) | `/speckit.clarify` | Resolve underspecified areas |
| [8. Plan](#8-plan) | `/speckit.plan` | Generate implementation design |
| [9. Checklist](#9-checklist) | `/speckit.checklist` | Generate feature-specific checklist |
| [10. Tasks](#10-tasks) | `/speckit.tasks` | Generate dependency-ordered tasks |
| [11. Implement](#11-implement) | `/speckit.implement` | Execute tasks |

---

## Prerequisites

- Linux, WSL2, or macOS shell (Bash).
- `curl` available in PATH.
- Node Version Manager (NVM) or equivalent shell profile already installed.

---

## 1. Install uv

`uv` is a fast Python package and tool manager used to install the Specify CLI.

```bash
# Option 1: download first, inspect, then run
curl -LsSf https://astral.sh/uv/install.sh -o install_uv.sh
# review install_uv.sh
sh install_uv.sh

# Option 2: use a package manager (no remote script execution)
# macOS
brew install uv
# Linux (pip fallback)
pip install uv
```

---

## 2. Refresh Shell

After installing `uv`, reload your shell profile to pick up the updated PATH:

```bash
source ~/.bashrc
```

---

## 3. Install Specify CLI

Install the Spec Kit CLI as a global `uv` tool directly from the GitHub repository:

```bash
uv tool install specify-cli --from git+https://github.com/github/spec-kit.git
```

Verify the installation:

```bash
specify --version
```

---

## 4. Initialize Project

> **Skip this step** — this repository is already initialized. `.specify/` and all templates are present.

If setting up a new repository from scratch:

```bash
specify init --here
```

This scaffolds `.specify/templates/`, `.specify/extensions.yml`, and `.specify/init-options.json`.

---

## 5. Constitution

The constitution captures non-negotiable project principles that all Spec Kit agents will follow when generating specs, plans, and tasks.

Invoke in VS Code Copilot Chat:

```
/speckit.constitution Update for Python based Azure Functions backend. Testing using PyTest, Documentation update are those that come to my mind. What others can be listed down?
```

**This project's key principles for the constitution:**

- Language and runtime: Python, Azure Functions v2 programming model.
- Testing: `pytest` — tests under `tests/test_*.py`; mock external Azure dependencies.
- Documentation: Update `docs/` and function docstrings when changing architecture, endpoints, or integration behavior.
- Blueprint pattern: New endpoints go in `blueprints/bp_<feature>.py`; register in `function_app.py`.
- Latency: Parallelize independent I/O; reuse credentials and connections; never degrade output quality for performance.
- Security: No secrets, tokens, or PII in logs; parameterized SQL; structured error payloads.
- Code style: Python `snake_case`; utility naming `prepare_*`, `build_*`, `generate_*`, `update_*`.

The constitution is stored in `.specify/` and referenced by all downstream Spec Kit commands.

---

## 6. Specify

Write a natural language feature description and let Spec Kit generate a structured specification.

```
/speckit.specify Promptflow API : An orchestration engine that powers the marketing content generation workflow. Users submit a content request (query) targeting one or more audiences, and the system generates tailored marketing messages for each audience in parallel using LLMs with brand guideline compliance. It supports three modes: single-audience (one tailored response), multi-audience (separate parallel responses per audience with a comparative analysis), and unified message (synthesizes previous multi-audience responses into one message that works across all audiences). The system maintains conversation continuity, generates contextual follow-up questions, persists all interactions to a database, and sends email notifications with the generated content. Latency is optimized through parallel execution, early database saves to prevent data loss on timeout, and time-budget checks that gracefully degrade non-critical features when approaching gateway limits.
```

The output is written to `.specify/spec.md` (or the active feature branch's spec file).

See [docs/Promptflow.md](Promptflow.md) for full context on the Promptflow API.

---

## 7. Clarify

After generating a spec, run clarification to identify underspecified areas before planning.
Spec Kit will ask up to 5 targeted questions and encode answers back into the spec.

```
/speckit.clarify
```

> Run this **before** `/speckit.plan`. Skipping increases downstream rework risk.
> If the spec file is missing, run `/speckit.specify` first.

---

## 8. Plan

Generate implementation design artifacts including architecture decisions, component breakdown, and integration points.

```
/speckit.plan The application uses Python, Azure OpenAI, Azure MSSQL, OpenTelemetry tracing to Azure Application Insights
```

The plan is written to `.specify/plan.md`.

Key context for plans in this repo:

- Azure OpenAI: LLM calls via `llm.complete()` or RAG pipeline (`run_multi_audience_queries()`).
- Azure MSSQL: Connection pooling via `_ConnectionPoolManager` in `utils/utils_connections.py`.
- OpenTelemetry: Tracing exported to Azure Application Insights (configured in `function_app.py`).
- Parallel I/O: `ThreadPoolExecutor(max_workers=2)` for independent DB and preparation tasks.

---

## 9. Checklist

Generate a feature-specific implementation checklist based on the spec and plan.

```
/speckit.checklist
```

The checklist is written to `.specify/checklist.md` using the template at `.specify/templates/checklist-template.md`.

---

## 10. Tasks

Generate a dependency-ordered task list ready for implementation.

```
/speckit.tasks
```

Tasks are written to `.specify/tasks.md` using the template at `.specify/templates/tasks-template.md`.

---

## 11. Implement

Execute all tasks in `tasks.md` sequentially.

```
/speckit.implement
```

The agent processes each task, updates status, and marks tasks completed as it works through the list.

---

## Repository References

- Constitution template: `.specify/templates/constitution-template.md`
- Spec template: `.specify/templates/spec-template.md`
- Plan template: `.specify/templates/plan-template.md`
- Checklist template: `.specify/templates/checklist-template.md`
- Tasks template: `.specify/templates/tasks-template.md`
- Spec Kit init config: `.specify/init-options.json`
- Copilot context file with engineering principles used by Spec Kit: `.github/copilot-instructions.md`
- Blueprint pattern reference: [docs/BlueprintPattern.md](BlueprintPattern.md)
- Promptflow feature context: [docs/Promptflow.md](Promptflow.md)
