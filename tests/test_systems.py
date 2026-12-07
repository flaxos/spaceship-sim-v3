import math
import unittest

from flight_lab.systems import DriveBank, ShipSystems


class SystemsTests(unittest.TestCase):
    def test_mass_depletion_and_tsiolkovsky_dv(self):
        sys = ShipSystems()
        dt = 1.0 / 60.0
        m0 = sys.mass_kg
        dv0 = sys.remaining_dv_mps
        self.assertEqual(m0, 1000.0)
        for _ in range(600):  # 10 s at full thrust
            avail, _, _ = sys.available_limits(dt)
            self.assertAlmostEqual(avail, 1.0)
            sys.step_after_forces(dt, 1.0, 0.0)
        self.assertAlmostEqual(sys.main_fuel_kg, 110.0, places=9)
        self.assertAlmostEqual(sys.mass_kg, 990.0, places=9)
        self.assertLess(sys.remaining_dv_mps, dv0)
        self.assertAlmostEqual(dv0 - sys.remaining_dv_mps, 1000.0 * math.log(1000.0 / 990.0), places=6)

        # Zero thrust leaves fuel untouched
        fuel_before = sys.main_fuel_kg
        rcs_before = sys.rcs_fuel_kg
        sys.step_after_forces(dt, 0.0, 0.0)
        self.assertEqual(sys.main_fuel_kg, fuel_before)
        self.assertEqual(sys.rcs_fuel_kg, rcs_before)

    def test_thermal_derate_trip_cooldown_and_reset(self):
        sys = ShipSystems()
        dt = 1.0 / 60.0
        saw_derate = False
        saw_trip = False
        for _ in range(60 * 90):
            avail, _, reasons = sys.available_limits(dt)
            if "thermal_derate" in reasons:
                saw_derate = True
                self.assertLess(avail, 1.0)
                self.assertGreater(avail, 0.0)
            if "thermal_trip" in reasons:
                saw_trip = True
                self.assertEqual(avail, 0.0)
                break
            sys.step_after_forces(dt, avail, 0.0)
        self.assertTrue(saw_derate)
        self.assertTrue(saw_trip)
        with self.assertRaisesRegex(ValueError, "drive_too_hot"):
            sys.set_breaker("drive", "reset")
        # Cool down under zero thrust with COOL_PURGE
        sys.set_radiator_mode("COOL_PURGE")
        for _ in range(60 * 60):
            sys.step_after_forces(dt, 0.0, 0.0)
        self.assertLessEqual(sys.drive_temp_k, sys.t_reset_k)
        sys.set_breaker("drive", "reset")
        avail, _, _ = sys.available_limits(dt)
        self.assertGreater(avail, 0.0)

    def test_power_cap_and_degraded_bank_limits(self):
        sys = ShipSystems(
            banks={"a": DriveBank("a", "NOMINAL", 0.5, 1.0), "b": DriveBank("b", "ISOLATED", 0.5, 1.0)}
        )
        avail, _, reasons = sys.available_limits(1.0 / 60.0)
        self.assertAlmostEqual(avail, 0.5)
        self.assertIn("bank_limited", reasons)
        sys.set_reactor_cap(0.3)
        avail, _, reasons = sys.available_limits(1.0 / 60.0)
        self.assertLess(avail, 0.4)
        self.assertIn("power_limited", reasons)
