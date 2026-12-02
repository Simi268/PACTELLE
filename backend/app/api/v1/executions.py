"""Execution history, failure intelligence and analytics endpoints."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import require_organization_role
from app.models.membership import OrganizationMembership
from app.services.execution_intelligence_service import (
    ExecutionIntelligenceValidationError,
    get_execution_analytics,
    get_execution_detail,
    get_execution_history,
    get_failure_history,
)
from app.services.agent_execution_service import AgentExecutionNotFoundError
from sqlalchemy.orm import sessionmaker

from app.agents.obligation_agent import ObligationAgent
from app.agents.verification_agent import VerificationAgent
from app.agents.intelligence_agent import IntelligenceAgent
from app.orchestration.supervisor import Supervisor
from app.services.agent_execution_service import (
    AgentExecutionNotFoundError,
    AgentExecutionConflictError,
    AgentExecutionValidationError,
    get_execution,
)

router = APIRouter(prefix="/organizations", tags=["Agent Execution Intelligence"])


def _execution_payload(row):
    return {
        "execution_id": row.execution_id,
        "organization_id": row.organization_id,
        "task_type": row.task_type,
        "status": row.status,
        "checkpoint_agent": row.checkpoint_agent,
        "next_agent_index": row.next_agent_index,
        "resume_count": row.resume_count,
        "version": row.version,
        "failure_code": row.failure_code,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "started_at": row.started_at,
        "completed_at": row.completed_at,
    }


def _event_payload(event):
    return {
        "event_id": event.event_id,
        "execution_id": event.execution_id,
        "event_type": event.event_type,
        "agent_name": event.agent_name,
        "status": event.status,
        "message": event.message,
        "details": event.details or {},
        "occurred_at": event.occurred_at,
    }


def _handle_error(exc):
    if isinstance(exc, AgentExecutionNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ExecutionIntelligenceValidationError):
        raise HTTPException(status_code=422, detail=str(exc))
    raise HTTPException(status_code=500, detail="Execution intelligence request failed.")


@router.get("/{organization_id}/executions")
def execution_history(
    organization_id: UUID,
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    membership: OrganizationMembership = Depends(require_organization_role("owner", "admin", "member")),
    db: Session = Depends(get_db),
):
    try:
        rows, total = get_execution_history(
            db, organization_id=organization_id, status=status,
            offset=(page - 1) * page_size, limit=page_size,
        )
        return {
            "organization_id": organization_id, "total": total,
            "page": page, "page_size": page_size,
            "executions": [_execution_payload(row) for row in rows],
        }
    except ExecutionIntelligenceValidationError as exc:
        _handle_error(exc)


@router.get("/{organization_id}/executions/analytics")
def execution_analytics(
    organization_id: UUID,
    membership: OrganizationMembership = Depends(require_organization_role("owner", "admin", "member")),
    db: Session = Depends(get_db),
):
    try:
        return {"organization_id": organization_id, **get_execution_analytics(db, organization_id=organization_id)}
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="Could not calculate execution analytics.") from exc


@router.get("/{organization_id}/executions/failures")
def execution_failures(
    organization_id: UUID,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    membership: OrganizationMembership = Depends(require_organization_role("owner", "admin", "member")),
    db: Session = Depends(get_db),
):
    try:
        rows, total = get_failure_history(
            db, organization_id=organization_id,
            offset=(page - 1) * page_size, limit=page_size,
        )
        return {"organization_id": organization_id, "total": total,
                "page": page, "page_size": page_size, "failures": rows}
    except ExecutionIntelligenceValidationError as exc:
        _handle_error(exc)


@router.get("/{organization_id}/executions/{execution_id}")
def execution_detail(
    organization_id: UUID,
    execution_id: UUID,
    membership: OrganizationMembership = Depends(require_organization_role("owner", "admin", "member")),
    db: Session = Depends(get_db),
):
    try:
        row, events, total = get_execution_detail(
            db, organization_id=organization_id, execution_id=execution_id
        )
        return {**_execution_payload(row), "event_count": total,
                "events": [_event_payload(event) for event in events]}
    except (AgentExecutionNotFoundError, ExecutionIntelligenceValidationError) as exc:
        _handle_error(exc)
@router.post("/{organization_id}/executions/{execution_id}/resume")
def resume_execution(
    organization_id: UUID,
    execution_id: UUID,
    db: Session = Depends(get_db),
    membership: OrganizationMembership = Depends(
    require_organization_role("owner", "admin")
),
):
    """
    Resume a suspended organization analysis only after its linked
    human-review request has been approved.

    Verification is re-run before intelligence continues.
    """

    try:
        execution = get_execution(
            db,
            organization_id=organization_id,
            execution_id=execution_id,
        )

        if execution.task_type != "organization_obligation_analysis":
            raise HTTPException(
                status_code=409,
                detail="This execution type does not support resume.",
            )

        factory = sessionmaker(
            bind=db.get_bind(),
            autoflush=False,
            autocommit=False,
        )

        supervisor = Supervisor(
            handlers=[
                ObligationAgent(session_factory=factory),
                VerificationAgent(session_factory=factory),
                IntelligenceAgent(),
            ]
        )

        state = supervisor.resume_persisted(
            db,
            organization_id=organization_id,
            execution_id=execution_id,
        )

        return {
            "execution_id": str(state.execution_id),
            "organization_id": str(organization_id),
            "status": state.status.value,
            "human_review_required": state.human_review_required,
            "unresolved_questions": state.unresolved_questions,
            "errors": [
                error.model_dump(mode="json")
                for error in state.errors
            ],
            "execution_trace": [
                record.model_dump(mode="json")
                for record in state.execution_trace
            ],
        }

    except AgentExecutionNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Execution not found.",
        )

    except AgentExecutionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    except AgentExecutionValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Execution could not be resumed.",
        )