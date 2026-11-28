"""Tenant-scoped execution history, failure intelligence and analytics.

This layer is intentionally read-only: it classifies recorded failures and
reports retry eligibility, but does not replay work or repeat side effects.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.agent_execution import AgentExecution
from app.models.agent_execution_event import AgentExecutionEvent
from app.services.agent_execution_observability import (
    ExecutionEventNotFoundError,
    list_execution_events,
)
from app.services.agent_execution_service import (
    AgentExecutionNotFoundError,
)


class ExecutionIntelligenceValidationError(ValueError):
    pass


def classify_failure(code: str | None, message: str | None = None) -> str:
    """Map an error to a stable, non-sensitive operational category."""
    token = f"{code or ''} {message or ''}".lower()
    if any(x in token for x in ("timeout", "timed out", "deadline")):
        return "timeout"
    if any(x in token for x in ("database", "sqlalchemy", "postgres", "connection")):
        return "database"
    if any(x in token for x in ("validation", "invalid", "schema", "valueerror", "typeerror")):
        return "validation"
    if any(x in token for x in ("permission", "forbidden", "unauthorized", "auth")):
        return "authorization"
    if any(x in token for x in ("network", "http", "upstream", "connectionerror")):
        return "dependency"
    if any(x in token for x in ("orchestrat", "checkpoint", "resume", "supervisor")):
        return "orchestration"
    return "agent"


def _execution_query(db: Session, organization_id: UUID):
    return db.query(AgentExecution).filter(
        AgentExecution.organization_id == organization_id
    )


def get_execution_history(
    db: Session, *, organization_id: UUID, status: str | None = None,
    offset: int = 0, limit: int = 50,
):
    if offset < 0 or not 1 <= limit <= 200:
        raise ExecutionIntelligenceValidationError("Invalid pagination values.")
    query = _execution_query(db, organization_id)
    if status:
        allowed = {"pending", "running", "completed", "needs_ocr", "superseded",
                   "failed", "review_required", "cancelled"}
        if status not in allowed:
            raise ExecutionIntelligenceValidationError("Unsupported execution status.")
        query = query.filter(AgentExecution.status == status)
    total = query.count()
    rows = query.order_by(AgentExecution.created_at.desc()).offset(offset).limit(limit).all()
    return rows, total


def get_execution_detail(db: Session, *, organization_id: UUID, execution_id: UUID):
    row = _execution_query(db, organization_id).filter(
        AgentExecution.execution_id == execution_id
    ).first()
    if row is None:
        raise AgentExecutionNotFoundError("Agent execution not found.")
    events, total_events = list_execution_events(
        db, organization_id=organization_id, execution_id=execution_id,
        offset=0, limit=200,
    )
    return row, events, total_events


def get_failure_history(
    db: Session, *, organization_id: UUID, offset: int = 0, limit: int = 50,
):
    if offset < 0 or not 1 <= limit <= 200:
        raise ExecutionIntelligenceValidationError("Invalid pagination values.")
    query = _execution_query(db, organization_id).filter(
        AgentExecution.status == "failed"
    )
    total = query.count()
    rows = query.order_by(AgentExecution.completed_at.desc(), AgentExecution.created_at.desc())        .offset(offset).limit(limit).all()
    output = []
    for row in rows:
        snapshot = row.state_snapshot or {}
        errors = snapshot.get("errors") or []
        latest = errors[-1] if errors else {}
        code = row.failure_code or latest.get("code")
        message = latest.get("message")
        output.append({
            "execution_id": row.execution_id,
            "task_type": row.task_type,
            "failure_code": code,
            "failure_category": classify_failure(code, message),
            "failed_agent": latest.get("agent"),
            "failed_at": row.completed_at or row.updated_at,
            "retry_recommendation": (
                "manual_review_required"
                if classify_failure(code, message) in {"authorization", "validation"}
                else "inspect_failure_before_retry"
            ),
            "automatic_retry_allowed": False,
        })
    return output, total


def get_execution_analytics(
    db: Session, *, organization_id: UUID,
):
    rows = _execution_query(db, organization_id).all()
    counts = Counter(row.status for row in rows)
    terminal_count = sum(counts[s] for s in ("completed", "failed", "cancelled", "needs_ocr", "superseded"))
    successful = counts["completed"]
    failed = counts["failed"]
    durations = []
    for row in rows:
        if row.started_at and row.completed_at:
            start, end = row.started_at, row.completed_at
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            durations.append(max(0.0, (end - start).total_seconds() * 1000))

    # Agent-level duration and outcome metrics are derived from durable events.
    events = db.query(AgentExecutionEvent).filter(
        AgentExecutionEvent.organization_id == organization_id,
        AgentExecutionEvent.event_type == "agent_finished",
    ).all()
    agent_stats = defaultdict(lambda: {"runs": 0, "completed": 0, "failed": 0, "duration_ms_total": 0.0})
    for event in events:
        name = event.agent_name or "unknown"
        item = agent_stats[name]
        item["runs"] += 1
        if event.status == "completed":
            item["completed"] += 1
        elif event.status == "failed":
            item["failed"] += 1
        try:
            item["duration_ms_total"] += max(0.0, float((event.details or {}).get("duration_ms", 0)))
        except (TypeError, ValueError):
            pass

    per_agent = []
    for name, item in sorted(agent_stats.items()):
        per_agent.append({
            "agent_name": name, **item,
            "average_duration_ms": round(item["duration_ms_total"] / item["runs"], 2) if item["runs"] else 0.0,
            "success_rate": round(item["completed"] / item["runs"], 4) if item["runs"] else 0.0,
        })

    return {
        "total_executions": len(rows),
        "status_counts": {key: counts.get(key, 0) for key in
            ("pending", "running", "review_required", "completed", "failed", "cancelled", "needs_ocr", "superseded")},
        "terminal_executions": terminal_count,
        "success_rate": round(successful / terminal_count, 4) if terminal_count else 0.0,
        "failure_rate": round(failed / terminal_count, 4) if terminal_count else 0.0,
        "average_execution_duration_ms": round(sum(durations) / len(durations), 2) if durations else 0.0,
        "agent_metrics": per_agent,
        "retry_policy": "manual_only_until_agent_side_effects_are_idempotent",
    }
