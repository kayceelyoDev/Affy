import asyncio
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.logging import logger
from backend.app.models.models import Setting
from backend.app.services.vault import vault_service

BUFFER_GRAPHQL_ENDPOINT = "https://api.buffer.com"


class BufferQuotaExceededError(Exception):
    pass


class BufferAPIError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


CREATE_POST_MUTATION = """
mutation CreatePost($input: CreatePostInput!) {
    createPost(input: $input) {
        ... on PostActionSuccess {
            post {
                id
                text
                status
                dueAt
            }
        }
        ... on MutationError {
            message
        }
    }
}
"""

ACCOUNT_QUERY = """
query {
    account {
        id
        email
        name
        organizations {
            id
            name
        }
    }
}
"""

CHANNELS_QUERY = """
query($input: ChannelsInput!) {
    channels(input: $input) {
        id
        name
        displayName
        service
        serviceId
    }
}
"""

POST_METRICS_QUERY = """
query($input: PostInput!) {
    post(input: $input) {
        id
        status
        dueAt
        sentAt
        externalLink
        metrics {
            name
            value
        }
    }
}
"""

ORG_SENT_POSTS_QUERY = """
query($input: PostsInput!, $first: Int) {
    posts(input: $input, first: $first) {
        edges {
            node {
                id
                text
                status
                sentAt
                externalLink
                channelId
                metrics {
                    name
                    value
                }
            }
        }
    }
}
"""


