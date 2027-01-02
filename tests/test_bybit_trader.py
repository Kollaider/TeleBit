import unittest

from app.bybit_trader import (
    closed_trade_status,
    margin_usdt,
    match_closed_pnl,
    position_margin_usdt,
    position_notional_usdt,
    round_step,
    split_tp_quantities,
    stamp_to_ms,
    symbol_has_exposure,
)


class QtyHelpersTests(unittest.TestCase):
    def test_round_step_down(self) -> None:
        self.assertEqual(round_step(0.0019, "0.001"), "0.001")
        self.assertEqual(round_step(48875.76, "0.10"), "48875.70")

    def test_margin_usdt_fixed(self) -> None:
        self.assertEqual(margin_usdt({"risk_mode": "usdt", "risk_usdt": 10}), 10.0)

    def test_margin_percent(self) -> None:
        self.assertEqual(
            margin_usdt({"risk_mode": "percent", "bybit_balance_usdt": 5000, "risk_percent": 1}),
            50.0,
        )

    def test_margin_defaults_to_percent(self) -> None:
        self.assertEqual(
            margin_usdt({"bybit_balance_usdt": 5000, "risk_percent": 1}),
            50.0,
        )

    def test_stop_risk_keeps_loss_when_leverage_changes(self) -> None:
        settings = {
            "risk_mode": "percent",
            "risk_basis": "stop",
            "risk_percent": 5,
            "bybit_balance_usdt": 1000,
        }
        notional_10 = position_notional_usdt(settings, 10, 100, 98.5)
        notional_50 = position_notional_usdt(settings, 50, 100, 98.5)
        self.assertAlmostEqual(notional_10, 50 / 0.015)
        self.assertAlmostEqual(notional_10, notional_50)
        self.assertAlmostEqual(position_margin_usdt(settings, 10, 100, 98.5), notional_10 / 10)
        self.assertAlmostEqual(position_margin_usdt(settings, 50, 100, 98.5), notional_50 / 50)

    def test_symbol_busy_from_position(self) -> None:
        self.assertTrue(
            symbol_has_exposure(
                "BTCUSDT",
                positions=[{"symbol": "BTCUSDT", "size": 0.01}],
                trades=[],
            )
        )

    def test_symbol_busy_from_pending_trade(self) -> None:
        self.assertTrue(
            symbol_has_exposure(
                "ethusdt",
                positions=[],
                trades=[{"symbol": "ETHUSDT", "status": "pending"}],
            )
        )

    def test_symbol_busy_from_open_order(self) -> None:
        self.assertTrue(
            symbol_has_exposure(
                "SOLUSDT",
                positions=[],
                trades=[],
                orders=[{"symbol": "SOLUSDT"}],
            )
        )

    def test_split_two_take_profits(self) -> None:
        self.assertEqual(split_tp_quantities("1.000", 2, "0.001"), ["0.500", "0.500"])

    def test_split_last_tp_gets_remainder(self) -> None:
        parts = split_tp_quantities("1.000", 3, "0.001")
        self.assertEqual(parts, ["0.333", "0.333", "0.334"])

    def test_symbol_free_after_close(self) -> None:
        self.assertFalse(
            symbol_has_exposure(
                "BTCUSDT",
                positions=[{"symbol": "ETHUSDT", "size": 1}],
                trades=[{"symbol": "BTCUSDT", "status": "closed_win"}],
                orders=[],
            )
        )


class ClosedPnlMatchTests(unittest.TestCase):
    def test_match_sums_partial_closes(self) -> None:
        rows = [
            {
                "orderId": "tp1",
                "closedSize": "0.002",
                "closedPnl": "1.25",
                "createdTime": "1000",
                "updatedTime": "2000",
            },
            {
                "orderId": "sl",
                "closedSize": "0.003",
                "closedPnl": "-0.40",
                "createdTime": "1000",
                "updatedTime": "3000",
            },
        ]
        matched = match_closed_pnl(rows, since_ms=500, qty=0.005)
        self.assertIsNotNone(matched)
        assert matched is not None
        self.assertAlmostEqual(matched["pnl"], 0.85)
        self.assertEqual(matched["ids"], ["tp1", "sl"])

    def test_incomplete_close_waits(self) -> None:
        rows = [
            {
                "orderId": "tp1",
                "closedSize": "0.002",
                "closedPnl": "1.25",
                "createdTime": "1000",
                "updatedTime": "2000",
            }
        ]
        self.assertIsNone(match_closed_pnl(rows, since_ms=500, qty=0.005))

    def test_ignores_previous_trade_and_used_ids(self) -> None:
        rows = [
            {
                "orderId": "old",
                "closedSize": "0.005",
                "closedPnl": "-1.0",
                "createdTime": "1000",
                "updatedTime": "1500",
            },
            {
                "orderId": "new",
                "closedSize": "0.005",
                "closedPnl": "2.77",
                "createdTime": "4000",
                "updatedTime": "9000",
            },
        ]
        matched = match_closed_pnl(rows, since_ms=3000, qty=0.005, used_ids={"old"})
        self.assertIsNotNone(matched)
        assert matched is not None
        self.assertAlmostEqual(matched["pnl"], 2.77)
        self.assertEqual(matched["ids"], ["new"])

    def test_zero_pnl_is_not_a_win(self) -> None:
        self.assertEqual(closed_trade_status(0.0), "closed_loss")
        self.assertEqual(closed_trade_status(0.01), "closed_win")
        self.assertEqual(closed_trade_status(-0.01), "closed_loss")

    def test_stamp_to_ms(self) -> None:
        self.assertEqual(stamp_to_ms("2026-12-30T09:25:14Z"), 1798622714000)


if __name__ == "__main__":
    unittest.main()
