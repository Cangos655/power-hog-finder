"""Tests for the cost calculation.

Run with:  python3 -m unittest discover -s tests
No Home Assistant needed: calc.py is loaded without the integration's
__init__ (which imports Home Assistant).
"""

from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from pathlib import Path

PKG_DIR = (
    Path(__file__).resolve().parent.parent / "custom_components" / "power_hog_finder"
)
PKG = "phf_under_test"


def _load(name: str):
    if PKG not in sys.modules:
        pkg = types.ModuleType(PKG)
        pkg.__path__ = [str(PKG_DIR)]
        sys.modules[PKG] = pkg
    full = f"{PKG}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PKG_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


_load("const")
calc = _load("calc")


class PriceUnitTest(unittest.TestCase):
    def test_units(self):
        self.assertAlmostEqual(calc.price_to_eur_per_kwh(0.32, "EUR/kWh"), 0.32)
        self.assertAlmostEqual(calc.price_to_eur_per_kwh(0.32, "€/kWh"), 0.32)
        self.assertAlmostEqual(calc.price_to_eur_per_kwh(32, "ct/kWh"), 0.32)
        self.assertAlmostEqual(calc.price_to_eur_per_kwh(32, "Cent/kWh"), 0.32)
        self.assertAlmostEqual(calc.price_to_eur_per_kwh(320, "EUR/MWh"), 0.32)
        self.assertAlmostEqual(calc.price_to_eur_per_kwh(0.32, None), 0.32)


class DeviceCostTest(unittest.TestCase):
    def test_fixed_price_one_week(self):
        # 0.1 kWh every hour for 7 days = 2.4 kWh/day
        hourly = {h: 0.1 for h in range(7 * 24)}
        cost = calc.device_cost(hourly, fixed_price=0.30)
        self.assertAlmostEqual(cost.kwh_day, 2.4)
        self.assertAlmostEqual(cost.cost_day, 0.72)
        self.assertAlmostEqual(cost.cost_month, 0.72 * 365.25 / 12)
        self.assertAlmostEqual(cost.cost_year, 0.72 * 365)
        self.assertEqual(cost.hours, 168)
        self.assertFalse(cost.dynamic_price)

    def test_dynamic_price_weights_by_hour(self):
        # 1 kWh at a cheap hour, 0 kWh at an expensive one
        hourly = {0: 1.0, 1: 0.0}
        prices = {0: 0.10, 1: 0.50}
        cost = calc.device_cost(hourly, fixed_price=0.30, hourly_price=prices)
        self.assertAlmostEqual(cost.cost_day, 0.10 / 2 * 24)
        self.assertTrue(cost.dynamic_price)

    def test_missing_price_hours_fall_back_to_fixed(self):
        hourly = {0: 1.0, 1: 1.0}
        cost = calc.device_cost(hourly, fixed_price=0.30, hourly_price={0: 0.10})
        self.assertAlmostEqual(cost.cost_day, (0.10 + 0.30) / 2 * 24)

    def test_short_history_is_averaged_over_available_hours(self):
        hourly = {h: 0.05 for h in range(12)}  # half a day of data
        cost = calc.device_cost(hourly, fixed_price=0.30)
        self.assertAlmostEqual(cost.kwh_day, 1.2)

    def test_meter_with_gaps_uses_the_whole_span(self):
        # A washing machine: 2 rows in 48 hours, the second holds 1 kWh
        # used while the sensor was unavailable.
        hourly = {0: 0.0, 47: 1.0}
        cost = calc.device_cost(hourly, fixed_price=0.30, span_hours=48)
        self.assertAlmostEqual(cost.kwh_day, 0.5)
        self.assertEqual(cost.hours, 48)

    def test_no_data(self):
        self.assertIsNone(calc.device_cost({}, fixed_price=0.30))
        self.assertIsNone(calc.device_cost({0: None}, fixed_price=0.30))

    def test_negative_change_is_ignored(self):
        hourly = {0: 1.0, 1: -500.0}  # meter reset
        cost = calc.device_cost(hourly, fixed_price=1.0)
        self.assertAlmostEqual(cost.kwh_day, 12.0)

    def test_power_to_energy(self):
        hourly = calc.hourly_kwh_from_power({0: 100.0, 1: None, 2: -3.0})
        self.assertEqual(hourly, {0: 0.1, 2: 0.0})
        cost = calc.device_cost(hourly, fixed_price=0.30, source="power")
        self.assertEqual(cost.source, "power")
        self.assertAlmostEqual(cost.kwh_day, 1.2)


class RankingTest(unittest.TestCase):
    def _dev(self, key, cost_day):
        return calc.RankedDevice(
            key=key,
            name=key,
            cost=calc.DeviceCost(kwh_day=0, cost_day=cost_day, hours=1, source="energy"),
        )

    def test_rank_and_share(self):
        ranked = calc.rank_devices(
            [self._dev("a", 0.25), self._dev("b", 0.75), self._dev("c", 0.0)]
        )
        self.assertEqual([d.key for d in ranked], ["b", "a", "c"])
        self.assertEqual([d.rank for d in ranked], [1, 2, 3])
        self.assertAlmostEqual(ranked[0].share, 75.0)
        self.assertAlmostEqual(ranked[2].share, 0.0)

    def test_all_zero(self):
        ranked = calc.rank_devices([self._dev("a", 0.0)])
        self.assertEqual(ranked[0].share, 0.0)


if __name__ == "__main__":
    unittest.main()
