"""Human expert escalation queue and undoable self-evolving memory service."""

from __future__ import annotations

import json
import uuid
import aiosqlite

from app.db.database import utc_now_iso
from app.db.vector_store import ChunkInput, HybridVectorStore
from app.models.schemas import EscalationTaskItem


class EscalationService:
    """Manages unanswered-question escalations and learned expert knowledge."""

    def __init__(self, vector_store: HybridVectorStore) -> None:
        self._vector_store = vector_store

    async def create_task(
        self,
        conn: aiosqlite.Connection,
        *,
        question: str,
        caller_service: str = "API",
        context: dict[str, object] | None = None,
    ) -> str:
        """Create an OPEN human-expert task (or reuse an existing identical OPEN task)."""
        cur = await conn.execute(
            "SELECT id FROM expert_tasks WHERE LOWER(question) = LOWER(?) AND status = 'OPEN' LIMIT 1",
            (question.strip(),),
        )
        existing = await cur.fetchone()
        if existing is not None:
            return str(existing["id"])

        count_cur = await conn.execute("SELECT COUNT(*) FROM expert_tasks")
        count_row = await count_cur.fetchone()
        seq = (int(count_row[0]) if count_row else 0) + 1
        task_id = f"EXP-2026-{seq:04d}-{uuid.uuid4().hex[:4]}"
        await conn.execute(
            """
            INSERT INTO expert_tasks (
                id, question, caller_service, context_json, status, created_at
            ) VALUES (?, ?, ?, ?, 'OPEN', ?)
            """,
            (
                task_id,
                question.strip(),
                caller_service,
                json.dumps(context) if context else None,
                utc_now_iso(),
            ),
        )
        await conn.commit()
        return task_id

    async def list_tasks(
        self,
        conn: aiosqlite.Connection,
        status: str = "ALL",
    ) -> list[EscalationTaskItem]:
        """List escalation tasks with their active learned-knowledge state."""
        where_sql = ""
        params: list[str] = []
        if status != "ALL":
            where_sql = "WHERE t.status = ?"
            params.append(status)

        cur = await conn.execute(
            f"""
            SELECT t.*, k.id AS knowledge_id, k.is_active AS knowledge_active
            FROM expert_tasks t
            LEFT JOIN expert_knowledge k
              ON k.task_id = t.id
             AND k.version = (SELECT MAX(k2.version) FROM expert_knowledge k2 WHERE k2.task_id = t.id)
            {where_sql}
            ORDER BY t.created_at DESC
            """,
            params,
        )
        rows = await cur.fetchall()
        return [
            EscalationTaskItem(
                id=str(r["id"]),
                question=str(r["question"]),
                caller_service=r["caller_service"],
                context_json=r["context_json"],
                status=r["status"],
                expert_answer=r["expert_answer"],
                answered_by=r["answered_by"],
                created_at=str(r["created_at"]),
                resolved_at=r["resolved_at"],
                knowledge_id=str(r["knowledge_id"]) if r["knowledge_id"] else None,
                knowledge_active=bool(r["knowledge_active"]) if r["knowledge_active"] is not None else False,
            )
            for r in rows
        ]

    async def resolve_task(
        self,
        conn: aiosqlite.Connection,
        *,
        task_id: str,
        expert_answer: str,
        answered_by: str = "Human Expert",
    ) -> EscalationTaskItem:
        """Mark escalation RESOLVED, save versioned expert_knowledge, and index into retrieval."""
        cur = await conn.execute("SELECT * FROM expert_tasks WHERE id = ?", (task_id,))
        row = await cur.fetchone()
        if row is None:
            raise KeyError(f"Escalation task not found: {task_id}")

        now = utc_now_iso()
        await conn.execute(
            """
            UPDATE expert_tasks
            SET status = 'RESOLVED', expert_answer = ?, answered_by = ?, resolved_at = ?
            WHERE id = ?
            """,
            (expert_answer.strip(), answered_by.strip(), now, task_id),
        )

        # Deactivate any prior knowledge versions for this task before inserting new version
        ver_cur = await conn.execute(
            "SELECT COALESCE(MAX(version), 0) FROM expert_knowledge WHERE task_id = ?",
            (task_id,),
        )
        ver_row = await ver_cur.fetchone()
        next_version = (int(ver_row[0]) if ver_row else 0) + 1

        old_cur = await conn.execute(
            "SELECT id FROM expert_knowledge WHERE task_id = ? AND is_active = 1",
            (task_id,),
        )
        for old_row in await old_cur.fetchall():
            await self._vector_store.purge_expert_chunk(conn, str(old_row["id"]))
        await conn.execute(
            "UPDATE expert_knowledge SET is_active = 0, deactivated_at = ? WHERE task_id = ? AND is_active = 1",
            (now, task_id),
        )

        knowledge_id = str(uuid.uuid4())
        question_text = str(row["question"])
        await conn.execute(
            """
            INSERT INTO expert_knowledge (
                id, task_id, question, answer, version, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (knowledge_id, task_id, question_text, expert_answer.strip(), next_version, now),
        )

        chunk = ChunkInput(
            chunk_id=f"exp:{knowledge_id}",
            source_kind="EXPERT_KNOWLEDGE",
            article_id=None,
            expert_knowledge_id=knowledge_id,
            chunk_index=0,
            title=f"Verified Expert Answer: {question_text[:80]}",
            url=None,
            category="Expert Knowledge",
            folder=answered_by.strip(),
            content=f"Question: {question_text}\nVerified Answer: {expert_answer.strip()}",
            image_urls=[],
        )
        await self._vector_store.upsert_expert_chunk(conn, chunk)
        await conn.commit()

        tasks = await self.list_tasks(conn, status="ALL")
        for t in tasks:
            if t.id == task_id:
                return t
        raise RuntimeError("Failed to reload resolved task")

    async def undo_task_knowledge(
        self,
        conn: aiosqlite.Connection,
        *,
        task_id: str,
    ) -> EscalationTaskItem:
        """Deactivate learned expert knowledge for a task and remove it from retrieval."""
        cur = await conn.execute("SELECT * FROM expert_tasks WHERE id = ?", (task_id,))
        if await cur.fetchone() is None:
            raise KeyError(f"Escalation task not found: {task_id}")

        now = utc_now_iso()
        k_cur = await conn.execute(
            "SELECT id FROM expert_knowledge WHERE task_id = ? AND is_active = 1",
            (task_id,),
        )
        for k_row in await k_cur.fetchall():
            await self._vector_store.purge_expert_chunk(conn, str(k_row["id"]))

        await conn.execute(
            "UPDATE expert_knowledge SET is_active = 0, deactivated_at = ? WHERE task_id = ? AND is_active = 1",
            (now, task_id),
        )
        await conn.execute(
            "UPDATE expert_tasks SET status = 'OPEN', resolved_at = NULL WHERE id = ?",
            (task_id,),
        )
        await conn.commit()

        tasks = await self.list_tasks(conn, status="ALL")
        for t in tasks:
            if t.id == task_id:
                return t
        raise RuntimeError("Failed to reload undone task")
