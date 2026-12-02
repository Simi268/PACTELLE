from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.agents.contracts import ExecutionStatus
from app.agents.state import AgentState
from app.models.agent_execution import AgentExecution
from app.models.contract import Contract
from app.models.document import ContractDocument
from app.models.evidence_record import EvidenceRecord
from app.models.membership import OrganizationMembership
from app.models.review_request import ReviewRequest, ReviewRequestAudit


class ReviewRequestNotFoundError(Exception):
    pass


class ReviewRequestValidationError(Exception):
    pass


class ReviewRequestPermissionError(Exception):
    pass


REQUIRED_PROVENANCE_CHECKS = {
    "document_exists",
    "clause_exists",
    "document_matches",
    "page_matches",
    "offsets_valid",
    "source_text_matches",
}


def _evidence_snapshot(
    db: Session,
    organization_id: UUID,
    evidence_ids: list[UUID],
) -> list[dict]:
    if not evidence_ids:
        return []

    rows = (
        db.query(EvidenceRecord, ContractDocument, Contract)
        .join(
            ContractDocument,
            ContractDocument.id == EvidenceRecord.document_id,
        )
        .join(
            Contract,
            Contract.id == ContractDocument.contract_id,
        )
        .filter(
            EvidenceRecord.id.in_(evidence_ids),
            Contract.organization_id == organization_id,
        )
        .all()
    )

    by_id = {
        evidence.id: (evidence, document, contract)
        for evidence, document, contract in rows
    }

    missing = set(evidence_ids) - set(by_id)

    if missing:
        raise ReviewRequestValidationError(
            "One or more evidence records are unavailable in this organization."
        )

    snapshots = []

    for evidence_id in evidence_ids:
        evidence, document, contract = by_id[evidence_id]

        snapshots.append(
            {
                "evidence_record_id": str(evidence.id),
                "contract_id": str(contract.id),
                "document_id": str(document.id),
                "document_name": document.original_filename,
                "clause_id": str(evidence.clause_id),
                "claim": evidence.claim,
                "evidence_text": evidence.evidence_text,
                "page_number": evidence.page_number,
                "char_start": evidence.char_start,
                "char_end": evidence.char_end,
                "verification_status_at_request": (
                    evidence.verification_status
                ),
                "is_current_at_request": evidence.is_current,
                "captured_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    return snapshots


def create_review_request(
    db: Session,
    *,
    organization_id: UUID,
    requested_by_user_id: UUID,
    review_type: str,
    reason: str,
    evidence_record_ids: list[UUID],
    execution_id: UUID | None = None,
    subject_type: str | None = None,
    subject_id: UUID | None = None,
    proposed_interpretation: str | None = None,
    assigned_to_user_id: UUID | None = None,
    verification_diagnostics: dict | None = None,
) -> ReviewRequest:

    evidence_snapshot = _evidence_snapshot(
        db,
        organization_id,
        evidence_record_ids,
    )

    diagnostics_by_id = verification_diagnostics or {}

    for item in evidence_snapshot:
        diagnostics = diagnostics_by_id.get(
            item["evidence_record_id"]
        )

        if diagnostics is not None:
            item["verification_diagnostics"] = diagnostics

    if assigned_to_user_id is not None:
        assignee = (
            db.query(OrganizationMembership)
            .filter(
                OrganizationMembership.organization_id == organization_id,
                OrganizationMembership.user_id == assigned_to_user_id,
            )
            .first()
        )

        if assignee is None or assignee.role not in {"owner", "admin"}:
            raise ReviewRequestValidationError(
                "Assigned reviewer must be an owner or admin in this organization."
            )

    review = ReviewRequest(
        organization_id=organization_id,
        execution_id=execution_id,
        review_type=review_type,
        subject_type=subject_type,
        subject_id=subject_id,
        status="pending",
        reason=reason,
        proposed_interpretation=proposed_interpretation,
        evidence_snapshot=evidence_snapshot,
        requested_by_user_id=requested_by_user_id,
        assigned_to_user_id=assigned_to_user_id,
    )

    db.add(review)
    db.flush()

    db.add(
        ReviewRequestAudit(
            review_request_id=review.id,
            actor_user_id=requested_by_user_id,
            event_type="created",
            previous_status=None,
            new_status="pending",
            comment=reason,
        )
    )

    db.commit()
    db.refresh(review)

    return review


def list_review_requests(
    db: Session,
    organization_id: UUID,
    *,
    status: str | None = None,
    assigned_to_user_id: UUID | None = None,
    offset: int = 0,
    limit: int = 50,
) -> tuple[list[ReviewRequest], int]:

    query = db.query(ReviewRequest).filter(
        ReviewRequest.organization_id == organization_id
    )

    if status:
        query = query.filter(
            ReviewRequest.status == status
        )

    if assigned_to_user_id:
        query = query.filter(
            ReviewRequest.assigned_to_user_id == assigned_to_user_id
        )

    total = query.count()

    items = (
        query
        .order_by(ReviewRequest.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return items, total


def get_review_request(
    db: Session,
    organization_id: UUID,
    review_id: UUID,
) -> ReviewRequest:

    review = (
        db.query(ReviewRequest)
        .filter(
            ReviewRequest.id == review_id,
            ReviewRequest.organization_id == organization_id,
        )
        .first()
    )

    if review is None:
        raise ReviewRequestNotFoundError(
            "Review request not found."
        )

    return review


def _approve_evidence_snapshot(
    db: Session,
    *,
    review: ReviewRequest,
    organization_id: UUID,
) -> None:
    """
    Approve only evidence whose recorded provenance checks all passed.

    The Supervisor still reruns the Verification Agent after resume.
    This transaction records human approval; it does not bypass the gate.
    """

    snapshot = review.evidence_snapshot

    if not isinstance(snapshot, list) or not snapshot:
        raise ReviewRequestValidationError(
            "This evidence review has no evidence snapshot to approve."
        )

    evidence_ids: list[UUID] = []
    snapshot_by_id: dict[UUID, dict] = {}

    for item in snapshot:

        if not isinstance(item, dict):
            raise ReviewRequestValidationError(
                "The evidence snapshot is malformed; approval was not applied."
            )

        raw_id = item.get("evidence_record_id")

        try:
            evidence_id = UUID(str(raw_id))
        except (TypeError, ValueError, AttributeError) as exc:
            raise ReviewRequestValidationError(
                "The evidence snapshot contains an invalid evidence identifier."
            ) from exc

        diagnostics = item.get("verification_diagnostics")

        if not isinstance(diagnostics, dict):
            raise ReviewRequestValidationError(
                "Provenance diagnostics are missing. "
                "Re-run the analysis before approving this evidence."
            )

        checks = diagnostics.get("checks")

        if not isinstance(checks, dict):
            raise ReviewRequestValidationError(
                "Provenance checks are missing or malformed. "
                "Evidence cannot be approved."
            )

        missing_checks = REQUIRED_PROVENANCE_CHECKS - set(checks)

        failed_checks = {
            name
            for name in REQUIRED_PROVENANCE_CHECKS
            if checks.get(name) is not True
        }

        if missing_checks or failed_checks:
            problems = sorted(missing_checks | failed_checks)

            raise ReviewRequestValidationError(
                "Evidence failed provenance validation and cannot be approved: "
                + ", ".join(problems)
            )

        if diagnostics.get("outcome") not in {"unverified", "verified"}:
            raise ReviewRequestValidationError(
                "Evidence has an invalid verification outcome and cannot be approved."
            )

        if item.get("is_current_at_request") is not True:
            raise ReviewRequestValidationError(
                "Evidence was not current when this review was created. "
                "Re-run the analysis."
            )

        evidence_ids.append(evidence_id)
        snapshot_by_id[evidence_id] = item

    if len(set(evidence_ids)) != len(evidence_ids):
        raise ReviewRequestValidationError(
            "The evidence snapshot contains duplicate identifiers."
        )

    rows = (
        db.query(EvidenceRecord, ContractDocument, Contract)
        .join(
            ContractDocument,
            ContractDocument.id == EvidenceRecord.document_id,
        )
        .join(
            Contract,
            Contract.id == ContractDocument.contract_id,
        )
        .filter(
            EvidenceRecord.id.in_(evidence_ids),
            Contract.organization_id == organization_id,
        )
        .with_for_update()
        .all()
    )

    current_by_id = {
        evidence.id: (evidence, document, contract)
        for evidence, document, contract in rows
    }

    if set(current_by_id) != set(evidence_ids):
        raise ReviewRequestValidationError(
            "One or more evidence records are no longer available "
            "in this organization."
        )

    # Ensure source pointers have not changed since review creation.
    for evidence_id in evidence_ids:

        evidence, document, contract = current_by_id[evidence_id]
        item = snapshot_by_id[evidence_id]

        if evidence.is_current is not True:
            raise ReviewRequestValidationError(
                "An evidence record is no longer current. "
                "Re-run the analysis."
            )

        source_changed = (
            str(evidence.document_id) != str(item.get("document_id"))
            or str(evidence.clause_id) != str(item.get("clause_id"))
            or str(document.id) != str(item.get("document_id"))
            or str(contract.id) != str(item.get("contract_id"))
            or evidence.page_number != item.get("page_number")
            or evidence.char_start != item.get("char_start")
            or evidence.char_end != item.get("char_end")
            or evidence.evidence_text != item.get("evidence_text")
        )

        if source_changed:
            raise ReviewRequestValidationError(
                "Evidence source details changed after this review was created. "
                "Re-run the analysis."
            )

        if evidence.verification_status == "rejected":
            raise ReviewRequestValidationError(
                "Rejected evidence cannot be approved through this review."
            )

    # All evidence has passed validation. Apply the approval.
    for evidence_id in evidence_ids:
        evidence, _, _ = current_by_id[evidence_id]
        evidence.verification_status = "verified"


def decide_review_request(
    db: Session,
    *,
    organization_id: UUID,
    review_id: UUID,
    actor_user_id: UUID,
    decision: str,
    comment: str,
) -> ReviewRequest:

    if decision not in {
        "approved",
        "rejected",
        "clarification_requested",
    }:
        raise ReviewRequestValidationError(
            "Invalid review decision."
        )

    review = (
        db.query(ReviewRequest)
        .filter(
            ReviewRequest.id == review_id,
            ReviewRequest.organization_id == organization_id,
        )
        .with_for_update()
        .first()
    )

    if review is None:
        raise ReviewRequestNotFoundError(
            "Review request not found."
        )

    if review.status not in {
        "pending",
        "clarification_requested",
    }:
        raise ReviewRequestValidationError(
            "This review request has already been resolved."
        )

    if (
        review.assigned_to_user_id is not None
        and review.assigned_to_user_id != actor_user_id
    ):
        raise ReviewRequestPermissionError(
            "This review request is assigned to another reviewer."
        )

    # Evidence-verification approvals must pass all provenance checks.
    if (
        decision == "approved"
        and review.review_type == "evidence_verification"
    ):
        _approve_evidence_snapshot(
            db,
            review=review,
            organization_id=organization_id,
        )

    previous_status = review.status
    now = datetime.now(timezone.utc)

    review.status = decision
    review.decided_by_user_id = actor_user_id
    review.decision_comment = comment

    review.decided_at = (
        now
        if decision in {"approved", "rejected"}
        else None
    )

    # Rejection is terminal for the linked workflow.
    # Approval leaves execution suspended until explicit resume.
    # Clarification also leaves execution suspended.
    if decision == "rejected" and review.execution_id is not None:

        execution = (
            db.query(AgentExecution)
            .filter(
                AgentExecution.execution_id == review.execution_id,
                AgentExecution.organization_id == organization_id,
                AgentExecution.review_request_id == review.id,
            )
            .with_for_update()
            .first()
        )

        if execution is not None:

            if execution.status != ExecutionStatus.REVIEW_REQUIRED.value:
                raise ReviewRequestValidationError(
                    "The linked execution is no longer waiting for this review."
                )

            state = AgentState.model_validate(
                execution.state_snapshot
            )

            state.status = ExecutionStatus.CANCELLED
            state.current_agent = None
            state.completed_at = now

            execution.status = ExecutionStatus.CANCELLED.value
            execution.state_snapshot = state.model_dump(mode="json")
            execution.completed_at = now
            execution.version += 1
            execution.updated_at = now

    db.add(
        ReviewRequestAudit(
            review_request_id=review.id,
            actor_user_id=actor_user_id,
            event_type=decision,
            previous_status=previous_status,
            new_status=decision,
            comment=comment,
        )
    )

    db.commit()
    db.refresh(review)

    return review