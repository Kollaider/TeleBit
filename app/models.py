"""Pydantic-схемы настроек, сигналов и ответов API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class Level(BaseModel):
    kind: Literal["price", "pips"] = "price"
    value: float


class TakeProfit(BaseModel):
    index: int
    level: Level
    volume_weight: float = 1.0


class ParsedSignal(BaseModel):
    """Строгий результат разбора сообщения канала."""

    action: str = "IGNORE"
    confidence: float = 0.0
    symbol: str = ""
    side: str = ""
    order_kind: str = "MARKET"
    entry: float | None = None
    entry_from: float | None = None
    entry_to: float | None = None
    stop: Level | None = None
    take_profits: list[TakeProfit] = Field(default_factory=list)
    entries: list[float] = Field(default_factory=list)
    volume: float | None = None
    open_at_market: bool = False
    close_mode: str | None = None
    close_value: float | None = None
    offset_points: int = 0
    also_breakeven: bool = False
    parser: str = "regex"

    @property
    def ignored(self) -> bool:
        return self.action == "IGNORE"

    @property
    def is_incomplete(self) -> bool:
        return self.action == "NEW_ORDER" and (self.stop is None or not self.take_profits)

    @property
    def is_trade_setup(self) -> bool:
        if self.action != "NEW_ORDER" or not self.side:
            return False
        if self.stop is not None and self.take_profits:
            return True
        if self.open_at_market:
            return True
        return self.entry is not None or self.entry_from is not None


class TelegramKeysIn(BaseModel):
    api_id: str = ""
    api_hash: str = ""


class TelegramPasswordIn(BaseModel):
    password: str


class ChannelSelectionIn(BaseModel):
    enabled_ids: list[str] = Field(default_factory=list)


class ChannelAddIn(BaseModel):
    query: str = ""


class BybitKeysIn(BaseModel):
    api_key: str = ""
    api_secret: str = ""
    demo: bool = True


class TradeSettingsIn(BaseModel):
    xai_api_key: str = ""
    deepseek_api_key: str = ""
    llm_api_key: str = ""
    llm_provider: str = "grok"
    grok_model: str = "grok-3-mini"
    llm_enabled: bool = True
    risk_mode: Literal["usdt", "percent"] = "percent"
    risk_basis: Literal["margin", "stop"] = "margin"
    risk_usdt: float = 10.0
    risk_percent: float = 1.0
    leverage: int = 10
    breakeven_enabled: bool = True
    breakeven_trigger: Literal["tp1", "percent"] = "tp1"
    breakeven_trigger_percent: float = 1.0
    breakeven_offset_percent: float = 0.05
    one_trade_per_symbol: bool = True

    @field_validator("leverage")
    @classmethod
    def _leverage_range(cls, value: int) -> int:
        return max(1, min(100, int(value)))

    @field_validator("risk_usdt", "risk_percent", "breakeven_trigger_percent", "breakeven_offset_percent")
    @classmethod
    def _non_negative(cls, value: float) -> float:
        return max(0.0, float(value))


class DetectedSymbol(BaseModel):
    raw: str = ""
    symbol: str = ""
    status: Literal["available", "mapped", "unmapped"] = "unmapped"
    bybit_symbol: str = ""


class ChannelProfile(BaseModel):
    channel_id: str = ""
    title: str = ""
    signal_keywords: list[str] = Field(default_factory=list)
    noise_patterns: list[str] = Field(default_factory=list)
    custom_parsing_prompt: str = ""
    default_leverage: int | None = None
    symbol_aliases: dict[str, str] = Field(default_factory=dict)
    detected_symbols: list[DetectedSymbol] = Field(default_factory=list)
    history_count: int = 0
    updated_at: str = ""


class ChannelProfileIn(BaseModel):
    channel_id: str
    title: str = ""
    signal_keywords: list[str] = Field(default_factory=list)
    noise_patterns: list[str] = Field(default_factory=list)
    custom_parsing_prompt: str = ""
    default_leverage: int | None = None
    symbol_aliases: dict[str, str] = Field(default_factory=dict)
    detected_symbols: list[DetectedSymbol] = Field(default_factory=list)


class AnalyzeHistoryIn(BaseModel):
    source: Literal["telethon"] = "telethon"
    channel_id: str = ""
    limit: int = 100


class BacktestRunIn(BaseModel):
    channel_id: str = ""
    zone_ttl_minutes: int = 240
    zone_fill: Literal["mid", "edge"] = "mid"
    history_limit: int = 0
    history_days: int = 0
    hold_hours: int = 168

    @field_validator("zone_ttl_minutes")
    @classmethod
    def _ttl_range(cls, value: int) -> int:
        return max(1, min(7 * 24 * 60, int(value)))

    @field_validator("hold_hours")
    @classmethod
    def _hold_range(cls, value: int) -> int:
        return max(1, min(24 * 30, int(value)))

    @field_validator("history_days")
    @classmethod
    def _history_days_range(cls, value: int) -> int:
        return max(0, min(3650, int(value)))


class StatusOut(BaseModel):
    telegram: dict[str, Any]
    bybit: dict[str, Any]
    settings: dict[str, Any]
    stats: dict[str, Any]
