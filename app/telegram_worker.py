"""Telethon: QR-вход, 2FA, сессия, список каналов и чтение новых сообщений."""

from __future__ import annotations

import asyncio
import base64
import logging
from io import BytesIO
from pathlib import Path
from typing import Any

import qrcode
from telethon import TelegramClient, events
from telethon.errors import (
    AuthKeyUnregisteredError,
    AuthRestartError,
    FloodWaitError,
    PasswordHashInvalidError,
    SessionPasswordNeededError,
    SessionRevokedError,
    UserAlreadyParticipantError,
)
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import Channel, Chat, User
from telethon.utils import get_peer_id

from app.config import (
    AUTH_TIMEOUT_SECONDS,
    QR_WAIT_SECONDS,
    ensure_data_dirs,
    session_file,
    session_stem,
    telegram_credentials_ready,
)
from app.database import db
from app.ws_hub import hub

log = logging.getLogger("telebit")

AUTH_DISCONNECTED = "disconnected"
AUTH_QR_PENDING = "qr_pending"
AUTH_PASSWORD_REQUIRED = "password_required"
AUTH_CONNECTED = "connected"


def _session_sidecars(stem: Path) -> tuple[Path, ...]:
    base = Path(str(stem) + ".session")
    return (base, Path(str(base) + "-journal"), Path(str(base) + "-wal"), Path(str(base) + "-shm"))


def delete_session_files() -> None:
    for path in _session_sidecars(session_stem()):
        path.unlink(missing_ok=True)


