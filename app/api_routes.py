"""REST API и WebSocket для веб-интерфейса."""

from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect

from app.ai_parser import probe_llm
from app.backtester import get_run_progress, load_trade_klines, start_backtest_run
from app.bybit_trader import bybit_trader
from app.channel_profiler import _ensure_parser_schema, analyze_channel_history, profile_from_dict
from app.config import LLM_MODELS, LLM_PROVIDERS
from app.llm import llm_key_setting, resolve_model, resolve_provider
from app.version import APP_VERSION
from app.database import db
from app.models import (
    BacktestRunIn,
    BybitKeysIn,
    ChannelAddIn,
    ChannelProfileIn,
    ChannelSelectionIn,
    TelegramKeysIn,
    TelegramPasswordIn,
    TradeSettingsIn,
)
from app.telegram_worker import telegram_worker
from app.tg_export import HistoryMessage, iter_export_messages, parse_export_meta
from app.ws_hub import hub

router = APIRouter()


async def _live_stats() -> dict:
    stats = await db.dashboard_stats()
    bybit = await bybit_trader.status()
    if bybit.get("connected"):
        stats["open_positions"] = len(bybit.get("positions") or [])
    return stats


@router.get("/api/status")
async def api_status():
    return {
        "telegram": telegram_worker.snapshot(),
        "bybit": await bybit_trader.status(),
        "settings": await db.public_settings(),
        "stats": await _live_stats(),
        "grok_models": list(LLM_MODELS),
        "llm_models": list(LLM_MODELS),
        "llm_providers": list(LLM_PROVIDERS),
        "channels": await db.list_channels(),
        "signals": await db.list_recent_signals(),
        "logs": await db.recent_logs(),
        "version": APP_VERSION,
    }


@router.post("/api/telegram/keys")
async def save_telegram_keys(body: TelegramKeysIn):
    api_id = body.api_id.strip()
    api_hash = body.api_hash.strip()
    if api_id:
        if not api_id.isdigit():
            raise HTTPException(400, "api_id должен быть числом")
        await db.set_setting("telegram_api_id", api_id)
    if api_hash:
        await db.set_setting("telegram_api_hash", api_hash, secret=True)
    await hub.emit_log("INFO", "Ключи Telegram сохранены.")
    return await db.public_settings()


@router.post("/api/telegram/qr/start")
async def telegram_qr_start():
    try:
        return await telegram_worker.start_qr_login()
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/telegram/qr/cancel")
async def telegram_qr_cancel():
    await telegram_worker.cancel_qr_login()
    return telegram_worker.snapshot()


@router.post("/api/telegram/password")
async def telegram_password(body: TelegramPasswordIn):
    try:
        return await telegram_worker.submit_password(body.password)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, str(exc)) from exc


@router.post("/api/telegram/logout")
async def telegram_logout():
    return await telegram_worker.logout()


@router.post("/api/telegram/session/delete")
async def telegram_delete_session():
    return await telegram_worker.delete_session()


@router.get("/api/telegram/dialogs")
async def telegram_dialogs():
    try:
        return {"dialogs": await telegram_worker.list_dialogs()}
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/telegram/channels")
async def telegram_save_channels(body: ChannelSelectionIn):
    try:
        rows = await telegram_worker.save_selection(set(body.enabled_ids))
        return {"channels": rows}
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/telegram/channels/add")
async def telegram_add_channel(body: ChannelAddIn):
    try:
        channel = await telegram_worker.add_channel(body.query)
        return {"channel": channel, "channels": await db.list_channels()}
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/api/telegram/channels/{channel_id}")
async def telegram_remove_channel(channel_id: str):
    try:
        rows = await telegram_worker.remove_channel(channel_id)
        return {"channels": rows}
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/api/bybit/assets")
async def bybit_assets():
    return await bybit_trader.assets()


@router.post("/api/bybit/positions/{symbol}/close")
async def bybit_close_position(symbol: str):
    try:
        result = await bybit_trader.close_symbol(symbol.upper())
        return {"ok": True, "result": result, "positions": await bybit_trader.positions()}
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/bybit/connect")
async def bybit_connect(body: BybitKeysIn):
    try:
        return await bybit_trader.check_and_save(body.api_key, body.api_secret, body.demo)
    except Exception as exc:
        await db.set_setting("bybit_connected", "0")
        await hub.emit_log("ERROR", f"Bybit: {exc}")
        raise HTTPException(400, str(exc)) from exc