def parse_buffer_metrics_list(metrics_list: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Normalize Buffer GraphQL post metrics list into structured creator analytics fields."""
    parsed: Dict[str, Any] = {
        "views": 0,
        "likes": 0,
        "comments": 0,
        "shares": 0,
        "reach": 0,
        "engagement_rate": None,
        "watch_time_min": None,
        "avg_watch_time_sec": None,
    }
    has_explicit_views = False

    for m in metrics_list or []:
        m_name = str(m.get("name") or "").strip().lower()
        try:
            raw_val = float(m.get("value") or 0)
        except (TypeError, ValueError):
            continue

        if "avg" in m_name and "watch" in m_name:
            parsed["avg_watch_time_sec"] = round(raw_val, 2)
        elif "watch" in m_name and "time" in m_name:
            parsed["watch_time_min"] = round(raw_val, 2)
        elif "eng" in m_name and "rate" in m_name:
            parsed["engagement_rate"] = round(raw_val, 2)
        elif "video view" in m_name or "view" in m_name or "impression" in m_name:
            has_explicit_views = True
            parsed["views"] = max(parsed["views"], int(raw_val))
        elif "reach" in m_name:
            parsed["reach"] = max(parsed["reach"], int(raw_val))
        elif "reaction" in m_name or "like" in m_name:
            parsed["likes"] = max(parsed["likes"], int(raw_val))
        elif "comment" in m_name:
            parsed["comments"] = max(parsed["comments"], int(raw_val))
        elif "share" in m_name:
            parsed["shares"] = max(parsed["shares"], int(raw_val))

    if not has_explicit_views and parsed["views"] == 0 and parsed["reach"] > 0:
        parsed["views"] = parsed["reach"]

    return parsed


class BufferClient:
    def __init__(
        self,
        access_token: Optional[str] = None,
        monthly_limit: int = 1000,
        mock_mode: Optional[bool] = None,
    ):
        self.access_token = (access_token or os.getenv("BUFFER_ACCESS_TOKEN", "")).strip()
        self.monthly_limit = monthly_limit
        if mock_mode is not None:
            self.mock_mode = mock_mode
        else:
            self.mock_mode = not bool(self.access_token) or os.getenv("MOCK_BUFFER", "false").lower() in ("true", "1")
        self.call_count = 0

    @classmethod
    async def from_db(cls, db: AsyncSession, account_id: int = 1) -> "BufferClient":
        acct_id = int(account_id or 1)
        token = await vault_service.get_secret(db, "BUFFER_ACCESS_TOKEN", account_id=acct_id)
        if not token and acct_id > 1:
            return cls(access_token="", mock_mode=True)
        return cls(access_token=token or "")

    def get_remaining_quota(self) -> int:
        return max(0, self.monthly_limit - self.call_count)

    def check_quota(self, is_publishing: bool = True) -> None:
        remaining = self.get_remaining_quota()
        if not is_publishing and remaining < 10:
            raise BufferQuotaExceededError(
                f"Buffer quota low ({remaining} calls remaining). Analytics sync paused to protect scheduled posts."
            )
        if remaining <= 0:
            raise BufferQuotaExceededError("Monthly Buffer API quota exhausted (limit reached).")

    async def _graphql(
        self,
        query: str,
        variables: Optional[Dict[str, Any]] = None,
        is_publishing: bool = False,
        timeout: float = 20.0,
    ) -> Dict[str, Any]:
        self.check_quota(is_publishing=is_publishing)
        self.call_count += 1
        if not self.access_token:
            raise BufferAPIError("BUFFER_ACCESS_TOKEN is not configured in Secrets Vault.")

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(
                BUFFER_GRAPHQL_ENDPOINT,
                json={"query": query, "variables": variables or {}},
                headers=headers,
            )
            body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
            if resp.status_code >= 400:
                errs = body.get("errors") or []
                msg = errs[0].get("message") if errs else (resp.text[:300] or f"HTTP {resp.status_code}")
                raise BufferAPIError(msg, status_code=resp.status_code)
            if body.get("errors"):
                err_msg = "; ".join(str(e.get("message", "Unknown GraphQL error")) for e in body["errors"])
                raise BufferAPIError(err_msg, status_code=resp.status_code)
            return body.get("data") or {}

    async def diagnose(self, channel_id_configured: Optional[str] = None) -> Dict[str, Any]:
        """Run full read + channels + sample sent posts diagnostics for Personal API Key."""
        if not self.access_token:
            return {"ok": False, "error": "BUFFER_ACCESS_TOKEN not configured in Secrets Vault.", "channels": []}

        diag: Dict[str, Any] = {
            "ok": False,
            "account": None,
            "organizations": [],
            "channels": [],
            "configured_channel_id": channel_id_configured,
            "configured_channel_found": False,
            "insights_readable": False,
            "sent_posts_sample": 0,
            "warnings": [],
            "error": None,
        }
        try:
            data = await self._graphql(ACCOUNT_QUERY, is_publishing=False)
            acc = data.get("account") or {}
            diag["account"] = {"id": acc.get("id"), "name": acc.get("name"), "email": acc.get("email")}
            orgs = acc.get("organizations") or []
            diag["organizations"] = orgs

            all_channels: List[Dict[str, Any]] = []
            for org in orgs:
                oid = org.get("id")
                if not oid:
                    continue
                try:
                    ch_data = await self._graphql(CHANNELS_QUERY, {"input": {"organizationId": oid}})
                    for ch in ch_data.get("channels") or []:
                        all_channels.append(
                            {
                                "id": ch.get("id"),
                                "name": ch.get("displayName") or ch.get("name") or ch.get("id"),
                                "service": ch.get("service"),
                                "serviceId": ch.get("serviceId"),
                                "organizationId": oid,
                            }
                        )
                except Exception as exc:
                    diag["warnings"].append(f"Channels query for org {oid}: {exc}")

                # Check insightsRead access on sent posts
                try:
                    p_data = await self._graphql(
                        ORG_SENT_POSTS_QUERY,
                        {
                            "input": {
                                "organizationId": oid,
                                "filter": {"status": ["sent"]},
                            },
                            "first": 10,
                        },
                    )
                    edges = (p_data.get("posts") or {}).get("edges") or []
                    diag["sent_posts_sample"] += len(edges)
                    diag["insights_readable"] = True
                except Exception as exc:
                    msg = str(exc)
                    if "insights" in msg.lower() or "scope" in msg.lower() or "forbidden" in msg.lower():
                        diag["warnings"].append(
                            "Buffer Personal API Key missing analytics/insightsRead permission or no sent posts accessible: "
                            + msg
                        )
                    else:
                        diag["warnings"].append(f"Sent posts insights probe: {msg}")

            diag["channels"] = all_channels
            if channel_id_configured:
                diag["configured_channel_found"] = any(
                    c.get("id") == channel_id_configured for c in all_channels
                )
                if not diag["configured_channel_found"] and all_channels:
                    diag["warnings"].append(
                        f"Configured BUFFER_CHANNEL_ID '{channel_id_configured}' does not match any channel in Buffer "
                        f"({', '.join(c['id'] for c in all_channels)})."
                    )
            diag["ok"] = True
            return diag
        except Exception as exc:
            diag["error"] = str(exc)
            return diag

    async def fetch_sent_posts(self, limit: int = 30) -> List[Dict[str, Any]]:
        """Fetch recent sent posts + metrics across all organizations accessible via Personal API key."""
        if self.mock_mode or not self.access_token:
            return []
        acc_data = await self._graphql(ACCOUNT_QUERY)
        orgs = (acc_data.get("account") or {}).get("organizations") or []
        posts: List[Dict[str, Any]] = []
        for org in orgs:
            oid = org.get("id")
            if not oid:
                continue
            data = await self._graphql(
                ORG_SENT_POSTS_QUERY,
                {
                    "input": {
                        "organizationId": oid,
                        "filter": {"status": ["sent"]},
                    },
                    "first": limit,
                },
            )
            edges = (data.get("posts") or {}).get("edges") or []
            for edge in edges:
                node = edge.get("node") or {}
                if node.get("id"):
                    posts.append(node)
        return posts

    async def fetch_post_metrics(self, post_id: str) -> Optional[Dict[str, Any]]:
        """Query metrics for a specific Buffer post ID."""
        if self.mock_mode or not self.access_token:
            return None
        data = await self._graphql(POST_METRICS_QUERY, {"input": {"id": post_id}})
        post = data.get("post") or {}
        if not post:
            return None
        parsed = parse_buffer_metrics_list(post.get("metrics") or [])
        if post.get("externalLink"):
            parsed["external_link"] = post.get("externalLink")
        if post.get("sentAt"):
            parsed["sent_at"] = post.get("sentAt")
        if post.get("status"):
            parsed["buffer_status"] = str(post.get("status")).lower()
        return parsed

    async def create_post(
        self,
        channel_id: str,
        text: str,
        media_url: str,
        mode: str = "queue",
        due_at: Optional[datetime] = None,
        max_retries: int = 3,
    ) -> Dict[str, Any]:
        """
        Creates a scheduled video post on Buffer via GraphQL.
        Supports Queue mode and Exact-time mode.
        """
        self.check_quota(is_publishing=True)
        self.call_count += 1

        if self.mock_mode:
            return self._mock_create_post(channel_id, text, media_url, mode, due_at)

        if mode == "exact" and due_at:
            due_at_utc = due_at.astimezone(timezone.utc) if due_at.tzinfo else due_at.replace(tzinfo=timezone.utc)
            due_at_str = due_at_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
            scheduling_type = "automatic"
            post_mode = "customScheduled"
        else:
            due_at_str = None
            scheduling_type = "automatic"
            post_mode = "addToQueue"

        input_payload: Dict[str, Any] = {
            "channelId": channel_id,
            "text": text,
            "schedulingType": scheduling_type,
            "mode": post_mode,
            "assets": [{"video": {"url": media_url}}],
        }
        if due_at_str:
            input_payload["dueAt"] = due_at_str

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

        last_error = None
        for attempt in range(max_retries):
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(
                        BUFFER_GRAPHQL_ENDPOINT,
                        json={"query": CREATE_POST_MUTATION, "variables": {"input": input_payload}},
                        headers=headers,
                    )
                    if resp.status_code in (429, 500, 502, 503, 504):
                        logger.warning("Buffer API transient error, retrying", status=resp.status_code, attempt=attempt + 1)
                        await asyncio.sleep(2 ** attempt)
                        continue

                    if resp.status_code >= 400:
                        try:
                            err_data = resp.json()
                            if isinstance(err_data, dict) and err_data.get("errors"):
                                error_msg = "; ".join([e.get("message", "Unknown error") for e in err_data["errors"]])
                                raise BufferAPIError(f"Buffer GraphQL error: {error_msg}")
                        except ValueError:
                            pass
                        resp.raise_for_status()

                    data = resp.json()

                    if "errors" in data and data["errors"]:
                        error_msg = "; ".join([e.get("message", "Unknown error") for e in data["errors"]])
                        raise BufferAPIError(f"Buffer GraphQL error: {error_msg}")

                    post_res = data.get("data", {}).get("createPost", {})
                    if "message" in post_res and not post_res.get("post"):
                        raise BufferAPIError(f"Buffer mutation failed: {post_res['message']}")

                    created_post = post_res.get("post", {})
                    logger.info("Buffer post scheduled successfully", id=created_post.get("id"), mode=mode)
                    return created_post
            except httpx.HTTPError as e:
                last_error = e
                logger.warning("Buffer network exception", error=str(e), attempt=attempt + 1)
                await asyncio.sleep(2 ** attempt)

        raise BufferAPIError(f"Failed to post to Buffer after {max_retries} attempts: {str(last_error)}")

    def _mock_create_post(
        self,
        channel_id: str,
        text: str,
        media_url: str,
        mode: str,
        due_at: Optional[datetime],
    ) -> Dict[str, Any]:
        mock_id = f"buf_post_{uuid.uuid4().hex[:12]}"
        due_str = due_at.isoformat() if due_at else datetime.now(timezone.utc).isoformat()
        logger.info("[MOCK] Buffer post created", id=mock_id, mode=mode, dueAt=due_str, text_snippet=text[:40])
        return {
            "id": mock_id,
            "text": text,
            "status": "scheduled" if mode == "exact" else "queued",
            "dueAt": due_str,
            "channelId": channel_id,
            "mediaUrl": media_url,
        }