def qr_png_base64(url: str, size: int = 220) -> str:
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(url)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    if image.size != (size, size):
        image = image.resize((size, size))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class TelegramWorker:
    """Асинхронный клиент пользователя Telegram с QR-авторизацией."""

    def __init__(self) -> None:
        self._client: TelegramClient | None = None
        self._dialogs: list[dict[str, Any]] = []
        self._titles: dict[str, str] = {}
        self._handlers: list = []
        self._auth_state = AUTH_DISCONNECTED
        self._busy = False
        self._qr_url = ""
        self._qr_png = ""
        self._qr_cancel: asyncio.Event | None = None
        self._qr_cancelled = False
        self._account_label = ""
        self._qr_task: asyncio.Task | None = None
        self.auth_timeout = AUTH_TIMEOUT_SECONDS
        self.qr_wait_seconds = QR_WAIT_SECONDS

    def snapshot(self) -> dict[str, Any]:
        return {
            "state": self._auth_state,
            "busy": self._busy,
            "account": self._account_label,
            "qr_png": self._qr_png,
            "session_file": session_file().is_file(),
        }

    async def restore(self) -> None:
        """Поднимает сохранённую сессию при старте сервера."""
        ensure_data_dirs()
        api_id, api_hash = await self._credentials()
        if not telegram_credentials_ready(api_id, api_hash):
            self._auth_state = AUTH_DISCONNECTED
            return
        if not session_file().is_file():
            self._auth_state = AUTH_DISCONNECTED
            await hub.emit_log("INFO", "Файл сессии Telegram не найден. Нужен QR-вход.")
            return
        try:
            client = await self._open_client()
            if not await self._authorized(client):
                await self._drop_client()
                delete_session_files()
                self._auth_state = AUTH_DISCONNECTED
                await hub.emit_log("WARNING", "Сессия Telegram устарела и удалена.")
                return
            await self._finish_connected("Сессия Telegram восстановлена.")
        except Exception as exc:
            await self._drop_client()
            self._auth_state = AUTH_DISCONNECTED
            await hub.emit_log("ERROR", f"Не удалось восстановить Telegram: {exc}")
        await self._publish_auth()

    async def start_qr_login(self) -> dict[str, Any]:
        if self._busy or self._auth_state == AUTH_CONNECTED:
            return self.snapshot()
        api_id, api_hash = await self._credentials()
        if not telegram_credentials_ready(api_id, api_hash):
            raise ValueError("Сначала сохраните Telegram api_id и api_hash.")
        if self._qr_task and not self._qr_task.done():
            return self.snapshot()
        self._qr_task = asyncio.create_task(self._qr_loop())
        await asyncio.sleep(0.2)
        return self.snapshot()

    async def _qr_loop(self) -> None:
        self._qr_cancelled = False
        self._qr_cancel = asyncio.Event()
        self._qr_url = ""
        self._qr_png = ""
        self._busy = True
        self._auth_state = AUTH_QR_PENDING
        await self._publish_auth()
        await hub.emit_log("INFO", "Ожидание сканирования QR-кода Telegram.")
        try:
            client = await asyncio.wait_for(self._open_client(), timeout=self.auth_timeout)
            if self._qr_cancelled:
                return
            if await self._authorized(client):
                await self._finish_connected("Telegram уже авторизован по сохранённой сессии.")
                return
            qr_login = await asyncio.wait_for(client.qr_login(), timeout=self.auth_timeout)
            await self._publish_qr(qr_login.url)
            while not self._qr_cancelled:
                try:
                    await self._wait_qr(qr_login)
                except asyncio.TimeoutError:
                    if self._qr_cancelled:
                        return
                    await qr_login.recreate()
                    await self._publish_qr(qr_login.url)
                    await hub.emit_log("INFO", "QR-код обновлён: предыдущий токен истёк.")
                    continue
                except SessionPasswordNeededError:
                    self._busy = False
                    self._qr_url = ""
                    self._qr_png = ""
                    self._auth_state = AUTH_PASSWORD_REQUIRED
                    await self._publish_auth()
                    await hub.emit_log("INFO", "Нужен облачный пароль Telegram (2FA).")
                    return
                if self._qr_cancelled:
                    return
                await self._finish_connected("Telegram подключён по QR-коду.")
                return
        except asyncio.CancelledError:
            self._qr_cancelled = True
            raise
        except asyncio.TimeoutError:
            if not self._qr_cancelled:
                await self._drop_client()
                self._auth_state = AUTH_DISCONNECTED
                await hub.emit_log("ERROR", "Таймаут авторизации Telegram.")
        except FloodWaitError as exc:
            await self._drop_client()
            self._auth_state = AUTH_DISCONNECTED
            await hub.emit_log("ERROR", f"Telegram FloodWait: подождите {exc.seconds} с.")
        except (AuthRestartError, ConnectionError):
            await self._drop_client()
            self._auth_state = AUTH_DISCONNECTED
            await hub.emit_log("ERROR", "Соединение с Telegram потеряно.")
        except (AuthKeyUnregisteredError, SessionRevokedError):
            await self._drop_client()
            delete_session_files()
            self._auth_state = AUTH_DISCONNECTED
            await hub.emit_log("ERROR", "Сессия Telegram отозвана.")
        except Exception as exc:
            if not self._qr_cancelled:
                await self._drop_client()
                self._auth_state = AUTH_DISCONNECTED
                await hub.emit_log("ERROR", f"Ошибка QR-входа: {exc}")
        finally:
            if self._auth_state != AUTH_PASSWORD_REQUIRED:
                self._busy = False
            if self._qr_cancelled and self._auth_state == AUTH_QR_PENDING:
                await self._drop_client()
                self._auth_state = AUTH_DISCONNECTED
                self._qr_url = ""
                self._qr_png = ""
            if self._auth_state != AUTH_QR_PENDING:
                self._qr_url = ""
                if self._auth_state != AUTH_PASSWORD_REQUIRED:
                    self._qr_png = ""
            self._qr_cancel = None
            await self._publish_auth()

    async def cancel_qr_login(self) -> None:
        if self._auth_state == AUTH_PASSWORD_REQUIRED:
            await self._drop_client()
            self._busy = False
            self._auth_state = AUTH_DISCONNECTED
            await self._publish_auth()
            return
        self._qr_cancelled = True
        if self._qr_cancel is not None:
            self._qr_cancel.set()

    async def submit_password(self, password: str) -> dict[str, Any]:
        if self._auth_state != AUTH_PASSWORD_REQUIRED:
            raise ValueError("Сейчас пароль 2FA не требуется.")
        if not password:
            raise ValueError("Введите облачный пароль.")
        client = self._client
        if client is None:
            self._auth_state = AUTH_DISCONNECTED
            raise RuntimeError("Клиент Telegram не создан.")
        if not client.is_connected():
            await client.connect()
        try:
            await client.sign_in(password=password)
        except PasswordHashInvalidError as exc:
            raise ValueError("Неверный облачный пароль.") from exc
        await self._finish_connected("Telegram подключён после 2FA.")
        return self.snapshot()

    async def logout(self) -> dict[str, Any]:
        """Завершает сессию на стороне Telegram, файл .session не удаляет сразу после log_out Telethon обычно чистит сам."""
        await self.cancel_qr_login()
        client = self._client
        try:
            if client is None and session_file().is_file():
                api_id, api_hash = await self._credentials()
                if telegram_credentials_ready(api_id, api_hash):
                    client = await self._open_client()
            if client is not None:
                if not client.is_connected():
                    await client.connect()
                if await self._authorized(client):
                    await asyncio.wait_for(client.log_out(), timeout=self.auth_timeout)
        except Exception as exc:
            await hub.emit_log("WARNING", f"Logout Telegram завершился с ошибкой: {exc}")
        finally:
            await self._drop_client()
            self._busy = False
            self._account_label = ""
            self._auth_state = AUTH_DISCONNECTED
            await hub.emit_log("INFO", "Сессия Telegram завершена (logout).")
            await self._publish_auth()
        return self.snapshot()

    async def delete_session(self) -> dict[str, Any]:
        """Удаляет локальный файл сессии, не вызывая log_out, если клиент уже отключён."""
        await self.cancel_qr_login()
        await self._drop_client()
        delete_session_files()
        self._busy = False
        self._account_label = ""
        self._auth_state = AUTH_DISCONNECTED
        await hub.emit_log("INFO", "Файл сессии Telegram удалён.")
        await self._publish_auth()
        return self.snapshot()

    async def list_dialogs(self) -> list[dict[str, Any]]:
        client = self._client
        if client is None:
            raise RuntimeError("Сначала подключите Telegram.")
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Сначала подключите Telegram.")
        rows: list[dict[str, Any]] = []
        saved = {item["id"]: item for item in await db.list_channels()}
        async for dialog in client.iter_dialogs(limit=300):
            entity = dialog.entity
            if isinstance(entity, User):
                kind = "личный чат"
            elif getattr(entity, "megagroup", False):
                kind = "группа"
            else:
                kind = "канал"
            channel_id = str(dialog.id)
            title = dialog.title or dialog.name or channel_id
            username = getattr(entity, "username", None)
            self._titles[channel_id] = title
            rows.append(
                {
                    "id": channel_id,
                    "title": title,
                    "username": username,
                    "kind": kind,
                    "enabled": bool(saved.get(channel_id, {}).get("enabled")),
                }
            )
        self._dialogs = rows
        return rows

    async def save_selection(self, enabled_ids: set[str]) -> list[dict[str, Any]]:
        dialogs = self._dialogs or await self.list_dialogs()
        await db.save_channels(dialogs, enabled_ids)
        await self._listen()
        await hub.emit_log("INFO", f"Слушаем каналов: {len(enabled_ids)}.")
        return await db.list_channels()

    async def add_channel(self, query: str) -> dict[str, Any]:
        client = await self._ready_client()
        entity = await self._resolve_channel(client, query)
        if isinstance(entity, User):
            raise RuntimeError("Это личный чат. Укажите канал или группу.")
        try:
            await client(JoinChannelRequest(entity))
        except UserAlreadyParticipantError:
            pass
        except Exception:
            # Уже состоим в канале или вступление не требуется для чтения.
            pass
        channel_id = str(get_peer_id(entity))
        title = getattr(entity, "title", None) or getattr(entity, "username", None) or channel_id
        username = getattr(entity, "username", None)
        kind = "группа" if getattr(entity, "megagroup", False) or isinstance(entity, Chat) else "канал"
        row = {
            "id": channel_id,
            "title": str(title),
            "username": username,
            "kind": kind,
            "enabled": True,
        }
        self._titles[channel_id] = str(title)
        await db.upsert_channel(row, enabled=True)
        await self._listen()
        await hub.emit_log("INFO", f"Добавлен канал {title}.")
        return row

    async def remove_channel(self, channel_id: str) -> list[dict[str, Any]]:
        await db.remove_channel(str(channel_id))
        self._titles.pop(str(channel_id), None)
        await self._listen()
        await hub.emit_log("INFO", f"Канал {channel_id} убран из прослушивания.")
        return await db.list_channels()

    async def _ready_client(self) -> TelegramClient:
        client = self._client
        if client is None:
            raise RuntimeError("Сначала подключите Telegram.")
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Сначала подключите Telegram.")
        return client

    async def _resolve_channel(self, client: TelegramClient, query: str) -> Any:
        raw = (query or "").strip()
        if not raw:
            raise RuntimeError("Укажите ссылку, @username или имя канала.")
        invite = _invite_hash(raw)
        if invite:
            try:
                updates = await client(ImportChatInviteRequest(invite))
                chats = getattr(updates, "chats", None) or []
                if chats:
                    return chats[0]
            except UserAlreadyParticipantError:
                checked = await client(CheckChatInviteRequest(invite))
                chat = getattr(checked, "chat", None)
                if chat is not None:
                    return chat
            raise RuntimeError("Не удалось открыть канал по приглашению.")
        explicit = _explicit_username_or_id(raw)
        if explicit is not None:
            try:
                return await client.get_entity(explicit)
            except Exception as exc:
                raise RuntimeError(f"Канал не найден: {raw}") from exc
        needle = raw.casefold()
        exact: list[Any] = []
        async for dialog in client.iter_dialogs(limit=400):
            title = str(dialog.title or dialog.name or "")
            entity = dialog.entity
            if isinstance(entity, User):
                continue
            if title.casefold() == needle:
                exact.append(entity)
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            raise RuntimeError("Найдено несколько каналов с таким именем. Укажите ссылку или @username.")
        bare = _username_or_id(raw)
        if isinstance(bare, str):
            try:
                return await client.get_entity(bare)
            except Exception:
                pass
        raise RuntimeError(f"Канал не найден: {raw}. Укажите точное имя, ссылку или @username.")

    async def fetch_channel_history(self, channel_id: str, limit: int = 100) -> tuple[str, str, list[dict[str, Any]]]:
        """Читает последние сообщения канала без live-ingest. Возвращает id, title, rows."""
        from app.tg_export import HistoryMessage, normalize_tg_text

        client = self._client
        if client is None:
            raise RuntimeError("Сначала подключите Telegram.")
        if not client.is_connected():
            await client.connect()
        if not await client.is_user_authorized():
            raise RuntimeError("Сначала подключите Telegram.")
        entity = await self._resolve_entity(client, channel_id)
        title = self._titles.get(str(channel_id)) or getattr(entity, "title", None) or str(channel_id)
        resolved_id = str(getattr(entity, "id", channel_id))
        rows: list[dict[str, Any]] = []
        async for msg in client.iter_messages(entity, limit=max(1, min(limit, 2000))):
            text = normalize_tg_text(getattr(msg, "raw_text", None) or getattr(msg, "message", None) or "")
            if not str(text).strip():
                continue
            ts = 0
            date = getattr(msg, "date", None)
            if date is not None:
                ts = int(date.timestamp())
            reply = getattr(msg, "reply_to_msg_id", None)
            item = HistoryMessage(
                msg_id=int(msg.id),
                date_unixtime=ts,
                text=str(text).strip(),
                reply_to_message_id=int(reply) if reply else None,
            )
            rows.append(
                {
                    "msg_id": item.msg_id,
                    "date_unixtime": item.date_unixtime,
                    "reply_to_message_id": item.reply_to_message_id,
                    "text": item.text,
                }
            )
        rows.reverse()
        return resolved_id, str(title), rows

    async def _resolve_entity(self, client: TelegramClient, channel_id: str):
        raw = str(channel_id).strip()
        candidates: list[Any] = [raw]
        try:
            numeric = int(raw)
            candidates.append(numeric)
            if numeric > 0:
                candidates.append(int(f"-100{numeric}"))
        except ValueError:
            pass
        last_error: Exception | None = None
        for candidate in candidates:
            try:
                return await client.get_entity(candidate)
            except Exception as exc:
                last_error = exc
        raise RuntimeError(f"Не удалось открыть канал {channel_id}: {last_error}")

    async def disconnect(self) -> None:
        await self._drop_client()

    async def _credentials(self) -> tuple[str, str]:
        api_id = await db.get_setting("telegram_api_id")
        api_hash = await db.get_setting("telegram_api_hash")
        return api_id, api_hash

    async def _finish_connected(self, message: str) -> None:
        await self._listen()
        await self._refresh_account()
        self._qr_url = ""
        self._qr_png = ""
        self._busy = False
        self._auth_state = AUTH_CONNECTED
        await hub.emit_log("INFO", message)
        await self._publish_auth()
        asyncio.create_task(self._catch_up_missed())

    async def _publish_auth(self) -> None:
        await hub.broadcast("auth", self.snapshot())

    async def _publish_qr(self, url: str) -> None:
        self._qr_url = url
        self._qr_png = qr_png_base64(url)
        self._auth_state = AUTH_QR_PENDING
        await hub.broadcast("qr", {"png": self._qr_png, "expires_in": self.qr_wait_seconds})
        await self._publish_auth()

    async def _wait_qr(self, qr_login) -> None:
        wait_task = asyncio.create_task(qr_login.wait(timeout=self.qr_wait_seconds))
        cancel = self._qr_cancel
        if cancel is None:
            await wait_task
            return
        cancel_task = asyncio.create_task(cancel.wait())
        done, pending = await asyncio.wait({wait_task, cancel_task}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        if cancel.is_set() or self._qr_cancelled:
            return
        await wait_task

    async def _refresh_account(self) -> None:
        self._account_label = ""
        client = self._client
        if client is None:
            return
        try:
            me = await client.get_me()
        except Exception:
            return
        if me is None:
            return
        username = str(getattr(me, "username", "") or "").strip()
        phone = str(getattr(me, "phone", "") or "").strip()
        name = " ".join(
            part for part in (getattr(me, "first_name", None), getattr(me, "last_name", None)) if part
        ).strip()
        parts = []
        if name:
            parts.append(name)
        if username:
            parts.append(f"@{username}")
        if phone:
            parts.append(f"+{phone}" if not phone.startswith("+") else phone)
        self._account_label = " · ".join(parts)

    async def _authorized(self, client: TelegramClient) -> bool:
        try:
            return await client.is_user_authorized()
        except ConnectionError:
            await client.connect()
            return await client.is_user_authorized()

    async def _open_client(self) -> TelegramClient:
        ensure_data_dirs()
        await self._drop_client()
        api_id, api_hash = await self._credentials()
        if not telegram_credentials_ready(api_id, api_hash):
            raise RuntimeError("Не заданы Telegram api_id / api_hash")
        client = TelegramClient(
            str(session_stem()),
            int(api_id),
            api_hash,
            request_retries=1,
            connection_retries=3,
            raise_last_call_error=True,
        )
        self._client = client
        await client.connect()
        return client

    async def _drop_client(self) -> None:
        client = self._client
        self._client = None
        self._clear_handlers(client)
        if client is not None:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _listen(self) -> None:
        client = self._client
        if client is None:
            return
        self._clear_handlers(client)
        enabled = await db.enabled_channel_ids()
        if not enabled:
            return
        chats = []
        for channel_id in enabled:
            try:
                chats.append(int(channel_id))
            except ValueError:
                continue

        async def on_event(event) -> None:
            asyncio.create_task(self._on_event(event))

        client.add_event_handler(on_event, events.NewMessage(chats=chats))
        client.add_event_handler(on_event, events.MessageEdited(chats=chats))
        self._handlers.append(on_event)

    def _clear_handlers(self, client: TelegramClient | None) -> None:
        if client is not None:
            for handler in self._handlers:
                client.remove_event_handler(handler)
        self._handlers = []

    async def _catch_up_missed(self) -> None:
        client = self._client
        if client is None:
            return
        last_ids = await db.last_telegram_msg_ids()
        enabled = await db.enabled_channel_ids()
        total = 0
        for channel_id in enabled:
            max_id = int(last_ids.get(channel_id) or 0)
            if max_id <= 0:
                continue
            try:
                entity = await client.get_entity(int(channel_id))
            except Exception:
                continue
            missed = []
            async for msg in client.iter_messages(entity, min_id=max_id, reverse=True):
                missed.append(msg)
                if len(missed) >= 80:
                    break
            for msg in missed:
                kind = "edited" if getattr(msg, "edit_date", None) else "new"
                await self._ingest_post(channel_id, msg, event_kind=kind)
                total += 1
        if total:
            await hub.emit_log("INFO", f"Догон пропущенных сообщений: {total}.")

    async def _on_event(self, event) -> None:
        channel_id = str(event.chat_id)
        msg = getattr(event, "message", event)
        kind = "edited" if isinstance(event, events.MessageEdited.Event) else "new"
        await self._ingest_post(channel_id, msg, event_kind=kind)

    async def _ingest_post(self, channel_id: str, msg, event_kind: str = "new") -> None:
        from app.ingest import ingest_message

        text = getattr(msg, "raw_text", None) or getattr(msg, "message", None) or ""
        if not str(text).strip():
            return
        reply = getattr(msg, "reply_to_msg_id", None)
        msg_id = int(getattr(msg, "id", 0) or 0)
        if msg_id <= 0:
            return
        source = {
            "channel_id": channel_id,
            "channel_title": self._titles.get(channel_id, channel_id)[:128],
            "telegram_msg_id": msg_id,
            "reply_to_msg_id": int(reply) if reply else None,
        }
        try:
            await ingest_message(text=str(text), source=source, event_kind=event_kind)
        except Exception as exc:
            await hub.emit_log("ERROR", f"Ошибка обработки сообщения: {exc}")


def _invite_hash(query: str) -> str:
    text = query.strip()
    for prefix in (
        "https://t.me/+",
        "http://t.me/+",
        "t.me/+",
        "https://t.me/joinchat/",
        "http://t.me/joinchat/",
        "t.me/joinchat/",
    ):
        if text.lower().startswith(prefix):
            return text[len(prefix) :].strip().strip("/")
    if text.startswith("+") and len(text) > 8:
        return text[1:]
    return ""


def _explicit_username_or_id(query: str) -> str | int | None:
    text = query.strip()
    lowered = text.lower()
    linked = False
    for prefix in ("https://t.me/", "http://t.me/", "t.me/", "https://telegram.me/", "telegram.me/"):
        if lowered.startswith(prefix):
            text = text[len(prefix) :]
            linked = True
            break
    text = text.split("?")[0].strip().strip("/")
    if text.startswith("@"):
        text = text[1:]
        linked = True
    if text.lstrip("-").isdigit():
        return int(text)
    if linked and text and "/" not in text:
        return text
    return None


def _username_or_id(query: str) -> str | int | None:
    explicit = _explicit_username_or_id(query)
    if explicit is not None:
        return explicit
    text = query.strip()
    if text.replace("_", "").isalnum() and not text.isdigit():
        return text
    return None


telegram_worker = TelegramWorker()
