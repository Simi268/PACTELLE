from uuid import uuid4

from app.agents.contracts import AgentTask
from app.services.agent_execution_service import create_execution
from app.services.agent_execution_observability import (
    list_execution_events,
    record_execution_event,
)


def test_execution_events_are_returned_in_lifecycle_order(db_session, contract_api_data):
    organization_id = contract_api_data["organization_a"].id
    task = AgentTask(organization_id=organization_id, task_type="test")
    execution = create_execution(db_session, task=task)

    # Explicitly use the same event timestamp to reproduce databases whose
    # timestamp precision collapses events created in one transaction.
    from datetime import datetime, timezone
    stamp = datetime.now(timezone.utc)
    for event_type in (
        "execution_started",
        "agent_finished",
        "agent_started",
        "execution_completed",
    ):
        event = record_execution_event(
            db_session,
            organization_id=organization_id,
            execution_id=task.execution_id,
            event_type=event_type,
            message=event_type,
        )
        event.occurred_at = stamp
    db_session.commit()

    events, total = list_execution_events(
        db_session,
        organization_id=organization_id,
        execution_id=task.execution_id,
    )

    assert total == 4
    assert [event.event_type for event in events] == [
        "execution_started",
        "agent_started",
        "agent_finished",
        "execution_completed",
    ]
