"""Organization-level obligation, verification and intelligence workflow."""
import logging
from uuid import UUID

from app.agents.contracts import AgentTask
from app.agents.obligation_agent import ObligationAgent
from app.agents.verification_agent import VerificationAgent
from app.agents.intelligence_agent import IntelligenceAgent
from app.core.database import SessionLocal
from app.orchestration.supervisor import Supervisor

logger = logging.getLogger(__name__)


def _serialize(state, organization_id):
    agent_results = {name: result.model_dump(mode="json") for name, result in state.results.items()}
    return {
        "execution_id": str(state.execution_id),
        "organization_id": str(organization_id),
        "status": state.status.value,
        "human_review_required": state.human_review_required,
        "unresolved_questions": state.unresolved_questions,
        "errors": [error.model_dump(mode="json") for error in state.errors],
        "agent_results": agent_results,
        "gate_decisions": state.gate_decisions,
        "execution_trace": [record.model_dump(mode="json") for record in state.execution_trace],
        "obligation_result": agent_results.get("obligation"),
        "verification_result": agent_results.get("verification"),
        "intelligence_result": agent_results.get("intelligence"),
    }


def run_organization_obligation_analysis(
    organization_id: UUID,
    requested_by_user_id: UUID | None = None,
) -> dict:
    task = AgentTask(
        organization_id=organization_id,
        task_type="organization_obligation_analysis",
        requested_by_user_id=requested_by_user_id,
        input_data={"organization_id": str(organization_id)},
    )
    handlers = [ObligationAgent(), VerificationAgent(), IntelligenceAgent()]
    supervisor = Supervisor(handlers=handlers)

    # Compatibility for unit-test fakes and legacy internal callers without an
    # authenticated requester. Production API paths use persisted workflows.
    if requested_by_user_id is None or not hasattr(supervisor, "run_persisted"):
        state = supervisor.run(task)
    else:
        db = SessionLocal()
        try:
            state = supervisor.run_persisted(
                task, db, requested_by_user_id=requested_by_user_id
            )
        finally:
            db.close()

    logger.info(
        "Organization intelligence execution finished: execution_id=%s organization_id=%s status=%s",
        state.execution_id, organization_id, state.status.value,
    )
    return _serialize(state, organization_id)
