# GitHub Skills

This document describes the Copilot skills available in this repository under `.github/skills/`.
Skills are modular instruction packages that extend GitHub Copilot's behavior for specific, repeatable tasks.
Each skill is a self-contained directory containing a `SKILL.md` file and optional bundled resources.

## Available Skills

| Skill | Path | Purpose |
|-------|------|---------|
| `project-doc-template-updater` | `.github/skills/project-doc-template-updater/` | Populate documentation templates with validated facts extracted from existing docs and README |
| `skill-creator` | `.github/skills/skill-creator/` | Create or update skills in this repository |
| `up-to-date-readme` | `.github/skills/up-to-date-readme/` | Refresh and synchronize the root README from docs and source files |

---

## How Skills Work

Skills use a three-level loading system:

1. **Metadata** (`name` + `description` in SKILL.md frontmatter) — Always available to Copilot.
2. **SKILL.md body** — Loaded when Copilot determines the skill applies to the current request.
3. **Bundled resources** (`scripts/`, `references/`, `assets/`) — Loaded on demand by Copilot as needed during execution.

### Skill Directory Structure

```
.github/skills/<skill-name>/
├── SKILL.md               # Required: YAML frontmatter + workflow instructions
├── scripts/               # Optional: executable Python/Bash scripts
├── references/            # Optional: reference docs loaded into Copilot context
└── assets/                # Optional: template files or static assets used in output
```

---

## How To Invoke a Skill

Type `/` followed by the skill name directly in VS Code Copilot Chat:

```
/project-doc-template-updater Update docs/SkillsGitHub.md using docs content
/up-to-date-readme Refresh README with current blueprint list
/skill-creator Create a new skill for impact tracker workflows
```
---

## Skill Reference

### project-doc-template-updater

**File:** [.github/skills/project-doc-template-updater/SKILL.md](../.github/skills/project-doc-template-updater/SKILL.md)

**Use when:**
- A documentation template file contains placeholders, TODO blocks, or stale generic content.
- Docs folder content changed and template documents must be synchronized.
- README and detailed docs disagree and a reconciled document is required.

**Workflow summary:**
1. Identify target template and authoritative source files (README, `docs/`).
2. Build a section-to-source mapping with confidence levels.
3. Replace placeholders and generic text with repository-specific facts.
4. Resolve source conflicts using precedence rules (implementation > docs > stale templates).
5. Apply quality gates: no placeholders remain, all paths and commands are valid.

**Bundled resources:**
- `references/template_update_reference.md` — Section population checklist, fact confidence rules, and validation checklist.

---

### up-to-date-readme

**File:** [.github/skills/up-to-date-readme/SKILL.md](../.github/skills/up-to-date-readme/SKILL.md)

**Use when:**
- The root `README.md` is a template, stale, incomplete, or inconsistent with docs and code.
- Blueprints, endpoints, CI/CD flow, or operational behavior changed.
- Onboarding instructions or setup commands need to be synchronized.

**Workflow summary:**
1. Read root-level files: `README.md`, `Agents.md`, `makefile`, `requirements.txt`, `host.json`, `function_app.py`.
2. Read key docs: `docs/Setup.md`, `docs/Architecture.md`, `docs/Functions.md`, `docs/BlueprintPattern.md`, `docs/Performance-Optimization.md`, `docs/backendCICD.md`.
3. Build a README facts table tracking source, extracted fact, and confidence.
4. Draft required sections: project summary, architecture, prerequisites, local setup, run instructions, testing, blueprint/endpoint map, deployment/CI+CD, troubleshooting, documentation map.
5. Validate commands, file paths, and links against the repository.

**Bundled resources:**
- `references/readme_update_workflow.md` — Primary source map, extraction checklist, validation checklist, and conflict handling rules.

---

### skill-creator

**File:** [.github/skills/skill-creator/SKILL.md](../.github/skills/skill-creator/SKILL.md)

**Use when:**
- You want to create a new skill for a repeated workflow in this repository.
- You want to update or improve an existing skill.
- You need guidance on structuring `SKILL.md` frontmatter, bundled resources, and progressive disclosure.

**Workflow summary:**
1. Clarify skill usage with concrete examples.
2. Plan reusable contents: scripts, reference docs, and assets needed.
3. Write `SKILL.md` with YAML frontmatter (`name`, `description`) and workflow instructions.
4. Add bundled resources to `scripts/`, `references/`, or `assets/` as appropriate.
5. Register the skill so Copilot can discover it by placing it under `.github/skills/<skill-name>/`.

**Key authoring rules:**
- `description` in frontmatter determines when Copilot auto-selects the skill; make it specific.
- Keep `SKILL.md` body under 5,000 words; move detailed reference material to `references/`.
- Scripts in `scripts/` can be executed without loading into the context window.

---

## Adding a New Skill

1. Create a directory under `.github/skills/<your-skill-name>/`.
2. Add a `SKILL.md` file with required YAML frontmatter:

```yaml
---
name: your-skill-name
description: This skill should be used when... <specific trigger description>
---
```

3. Add workflow instructions in the `SKILL.md` body.
4. Add reference files to `references/` for detailed material Copilot should load on demand.
5. Add executable scripts to `scripts/` for deterministic automation tasks.
6. Use the `skill-creator` skill for guided creation: [.github/skills/skill-creator/SKILL.md](../.github/skills/skill-creator/SKILL.md).

---

## Related Documentation

- [Copilot Instructions](../.github/copilot-instructions.md) — Project-wide Copilot behavior, conventions and core engineering principles applied to all AI-assisted work.
- [docs/BlueprintPattern.md](BlueprintPattern.md) — Blueprint pattern for adding new endpoints.
- [Agents.md](../Agents.md) — Repository overview and anti-patterns for AI agents.