@router.post("/api/settings")
async def save_settings(body: TradeSettingsIn):
    current = await db.public_settings()
    provider = resolve_provider(body.llm_provider, body.grok_model)
    if provider != str(current.get("llm_provider") or ""):
        await db.set_setting("xai_api_key", "", secret=True)
        await db.set_setting("deepseek_api_key", "", secret=True)
    llm_api_key = body.llm_api_key.strip()
    if not llm_api_key:
        llm_api_key = (
            body.deepseek_api_key.strip()
            if provider == "deepseek"
            else body.xai_api_key.strip()
        )
    if llm_api_key:
        await db.set_setting(llm_key_setting(provider), llm_api_key, secret=True)
    await db.set_setting("llm_provider", provider)
    await db.set_setting("grok_model", resolve_model(body.grok_model, provider))
    await db.set_setting("llm_enabled", "1" if body.llm_enabled else "0")
    await db.set_setting("risk_mode", body.risk_mode)
    await db.set_setting("risk_basis", body.risk_basis)
    await db.set_setting("risk_usdt", str(body.risk_usdt))
    await db.set_setting("risk_percent", str(body.risk_percent))
    await db.set_setting("leverage", str(body.leverage))
    await db.set_setting("breakeven_enabled", "1" if body.breakeven_enabled else "0")
    await db.set_setting("breakeven_trigger", body.breakeven_trigger)
    await db.set_setting("breakeven_trigger_percent", str(body.breakeven_trigger_percent))
    await db.set_setting("breakeven_offset_percent", str(body.breakeven_offset_percent))
    await db.set_setting("one_trade_per_symbol", "1" if body.one_trade_per_symbol else "0")
    await hub.emit_log("INFO", "Торговые настройки сохранены.")
    return await db.public_settings()


@router.post("/api/settings/llm/probe")
async def probe_settings_llm():
    llm = await db.active_llm()
    try:
        message = await probe_llm(llm["api_key"], llm["model"], llm["provider"])
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    await hub.emit_log("INFO", message)
    return {"ok": True, "message": message}


@router.get("/api/dashboard")
async def dashboard():
    return {
        "stats": await _live_stats(),
        "signals": await db.list_recent_signals(),
        "logs": await db.recent_logs(),
    }


@router.post("/api/channels/analyze-history")
async def analyze_history(request: Request):
    llm = await db.active_llm()
    content_type = (request.headers.get("content-type") or "").lower()
    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            upload = form.get("file")
            source = str(form.get("source") or "")
            channel_id = str(form.get("channel_id") or "")
            if upload is not None and hasattr(upload, "read"):
                raw = await upload.read()
                if len(raw) > 25 * 1024 * 1024:
                    raise HTTPException(400, "Файл экспорта больше 25 МБ")
                payload = json.loads(raw.decode("utf-8"))
                channel_id, title = parse_export_meta(payload)
                messages = iter_export_messages(payload)
            elif source == "telethon":
                channel_id, title, messages = await _telethon_history(channel_id, 100)
            else:
                raise HTTPException(400, "Передайте result.json или source=telethon")
        else:
            body = await request.json()
            source = str(body.get("source") or "")
            channel_id = str(body.get("channel_id") or "")
            if source != "telethon":
                raise HTTPException(400, "Для JSON укажите source=telethon или загрузите файл")
            limit = int(body.get("limit") or 100)
            channel_id, title, messages = await _telethon_history(channel_id, min(limit, 100))
        profile = await analyze_channel_history(
            channel_id=channel_id,
            title=title,
            messages=messages,
            api_key=llm["api_key"],
            model=llm["model"],
            provider=llm["provider"],
        )
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        await hub.emit_log("ERROR", f"Калибровка канала: {exc}")
        raise HTTPException(400, str(exc)) from exc
    await hub.emit_log("INFO", f"Профиль канала {profile.title}: {profile.history_count} сообщ.")
    return profile.model_dump()


@router.get("/api/channels/profile")
async def get_channel_profile(channel_id: str = ""):
    row = await db.get_channel_profile(channel_id) if channel_id else await db.get_active_channel_profile()
    profile = profile_from_dict(row)
    if profile is None:
        return {"profile": None, "profiles": await db.list_channel_profiles()}
    data = profile.model_dump()
    data["history_count"] = await db.channel_history_count(profile.channel_id)
    return {"profile": data, "profiles": await db.list_channel_profiles()}


@router.put("/api/channels/profile")
async def put_channel_profile(body: ChannelProfileIn):
    current = await db.get_channel_profile(body.channel_id)
    if current is None:
        raise HTTPException(404, "Профиль канала не найден")
    merged = dict(current)
    merged.update(body.model_dump())
    merged["custom_parsing_prompt"] = _ensure_parser_schema(str(merged.get("custom_parsing_prompt") or ""))
    await db.save_channel_profile(body.channel_id, body.title or str(current.get("title") or ""), merged)
    stored = profile_from_dict(await db.get_channel_profile(body.channel_id))
    await hub.emit_log("INFO", f"Профиль канала {body.channel_id} сохранён.")
    return stored.model_dump() if stored else merged


