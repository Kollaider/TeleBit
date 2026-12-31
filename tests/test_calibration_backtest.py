"""Проверки нормализации экспорта, кэша свечей и симуляции бэктеста."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from app.backtester import (
    apply_risk_to_trades,
    compare_channel_result,
    format_exit_label,
    simulate_trade,
    summarize_trades,
    trade_margin_usdt,
    trade_pnl_usdt,
)
from app.channel_profiler import (
    listed_price_multiplier,
    match_noise_pattern,
    sanitize_noise_patterns,
    scale_parsed_prices,
)
from app.market_data import MarketDataStore, missing_ranges
from app.noise import profile_noise_reason
from app.regex_parser import parse_regex
from app.tg_export import iter_export_messages, normalize_tg_text, parse_export_meta

EXPORT_PATH = (
    Path(__file__).resolve().parents[1]
    / "data copy"
    / "chat_history"
    / "ChatExport_2026-12-24_Crypto"
    / "ChatExport_2026-12-24"
    / "result.json"
)

ASTER_TEXT = [
    "🔴 ",
    {"type": "hashtag", "text": "#ASTER"},
    "/USDT Short\n💰 Leverage: Cross (5X)\n\n✅ Entry Zone: 0.7025 - 0.7084 \n\n🎯 Take-Profit Targets:\n1) 0.6862\n\nStop Target: 0.7132",
]


class NormalizeTests(unittest.TestCase):
    def test_normalize_hashtag_array(self) -> None:
        text = normalize_tg_text(ASTER_TEXT)
        self.assertIn("#ASTER", text)
        self.assertIn("Entry Zone: 0.7025 - 0.7084", text)
        self.assertTrue(text.startswith("🔴 "))

    def test_normalize_plain_string(self) -> None:
        self.assertEqual(normalize_tg_text("hello"), "hello")

    def test_export_skips_service_and_parses_aster(self) -> None:
        payload = {
            "name": "Zuzu x CH Beta NIC",
            "id": 3470185284,
            "messages": [
                {"id": 1, "type": "service", "date_unixtime": "1", "text": ""},
                {
                    "id": 206,
                    "type": "message",
                    "date_unixtime": "1768207561",
                    "text": ASTER_TEXT,
                },
            ],
        }
        channel_id, title = parse_export_meta(payload)
        self.assertEqual(channel_id, "3470185284")
        self.assertEqual(title, "Zuzu x CH Beta NIC")
        rows = iter_export_messages(payload)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].msg_id, 206)
        parsed = parse_regex(rows[0].text)
        self.assertEqual(parsed.action, "NEW_ORDER")
        self.assertEqual(parsed.side, "SELL")
        self.assertEqual(parsed.symbol, "ASTERUSDT")
        bad = r"📣.*Short|Long.*❌|✅|🟠"
        self.assertIsNone(match_noise_pattern(rows[0].text, [bad]))
        self.assertEqual(
            sanitize_noise_patterns([bad, "Сработал стоп-лосс"], [rows[0].text, "Сработал стоп-лосс"]),
            ["Сработал стоп-лосс"],
        )
        self.assertAlmostEqual(parsed.entry_from or 0, 0.7025)
        self.assertAlmostEqual(parsed.entry_to or 0, 0.7084)
        self.assertIsNotNone(parsed.stop)
        self.assertTrue(parsed.take_profits)
        mog = parse_regex(
            "🟢 #1000000MOG/USDT Long\n✅ Entry Target: 0.1055 (Entry as market)\n"
            "Take-Profit Targets:\n1) 0.1063861\nStop Target: 0.1044054"
        )
        self.assertEqual(mog.symbol, "1000000MOGUSDT")
        pepe = parse_regex(
            "🟢 #1000PEPE/USDT Long\n✅ Entry Zone: 0.010 - 0.011\n"
            "Take-Profit Targets:\n1) 0.012\nStop Target: 0.009"
        )
        self.assertEqual(pepe.symbol, "1000PEPEUSDT")
        pepes = parse_regex(
            "🔴 #PEPE/USDT Short\n✅ Entry Zone: 3.8701E-6 - 3.8869E-6\n"
            "Take-Profit Targets:\n1) 0.0000038377\nStop Target: 0.0000039121"
        )
        self.assertEqual(pepes.symbol, "PEPEUSDT")
        self.assertAlmostEqual(pepes.entry_from or 0, 3.8701e-6)
        self.assertAlmostEqual(pepes.entry_to or 0, 3.8869e-6)
        self.assertAlmostEqual(pepes.stop.value if pepes.stop else 0, 3.9121e-6)
        self.assertEqual(listed_price_multiplier("PEPEUSDT", "1000PEPEUSDT"), 1000.0)
        scale_parsed_prices(pepes, 1000.0)
        self.assertAlmostEqual(pepes.entry_from or 0, 0.0038701)
        self.assertAlmostEqual(pepes.stop.value if pepes.stop else 0, 0.0039121)

    def test_real_export_sample_if_present(self) -> None:
        if not EXPORT_PATH.is_file():
            self.skipTest("result.json not found")
        payload = json.loads(EXPORT_PATH.read_text(encoding="utf-8"))
        rows = iter_export_messages(payload)
        self.assertGreater(len(rows), 100)
        aster = next(item for item in rows if "#ASTER" in item.text and "Entry Zone" in item.text)
        parsed = parse_regex(aster.text)
        self.assertEqual(parsed.symbol, "ASTERUSDT")
        update = next(item for item in rows if "Сработал стоп-лосс" in item.text)
        self.assertIsNotNone(
            match_noise_pattern(update.text, [r"сработал\s+стоп", r"достигнут(?:ы)?\s+(?:все\s+)?тейк"])
        )
        self.assertEqual(
            profile_noise_reason(update.text, [r"сработал\s+стоп"]),
            "profile_noise",
        )
        bad = r"📣.*Short|Long.*❌|✅|🟠"
        self.assertIsNone(match_noise_pattern(aster.text, [bad]))
        self.assertIsNotNone(match_noise_pattern(update.text, [bad, r"сработал\s+стоп"]))
        self.assertEqual(sanitize_noise_patterns([bad, r"сработал\s+стоп"], [aster.text, update.text]), [r"сработал\s+стоп"])


class MarketDataTests(unittest.TestCase):
    def test_missing_ranges(self) -> None:
        existing = {960, 1020, 1140}
        gaps = missing_ranges(existing, 960, 1140)
        self.assertEqual(gaps, [(1080, 1080)])

    def test_ensure_klines_skips_api_when_cached(self) -> None:
        async def _run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                store = MarketDataStore()
                store._db = None
                import app.market_data as md

                original = md.KLINES_DB_PATH
                md.KLINES_DB_PATH = Path(tmp) / "klines.db"
                try:
                    await store.connect()
                    start = 1_700_000_000
                    start -= start % 60
                    rows = [(start + i * 60, 1.0, 1.1, 0.9, 1.05, 10.0) for i in range(5)]
                    await store.upsert_klines("BTCUSDT", rows)

                    def boom(*_args, **_kwargs):
                        raise AssertionError("API must not be called")

                    store._fetch_chunk = boom  # type: ignore[method-assign]
                    written = await store.ensure_klines("BTCUSDT", start, start + 4 * 60)
                    self.assertEqual(written, 0)
                    loaded = await store.load_klines("BTCUSDT", start, start + 4 * 60)
                    self.assertEqual(len(loaded), 5)
                finally:
                    await store.close()
                    md.KLINES_DB_PATH = original

        asyncio.run(_run())


class BacktestSimTests(unittest.TestCase):
    def _candles(self, start: int, rows: list[tuple[float, float, float, float]]) -> list[dict]:
        out = []
        for index, (o, h, l, c) in enumerate(rows):
            out.append({"ts": start + index * 60, "open": o, "high": h, "low": l, "close": c, "volume": 1})
        return out

    def test_market_tp_and_fees(self) -> None:
        start = 1_700_000_000
        candles = self._candles(
            start,
            [
                (100, 100.2, 99.8, 100),
                (100, 103.5, 99.9, 103),
            ],
        )
        result = simulate_trade(
            side="BUY",
            candles=candles,
            signal_ts=start,
            entry_mode="market",
            entry=100,
            entry_from=None,
            entry_to=None,
            stop=98,
            take_profits=[103],
            zone_ttl_minutes=240,
            zone_fill="mid",
            leverage=1,
            breakeven_enabled=False,
            breakeven_trigger="tp1",
            breakeven_trigger_percent=1,
            breakeven_offset_percent=0.05,
            hold_hours=24,
        )
        self.assertEqual(result["exit_reason"], "tp")
        self.assertEqual(result["exit_label"], "TP1")
        self.assertGreater(result["pnl_pct"], 0)
        self.assertAlmostEqual(result["entry_price"], 100)

    def test_zone_fill_and_sl(self) -> None:
        start = 1_700_000_000
        candles = self._candles(
            start,
            [
                (110, 111, 109, 110),
                (110, 110.5, 104.5, 105),
                (105, 105.2, 97, 98),
            ],
        )
        result = simulate_trade(
            side="BUY",
            candles=candles,
            signal_ts=start,
            entry_mode="zone",
            entry=None,
            entry_from=104,
            entry_to=106,
            stop=99,
            take_profits=[120],
            zone_ttl_minutes=240,
            zone_fill="mid",
            leverage=1,
            breakeven_enabled=False,
            breakeven_trigger="tp1",
            breakeven_trigger_percent=1,
            breakeven_offset_percent=0.05,
            hold_hours=24,
        )
        self.assertEqual(result["entry_mode"], "zone")
        self.assertAlmostEqual(result["entry_price"], 105)
        self.assertEqual(result["exit_reason"], "sl")
        self.assertEqual(result["exit_label"], "SL")
        self.assertLess(result["pnl_pct"], 0)

    def test_zone_mid_waits_until_price_traded(self) -> None:
        start = 1_700_000_000
        candles = self._candles(
            start,
            [
                (110, 111, 109, 110),
                (104.2, 104.4, 104.1, 104.3),
                (104.8, 105.2, 104.7, 105.0),
                (105, 105.1, 97, 98),
            ],
        )
        result = simulate_trade(
            side="BUY",
            candles=candles,
            signal_ts=start,
            entry_mode="zone",
            entry=None,
            entry_from=104,
            entry_to=106,
            stop=99,
            take_profits=[120],
            zone_ttl_minutes=240,
            zone_fill="mid",
            leverage=1,
            breakeven_enabled=False,
            breakeven_trigger="tp1",
            breakeven_trigger_percent=1,
            breakeven_offset_percent=0.05,
            hold_hours=24,
        )
        self.assertEqual(result["entry_ts"], start + 120)
        self.assertAlmostEqual(result["entry_price"], 105)
        fill = next(item for item in result["events"] if item["kind"] == "fill")
        fill_candle = candles[2]
        self.assertGreaterEqual(fill["price"], fill_candle["low"])
        self.assertLessEqual(fill["price"], fill_candle["high"])

    def test_same_candle_sl_before_tp(self) -> None:
        start = 1_700_000_000
        candles = self._candles(start, [(100, 104, 97, 101)])
        result = simulate_trade(
            side="BUY",
            candles=candles,
            signal_ts=start,
            entry_mode="market",
            entry=100,
            entry_from=None,
            entry_to=None,
            stop=98,
            take_profits=[103],
            zone_ttl_minutes=240,
            zone_fill="mid",
            leverage=1,
            breakeven_enabled=False,
            breakeven_trigger="tp1",
            breakeven_trigger_percent=1,
            breakeven_offset_percent=0.05,
            hold_hours=24,
        )
        self.assertEqual(result["exit_reason"], "sl")
        self.assertEqual(result["exit_label"], "SL")

    def test_breakeven_after_tp1(self) -> None:
        start = 1_700_000_000
        candles = self._candles(
            start,
            [
                (100, 100.1, 99.9, 100),
                (100, 102.2, 99.95, 102),
                (102, 102.1, 99.9, 100),
            ],
        )
        result = simulate_trade(
            side="BUY",
            candles=candles,
            signal_ts=start,
            entry_mode="market",
            entry=100,
            entry_from=None,
            entry_to=None,
            stop=97,
            take_profits=[102, 108],
            zone_ttl_minutes=240,
            zone_fill="mid",
            leverage=2,
            breakeven_enabled=True,
            breakeven_trigger="tp1",
            breakeven_trigger_percent=1,
            breakeven_offset_percent=0.0,
            hold_hours=24,
        )
        self.assertIn("TP1", result["hits"])
        self.assertIn("BE", result["hits"])
        self.assertIn("SL", result["hits"])
        self.assertEqual(result["exit_label"], "TP1 → SL в БУ")
        self.assertEqual(
            format_exit_label(hits=["TP1", "TP2"], exit_reason="tp", status="closed_win"),
            "TP2",
        )
        kinds = [item["kind"] for item in result["events"]]
        self.assertEqual(kinds[:2], ["signal", "fill"])
        self.assertIn("tp1", kinds)
        self.assertIn("be", kinds)
        self.assertIn("sl", kinds)
        stamps = [int(item["ts"]) for item in result["events"] if item.get("ts") is not None]
        self.assertEqual(stamps, sorted(stamps))

    def test_summarize(self) -> None:
        stats = summarize_trades(
            [
                {
                    "status": "closed_win",
                    "pnl_pct": 2.0,
                    "pnl_usdt": 20.0,
                    "pnl_account_pct": 2.0,
                    "exit_ts": 1,
                    "symbol": "BTCUSDT",
                },
                {
                    "status": "closed_loss",
                    "pnl_pct": -1.0,
                    "pnl_usdt": -10.0,
                    "pnl_account_pct": -0.98,
                    "exit_ts": 2,
                    "symbol": "ETHUSDT",
                },
            ],
            start_balance=1000.0,
        )
        self.assertEqual(stats["winrate"], 50.0)
        self.assertEqual(stats["net_pnl_usdt"], 10.0)
        self.assertEqual(stats["net_pnl_pct"], 1.0)
        self.assertGreaterEqual(stats["max_drawdown_usdt"], 10.0)

    def test_risk_percent_sizes_margin_and_dollars(self) -> None:
        settings = {
            "risk_mode": "percent",
            "risk_percent": 1,
            "risk_usdt": 10,
            "bybit_balance_usdt": 1000,
        }
        self.assertEqual(trade_margin_usdt(settings, 1000), 10.0)
        self.assertEqual(trade_pnl_usdt(10.0, 12.0), 1.2)
        trades = [
            {
                "status": "closed_win",
                "pnl_pct": 10.0,
                "entry_ts": 1,
                "exit_ts": 2,
                "signal_ts": 1,
                "msg_id": 1,
            }
        ]
        end = apply_risk_to_trades(trades, settings, 1000.0)
        self.assertEqual(trades[0]["margin_usdt"], 10.0)
        self.assertEqual(trades[0]["pnl_usdt"], 1.0)
        self.assertEqual(end, 1001.0)

    def test_stop_risk_sizes_from_stop_distance(self) -> None:
        settings = {
            "risk_mode": "percent",
            "risk_basis": "stop",
            "risk_percent": 5,
            "risk_usdt": 10,
            "leverage": 10,
            "bybit_balance_usdt": 1000,
        }
        trades = [
            {
                "status": "closed_loss",
                "pnl_pct": -15.0,
                "entry_price": 100.0,
                "stop": 98.5,
                "leverage": 10,
                "entry_ts": 1,
                "exit_ts": 2,
                "signal_ts": 1,
                "msg_id": 1,
            }
        ]
        apply_risk_to_trades(trades, settings, 1000.0)
        self.assertAlmostEqual(trades[0]["margin_usdt"], (50 / 0.015) / 10, places=6)
        self.assertAlmostEqual(trades[0]["pnl_usdt"], -50.0, places=4)

    def test_risk_usdt_mode_uses_fixed_margin(self) -> None:
        settings = {"risk_mode": "usdt", "risk_usdt": 25, "risk_percent": 1}
        self.assertEqual(trade_margin_usdt(settings, 1000), 25.0)

    def test_channel_compare_mismatch(self) -> None:
        verdict = compare_channel_result(
            [{"text": "Достигнут тейк-профит 1"}],
            "sl",
            ["SL"],
        )
        self.assertEqual(verdict, "mismatch")
        matched = compare_channel_result(
            [{"text": "Сработал стоп-лосс"}],
            "sl",
            ["SL"],
        )
        self.assertEqual(matched, "match")


if __name__ == "__main__":
    unittest.main()
