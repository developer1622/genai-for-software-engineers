---
name: incident-triage
description: Progressive-disclosure runbook for triaging SEV1/SEV2 incidents across FinTech, Healthcare, DevOps, and E-Commerce services using Hybrid RAG and MCP guardrails.
---

# Incident Triage Skill

Use this skill when a user reports elevated latency, error spikes, failed settlements, or outage symptoms.

## Step 1: Classify Intent & Sensitivity
Call `POST /router/classify` on `svc-rag-python` using Gemma (`gemma-3-4b-it`) to detect domain (`fintech`, `healthcare`, `devops`, `ecommerce`), severity (`SEV1`–`SEV3`), and PII risk.

## Step 2: Retrieve Grounded Evidence
Call `POST /rag/search` with the caller's `acl_group` to run Hybrid Search (BM25 + Dense Cosine + RRF + Reranker). Never fabricate SLA numbers or escalation contacts.

## Step 3: Check MCP Policy & Mint Approval Token
Call MCP Tool `check_escalation_policy` on `svc-mcp-go` (`POST /mcp`). Capture the HMAC-signed `policy_approval_token`.

## Step 4: Enforce HITL Gate for SEV1
If severity is `SEV1`, pause execution and request explicit Human-in-the-Loop approval before calling `create_incident`.

## Step 5: Execute Idempotent Action
Call MCP Tool `create_incident` with a deterministic `idempotency_key` and the `policy_approval_token`.
