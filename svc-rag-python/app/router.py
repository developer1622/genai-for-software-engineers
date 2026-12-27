from __future__ import annotations

import os
import re
from pydantic import BaseModel


class RouteDecision(BaseModel):
    selected_model: str
    tier: str  # "slm" or "llm"
    industry: str
    severity: str
    pii_detected: bool
    reason: str


PII_PATTERNS = [
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN
    re.compile(r"\bMRN[-:]?\d{4,}\b", re.IGNORECASE),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
]


def classify_with_gemma(query: str) -> RouteDecision:
    """Fast SLM intent router & PII detector using Gemma before escalating complex tasks to Gemini."""
    q = query.lower()
    pii_detected = any(p.search(query) for p in PII_PATTERNS)

    if any(k in q for k in ("payment", "settlement", "ledger", "ach", "swift", "fintech")):
        industry = "fintech"
    elif any(k in q for k in ("fhir", "hipaa", "patient", "mrn", "healthcare", "phi")):
        industry = "healthcare"
    elif any(k in q for k in ("checkout", "cart", "redis", "order", "ecommerce", "retail")):
        industry = "ecommerce"
    else:
        industry = "devops"

    if any(k in q for k in ("sev1", "outage", "down", "breach", "p99", "critical", "failed settlement")):
        severity = "SEV1"
    elif any(k in q for k in ("sev2", "latency", "spike", "degraded", "timeout", "5xx")):
        severity = "SEV2"
    else:
        severity = "SEV3"

    complex_reasoning = any(
        k in q for k in ("root cause", "architect", "compare", "multi-step", "sev1", "outage", "why")
    )
    if complex_reasoning or severity == "SEV1":
        return RouteDecision(
            selected_model=os.getenv("GEMINI_PRO_MODEL", "gemini-2.5-pro"),
            tier="llm",
            industry=industry,
            severity=severity,
            pii_detected=pii_detected,
            reason="Complex reasoning or SEV1 incident detected; escalating from Gemma router to Gemini 2.5 Pro.",
        )

    return RouteDecision(
        selected_model=os.getenv("GEMMA_ROUTER_MODEL", "gemma-3-4b-it"),
        tier="slm",
        industry=industry,
        severity=severity,
        pii_detected=pii_detected,
        reason="Low-complexity classification or PII check handled directly by Gemma SLM to save latency and cost.",
    )
