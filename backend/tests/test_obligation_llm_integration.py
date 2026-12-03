from types import SimpleNamespace

from app.services import obligation_context_analyzer as analyzer
from app.services import groq_client


SAMPLE_OBLIGATION = {
    "evidence_id": "test-evidence-001",
    "contract_id": "test-contract-001",
    "obligation_type": "security_incident_notification",
    "claim": (
        "The Provider shall notify the Customer "
        "of any Security Incident within thirty days."
    ),
    "original_text": (
        "The Provider shall notify the Customer "
        "of any Security Incident within thirty days."
    ),
    "verification_status": "verified",
    "analysis_eligible": True,
    "provenance": {
        "document_id": "test-document-001",
        "clause_id": "test-clause-001",
        "page_number": 1,
        "char_start": 0,
        "char_end": 100,
    },
}


def test_verified_obligation_attaches_llm_context(monkeypatch):
    llm_result = {
        "trigger": "Security Incident occurs",
        "responsible_party": "Provider",
        "recipient": "Customer",
        "confidence": 0.99,
        "source_quote": SAMPLE_OBLIGATION["original_text"],
        "analysis_method": "llm",
    }

    monkeypatch.setattr(
        analyzer,
        "analyze_obligation_with_llm",
        lambda obligation: llm_result,
    )

    result = analyzer.analyze_obligation_context(
        SAMPLE_OBLIGATION
    )

    assert result["trigger"]["trigger_type"] == "security_incident"
    assert result["responsibility"]["responsible_party"] == "provider"
    assert result["recipient"]["recipient_party"] == "customer"
    assert result["llm_context"] == llm_result


def test_unverified_obligation_does_not_call_llm(monkeypatch):
    obligation = {
        **SAMPLE_OBLIGATION,
        "verification_status": "unverified",
    }

    def unexpected_llm_call(_obligation):
        raise AssertionError(
            "LLM should not be called for unverified evidence"
        )

    monkeypatch.setattr(
        analyzer,
        "analyze_obligation_with_llm",
        unexpected_llm_call,
    )

    result = analyzer.analyze_obligation_context(obligation)

    assert "llm_context" not in result
    assert result["trigger"]["trigger_type"] == "security_incident"


def test_llm_failure_preserves_deterministic_analysis(monkeypatch):
    monkeypatch.setattr(
        analyzer,
        "analyze_obligation_with_llm",
        lambda obligation: None,
    )

    result = analyzer.analyze_obligation_context(
        SAMPLE_OBLIGATION
    )

    assert "llm_context" not in result
    assert result["trigger"]["trigger_type"] == "security_incident"
    assert result["responsibility"]["responsible_party"] == "provider"
    assert result["recipient"]["recipient_party"] == "customer"


def test_llm_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(
        groq_client.settings,
        "LLM_ENABLED",
        False,
    )

    monkeypatch.setattr(
        groq_client.settings,
        "GROQ_API_KEY",
        None,
    )

    result = groq_client.analyze_obligation_with_llm(
        SAMPLE_OBLIGATION
    )

    assert result is None


def test_llm_quote_not_in_source_is_rejected(monkeypatch):
    fake_result = {
        "trigger": "Security Incident occurs",
        "responsible_party": "Provider",
        "recipient": "Customer",
        "confidence": 0.95,
        "source_quote": "This quote does not exist in the source.",
    }

    fake_message = SimpleNamespace(
        content=__import__("json").dumps(fake_result)
    )

    fake_response = SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=fake_message
            )
        ]
    )

    fake_client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: fake_response
            )
        )
    )

    monkeypatch.setattr(
        groq_client,
        "_get_client",
        lambda: fake_client,
    )

    result = groq_client.analyze_obligation_with_llm(
        SAMPLE_OBLIGATION
    )

    assert result is None