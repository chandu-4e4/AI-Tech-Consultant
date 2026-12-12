"""Human expert escalation queue and undoable learned-memory endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.db.database import open_db
from app.models.schemas import (
    ApiResponse,
    EscalationCreateRequest,
    EscalationResolveRequest,
    EscalationTaskItem,
)


router = APIRouter(prefix="/api/v1/escalations", tags=["escalations"])


@router.get("", response_model=ApiResponse[list[EscalationTaskItem]])
async def list_escalations(
    request: Request,
    status: str = Query(default="ALL", pattern="^(OPEN|RESOLVED|DISMISSED|ALL)$"),
) -> ApiResponse[list[EscalationTaskItem]]:
    """List human expert escalation tasks."""
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    conn = await open_db(settings.db_path)
    try:
        items = await escalation_service.list_tasks(conn, status=status)
        return ApiResponse[list[EscalationTaskItem]](
            success=True,
            message=f"Retrieved {len(items)} escalation task(s).",
            data=items,
        )
    finally:
        await conn.close()


@router.post("", response_model=ApiResponse[dict[str, str]])
async def create_escalation(
    payload: EscalationCreateRequest,
    request: Request,
) -> ApiResponse[dict[str, str]]:
    """Create a manual escalation task for a human expert."""
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    conn = await open_db(settings.db_path)
    try:
        task_id = await escalation_service.create_task(
            conn,
            question=payload.question,
            caller_service=payload.caller_service,
            context={"note": payload.note} if payload.note else None,
        )
        return ApiResponse[dict[str, str]](
            success=True,
            message="Escalation task created.",
            data={"task_id": task_id},
        )
    finally:
        await conn.close()


@router.post("/{task_id}/resolve", response_model=ApiResponse[EscalationTaskItem])
async def resolve_escalation(
    task_id: str,
    payload: EscalationResolveRequest,
    request: Request,
) -> ApiResponse[EscalationTaskItem]:
    """Resolve an escalation with an expert answer and embed it into active memory."""
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    conn = await open_db(settings.db_path)
    try:
        try:
            updated = await escalation_service.resolve_task(
                conn,
                task_id=task_id,
                expert_answer=payload.expert_answer,
                answered_by=payload.answered_by,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ApiResponse[EscalationTaskItem](
            success=True,
            message="Expert answer saved and indexed into memory.",
            data=updated,
        )
    finally:
        await conn.close()


@router.post("/{task_id}/undo", response_model=ApiResponse[EscalationTaskItem])
async def undo_escalation_knowledge(
    task_id: str,
    request: Request,
) -> ApiResponse[EscalationTaskItem]:
    """Deactivate learned expert knowledge for a task and remove it from retrieval."""
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    conn = await open_db(settings.db_path)
    try:
        try:
            updated = await escalation_service.undo_task_knowledge(conn, task_id=task_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ApiResponse[EscalationTaskItem](
            success=True,
            message="Learned knowledge deactivated and removed from search.",
            data=updated,
        )
    finally:
        await conn.close()
