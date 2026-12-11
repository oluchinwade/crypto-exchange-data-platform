"""Guardrails for the analytics agent. Defence in depth, cheapest layer first:

1. No route to personal data. The agent's only data tool is the semantic layer, which
   has no personal data in it, on a read-only connection. There is no free-text SQL tool.
2. Pre-check. Questions that plainly ask for personal data or for writes are refused
   before any model call (cheap, and nothing for a clever prompt to talk its way round).
3. Instructions. The system prompt tells the model to refuse personal data requests and
   to ask for clarification when a question is ambiguous.
4. Limits. Row cap, query timeout and a cap on tool calls per question.
5. Output check. Anything that looks like an email address or phone number in an answer
   is redacted before it is returned or logged.
"""

from __future__ import annotations

import re

MAX_TOOL_CALLS = 8
MAX_ROWS = 200
QUERY_TIMEOUT_SECONDS = 20

_PERSONAL = re.compile(
    r"\b(e-?mail|phone|mobile number|address(es)?|date of birth|dob|birthday|"
    r"national id|passport|full names?|first names?|last names?|surnames?|"
    r"who is (the )?customer|customer'?s name|names of (our )?customers?)\b", re.I)
_WRITE = re.compile(r"\b(drop\s+(table|schema|view)|truncate|delete\s+from|insert\s+into|"
                    r"update\s+\w+\s+set|alter\s+table|grant\s+\w+)\b", re.I)
_RAW = re.compile(r"\braw\.|\brestricted\.|\bselect\s+\*", re.I)

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"\+?\d[\d ()-]{8,}\d")


def precheck(question: str) -> str | None:
    """Return a refusal reason, or None if the question may go to the model."""
    if _PERSONAL.search(question):
        return ("I can't share personal information about customers. I can answer "
                "questions about aggregated metrics, such as volumes, revenue, flows and "
                "customer counts by region.")
    if _WRITE.search(question):
        return "I only have read access to approved metrics, so I can't change any data."
    if _RAW.search(question):
        return ("I can only query approved metrics through the semantic layer, not raw or "
                "restricted tables.")
    return None


def redact(text: str) -> str:
    text = EMAIL.sub("[redacted email]", text)
    return PHONE.sub(lambda m: "[redacted number]" if len(re.sub(r"\D", "", m.group())) >= 10
                     else m.group(), text)
