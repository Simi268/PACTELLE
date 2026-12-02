from uuid import uuid4

import pytest

from app.agents.contracts import AgentName, AgentResult, AgentStatus, AgentTask, ExecutionStatus
from app.models.agent_execution import AgentExecution
from app.orchestration.supervisor import Supervisor
from app.services.agent_execution_service import get_execution, load_execution_state


class CompletedDocumentHandler:
    agent_name = AgentName.DOCUMENT

    def __call__(self, state):
        return AgentResult(
            agent=AgentName.DOCUMENT,
            status=AgentStatus.COMPLETED,
            summary="Document processing completed.",
        )


def test_persisted_supervisor_run_checkpoints_and_completes(db_session, contract_api_data):
    organization_id = contract_api_data["organization_a"].id
    requester_id = contract_api_data["owner_a"].id
    task = AgentTask(
        organization_id=organization_id,
        task_type="document_processing",
        requested_by_user_id=requester_id,
    )

    result = Supervisor([CompletedDocumentHandler()]).run_persisted(task, db_session)

    row = get_execution(
        db_session, organization_id=organization_id, execution_id=task.execution_id
    )
    restored = load_execution_state(row)

    assert result.status == ExecutionStatus.COMPLETED
    assert row.status == ExecutionStatus.COMPLETED.value
    assert row.next_agent_index == 1
    assert restored.results[AgentName.DOCUMENT.value].status == AgentStatus.COMPLETED
    assert len(restored.execution_trace) == 1
    assert restored.execution_trace[0].agent == AgentName.DOCUMENT


def test_persisted_supervisor_requires_requester_before_creating_execution(db_session, contract_api_data):
    task = AgentTask(
        organization_id=contract_api_data["organization_a"].id,
        task_type="document_processing",
    )

    with pytest.raises(ValueError, match="requested_by_user_id"):
        Supervisor([CompletedDocumentHandler()]).run_persisted(task, db_session)

    assert db_session.query(AgentExecution).filter(
        AgentExecution.execution_id == task.execution_id
    ).first() is None


def test_persisted_workflow_pauses_for_review_and_resumes_after_reverification(
    db_session, contract_api_data, monkeypatch
):
    """Exercise the full review -> pause -> approval -> reverify -> resume path."""
    from app.models.review_request import ReviewRequest
    from app.orchestration import supervisor as supervisor_module
    from app.services.review_request_service import decide_review_request
    from app.services import review_request_service

    organization_id = contract_api_data["organization_a"].id
    requester_id = contract_api_data["owner_a"].id
    evidence_id = uuid4()
    calls = {"obligation": 0, "verification": 0, "intelligence": 0}

    def obligation_handler(state):
        calls["obligation"] += 1
        return AgentResult(
            agent=AgentName.OBLIGATION,
            status=AgentStatus.COMPLETED,
            data={"obligations": [{"evidence_id": str(evidence_id)}]},
        )
    obligation_handler.agent_name = AgentName.OBLIGATION

    def verification_handler(state):
        calls["verification"] += 1
        verified = calls["verification"] > 1
        checks = {
            "document_exists": True,
            "clause_exists": True,
            "document_matches": True,
            "page_matches": True,
            "offsets_valid": True,
            "source_text_matches": True,
        }
        return AgentResult(
            agent=AgentName.VERIFICATION,
            status=AgentStatus.COMPLETED,
            data={
                "results": [{
                    "evidence_id": str(evidence_id),
                    "outcome": "verified" if verified else "unverified",
                    "stored_verification_status": "verified" if verified else "unverified",
                    "checks": checks,
                }]
            },
        )
    verification_handler.agent_name = AgentName.VERIFICATION

    def intelligence_handler(state):
        calls["intelligence"] += 1
        return AgentResult(
            agent=AgentName.INTELLIGENCE,
            status=AgentStatus.COMPLETED,
            data={"completed": True},
        )
    intelligence_handler.agent_name = AgentName.INTELLIGENCE

    def create_test_review(db, **kwargs):
        review = ReviewRequest(
            organization_id=kwargs["organization_id"],
            execution_id=kwargs["execution_id"],
            review_type=kwargs["review_type"],
            status="pending",
            reason=kwargs["reason"],
            evidence_snapshot=[],
            requested_by_user_id=kwargs["requested_by_user_id"],
        )
        db.add(review)
        db.commit()
        db.refresh(review)
        return review

    monkeypatch.setattr(
        supervisor_module, "create_review_request", create_test_review
    )

    task = AgentTask(
        organization_id=organization_id,
        task_type="organization_obligation_analysis",
        requested_by_user_id=requester_id,
    )
    supervisor = Supervisor([
        obligation_handler,
        verification_handler,
        intelligence_handler,
    ])

    paused = supervisor.run_persisted(task, db_session)

    assert paused.status == ExecutionStatus.REVIEW_REQUIRED
    assert calls == {"obligation": 1, "verification": 1, "intelligence": 0}

    execution = get_execution(
        db_session, organization_id=organization_id, execution_id=task.execution_id
    )
    assert execution.status == ExecutionStatus.REVIEW_REQUIRED.value
    assert execution.next_agent_index == 1
    assert execution.checkpoint_agent == AgentName.VERIFICATION.value
    assert execution.review_request_id is not None

    review = db_session.query(ReviewRequest).filter(
        ReviewRequest.id == execution.review_request_id
    ).one()
    monkeypatch.setattr(
    review_request_service,
    "_approve_evidence_snapshot",
    lambda *args, **kwargs: None,
)
    decide_review_request(
        db_session,
        organization_id=organization_id,
        review_id=review.id,
        actor_user_id=requester_id,
        decision="approved",
        comment="Reviewed; proceed with fresh verification.",
    )

    completed = supervisor.resume_persisted(
        db_session,
        organization_id=organization_id,
        execution_id=task.execution_id,
    )

    assert completed.status == ExecutionStatus.COMPLETED
    assert calls == {"obligation": 1, "verification": 2, "intelligence": 1}
    assert completed.gate_decisions["evidence_verification"]["passed"] is True
    assert completed.unresolved_questions == []
    assert completed.human_review_required is False

    final_execution = get_execution(
        db_session, organization_id=organization_id, execution_id=task.execution_id
    )
    assert final_execution.status == ExecutionStatus.COMPLETED.value
    assert final_execution.resume_count == 1
