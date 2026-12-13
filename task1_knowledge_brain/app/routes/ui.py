"""Server-rendered Jinja2 HTML UI routes (zero JavaScript/TypeScript inside Task 1)."""

from __future__ import annotations

import re
from html import escape
from markupsafe import Markup
from typing import Any
from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import TASK_ROOT
from app.db.database import open_db, utc_now_iso
from app.models.schemas import AskRequest, CustomDocumentRequest
from app.services.crawler import CrawlerService
from app.services.sync_scheduler import DailySyncScheduler


router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=str(TASK_ROOT / "app" / "templates"))


def safe_markdown(text: str) -> Markup:
    """Escape input first. Only emit fixed tags, never user-controlled attributes."""
    lines = []
    in_list = False
    for raw in text.splitlines():
        line = escape(raw)
        line = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", line)
        line = re.sub(r"(?<!\*)\*([^*]+)\*", r"<em>\1</em>", line)
        line = re.sub(r"`([^`]+)`", r"<code>\1</code>", line)
        item = re.match(r"^[-*] (.+)", line)
        if bool(item) != in_list:
            in_list = bool(item)
            lines.append("<ul>" if in_list else "</ul>")
        if item:
            lines.append(f"<li>{item[1]}</li>")
        elif re.match(r"^#{1,6} ", line):
            lines.append(f"<h4>{line.lstrip('# ')}</h4>")
        elif line:
            lines.append(f"<p>{line}</p>")
    if in_list:
        lines.append("</ul>")
    return Markup("".join(lines))


templates.env.filters["safe_markdown"] = safe_markdown


