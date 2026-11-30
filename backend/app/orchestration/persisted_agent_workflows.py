"""Durable entry points for PACTELLE's read-only specialist agents.

Each workflow creates its own short-lived database session because API
request sessions must not be shared with background/agent orchestration.
"""
from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import sessionmaker

from app.agents.contracts import AgentTask
from app.agents.state import AgentState
from app.core.database import SessionLocal
from app.orchestration.supervisor import Supervisor


def _run(task: AgentTask, handlers, bind=None) -> AgentState:
    # Bind orchestration and specialist-agent sessions to the same configured
    # database as the calling API request (including test/dependency overrides).
    factory = sessionmaker(bind=bind or SessionLocal.kw["bind"], autoflush=False, autocommit=False)
    db = factory()
    try:
        return Supervisor(handlers=handlers).run_persisted(
            task, db, requested_by_user_id=task.requested_by_user_id
        )
    finally:
        db.close()


def run_organization_intelligence(
    organization_id: UUID, requested_by_user_id: UUID, bind=None
) -> AgentState:
    """Run Obligation -> Verification -> Intelligence with durable events.

    The verification gate may suspend the workflow for human review. In that
    case Intelligence is intentionally not invoked until the approved resume
    path re-runs verification.
    """
    from app.agents.obligation_agent import ObligationAgent
    from app.agents.verification_agent import VerificationAgent
    from app.agents.intelligence_agent import IntelligenceAgent

    task = AgentTask(
        organization_id=organization_id,
        task_type="organization_obligation_analysis",
        requested_by_user_id=requested_by_user_id,
        input_data={"organization_id": str(organization_id)},
    )
    factory = sessionmaker(bind=bind or SessionLocal.kw["bind"], autoflush=False, autocommit=False)
    return _run(
        task,
        [
            ObligationAgent(session_factory=factory),
            VerificationAgent(session_factory=factory),
            IntelligenceAgent(),
        ],
        bind=bind,
    )


def run_risk_investigation(
    organization_id: UUID, risk_finding_id: UUID, requested_by_user_id: UUID, bind=None
) -> AgentState:
    from app.orchestration.investigation_runner import InvestigationAgent

    task = AgentTask(
        organization_id=organization_id,
        task_type="risk_investigation",
        requested_by_user_id=requested_by_user_id,
        input_data={"risk_finding_id": str(risk_finding_id)},
    )
    factory = sessionmaker(bind=bind or SessionLocal.kw["bind"], autoflush=False, autocommit=False)
    return _run(task, [InvestigationAgent(session_factory=factory)], bind=bind)


def run_action_recommendation(
    organization_id: UUID, portfolio_finding_id: UUID, requested_by_user_id: UUID, bind=None
) -> AgentState:
    from app.agents.recommendation_agent import RecommendationAgent

    task = AgentTask(
        organization_id=organization_id,
        task_type="portfolio_action_recommendation",
        requested_by_user_id=requested_by_user_id,
        input_data={"portfolio_finding_id": str(portfolio_finding_id)},
    )
    factory = sessionmaker(bind=bind or SessionLocal.kw["bind"], autoflush=False, autocommit=False)
    return _run(task, [RecommendationAgent(session_factory=factory)], bind=bind)
