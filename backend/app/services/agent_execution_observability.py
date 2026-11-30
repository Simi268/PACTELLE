"""Tenant-scoped, append-only event history for agent executions."""

from uuid import UUID

from sqlalchemy.orm import Session
from sqlalchemy import case

from app.models.agent_execution import AgentExecution
from app.models.agent_execution_event import AgentExecutionEvent


class ExecutionEventNotFoundError(Exception):
    pass


def record_execution_event(
    db: Session,
    *,
    organization_id: UUID,
    execution_id: UUID,
    event_type: str,
    message: str,
    agent_name: str | None = None,
    status: str | None = None,
    details: dict | None = None,
) -> AgentExecutionEvent:
    """Stage an event in the current transaction; caller controls commit."""
    execution = db.query(AgentExecution.execution_id).filter(
        AgentExecution.execution_id == execution_id,
        AgentExecution.organization_id == organization_id,
    ).first()
    if execution is None:
        raise ExecutionEventNotFoundError("Agent execution not found in this organization.")

    event = AgentExecutionEvent(
        execution_id=execution_id,
        organization_id=organization_id,
        event_type=event_type,
        agent_name=agent_name,
        status=status,
        message=message,
        details=details or {},
    )
    db.add(event)
    db.flush()
    return event


def list_execution_events(
    db: Session,
    *,
    organization_id: UUID,
    execution_id: UUID,
    offset: int = 0,
    limit: int = 100,
) -> tuple[list[AgentExecutionEvent], int]:
    """Return a chronological event timeline, always scoped to the tenant."""
    if offset < 0 or limit < 1 or limit > 500:
        raise ValueError("offset must be non-negative and limit must be between 1 and 500.")

    exists = db.query(AgentExecution.execution_id).filter(
        AgentExecution.execution_id == execution_id,
        AgentExecution.organization_id == organization_id,
    ).first()
    if exists is None:
        raise ExecutionEventNotFoundError("Agent execution not found.")

    query = db.query(AgentExecutionEvent).filter(
        AgentExecutionEvent.organization_id == organization_id,
        AgentExecutionEvent.execution_id == execution_id,
    )
    total = query.count()
    # Database timestamps may share the same precision (or transaction
    # timestamp). Apply a stable lifecycle rank for ties so a start event is
    # never rendered after its corresponding finish event.
    event_order = case(
        (AgentExecutionEvent.event_type == "execution_started", 0),
        (AgentExecutionEvent.event_type == "execution_resumed", 1),
        (AgentExecutionEvent.event_type == "agent_started", 2),
        (AgentExecutionEvent.event_type == "agent_finished", 3),
        (AgentExecutionEvent.event_type == "review_required", 4),
        (AgentExecutionEvent.event_type == "execution_failed", 5),
        (AgentExecutionEvent.event_type == "execution_completed", 6),
        else_=2,
    )
    items = query.order_by(
        AgentExecutionEvent.occurred_at.asc(),
        event_order.asc(),
        AgentExecutionEvent.event_id.asc(),
    ).offset(offset).limit(limit).all()
    return items, total
