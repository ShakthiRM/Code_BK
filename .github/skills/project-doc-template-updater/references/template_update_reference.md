# Template Update Reference

Use this reference to update any project documentation template using existing repository documentation.

## Recommended Source Discovery Order

1. Root README
2. docs folder index and architecture/setup docs
3. Feature-specific docs in docs
4. CI and deployment docs
5. Implementation files only for fact verification when documentation conflicts

## Section Population Checklist

1. Purpose and scope
	- Extract system objective, key use cases, and major capabilities.
2. Architecture and components
	- Extract runtime model, key modules, integration boundaries.
3. Setup and prerequisites
	- Extract runtime versions, required tools, environment prerequisites.
4. Run and test guidance
	- Extract executable commands and caveats.
5. API or feature map
	- Extract route/function inventories from docs; verify against implementation if needed.
6. Deployment and operations
	- Extract branch strategy, pipeline flow, and slot/environment behavior.
7. Troubleshooting
	- Extract common failures and immediate recovery checks.
8. Documentation links
	- Link deep-dive docs instead of duplicating long content.

## Placeholder Removal Rules

1. Remove all TODO/TBD/sample guidance blocks.
2. Replace generic examples with project-specific instructions.
3. Replace non-actionable wording with explicit steps.

## Fact Confidence Rules

1. High confidence: statement confirmed by two or more consistent sources.
2. Medium confidence: statement confirmed by one authoritative source.
3. Low confidence: conflicting sources or legacy wording.

When low confidence exists, include a short ambiguity note and identify confirming files.

## Validation Checklist

1. Confirm all commands are syntactically valid and realistic for project tooling.
2. Confirm all paths and filenames exist.
3. Confirm all links resolve to existing repository files.
4. Confirm heading structure is coherent and not duplicated.
5. Confirm style is concise and operational.