async def _common_context(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        cfg_cur = await conn.execute("SELECT key, value FROM brain_config")
        cfg = {str(r["key"]): str(r["value"]) for r in await cfg_cur.fetchall()}
        esc_cur = await conn.execute("SELECT COUNT(*) FROM expert_tasks WHERE status = 'OPEN'")
        esc_row = await esc_cur.fetchone()
        open_esc = int(esc_row[0]) if esc_row else 0
        return {
            "request": request,
            "company_name": cfg.get("company_name", "Brilliant Directories"),
            "product_name": cfg.get("product_name", "Knowledge Base"),
            "brain_config": cfg,
            "open_escalations": open_esc,
        }
    finally:
        await conn.close()


@router.get("/", response_class=HTMLResponse)
async def ui_chat_page(request: Request) -> HTMLResponse:
    ctx = await _common_context(request)
    ctx.update(
        {
            "page_title": "Ask the Brain",
            "active_nav": "chat",
            "question": "",
            "category": "",
            "answer_data": None,
            "flash_ok": request.query_params.get("ok"),
            "flash_err": request.query_params.get("err"),
        }
    )
    return templates.TemplateResponse(request, "chat.html", ctx)


@router.post("/ask", response_class=HTMLResponse)
async def ui_ask_submit(
    request: Request,
    question: str = Form(...),
    category: str = Form(""),
) -> HTMLResponse:
    settings = request.app.state.settings
    rag_service = request.app.state.rag_service
    ctx = await _common_context(request)
    answer_data = None
    flash_err = None

    conn = await open_db(settings.db_path)
    try:
        try:
            answer_data = await rag_service.ask(
                conn,
                AskRequest(
                    question=question,
                    caller_service="UI",
                    category=category.strip() or None,
                ),
            )
        except Exception as exc:
            flash_err = str(exc)
    finally:
        await conn.close()

    ctx = await _common_context(request)
    ctx.update(
        {
            "page_title": "Ask the Brain",
            "active_nav": "chat",
            "question": question,
            "category": category,
            "answer_data": answer_data,
            "flash_ok": None,
            "flash_err": flash_err,
        }
    )
    return templates.TemplateResponse(request, "chat.html", ctx)


@router.post("/teach")
async def ui_teach_in_chat(
    request: Request,
    question: str = Form(...),
    expert_answer: str = Form(...),
    answered_by: str = Form("Support Lead"),
    task_id: str = Form(""),
) -> RedirectResponse:
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    conn = await open_db(settings.db_path)
    try:
        tid = task_id.strip()
        if not tid:
            tid = await escalation_service.create_task(
                conn, question=question, caller_service="UI"
            )
        await escalation_service.resolve_task(
            conn,
            task_id=tid,
            expert_answer=expert_answer,
            answered_by=answered_by,
        )
    finally:
        await conn.close()
    return RedirectResponse(url="/?ok=Saved+to+Knowledge+Brain+memory", status_code=303)


@router.get("/escalations", response_class=HTMLResponse)
async def ui_escalations(request: Request) -> HTMLResponse:
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    ctx = await _common_context(request)
    conn = await open_db(settings.db_path)
    try:
        tasks = await escalation_service.list_tasks(conn, status="ALL")
    finally:
        await conn.close()

    ctx.update(
        {
            "page_title": "Expert Queue",
            "active_nav": "escalations",
            "tasks": tasks,
            "flash_ok": request.query_params.get("ok"),
            "flash_err": request.query_params.get("err"),
        }
    )
    return templates.TemplateResponse(request, "escalations.html", ctx)


@router.post("/escalations/{task_id}/resolve")
async def ui_resolve_escalation(
    task_id: str,
    request: Request,
    expert_answer: str = Form(...),
    answered_by: str = Form("Product Expert"),
) -> RedirectResponse:
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    conn = await open_db(settings.db_path)
    try:
        await escalation_service.resolve_task(
            conn, task_id=task_id, expert_answer=expert_answer, answered_by=answered_by
        )
    finally:
        await conn.close()
    return RedirectResponse(url="/escalations?ok=Expert+answer+indexed+into+memory", status_code=303)


@router.post("/escalations/{task_id}/undo")
async def ui_undo_escalation(task_id: str, request: Request) -> RedirectResponse:
    settings = request.app.state.settings
    escalation_service = request.app.state.escalation_service
    conn = await open_db(settings.db_path)
    try:
        await escalation_service.undo_task_knowledge(conn, task_id=task_id)
    finally:
        await conn.close()
    return RedirectResponse(url="/escalations?ok=Learned+knowledge+deactivated", status_code=303)


@router.get("/admin", response_class=HTMLResponse)
async def ui_admin(request: Request) -> HTMLResponse:
    settings = request.app.state.settings
    ctx = await _common_context(request)
    conn = await open_db(settings.db_path)
    try:
        async def _count(sql: str) -> int:
            c = await conn.execute(sql)
            r = await c.fetchone()
            return int(r[0]) if r else 0

        stats = {
            "active_articles": await _count("SELECT COUNT(*) FROM articles WHERE status = 'ACTIVE'"),
            "removed_articles": await _count("SELECT COUNT(*) FROM articles WHERE status = 'REMOVED'"),
            "active_chunks": await _count("SELECT COUNT(*) FROM article_chunks WHERE status = 'ACTIVE'"),
            "active_images": await _count("SELECT COUNT(*) FROM article_images WHERE status = 'ACTIVE' AND caption_json != '{}'"),
        }
        job_cur = await conn.execute(
            "SELECT j.*, (SELECT COUNT(*) FROM crawl_pages WHERE job_id=j.id AND status='FAILED') AS failed_count "
            "FROM crawl_jobs j ORDER BY (job_type='DAILY_SYNC' AND status='RUNNING') DESC, "
            "started_at DESC, j.rowid DESC LIMIT 10"
        )
        jobs = [dict(r) for r in await job_cur.fetchall()]
        met_cur = await conn.execute("SELECT COALESCE(SUM(cost_inr), 0) AS inr FROM llm_telemetry WHERE execution_mode='LIVE'")
        met_row = await met_cur.fetchone()
        metrics = {"total_cost_inr": float(met_row["inr"]) if met_row else 0.0}
    finally:
        await conn.close()

    ctx.update(
        {
            "page_title": "Sync & Sources",
            "active_nav": "admin",
            "stats": stats,
            "jobs": jobs,
            "sync_active": any(j["job_type"] == "DAILY_SYNC" and j["status"] == "RUNNING" for j in jobs),
            "metrics": metrics,
            "default_sitemap": settings.kb_sitemap_url,
            "flash_ok": request.query_params.get("ok"),
            "flash_err": request.query_params.get("err"),
        }
    )
    return templates.TemplateResponse(request, "admin.html", ctx)


@router.post("/admin/sync")
async def ui_trigger_sync(request: Request) -> RedirectResponse:
    manager: DailySyncScheduler = request.app.state.scheduler
    try:
        await manager.trigger()
    except ValueError:
        return RedirectResponse("/admin?err=Check+sitemap+or+refresh+sync+status", status_code=303)
    return RedirectResponse("/admin#sync", status_code=303)


@router.post("/admin/sync/{job_id}/cancel")
async def ui_cancel_sync(job_id: str, request: Request) -> RedirectResponse:
    manager: DailySyncScheduler = request.app.state.scheduler
    if not await manager.cancel(job_id):
        return RedirectResponse("/admin?err=Sync+no+longer+active+on+this+worker", status_code=303)
    return RedirectResponse("/admin#sync", status_code=303)


@router.post("/admin/crawl")
async def ui_trigger_sample_crawl(request: Request) -> RedirectResponse:
    settings = request.app.state.settings
    crawler = CrawlerService(
        settings, request.app.state.vector_store, vision_service=request.app.state.vision_service
    )
    conn = await open_db(settings.db_path)
    try:
        try:
            job = await crawler.run_full_crawl(conn, max_pages=10)
            msg = f"Crawl+{job.status}:+{job.processed_urls}/{job.total_urls}+pages"
            return RedirectResponse(url=f"/admin?ok={msg}", status_code=303)
        except Exception as exc:
            return RedirectResponse(url=f"/admin?err={str(exc)[:120]}", status_code=303)
    finally:
        await conn.close()


@router.post("/admin/documents")
async def ui_add_document(
    request: Request,
    title: str = Form(...),
    category: str = Form("Company Policies"),
    folder: str = Form("SOPs"),
    content: str = Form(...),
) -> RedirectResponse:
    settings = request.app.state.settings
    rag_service = request.app.state.rag_service
    conn = await open_db(settings.db_path)
    try:
        await rag_service.ingest_custom_document(
            conn,
            CustomDocumentRequest(title=title, category=category, folder=folder, content=content),
        )
    finally:
        await conn.close()
    return RedirectResponse(url="/admin?ok=Custom+document+indexed", status_code=303)


@router.post("/admin/config")
async def ui_update_config(
    request: Request,
    company_name: str = Form(...),
    product_name: str = Form(...),
    soul_instructions: str = Form(...),
    escalation_threshold: str = Form(...),
) -> RedirectResponse:
    settings = request.app.state.settings
    conn = await open_db(settings.db_path)
    try:
        now = utc_now_iso()
        for key, value in {
            "company_name": company_name.strip(),
            "product_name": product_name.strip(),
            "soul_instructions": soul_instructions.strip(),
            "escalation_threshold": escalation_threshold.strip(),
        }.items():
            await conn.execute(
                """
                INSERT INTO brain_config (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, now),
            )
        await conn.commit()
    finally:
        await conn.close()
    return RedirectResponse(url="/admin?ok=Brain+soul+updated", status_code=303)
