import unittest

from app.bybit_trader import margin_usdt, round_step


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


if __name__ == "__main__":
    unittest.main()
