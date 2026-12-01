import asyncio
import os
import signal
import time
from typing import Optional

from sqlalchemy import select

from backend.app.core.database import AsyncSessionLocal
from backend.app.core.logging import configure_logging, logger
from backend.app.models.models import Account
from backend.app.services.account_config import get_setting
from backend.app.services.ai.gateway import AIGateway
from backend.app.services.notifications.service import resolve_telegram_config
from bot.client import TelegramClient
from bot.handlers import BotHandler

configure_logging(debug=os.getenv("DEBUG", "false").lower() == "true")


class TelegramBotDaemon:
    def __init__(self):
        self.running = False
        self.client = TelegramClient()
        self.handler = BotHandler(telegram_client=self.client)
        self.offset: Optional[int] = None
        self._last_vault_sync: float = 0.0

    async def _sync_vault_config(self):
        try:
            async with AsyncSessionLocal() as session:
                accts = (
                    await session.execute(
                        select(Account).where(Account.is_active == True).order_by(Account.id.asc())
                    )
                ).scalars().all()
                acct_ids = [a.id for a in accts] if accts else [1]
                # Check default/account 1 first for bot token, then any active account
                ordered_token_ids = [1] + [aid for aid in acct_ids if aid != 1]

                resolved_token: Optional[str] = None
                all_ids = set()
                for aid in ordered_token_ids:
                    tok, chat_ids = await resolve_telegram_config(session, account_id=aid)
                    if tok and not resolved_token:
                        resolved_token = tok
                    all_ids.update(chat_ids)
                    legacy_val = await get_setting(session, "TELEGRAM_ALLOWED_CHAT_IDS", account_id=aid)
                    if legacy_val:
                        all_ids.update(c.strip() for c in legacy_val.split(",") if c.strip())

                if not resolved_token:
                    env_tok = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
                    if env_tok:
                        resolved_token = env_tok

                if resolved_token and resolved_token != self.client.token:
                    self.client.set_token(resolved_token)
                    logger.info("Telegram bot token reloaded from vault")

                if all_ids:
                    self.handler.allowed_chats = all_ids

                # Keep BotHandler's AIGateway updated with latest vault Gemini key & model
                self.handler.ai = await AIGateway.from_db(session, account_id=1)
                self.handler.ingest.ai_gateway = self.handler.ai
                self._last_vault_sync = time.monotonic()
        except Exception as e:
            logger.warning("Failed syncing Telegram config from vault", error=str(e))

    async def start(self):
        self.running = True
        await self._sync_vault_config()
        logger.info(
            "Telegram Bot polling daemon initialized",
            mock_mode=self.client.mock_mode,
            allowed_chats=sorted(str(x) for x in self.handler.allowed_chats),
        )

        while self.running:
            try:
                # Periodically refresh vault token/keys (covers token replacement without container restart)
                if self.client.mock_mode or (time.monotonic() - self._last_vault_sync) > 60.0:
                    await self._sync_vault_config()

                updates = await self.client.get_updates(offset=self.offset, timeout=20)
                for update in updates:
                    update_id = update.get("update_id")
                    if update_id is not None:
                        self.offset = update_id + 1

                    async with AsyncSessionLocal() as session:
                        try:
                            await self.handler.handle_update(update, session)
                        except Exception as e:
                            logger.error("Error processing update", update_id=update_id, error=str(e))

                # Flush any completed album (media_group_id) batches cleanly
                async with AsyncSessionLocal() as session:
                    await self.handler.flush_pending_media_groups(session)

                await asyncio.sleep(0.4)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Telegram polling loop error", error=str(e))
                await asyncio.sleep(5)

    def stop(self):
        logger.info("Stopping Telegram Bot polling daemon...")
        self.running = False


async def run():
    bot = TelegramBotDaemon()
    loop = asyncio.get_running_loop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, bot.stop)
        except NotImplementedError:
            pass

    await bot.start()


def main():
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
