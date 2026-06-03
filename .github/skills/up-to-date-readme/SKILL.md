---
name: up-to-date-readme
description: This skill should be used when README content must be created or refreshed by scanning docs and project documentation, then synchronizing setup, architecture, endpoints, testing, and operations details into a complete and accurate root README.
---

# Up To Date Readme

## Overview

Generate and maintain an accurate root README by extracting facts from project documentation and source-of-truth files.
Preserve correctness and completeness while improving readability, onboarding quality, and discoverability of operating instructions.

## When To Use

- Use when the root README is a template, stale, incomplete, or inconsistent with docs and code.
- Use when onboarding instructions, environment setup, or run and test commands changed.
- Use when blueprints, endpoints, architecture, CI and CD flow, or operational behavior changed.
- Use when release, deployment, or troubleshooting docs were updated in docs and README must be synchronized.

## Workflow

### 1. Gather authoritative sources

- Read root-level documentation: README.md, Agents.md, Makefile, requirements.txt, host.json, function_app.py.
- Read docs index and key docs files under docs to capture architecture, setup, CI and CD, API and integration notes, performance guidance, and blueprint behavior.
- Inventory route and feature surfaces from blueprints and match them to documented API behavior.

### 2. Build a README facts table

- Track each README section candidate with: source file, extracted fact, confidence level, and whether evidence appears in multiple files.
- Prefer facts confirmed by source files or implementation over outdated prose.
- Flag conflicts explicitly before writing.

### 3. Draft README using required sections

- Produce these sections unless inapplicable:
	- Project summary and purpose
	- Architecture and components
	- Prerequisites
	- Local setup and configuration
	- Run instructions for Azure Functions
	- Testing and validation
	- Blueprint and endpoint map
	- Deployment or CI and CD overview
	- Troubleshooting and operational notes
	- Documentation map with links
- Keep commands copy-pastable and aligned with Makefile or documented scripts when available.

### 4. Validate technical accuracy

- Verify command names, file paths, environment variables, and package requirements against repository files.
- Verify endpoint names and behavior against blueprint modules and function registration points.
- Verify Azure-specific claims against docs and configuration files.

### 5. Apply quality gates

- Ensure no TODO placeholders remain.
- Ensure each major section contains actionable details, not generic guidance.
- Ensure links target existing files.
- Ensure content is concise but complete for first-time setup.
- Ensure edits preserve markdown readability and consistent heading hierarchy.

## Output Requirements

- Update root README.md directly unless instructed to create a draft.
- Include a short change summary listing added, removed, and corrected sections.
- Call out unresolved ambiguities and identify files requiring human confirmation.

## Conflict Resolution Rules

- Treat implementation files and actively used config as highest authority.
- Treat docs under docs as next authority.
- Treat stale README text as lowest authority.
- If two authoritative sources conflict, retain the safer operational instruction and surface the conflict explicitly.

## Resources

- Follow the detailed extraction and validation checklist in references/readme_update_workflow.md.

