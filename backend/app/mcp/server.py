"""Minimal stateless MCP Streamable HTTP endpoint for PACTELLE.

The endpoint implements MCP JSON-RPC initialize, ping, tools/list and
 tools/call over authenticated HTTP POST. It intentionally exposes read-only
 tools in this milestone.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import decode_access_token
from app.models.user import User
from app.models.membership import OrganizationMembership
from app.models.contract import Contract
from app.models.document import ContractDocument
from app.models.contractual_obligation import ContractualObligation
from app.models.risk_finding import RiskFinding
from app.models.risk_event import RiskEvent
from app.models.review_request import ReviewRequest
from app.models.evidence_record import EvidenceRecord
from app.models.risk_finding_evidence import RiskFindingEvidence
from app.models.clause import ContractClause
from app.services.risk_explanation import explain_risk_finding
from app.services.risk_investigation import reconstruct_investigation
from app.services.cross_contract_comparator import compare_cross_contract_obligations

router = APIRouter(tags=["MCP"])

PROTOCOL_VERSION = "2025-03-26"

TOOLS = [
    {"name": "list_contracts", "description": "List contracts in an authorized PACTELLE organization.", "inputSchema": {"type": "object", "properties": {"organization_id": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, "required": ["organization_id"]}},
    {"name": "get_contract", "description": "Retrieve one contract and its document metadata. Does not expose stored file paths or file contents.", "inputSchema": {"type": "object", "properties": {"organization_id": {"type": "string"}, "contract_id": {"type": "string"}}, "required": ["organization_id", "contract_id"]}},
    {"name": "get_contract_obligations", "description": "Retrieve contractual obligations and source provenance for a contract.", "inputSchema": {"type": "object", "properties": {"organization_id": {"type": "string"}, "contract_id": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, "required": ["organization_id", "contract_id"]}},
    {"name": "get_risk_findings", "description": "List risk findings for a contract, including assessment status and evidence summary.", "inputSchema": {"type": "object", "properties": {"organization_id": {"type": "string"}, "contract_id": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, "required": ["organization_id", "contract_id"]}},
    {"name": "investigate_risk", "description": "Retrieve a risk explanation, evidence provenance, uncertainties and historical investigation timeline.", "inputSchema": {"type": "object", "properties": {"organization_id": {"type": "string"}, "risk_finding_id": {"type": "string"}}, "required": ["organization_id", "risk_finding_id"]}},
    {"name": "compare_contract_obligations", "description": "Compare normalized obligations across two or more contracts in the same organization. Variations are not legal conclusions.", "inputSchema": {"type": "object", "properties": {"organization_id": {"type": "string"}, "contract_ids": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 10}}, "required": ["organization_id", "contract_ids"]}},
    {"name": "get_pending_reviews", "description": "List pending human review requests in an authorized organization.", "inputSchema": {"type": "object", "properties": {"organization_id": {"type": "string"}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}, "required": ["organization_id"]}},
]


for _tool_definition in TOOLS:
    _tool_definition["outputSchema"] = {"type": "object"}


def _json(value: Any):
    if isinstance(value, (UUID, date, datetime)):
        return value.isoformat() if isinstance(value, (date, datetime)) else str(value)
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    return value


def _authenticate(request: Request, db: Session) -> User | None:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        return None
    try:
        payload = decode_access_token(header.split(" ", 1)[1].strip())
        user_id = UUID(payload["sub"])
    except Exception:
        return None
    user = db.query(User).filter(User.id == user_id).first()
    return user if user is not None and user.is_active else None


def _authorized_org(db: Session, user: User, org_id: str) -> UUID | None:
    try:
        parsed = UUID(org_id)
    except (TypeError, ValueError):
        return None
    membership = db.query(OrganizationMembership).filter(
        OrganizationMembership.organization_id == parsed,
        OrganizationMembership.user_id == user.id,
    ).first()
    return parsed if membership is not None else None


def _tool_error(message: str):
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _run_tool(name: str, args: dict, db: Session, user: User):
    org_id = _authorized_org(db, user, args.get("organization_id"))
    if org_id is None:
        return _tool_error("Organization is unavailable or access is not authorized.")
    limit = args.get("limit", 50)
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
        return _tool_error("limit must be an integer between 1 and 100.")

    if name == "list_contracts":
        rows = db.query(Contract).filter(Contract.organization_id == org_id).order_by(Contract.created_at.desc()).limit(limit).all()
        result = [{"contract_id": str(x.id), "title": x.title, "contract_type": x.contract_type, "status": x.status, "effective_date": _json(x.effective_date), "expiration_date": _json(x.expiration_date), "created_at": _json(x.created_at)} for x in rows]
        return {"content": [{"type": "text", "text": __import__("json").dumps(result)}], "structuredContent": {"contracts": result}}

    if name == "get_contract":
        try: contract_id = UUID(args.get("contract_id", ""))
        except (TypeError, ValueError): return _tool_error("contract_id must be a valid UUID.")
        contract = db.query(Contract).filter(Contract.id == contract_id, Contract.organization_id == org_id).first()
        if contract is None: return _tool_error("Contract not found in this organization.")
        docs = db.query(ContractDocument).filter(ContractDocument.contract_id == contract.id).order_by(ContractDocument.created_at.desc()).all()
        result = {"contract_id": str(contract.id), "organization_id": str(org_id), "title": contract.title, "contract_type": contract.contract_type, "status": contract.status, "effective_date": _json(contract.effective_date), "expiration_date": _json(contract.expiration_date), "created_at": _json(contract.created_at), "documents": [{"document_id": str(d.id), "filename": d.original_filename, "file_type": d.file_type, "file_size": d.file_size, "processing_status": d.processing_status, "created_at": _json(d.created_at)} for d in docs]}
        return {"content": [{"type": "text", "text": __import__("json").dumps(result)}], "structuredContent": result}

    if name == "get_contract_obligations":
        try: contract_id = UUID(args.get("contract_id", ""))
        except (TypeError, ValueError): return _tool_error("contract_id must be a valid UUID.")
        rows = db.query(ContractualObligation).filter(ContractualObligation.organization_id == org_id, ContractualObligation.contract_id == contract_id).order_by(ContractualObligation.due_date.asc().nullslast(), ContractualObligation.created_at.desc()).limit(limit).all()
        result = []
        for x in rows:
            ev = db.query(EvidenceRecord).filter(EvidenceRecord.id == x.evidence_record_id).first()
            doc = db.query(ContractDocument).filter(ContractDocument.id == ev.document_id).first() if ev else None
            clause = db.query(ContractClause).filter(ContractClause.id == ev.clause_id).first() if ev else None
            result.append({"obligation_id": str(x.id), "contract_id": str(x.contract_id), "obligation_type": x.obligation_type, "obligation_family": x.obligation_family, "description": x.description, "claim": x.claim, "original_text": x.original_text, "duration": x.duration, "verification_status": x.verification_status, "confidence": x.confidence, "due_date": _json(x.due_date), "status": x.status, "source": {"evidence_id": str(ev.id) if ev else None, "evidence_text": ev.evidence_text if ev else None, "document_id": str(doc.id) if doc else None, "document_name": doc.original_filename if doc else None, "clause_id": str(clause.id) if clause else None, "clause_number": clause.clause_number if clause else None, "page_number": ev.page_number if ev else None, "char_start": ev.char_start if ev else None, "char_end": ev.char_end if ev else None}})
        return {"content": [{"type": "text", "text": __import__("json").dumps(result)}], "structuredContent": {"obligations": result}}

    if name == "get_risk_findings":
        try: contract_id = UUID(args.get("contract_id", ""))
        except (TypeError, ValueError): return _tool_error("contract_id must be a valid UUID.")
        contract = db.query(Contract).filter(Contract.id == contract_id, Contract.organization_id == org_id).first()
        if contract is None: return _tool_error("Contract not found in this organization.")
        rows = db.query(RiskFinding).filter(RiskFinding.contract_id == contract_id).order_by(RiskFinding.created_at.desc()).limit(limit).all()
        result = [{"risk_finding_id": str(x.id), "risk_type": x.risk_type, "title": x.title, "description": x.description, "severity": x.severity, "status": x.status, "assessment_status": x.assessment_status, "deadline_date": _json(x.deadline_date), "confidence": x.confidence, "created_at": _json(x.created_at)} for x in rows]
        return {"content": [{"type": "text", "text": __import__("json").dumps(result)}], "structuredContent": {"risk_findings": result}}

    if name == "investigate_risk":
        try: finding_id = UUID(args.get("risk_finding_id", ""))
        except (TypeError, ValueError): return _tool_error("risk_finding_id must be a valid UUID.")
        finding = db.query(RiskFinding).join(Contract, Contract.id == RiskFinding.contract_id).options(joinedload(RiskFinding.evidence_links).joinedload(RiskFindingEvidence.evidence_record).joinedload(EvidenceRecord.document), joinedload(RiskFinding.evidence_links).joinedload(RiskFindingEvidence.evidence_record).joinedload(EvidenceRecord.clause)).filter(RiskFinding.id == finding_id, Contract.organization_id == org_id).first()
        if finding is None: return _tool_error("Risk finding not found in this organization.")
        events = db.query(RiskEvent).filter(RiskEvent.risk_finding_id == finding.id, RiskEvent.contract_id == finding.contract_id).order_by(RiskEvent.created_at.asc()).all()
        result = {"explanation": explain_risk_finding(finding), "investigation": reconstruct_investigation(finding, events), "legal_conclusion": False, "human_review_required": True}
        return {"content": [{"type": "text", "text": __import__("json").dumps(_json(result))}], "structuredContent": _json(result)}

    if name == "compare_contract_obligations":
        raw_ids = args.get("contract_ids")
        if not isinstance(raw_ids, list) or not 2 <= len(raw_ids) <= 10: return _tool_error("contract_ids must contain between 2 and 10 contract UUIDs.")
        try: ids = list(dict.fromkeys(UUID(x) for x in raw_ids))
        except (TypeError, ValueError): return _tool_error("Every contract_id must be a valid UUID.")
        if len(ids) < 2: return _tool_error("At least two distinct contract IDs are required.")
        contracts = db.query(Contract).filter(Contract.organization_id == org_id, Contract.id.in_(ids)).all()
        if len(contracts) != len(ids): return _tool_error("One or more contracts are unavailable in this organization.")
        rows = db.query(ContractualObligation).filter(ContractualObligation.organization_id == org_id, ContractualObligation.contract_id.in_(ids)).all()
        obligations = []
        for x in rows:
            ev = db.query(EvidenceRecord).filter(EvidenceRecord.id == x.evidence_record_id).first()
            obligations.append({"contract_id": str(x.contract_id), "contract_title": next((c.title for c in contracts if c.id == x.contract_id), None), "obligation_type": x.obligation_type, "obligation_family": x.obligation_family, "claim": x.claim, "original_text": x.original_text, "duration": x.duration, "verification_status": x.verification_status, "analysis_eligible": bool(ev and ev.is_current and ev.verification_status == "verified"), "evidence_id": str(ev.id) if ev else None, "liability_attributes": (x.duration or {}).get("liability_attributes") if isinstance(x.duration, dict) else None, "provenance": {"document_id": str(ev.document_id) if ev else None, "clause_id": str(ev.clause_id) if ev else None, "page_number": ev.page_number if ev else None, "char_start": ev.char_start if ev else None, "char_end": ev.char_end if ev else None}})
        result = compare_cross_contract_obligations(obligations)
        result["legal_conflict_established"] = False
        result["human_review_required"] = any(c.get("requires_review") for c in result["comparisons"])
        return {"content": [{"type": "text", "text": __import__("json").dumps(_json(result))}], "structuredContent": _json(result)}

    if name == "get_pending_reviews":
        rows = db.query(ReviewRequest).filter(ReviewRequest.organization_id == org_id, ReviewRequest.status.in_(["pending", "clarification_requested"])).order_by(ReviewRequest.created_at.asc()).limit(limit).all()
        result = [{"review_id": str(x.id), "review_type": x.review_type, "subject_type": x.subject_type, "subject_id": str(x.subject_id) if x.subject_id else None, "status": x.status, "reason": x.reason, "proposed_interpretation": x.proposed_interpretation, "evidence_snapshot": x.evidence_snapshot, "created_at": _json(x.created_at)} for x in rows]
        return {"content": [{"type": "text", "text": __import__("json").dumps(_json(result))}], "structuredContent": _json({"pending_reviews": result})}

    return _tool_error(f"Unknown tool: {name}")


@router.post("/mcp")
async def mcp_endpoint(request: Request, db: Session = Depends(get_db)):
    user = _authenticate(request, db)
    if user is None:
        return JSONResponse(status_code=401, content={"jsonrpc": "2.0", "error": {"code": -32001, "message": "Unauthorized"}, "id": None}, headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "error": {"code": -32700, "message": "Parse error"}, "id": None})
    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0" or not isinstance(payload.get("method"), str):
        return JSONResponse(status_code=400, content={"jsonrpc": "2.0", "error": {"code": -32600, "message": "Invalid Request"}, "id": payload.get("id") if isinstance(payload, dict) else None})
    method, request_id = payload["method"], payload.get("id")
    if method == "notifications/initialized" or method.startswith("notifications/"):
        return Response(status_code=202)
    if method == "initialize":
        result = {"protocolVersion": PROTOCOL_VERSION, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": "pactelle-mcp", "version": "1.0.0"}, "instructions": "PACTELLE tools are read-only. Supply organization_id for every tool call. Evidence verification state and provenance are preserved; comparisons are not legal conclusions and consequential decisions require human review."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = payload.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            tool_result = _tool_error("Tool arguments must be an object.")
        elif name not in {tool["name"] for tool in TOOLS}:
            tool_result = _tool_error("Unknown tool.")
        else:
            try:
                tool_result = _run_tool(name, args, db, user)
            except Exception:
                db.rollback()
                tool_result = _tool_error("Tool execution failed. No data was changed.")
        result = tool_result
    else:
        return JSONResponse(status_code=200, content={"jsonrpc": "2.0", "error": {"code": -32601, "message": "Method not found"}, "id": request_id})
    if request_id is None:
        return Response(status_code=202)
    return JSONResponse(content={"jsonrpc": "2.0", "result": _json(result), "id": request_id}, headers={"MCP-Protocol-Version": PROTOCOL_VERSION})
