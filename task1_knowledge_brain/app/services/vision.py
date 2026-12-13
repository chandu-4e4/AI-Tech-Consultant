"""Multimodal screenshot downloader, deduplicator, and Claude Vision captioner."""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Awaitable, Callable
from urllib.parse import urlparse
import aiosqlite

from app.config import Settings
from app.db.database import utc_now_iso
from app.db.vector_store import ChunkInput
from app.models.schemas import ImageCaptionOutput
from app.services.llm_router import ClaudeRouter
from app.services.prompt_loader import load_prompt


MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB safety limit
ALLOWED_MIME_TYPES: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


@dataclass(frozen=True)
class CaptionedImage:
    """Processed screenshot ready for DB storage and vector/FTS5 indexing."""

    image_id: str
    image_url: str
    image_hash: str
    local_path: str
    alt_text: str
    caption: ImageCaptionOutput
    prompt_version: str


def _infer_media_type(content_type: str | None, url: str) -> str:
    if content_type:
        ct = content_type.split(";", 1)[0].strip().lower()
        if ct in ALLOWED_MIME_TYPES:
            return "image/jpeg" if ct == "image/jpg" else ct
    path_lower = urlparse(url).path.lower()
    if path_lower.endswith(".png"):
        return "image/png"
    if path_lower.endswith(".webp"):
        return "image/webp"
    if path_lower.endswith(".gif"):
        return "image/gif"
    return "image/jpeg"


class VisionService:
    """Downloads article screenshots politely and captions them via Claude Vision."""

    def __init__(self, settings: Settings, router: ClaudeRouter) -> None:
        self._settings = settings
        self._router = router

    async def process_article_images(
        self,
        conn: aiosqlite.Connection,
        *,
        article_id: str,
        article_title: str,
        category: str,
        folder: str,
        image_items: list[tuple[str, str]],
        fetch_bytes_fn: Callable[[str], Awaitable[tuple[bytes, str | None]]],
        model_override: str | None = None,
    ) -> list[CaptionedImage]:
        """Download, deduplicate, and caption screenshots for an article."""
        if not image_items:
            return []

        prompt = load_prompt("vision_caption", "v1")
        self._settings.images_dir.mkdir(parents=True, exist_ok=True)
        results: list[CaptionedImage] = []

        version = ("mock:" if self._settings.offline_mock_mode else "live:") + prompt.version
        for img_url, alt_text in image_items:
            raw_bytes, content_type = await fetch_bytes_fn(img_url)

            if not raw_bytes or len(raw_bytes) > MAX_IMAGE_BYTES:
                raise ValueError("Empty or oversized image")

            media_type = _infer_media_type(content_type, img_url)
            ext = ALLOWED_MIME_TYPES.get(media_type, ".png")
            image_hash = hashlib.sha256(raw_bytes).hexdigest()
            local_file = self._settings.images_dir / f"{image_hash}{ext}"
            if not local_file.exists():
                local_file.write_bytes(raw_bytes)

            # Reuse existing caption if identical image hash was already analyzed
            dup_cur = await conn.execute(
                """
                SELECT caption_json, prompt_version
                FROM article_images
                WHERE image_hash = ? AND prompt_version = ? AND caption_json != '{}' AND status = 'ACTIVE'
                LIMIT 1
                """,
                (image_hash, version),
            )
            dup_row = await dup_cur.fetchone()
            if dup_row is not None:
                caption = ImageCaptionOutput.model_validate_json(str(dup_row["caption_json"]))
                used_prompt_version = str(dup_row["prompt_version"])
            else:
                b64_data = base64.standard_b64encode(raw_bytes).decode("ascii")
                context_text = (
                    f"Article Title: {article_title}\n"
                    f"Category: {category} > {folder}\n"
                    f"Alt Text: {alt_text or '(none)'}\n"
                    f"Image URL: {img_url}"
                )
                user_blocks: list[dict[str, object]] = [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": b64_data,
                        },
                    },
                    {"type": "text", "text": context_text},
                ]

                def _offline_caption() -> ImageCaptionOutput:
                    label = alt_text.strip() or f"Screenshot from {article_title}"
                    return ImageCaptionOutput(
                        summary=f"OFFLINE MOCK MODE: {label}",
                        menu_path=f"{category} > {folder}",
                        ui_elements=[],
                        settings_shown=[label],
                        visible_text=label,
                    )

                call_res = await self._router.complete_structured(
                    conn,
                    operation="vision_caption",
                    system_prompt=prompt.body,
                    user_content=user_blocks,
                    response_schema=ImageCaptionOutput,
                    prompt_id=prompt.prompt_id,
                    prompt_version=prompt.version,
                    tier=prompt.model_tier,
                    model_override=model_override,
                    offline_builder=_offline_caption,
                )
                caption = call_res.parsed
                used_prompt_version = version

            results.append(
                CaptionedImage(
                    image_id=str(uuid.uuid4()),
                    image_url=img_url,
                    image_hash=image_hash,
                    local_path=str(local_file.name),
                    alt_text=alt_text,
                    caption=caption,
                    prompt_version=used_prompt_version,
                )
            )

        return results


def captioned_images_to_chunks(
    article_id: str,
    article_title: str,
    url: str,
    category: str,
    folder: str,
    images: list[CaptionedImage],
) -> list[ChunkInput]:
    """Convert CaptionedImage objects into searchable IMAGE_CAPTION retrieval chunks."""
    chunks: list[ChunkInput] = []
    for idx, img in enumerate(images):
        c = img.caption
        parts = [
            f"[Screenshot in {article_title} ({category} > {folder})]",
            f"Summary: {c.summary}",
        ]
        if c.menu_path:
            parts.append(f"Menu Path: {c.menu_path}")
        if c.settings_shown:
            parts.append(f"Settings Shown: {', '.join(c.settings_shown)}")
        if c.ui_elements:
            parts.append(f"UI Elements: {', '.join(c.ui_elements)}")
        if c.visible_text:
            parts.append(f"Visible Text: {c.visible_text}")

        chunks.append(
            ChunkInput(
                chunk_id=f"{article_id}:img:{idx}",
                source_kind="IMAGE_CAPTION",
                article_id=article_id,
                expert_knowledge_id=None,
                chunk_index=idx,
                title=article_title,
                url=url,
                category=category,
                folder=folder,
                content="\n".join(parts),
                image_urls=[img.image_url],
            )
        )
    return chunks


async def save_captioned_images(
    conn: aiosqlite.Connection,
    article_id: str,
    images: list[CaptionedImage],
) -> None:
    """Persist captioned image records for an article."""
    now = utc_now_iso()
    await conn.execute("DELETE FROM article_images WHERE article_id = ?", (article_id,))
    for img in images:
        await conn.execute(
            """
            INSERT INTO article_images (
                id, article_id, image_url, image_hash, local_path,
                alt_text, caption_json, prompt_version, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'ACTIVE', ?)
            """,
            (
                img.image_id,
                article_id,
                img.image_url,
                img.image_hash,
                img.local_path,
                img.alt_text,
                img.caption.model_dump_json(),
                img.prompt_version,
                now,
            ),
        )
