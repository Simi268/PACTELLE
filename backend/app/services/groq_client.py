import json
import logging
import re
from typing import Any

from groq import Groq

from app.core.config import settings


logger = logging.getLogger(__name__)

_client = None


def _get_client():
    global _client

    if not settings.LLM_ENABLED or not settings.GROQ_API_KEY:
        return None

    if _client is None:
        _client = Groq(api_key=settings.GROQ_API_KEY)

    return _client


def _normalize_quote_text(text: str) -> str:
    """Normalize whitespace and capitalization for quote validation."""
    return re.sub(r"\s+", " ", text).strip().casefold()


def analyze_obligation_with_llm(
    obligation: dict[str, Any],
) -> dict[str, Any] | None:
    """
    Interpret obligation context using Groq.

    Returns None when the LLM is disabled, unavailable,
    or produces invalid/unverifiable output.
    """

    client = _get_client()

    if client is None:
        return None

    claim = obligation.get("claim") or ""
    original_text = obligation.get("original_text") or ""

    if not claim.strip() and not original_text.strip():
        return None

    # Include both fields so the model can use either the claim
    # or the original evidence text.
    source_text = f"{claim}\n{original_text}".strip()

    prompt = f"""
You are assisting with contract obligation context analysis.

Interpret only the obligation information provided below.
Do not invent contractual terms or make legal conclusions.

Return a JSON object with exactly these fields:
- trigger: a short description of the condition or event
- responsible_party: the party responsible, or null
- recipient: the party receiving notice/action, or null
- confidence: a number between 0 and 1
- source_quote: copy a short, continuous, EXACT substring from the
  Source text that supports your interpretation.

IMPORTANT SOURCE QUOTE RULES:
- Copy the quote verbatim from the Source text.
- Do not paraphrase or rewrite it.
- Do not combine separate fragments.
- Do not add ellipses.
- Do not change numbers, dates, or wording.
- If no exact supporting substring exists, return null.

If the context is ambiguous, set confidence below 0.5.
If a field is not explicitly supported, return null for that field.

Obligation type: {obligation.get("obligation_type")}
Claim: {claim}
Source text: {source_text}
"""

    try:
        response = client.chat.completions.create(
            model=settings.GROQ_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a cautious contract context extraction "
                        "assistant. Return valid JSON only. Any source_quote "
                        "must be copied verbatim from the supplied source "
                        "text. Never paraphrase or invent a quote."
                    ),
                },
                {
                    "role": "user",
                    "content": prompt,
                },
            ],
            temperature=0,
            response_format={"type": "json_object"},
        )

        content = response.choices[0].message.content

        if not content:
            return None

        result = json.loads(content)

        # Extract the quote before validating it.
        quote = result.get("source_quote")

        if not isinstance(quote, str):
            quote = ""

        normalized_quote = _normalize_quote_text(quote)
        normalized_source = _normalize_quote_text(source_text)

        # Reject quotes that cannot be verified against the evidence.
        if (
            not normalized_quote
            or normalized_quote not in normalized_source
        ):
            logger.warning(
                "Quote validation failed. "
                "Quote=%r | "
                "Matches claim=%s | "
                "Matches original_text=%s",
                quote[:120],
                normalized_quote in _normalize_quote_text(claim),
                normalized_quote in _normalize_quote_text(original_text),
            )
            return None

        confidence = result.get("confidence")

        if not isinstance(confidence, (int, float)):
            return None

        if not 0 <= confidence <= 1:
            return None

        return {
            "trigger": result.get("trigger"),
            "responsible_party": result.get("responsible_party"),
            "recipient": result.get("recipient"),
            "confidence": float(confidence),
            "source_quote": quote,
            "analysis_method": "llm",
        }

    except Exception:
        logger.exception("Groq obligation analysis failed.")
        return None