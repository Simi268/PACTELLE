from sqlalchemy.orm import sessionmaker

from app.agents.contracts import AgentName, AgentResult, AgentStatus
from app.models.agent_execution import AgentExecution
from app.models.agent_execution_event import AgentExecutionEvent
from app.orchestration import document_processing_runner


class CompletedDocumentHandler:
    agent_name = AgentName.DOCUMENT

    def __call__(self, state):
        return AgentResult(
            agent=AgentName.DOCUMENT,
            status=AgentStatus.COMPLETED,
            summary="Document processing completed.",
            data={"status": "completed"},
        )


def test_document_processing_runner_persists_execution_and_events(
    db_session, contract_api_data, monkeypatch
):
    organization_id = contract_api_data["organization_a"].id
    requester_id = contract_api_data["owner_a"].id
    document_id = contract_api_data["document_a"].id

    # Use a dedicated session bound to the test transaction. Closing the
    # background-task session must not close the fixture's outer session.
    connection = db_session.connection()
    test_session_local = sessionmaker(
        bind=connection,
        autoflush=False,
        autocommit=False,
        join_transaction_mode="create_savepoint",
    )
    monkeypatch.setattr(
        document_processing_runner, "SessionLocal", test_session_local
    )
    monkeypatch.setattr(
        document_processing_runner,
        "DocumentAgent",
        lambda: CompletedDocumentHandler(),
    )

    from uuid import uuid4
    attempt_id = uuid4()
    result = document_processing_runner.run_document_processing(
        document_id, attempt_id, organization_id, requester_id
    )

    assert result["status"] == "completed"
    execution_id = result["execution_id"]

    db_session.expire_all()
    execution = db_session.query(AgentExecution).filter(
        AgentExecution.execution_id == execution_id,
        AgentExecution.organization_id == organization_id,
    ).one()
    assert execution.requested_by_user_id == requester_id
    assert execution.task_type == "document_processing"
    assert execution.status == "completed"

    events = db_session.query(AgentExecutionEvent).filter(
        AgentExecutionEvent.execution_id == execution.execution_id,
        AgentExecutionEvent.organization_id == organization_id,
    ).all()
    event_types = [event.event_type for event in events]
    assert "execution_started" in event_types
    assert "agent_started" in event_types
    assert "agent_finished" in event_types
    assert "execution_completed" in event_types
