import unittest

from app.bybit_trader import margin_usdt, round_step, split_tp_quantities, symbol_has_exposure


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


if __name__ == "__main__":
    unittest.main()
