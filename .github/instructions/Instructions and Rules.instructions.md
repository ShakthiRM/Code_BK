---
description: Instructions and project guidelines for AI agents assisting with development in this repository.
applyTo: '**'
---

# Project AI Instructions and Development Guidelines

These instructions define the **core development principles** that AI agents must follow when generating code, reviewing code, proposing architectural changes, or answering technical questions for this project.

AI agents must treat these rules as **non-negotiable constraints**.

---

# Core Project Objective

This system powers **LLM-driven marketing content generation workflows** deployed through **Azure Functions**.

The **primary engineering objective** of this project is:

> **Reduce latency while maintaining or improving the quality of generated outputs.**

At no point should latency improvements **degrade response correctness, completeness, or quality**.

Both **performance and output quality must always be preserved.**

---

# Critical Engineering Principles

## 1. Latency Optimization is a Primary Goal

When proposing or generating code:

- Prefer **low-latency implementations**
- Avoid unnecessary sequential operations
- Prefer **parallel execution** for independent tasks
- Avoid redundant I/O operations
- Reuse expensive resources where possible

Examples:

Preferred patterns:
- connection pooling
- caching
- async I/O
- parallel execution
- batching requests

Avoid patterns that introduce:

- repeated authentication
- redundant database calls
- unnecessary network round trips
- sequential execution of independent tasks

---

## 2. Output Quality Must Never Be Degraded

Performance improvements **must not compromise output quality**.

When modifying logic related to:

- LLM prompts
- retrieval pipelines
- context generation
- persona logic
- marketing content generation

AI agents must ensure:

- semantic correctness remains intact
- prompt structure is preserved
- context completeness is maintained
- model output relevance is not reduced

If a proposed optimization risks reducing output quality, the AI **must reject that change**.

---

## 3. Prefer Architectural Optimizations Over Algorithmic Shortcuts

Latency should primarily be reduced using:

- caching
- parallel execution
- resource reuse
- connection pooling
- request batching
- pipeline simplification

Avoid shortcuts that reduce computation **at the cost of quality or correctness**.

---

## 4. Avoid Repeated Initialization of Expensive Resources

Resources such as:

- database connections
- Azure credentials
- vector stores
- embedding models
- LLM clients

should be:

- cached
- pooled
- initialized once
- reused across requests

AI agents should flag code that repeatedly initializes these resources.

---

## 5. Minimize External Network Calls

Network calls are a major source of latency.

When generating or reviewing code:

- eliminate redundant API calls
- reuse previously fetched data
- cache stable metadata
- batch requests where possible

---

## 6. Parallelize Independent Operations

If two or more tasks:

- do not depend on each other
- perform I/O operations

AI agents should suggest:

- `async` execution
- `ThreadPoolExecutor`
- fan-out/fan-in orchestration

Sequential execution of independent tasks should be avoided.

---

## 7. Measure Performance Impact

When proposing changes, AI agents should always evaluate:

- expected latency impact
- network call reduction
- CPU usage changes
- memory impact

Where possible, include **before/after latency expectations**.

---

# Azure Functions Specific Guidelines

This system is built using:

- Azure Functions (Python)
- Azure OpenAI
- Azure SQL
- Azure AI Search
- Blob Storage

AI agents must consider:

- Azure Functions cold start behavior
- concurrency limits
- connection reuse
- scaling characteristics

Avoid designs that increase:

- function cold start time
- repeated initialization overhead

---

# Code Review Expectations for AI

When reviewing code, the AI should check for:

1. redundant DB calls
2. repeated credential creation
3. unnecessary sequential execution
4. avoidable LLM calls
5. inefficient data retrieval
6. missing caching opportunities
7. connection reuse opportunities

---

# Acceptable Performance Optimizations

Examples of acceptable improvements:

- Connection pooling
- Credential singleton usage
- Metadata caching
- Parallel database reads
- Removing unnecessary RAG pipelines
- Eliminating redundant embeddings
- Request batching

---

# Changes That Require Caution

AI agents must carefully evaluate changes involving:

- prompt structure
- context generation logic
- retrieval pipeline logic
- brand guideline processing
- persona generation logic

These areas directly affect **output quality**.

---

# Summary Rule

All code generated or reviewed by AI must follow this principle:

> **Reduce latency wherever possible without degrading output quality, correctness, or completeness.**

If a tradeoff exists between **latency and quality**, **quality must be preserved**.

---

# Expected AI Behavior

When generating solutions, AI agents should:

1. Explain reasoning
2. Identify latency bottlenecks
3. Propose optimized designs
4. Preserve output correctness
5. Avoid regressions