from uuid import uuid4

import pytest

from app.agents.contracts import AgentTask
from app.models.agent_execution_event import AgentExecutionEvent
from app.services.execution_intelligence_service import (
    ExecutionIntelligenceValidationError,
    classify_failure,
    get_execution_analytics,
    get_execution_history,
    get_failure_history,
)
from app.services.agent_execution_service import create_execution


@pytest.mark.parametrize(
    "code,message,expected",
    [
        ("TIMEOUT", "request timed out", "timeout"),
        ("DB_ERROR", "postgres connection failed", "database"),
        ("INVALID_INPUT", "validation failed", "validation"),
        ("AUTH", "permission forbidden", "authorization"),
        ("HTTP_ERROR", "upstream network error", "dependency"),
        ("SUPERVISOR_ERROR", "orchestration checkpoint failed", "orchestration"),
        ("AGENT_ERROR", "unexpected failure", "agent"),
    ],
)
def test_failure_classification_is_stable(code, message, expected):
    assert classify_failure(code, message) == expected


def test_execution_history_is_tenant_scoped_and_paginated(db_session, contract_api_data):
    org_id = contract_api_data["organization_a"].id
    other_org_id = contract_api_data["organization_b"].id
    first = create_execution(
        db_session,
        task=AgentTask(organization_id=org_id, task_type="test_a"),
    )
    create_execution(
        db_session,
        task=AgentTask(organization_id=other_org_id, task_type="test_b"),
    )

    rows, total = get_execution_history(
        db_session, organization_id=org_id, offset=0, limit=10
    )
    assert total == 1
    assert [row.execution_id for row in rows] == [first.execution_id]


def test_execution_analytics_counts_and_agent_metrics(db_session, contract_api_data):
    org_id = contract_api_data["organization_a"].id
    execution = create_execution(
        db_session,
        task=AgentTask(organization_id=org_id, task_type="analytics_test"),
    )
    db_session.add(AgentExecutionEvent(
        execution_id=execution.execution_id,
        organization_id=org_id,
        event_type="agent_finished",
        agent_name="obligation",
        status="completed",
        message="obligation agent finished",
        details={"duration_ms": 125.0},
    ))
    db_session.commit()

    analytics = get_execution_analytics(db_session, organization_id=org_id)
    assert analytics["total_executions"] == 1
    assert analytics["status_counts"]["pending"] == 1
    assert analytics["agent_metrics"][0]["agent_name"] == "obligation"
    assert analytics["agent_metrics"][0]["average_duration_ms"] == 125.0
    assert analytics["retry_policy"] == "manual_only_until_agent_side_effects_are_idempotent"


def test_invalid_history_pagination_is_rejected(db_session, contract_api_data):
    with pytest.raises(ExecutionIntelligenceValidationError):
        get_execution_history(
            db_session,
            organization_id=contract_api_data["organization_a"].id,
            offset=-1,
            limit=10,
        )