@router.post("/api/channels/history")
async def load_channel_history(request: Request):
    """Догружает историю для бэктеста: JSON-файл целиком или до 2000 сообщений Telethon."""
    content_type = (request.headers.get("content-type") or "").lower()
    try:
        if "multipart/form-data" in content_type:
            form = await request.form()
            upload = form.get("file")
            if upload is None or not hasattr(upload, "read"):
                source = str(form.get("source") or "")
                channel_id = str(form.get("channel_id") or "")
                if source != "telethon":
                    raise HTTPException(400, "Передайте файл или source=telethon")
                channel_id, title, messages = await _telethon_history(channel_id, 2000)
            else:
                raw = await upload.read()
                payload = json.loads(raw.decode("utf-8"))
                channel_id, title = parse_export_meta(payload)
                messages = iter_export_messages(payload)
        else:
            body = await request.json()
            if str(body.get("source") or "") != "telethon":
                raise HTTPException(400, "Укажите source=telethon")
            channel_id, title, messages = await _telethon_history(str(body.get("channel_id") or ""), 2000)
        await db.replace_channel_history(
            channel_id,
            [
                {
                    "msg_id": item.msg_id,
                    "date_unixtime": item.date_unixtime,
                    "reply_to_msg_id": item.reply_to_message_id,
                    "text": item.text,
                }
                for item in messages
            ],
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"channel_id": channel_id, "title": title, "history_count": len(messages)}


@router.post("/api/backtest/run")
async def backtest_run(body: BacktestRunIn):
    profile = await db.get_channel_profile(body.channel_id) if body.channel_id else await db.get_active_channel_profile()
    if profile is None:
        raise HTTPException(400, "Сначала выполните калибровку канала")
    channel_id = str(profile["channel_id"])
    # Если история пришла из Telethon только для калибровки (100), догружаем до 2000.
    count = await db.channel_history_count(channel_id)
    # Калибровка Telethon сохраняет 100 сообщений; для бэктеста догружаем до 2000.
    # Полный JSON-экспорт не перезаписываем.
    if 0 < count <= 100:
        try:
            resolved_id, _title, rows = await telegram_worker.fetch_channel_history(channel_id, 2000)
            if rows and len(rows) > count:
                messages = [
                    HistoryMessage(
                        msg_id=int(item["msg_id"]),
                        date_unixtime=int(item["date_unixtime"]),
                        text=str(item["text"]),
                        reply_to_message_id=item.get("reply_to_message_id"),
                    )
                    for item in rows
                ]
                await db.replace_channel_history(
                    resolved_id if resolved_id == channel_id else channel_id,
                    [
                        {
                            "msg_id": item.msg_id,
                            "date_unixtime": item.date_unixtime,
                            "reply_to_msg_id": item.reply_to_message_id,
                            "text": item.text,
                        }
                        for item in messages
                    ],
                )
        except Exception:
            pass
    params = body.model_dump()
    params["channel_id"] = channel_id
    run_id = await start_backtest_run(params)
    return {"run_id": run_id, "status": "queued"}


@router.get("/api/backtest/{run_id}/trades/{msg_id}/klines")
async def backtest_trade_klines(run_id: str, msg_id: int):
    try:
        return await load_trade_klines(run_id, msg_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/api/backtest/{run_id}")
async def backtest_status(run_id: str):
    row = await db.get_backtest_run(run_id)
    if row is None:
        raise HTTPException(404, "Прогон не найден")
    return {
        "run_id": row["run_id"],
        "channel_id": row["channel_id"],
        "status": row["status"],
        "params": row.get("params") or {},
        "result": row.get("result"),
        "error": row.get("error"),
        "progress": get_run_progress(run_id),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
    }


async def _telethon_history(channel_id: str, limit: int) -> tuple[str, str, list[HistoryMessage]]:
    target = channel_id.strip()
    if not target:
        enabled = await db.enabled_channel_ids()
        if not enabled:
            raise HTTPException(400, "Выберите канал или включите его во вкладке Подключения")
        target = enabled[0]
    resolved_id, title, rows = await telegram_worker.fetch_channel_history(target, limit)
    messages = [
        HistoryMessage(
            msg_id=int(item["msg_id"]),
            date_unixtime=int(item["date_unixtime"]),
            text=str(item["text"]),
            reply_to_message_id=item.get("reply_to_message_id"),
        )
        for item in rows
    ]
    return resolved_id or target, title, messages


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await hub.connect(websocket)
    try:
        await websocket.send_json(
            {
                "type": "hello",
                "payload": {
                    "telegram": telegram_worker.snapshot(),
                    "bybit": await bybit_trader.status(),
                    "stats": await _live_stats(),
                },
            }
        )
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await hub.disconnect(websocket)
    except Exception:
        await hub.disconnect(websocket)
