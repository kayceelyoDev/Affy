import asyncio
import os
import re
from typing import Any, Dict, List, Optional

import httpx

from backend.app.core.logging import logger

TELEGRAM_API_BASE = "https://api.telegram.org"


def _escape_markdown_text(text: str) -> str:
    return re.sub(r"([*_`\[\]])", r"\\\1", text or "")


class TelegramClient:
    def __init__(
        self,
        token: Optional[str] = None,
        mock_mode: Optional[bool] = None,
    ):
        self.token = token or os.getenv("TELEGRAM_BOT_TOKEN", "")
        if mock_mode is not None:
            self.mock_mode = mock_mode
        else:
            self.mock_mode = not bool(self.token) or os.getenv("MOCK_BOT", "false").lower() in ("true", "1")
        self.base_url = f"{TELEGRAM_API_BASE}/bot{self.token}" if self.token else ""
        self.sent_messages: List[Dict[str, Any]] = []

    def set_token(self, token: str) -> None:
        cleaned = (token or "").strip()
        if cleaned and cleaned != self.token:
            self.token = cleaned
            self.base_url = f"{TELEGRAM_API_BASE}/bot{self.token}"
            self.mock_mode = False

    async def get_updates(self, offset: Optional[int] = None, timeout: int = 30) -> List[Dict[str, Any]]:
        """Long polls the Telegram Bot API for incoming updates."""
        if self.mock_mode or not self.token:
            await asyncio.sleep(0.5)
            return []

        params: Dict[str, Any] = {"timeout": timeout}
        if offset is not None:
            params["offset"] = offset

        try:
            async with httpx.AsyncClient(timeout=timeout + 10.0) as client:
                resp = await client.get(f"{self.base_url}/getUpdates", params=params)
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("ok"):
                        return data.get("result", [])
        except httpx.HTTPError as e:
            logger.warning("Telegram long-poll update request failed", error=str(e))
        return []

    async def send_message(
        self,
        chat_id: int | str,
        text: str,
        parse_mode: Optional[str] = "Markdown",
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Sends a text message, splitting long texts and falling back to plain text on Markdown errors."""
        chunks: List[str] = []
        remaining = text or ""
        while remaining:
            if len(remaining) <= 3900:
                chunks.append(remaining)
                break
            cut = remaining.rfind("\n", 0, 3900)
            if cut <= 0:
                cut = 3900
            chunks.append(remaining[:cut])
            remaining = remaining[cut:].lstrip("\n")

        if not chunks:
            return {"ok": True}

        if self.mock_mode or not self.token:
            last_res: Dict[str, Any] = {"ok": True}
            for idx, chunk in enumerate(chunks):
                payload: Dict[str, Any] = {"chat_id": chat_id, "text": chunk, "parse_mode": parse_mode}
                if reply_markup and idx == len(chunks) - 1:
                    payload["reply_markup"] = reply_markup
                self.sent_messages.append(payload)
                last_res = {
                    "ok": True,
                    "result": {"message_id": len(self.sent_messages), "chat": {"id": chat_id}, "text": chunk},
                }
            return last_res

        last_response: Dict[str, Any] = {"ok": False}
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                for idx, chunk in enumerate(chunks):
                    payload = {"chat_id": chat_id, "text": chunk}
                    if parse_mode:
                        payload["parse_mode"] = parse_mode
                    if reply_markup and idx == len(chunks) - 1:
                        payload["reply_markup"] = reply_markup

                    resp = await client.post(f"{self.base_url}/sendMessage", json=payload)
                    if resp.status_code == 200:
                        last_response = resp.json()
                        continue

                    # Retry without parse_mode if Telegram rejected Markdown/HTML entities
                    stripped = (
                        re.sub(r"<[^>]+>", "", chunk)
                        if (parse_mode and "html" in parse_mode.lower())
                        else re.sub(r"[*_`]", "", chunk)
                    )
                    plain_payload: Dict[str, Any] = {
                        "chat_id": chat_id,
                        "text": stripped,
                    }
                    if reply_markup and idx == len(chunks) - 1:
                        plain_payload["reply_markup"] = reply_markup
                    resp2 = await client.post(f"{self.base_url}/sendMessage", json=plain_payload)
                    if resp2.status_code == 200:
                        last_response = resp2.json()
                    else:
                        logger.error("Telegram send_message failed", status=resp2.status_code, text=resp2.text)
        except Exception as e:
            logger.error("Failed to send telegram message", error=str(e))
        return last_response

    async def send_document(
        self,
        chat_id: int | str,
        file_bytes: bytes,
        filename: str,
        caption: str = "",
        parse_mode: Optional[str] = "HTML",
    ) -> Dict[str, Any]:
        """Send a document (XLSX/CSV/etc.) to a Telegram chat, recording in sent_messages when mocked."""
        if self.mock_mode or not self.token:
            payload: Dict[str, Any] = {
                "chat_id": chat_id,
                "document": filename,
                "size_bytes": len(file_bytes or b""),
                "caption": caption,
                "parse_mode": parse_mode,
            }
            self.sent_messages.append(payload)
            return {
                "ok": True,
                "result": {
                    "message_id": len(self.sent_messages),
                    "chat": {"id": chat_id},
                    "document": {"file_name": filename},
                },
            }

        from backend.app.services.notifications.service import send_telegram_document

        ok, err = await send_telegram_document(
            self.token,
            str(chat_id),
            file_bytes,
            filename,
            caption=caption,
            parse_mode=parse_mode or "HTML",
        )
        if not ok:
            logger.error("Telegram send_document failed", filename=filename, error=err)
            return {"ok": False, "error": err}
        return {"ok": True}

    async def answer_callback_query(self, callback_query_id: str, text: Optional[str] = None) -> bool:
        """Acknowledges an inline keyboard callback query."""
        if self.mock_mode or not self.token:
            return True

        payload = {"callback_query_id": callback_query_id}
        if text:
            payload["text"] = text

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(f"{self.base_url}/answerCallbackQuery", json=payload)
                return resp.status_code == 200
        except Exception:
            return False

    async def get_file_bytes(self, file_id: str) -> Optional[bytes]:
        """Fetches binary content of a photo or document uploaded to the bot."""
        if self.mock_mode or not self.token:
            return b"MOCK_MEDIA_BYTES"

        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                resp = await client.get(f"{self.base_url}/getFile", params={"file_id": file_id})
                if resp.status_code != 200:
                    return None
                file_info = resp.json().get("result", {})
                file_path = file_info.get("file_path")
                if not file_path:
                    return None

                download_url = f"{TELEGRAM_API_BASE}/file/bot{self.token}/{file_path}"
                dl_resp = await client.get(download_url)
                if dl_resp.status_code == 200:
                    return dl_resp.content
        except Exception as e:
            logger.error("Failed to download telegram file", file_id=file_id, error=str(e))
        return None
