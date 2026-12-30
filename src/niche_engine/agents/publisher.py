"""Agent 3 (Publisher): Publishes approved drafts to Threads (2-step post+reply) and Telegram Channel."""

from __future__ import annotations

import logging
import time
from pathlib import Path

import httpx

from niche_engine.config import AppSettings
from niche_engine.models import DraftRecord, PublishResult
from niche_engine.storage import EngineStorage

logger = logging.getLogger(__name__)


class TelegramPublisher:
    def __init__(self, bot_token: str, channel_id: str, timeout: float = 20.0) -> None:
        self.bot_token = bot_token.strip()
        self.channel_id = channel_id.strip()
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.bot_token and self.channel_id)

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.bot_token}"

    def publish(self, draft: DraftRecord, client: httpx.Client | None = None) -> PublishResult:
        if not self.is_configured:
            return PublishResult(
                target="telegram",
                success=False,
                detail="Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHANNEL_ID trong .env",
            )

        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            card_file = Path(draft.card_path) if draft.card_path else None
            post_html = draft.content_pack.telegram_post

            if card_file and card_file.exists():
                if len(post_html) <= 1000:
                    with card_file.open("rb") as f:
                        resp = http.post(
                            f"{self.base_url}/sendPhoto",
                            data={
                                "chat_id": self.channel_id,
                                "caption": post_html,
                                "parse_mode": "HTML",
                            },
                            files={"photo": (card_file.name, f, "image/png")},
                        )
                    resp.raise_for_status()
                    msg_id = str(resp.json()["result"]["message_id"])
                    return PublishResult(target="telegram", success=True, external_id=msg_id, detail="Sent photo+post")

                with card_file.open("rb") as f:
                    photo_resp = http.post(
                        f"{self.base_url}/sendPhoto",
                        data={
                            "chat_id": self.channel_id,
                            "caption": f"<b>{draft.content_pack.card_headline}</b>\n{draft.content_pack.card_subheadline}",
                            "parse_mode": "HTML",
                        },
                        files={"photo": (card_file.name, f, "image/png")},
                    )
                    photo_resp.raise_for_status()

            msg_resp = http.post(
                f"{self.base_url}/sendMessage",
                json={
                    "chat_id": self.channel_id,
                    "text": post_html[:4096],
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
            msg_resp.raise_for_status()
            msg_id = str(msg_resp.json()["result"]["message_id"])
            return PublishResult(target="telegram", success=True, external_id=msg_id, detail="Published to Telegram channel")
        except Exception as exc:
            logger.exception("Telegram publish failed")
            return PublishResult(target="telegram", success=False, detail=str(exc))
        finally:
            if own_client:
                http.close()


class ThreadsPublisher:
    """Publishes 2-step thread via Meta Threads Graph API (main hook + affiliate link in reply)."""

    API_BASE = "https://graph.threads.net/v1.0"

    def __init__(self, user_id: str, access_token: str, timeout: float = 20.0) -> None:
        self.user_id = user_id.strip()
        self.access_token = access_token.strip()
        self.timeout = timeout

    @property
    def is_configured(self) -> bool:
        return bool(self.user_id and self.access_token)

    def publish(
        self,
        draft: DraftRecord,
        *,
        reply_delay_seconds: float = 3.0,
        poll_interval_seconds: float = 2.0,
        client: httpx.Client | None = None,
    ) -> PublishResult:
        if not self.is_configured:
            return PublishResult(
                target="threads",
                success=False,
                detail="Thiếu THREADS_USER_ID hoặc THREADS_ACCESS_TOKEN trong .env",
            )

        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        main_post_id = ""
        try:
            main_creation_id = self._create_text_container(
                http,
                text=draft.content_pack.threads_main_post,
            )
            self._wait_container_ready(http, main_creation_id, poll_interval=poll_interval_seconds)
            main_post_id = self._publish_container(http, main_creation_id, retry_delay=poll_interval_seconds)

            reply_post_id = ""
            if draft.content_pack.threads_reply_post.strip():
                if reply_delay_seconds > 0:
                    time.sleep(reply_delay_seconds)
                reply_creation_id = self._create_text_container(
                    http,
                    text=draft.content_pack.threads_reply_post,
                    reply_to_id=main_post_id,
                )
                self._wait_container_ready(http, reply_creation_id, poll_interval=poll_interval_seconds)
                reply_post_id = self._publish_container(http, reply_creation_id, retry_delay=poll_interval_seconds)

            return PublishResult(
                target="threads",
                success=True,
                external_id=main_post_id,
                detail=f"Published main={main_post_id}, reply={reply_post_id}",
            )
        except Exception as exc:
            logger.exception("Threads publish failed")
            prefix = f"(Bài chính đã đăng: {main_post_id}, lỗi ở bước reply) " if main_post_id else ""
            return PublishResult(target="threads", success=False, external_id=main_post_id, detail=f"{prefix}{exc}")
        finally:
            if own_client:
                http.close()

    def publish_reply_to_post(
        self,
        *,
        reply_to_id: str,
        text: str,
        poll_interval_seconds: float = 2.0,
        client: httpx.Client | None = None,
    ) -> str:
        own_client = client is None
        http = client or httpx.Client(timeout=self.timeout)
        try:
            creation_id = self._create_text_container(http, text=text, reply_to_id=reply_to_id)
            self._wait_container_ready(http, creation_id, poll_interval=poll_interval_seconds)
            return self._publish_container(http, creation_id, retry_delay=poll_interval_seconds)
        finally:
            if own_client:
                http.close()

    def _create_text_container(
        self,
        http: httpx.Client,
        *,
        text: str,
        reply_to_id: str | None = None,
    ) -> str:
        params: dict[str, str] = {
            "media_type": "TEXT",
            "text": text[:500],
            "access_token": self.access_token,
        }
        if reply_to_id:
            params["reply_to_id"] = reply_to_id
        resp = http.post(f"{self.API_BASE}/{self.user_id}/threads", data=params)
        if resp.status_code >= 400:
            raise RuntimeError(f"Threads create container HTTP {resp.status_code}: {_extract_meta_error(resp)}")
        return str(resp.json()["id"])

    def _wait_container_ready(
        self,
        http: httpx.Client,
        creation_id: str,
        *,
        poll_interval: float = 2.0,
        max_attempts: int = 10,
    ) -> None:
        if poll_interval <= 0:
            return
        for attempt in range(max_attempts):
            resp = http.get(
                f"{self.API_BASE}/{creation_id}",
                params={"fields": "status,error_message", "access_token": self.access_token},
            )
            if resp.status_code >= 400:
                return
            data = resp.json()
            status = (data.get("status") or "").upper()
            if status == "FINISHED":
                return
            if status in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Threads container {status}: {data.get('error_message') or data}")
            if attempt < max_attempts - 1:
                time.sleep(poll_interval)

    def _publish_container(
        self,
        http: httpx.Client,
        creation_id: str,
        *,
        retry_delay: float = 2.0,
    ) -> str:
        last_err = ""
        for attempt in range(3):
            resp = http.post(
                f"{self.API_BASE}/{self.user_id}/threads_publish",
                data={"creation_id": creation_id, "access_token": self.access_token},
            )
            if resp.status_code < 400:
                return str(resp.json()["id"])
            last_err = f"Threads publish HTTP {resp.status_code}: {_extract_meta_error(resp)}"
            if attempt < 2 and retry_delay > 0:
                logger.warning("%s (retrying in %.1fs...)", last_err, retry_delay)
                time.sleep(retry_delay)
                continue
            break
        raise RuntimeError(last_err)


def _extract_meta_error(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error") or {}
        if err:
            parts = [err.get("message") or "", err.get("error_user_msg") or ""]
            code = err.get("code")
            sub = err.get("error_subcode")
            tag = f"[code={code}, subcode={sub}]" if code is not None else ""
            return " ".join(p for p in [tag, *parts] if p).strip()
    except Exception:
        pass
    return resp.text[:300]


class PublisherOrchestrator:
    def __init__(self, settings: AppSettings, storage: EngineStorage) -> None:
        self.storage = storage
        self.threads = ThreadsPublisher(settings.threads_user_id, settings.threads_access_token)
        self.telegram = TelegramPublisher(settings.telegram_bot_token, settings.telegram_channel_id)

    def publish_targets(
        self,
        draft: DraftRecord,
        targets: list[str],
    ) -> list[PublishResult]:
        results: list[PublishResult] = []
        any_success = False

        for target in targets:
            if target == "threads":
                res = self.threads.publish(draft)
            elif target == "telegram":
                res = self.telegram.publish(draft)
            else:
                res = PublishResult(target=target, success=False, detail=f"Unknown target: {target}")

            self.storage.log_publish(
                draft_id=draft.id,
                target=res.target,
                success=res.success,
                external_id=res.external_id,
                detail=res.detail,
            )
            if res.success:
                any_success = True
                self.storage.update_draft_status(draft.id, "published", add_target=res.target)
            results.append(res)

        if any_success:
            if draft.news_ids:
                self.storage.mark_news_published(draft.news_ids)
            if draft.deal_ids:
                deal_tuples = [
                    (sp.product_id, "published", sp.title)
                    for sp in draft.content_pack.deal_spotlights
                ]
                self.storage.mark_deals_published(deal_tuples)

        return results
