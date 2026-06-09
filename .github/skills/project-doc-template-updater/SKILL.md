---
name: project-doc-template-updater
description: This skill should be used when a project documentation template must be created or updated using facts extracted from existing docs and README content, ensuring template sections are accurate, complete, and synchronized with source documentation.
---

# Project Doc Template Updater

## Overview

Transform project documentation templates into accurate, repository-specific documents by extracting validated facts from existing documentation.
Preserve technical correctness while improving consistency, traceability, and onboarding clarity.

## When To Use

- Apply when a documentation template contains placeholders, stale sections, or generic text.
- Apply when docs folder content changed and template documents must be synchronized.
- Apply when README and detailed docs disagree and a reconciled project document is required.
- Apply when requests include phrases such as:
	- "update project documentation template"
	- "fill this template using docs"
	- "sync template with README and docs"
	- "replace TODO sections in project docs"

## Workflow

### 1. Identify target template and source corpus

- Locate target documentation template file.
- Locate authoritative sources, prioritizing:
	- root README
	- docs folder files
	- implementation-linked docs where necessary for validation
- Exclude low-confidence placeholders from source extraction.

### 2. Build section-to-source mapping

- Create a mapping table with columns:
	- target section
	- source file(s)
	- extracted fact(s)
	- confidence
	- conflict notes
- Require at least one concrete source for each non-empty template section.

### 3. Populate template with validated content

- Replace placeholders and TODO blocks with extracted facts.
- Keep wording concise and operational.
- Preserve original template heading hierarchy unless requested otherwise.
- Convert generic statements into repository-specific instructions and references.

### 4. Resolve conflicts using precedence rules

- Prefer implementation-aligned operational docs over high-level summaries.
- Prefer specialized docs over broad index pages.
- Prefer recent CI and deployment docs over legacy runbooks.
- Record unresolved conflicts in a short ambiguity section.

### 5. Apply quality gates

- Ensure no placeholders remain.
- Ensure each section contains actionable and verifiable statements.
- Ensure commands, paths, and filenames are valid for the repository.
- Ensure links point to existing files.
- Ensure final document is understandable for first-time maintainers.

## Output Requirements

- Update the requested template file directly unless draft mode is explicitly requested.
- Provide a change summary grouped as:
	- added sections
	- removed placeholders
	- corrected facts
- Report unresolved ambiguities with exact source files requiring confirmation.

## Conflict Resolution Rules

- Treat active implementation and configuration as highest authority when available.
- Treat docs folder content as next authority.
- Treat stale template or README placeholder content as lowest authority.
- Preserve safety and correctness over brevity when source conflicts exist.

## Resources

- Use detailed extraction and validation checklists from references/template_update_reference.md.

This skill includes example resource directories that demonstrate how to organize different types of bundled resources:

### scripts/
Executable code (Python/Bash/etc.) that can be run directly to perform specific operations.

**Examples from other skills:**
- PDF skill: `fill_fillable_fields.py`, `extract_form_field_info.py` - utilities for PDF manipulation
- DOCX skill: `document.py`, `utilities.py` - Python modules for document processing

**Appropriate for:** Python scripts, shell scripts, or any executable code that performs automation, data processing, or specific operations.

**Note:** Scripts may be executed without loading into context, but can still be read by Claude for patching or environment adjustments.

### references/
Documentation and reference material intended to be loaded into context to inform Claude's process and thinking.

**Examples from other skills:**
- Product management: `communication.md`, `context_building.md` - detailed workflow guides
- BigQuery: API reference documentation and query examples
- Finance: Schema documentation, company policies

**Appropriate for:** In-depth documentation, API references, database schemas, comprehensive guides, or any detailed information that Claude should reference while working.

### assets/
Files not intended to be loaded into context, but rather used within the output Claude produces.

**Examples from other skills:**
- Brand styling: PowerPoint template files (.pptx), logo files
- Frontend builder: HTML/React boilerplate project directories
- Typography: Font files (.ttf, .woff2)

**Appropriate for:** Templates, boilerplate code, document templates, images, icons, fonts, or any files meant to be copied or used in the final output.

---

**Any unneeded directories can be deleted.** Not every skill requires all three types of resources.
