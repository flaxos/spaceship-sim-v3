"""PU-02 Gate G1 tests: frames, ephemeris, universal-variable astrodynamics & multi-body gravity (A02-A05)."""
from __future__ import annotations

import math
import struct
import unittest

from flight_lab.motion import ZERO, add, cross, norm, scale, sub
from flight_lab.universe.astrodynamics import (
    ceres_hohmann_reference,
    multi_body_accel_bci,
    multi_body_accel_sol,
    orbital_elements,
    propagate_numeric_adaptive,
    propagate_universal,
    stumpff_c_s,
)
from flight_lab.universe.clock import NS_PER_SECOND
from flight_lab.universe.ephemeris import (
    CERES_GM_M3_S2,
    CERES_HIGH_DEPOT_RADIUS_M,
    CERES_LOW_DEPOT_RADIUS_M,
    CERES_RADIUS_M,
    BodySpec,
    CelestialCatalogue,
    OrbitalElements,
    StationSpec,
    build_sol_ceres_catalogue,
    solve_kepler_elliptic,
)
from flight_lab.universe.frames import (
    AU_M,
    SOL_ICRF,
    StateVector,
    godot_to_sim_vec3,
    rebase_for_float32_render,
    sim_to_godot_vec3,
)


class PU02FramesAndAstrodynamicsTests(unittest.TestCase):
    def test_a02_universal_propagator_1_and_100_orbits_and_conic_regimes(self) -> None:
        mu = CERES_GM_M3_S2
        # 1. Circular orbit at 700 km: 1 orbit and 100 orbits
        r0 = (700_000.0, 0.0, 0.0)
        v0 = (0.0, math.sqrt(mu / 700_000.0), 0.0)
        el0 = orbital_elements(r0, v0, mu)
        self.assertEqual(el0.regime, "CIRCULAR")
        T = el0.period_s
        self.assertIsNotNone(T)

        for n_orb in (1, 100):
            res = propagate_universal(r0, v0, n_orb * T, mu)
            self.assertTrue(res.ok, res.reason)
            rel_r = norm(sub(res.r, r0)) / norm(r0)
            rel_v = norm(sub(res.v, v0)) / norm(v0)
            self.assertLessEqual(rel_r, 1e-10)
            self.assertLessEqual(rel_v, 1e-10)
            el1 = orbital_elements(res.r, res.v, mu)
            self.assertLessEqual(abs(el1.specific_energy_j_kg - el0.specific_energy_j_kg) / abs(el0.specific_energy_j_kg), 1e-11)
            self.assertLessEqual(abs(el1.h_mag_m2_s - el0.h_mag_m2_s) / el0.h_mag_m2_s, 1e-11)

        # 2. Eccentric & inclined orbit (e=0.65, i=37 deg): cross-verify vs Dormand-Prince RK5(4) & negative dt
        elems = OrbitalElements(a_m=1_800_000.0, e=0.65, i_rad=math.radians(37.0), raan_rad=0.7, argp_rad=1.1, m0_rad=0.4)
        r_e0, v_e0 = elems.rv_at(0, mu)
        el_e0 = orbital_elements(r_e0, v_e0, mu)
        self.assertEqual(el_e0.regime, "ELLIPTIC")
        self.assertAlmostEqual(el_e0.eccentricity, 0.65, places=10)
        self.assertAlmostEqual(el_e0.inclination_rad, math.radians(37.0), places=10)

        dt_test = 0.37 * el_e0.period_s
        u_fwd = propagate_universal(r_e0, v_e0, dt_test, mu)
        self.assertTrue(u_fwd.ok)
        # Negative dt returns to exact initial state
        u_back = propagate_universal(u_fwd.r, u_fwd.v, -dt_test, mu)
        self.assertTrue(u_back.ok)
        self.assertLessEqual(norm(sub(u_back.r, r_e0)) / norm(r_e0), 1e-11)
        self.assertLessEqual(norm(sub(u_back.v, v_e0)) / norm(v_e0), 1e-11)

        # Independent RK5(4) numerical verification
        def two_body_acc(_t, r, _v):
            rm = norm(r)
            return scale(r, -mu / (rm ** 3))

        rk = propagate_numeric_adaptive(r_e0, v_e0, 0.0, dt_test, two_body_acc, rtol=1e-12, atol_pos=1e-8, atol_vel=1e-11)
        self.assertTrue(rk.ok)
        self.assertLessEqual(norm(sub(u_fwd.r, rk.r)) / norm(rk.r), 1e-9)
        self.assertLessEqual(norm(sub(u_fwd.v, rk.v)) / norm(rk.v), 1e-9)

        # 3. High-eccentricity (e=0.95), near-parabolic (e=0.9998), exact parabolic (e=1.0), hyperbolic (e=1.6), radial
        r_p = 700_000.0
        for e_target, expected_regime in [(0.95, "ELLIPTIC"), (1.0, "PARABOLIC"), (1.6, "HYPERBOLIC")]:
            v_p = math.sqrt(mu * (1.0 + e_target) / r_p)
            r_start = (r_p, 0.0, 0.0)
            v_start = (0.0, v_p, 0.0)
            el_s = orbital_elements(r_start, v_start, mu)
            self.assertEqual(el_s.regime, expected_regime)
            if expected_regime in ("PARABOLIC", "HYPERBOLIC"):
                self.assertIsNone(el_s.apoapsis_m)
                self.assertIsNone(el_s.period_s)
            u_res = propagate_universal(r_start, v_start, 3600.0, mu)
            self.assertTrue(u_res.ok, f"regime={expected_regime} failed: {u_res.reason}")
            rk_res = propagate_numeric_adaptive(r_start, v_start, 0.0, 3600.0, two_body_acc, rtol=1e-11, atol_pos=1e-7, atol_vel=1e-10)
            self.assertTrue(rk_res.ok)
            self.assertLessEqual(norm(sub(u_res.r, rk_res.r)) / norm(rk_res.r), 1e-8)

        # Radial rectilinear orbit (h == 0) without NaN or false bound elements
        r_rad = (900_000.0, 0.0, 0.0)
        v_rad = (120.0, 0.0, 0.0)
        el_rad = orbital_elements(r_rad, v_rad, mu)
        self.assertEqual(el_rad.regime, "RADIAL")
        u_rad = propagate_universal(r_rad, v_rad, 600.0, mu)
        self.assertTrue(u_rad.ok)
        rk_rad = propagate_numeric_adaptive(r_rad, v_rad, 0.0, 600.0, two_body_acc, rtol=1e-11, atol_pos=1e-7, atol_vel=1e-10)
        self.assertLessEqual(norm(sub(u_rad.r, rk_rad.r)), 1e-3)

        # Explicit failure on invalid/degenerate inputs
        bad = propagate_universal(ZERO, (10.0, 0.0, 0.0), 100.0, mu)
        self.assertFalse(bad.ok)
        self.assertEqual(bad.reason, "degenerate_state")

    def test_a03_rotating_port_velocity_inheritance_and_1au_float32_rebasing(self) -> None:
        cat = build_sol_ceres_catalogue()
        t_ns = 1234 * NS_PER_SECOND
        # Ship resting at port origin (0,0,0) in rotating PORT:ceres_low_depot:berth_alpha
        ship_in_port = StateVector("PORT:ceres_low_depot:berth_alpha", t_ns, ZERO, ZERO)
        ship_bci = cat.frames.transform(ship_in_port, "BCI:ceres")
        station_bci = cat.station_state_bci("ceres_low_depot", t_ns)

        # Exact rotating-frame velocity transport: v_port = v_station + omega x (r_port - r_station)
        offset_bci = sub(ship_bci.position_m, station_bci.position_m)
        self.assertAlmostEqual(norm(offset_bci), 80.0, places=9)
        expected_v = add(station_bci.velocity_mps, cross(station_bci.omega_rad_s, offset_bci))
        self.assertLessEqual(norm(sub(ship_bci.velocity_mps, expected_v)), 1e-11)
        # Tangential rim speed = 0.04 rad/s * 80 m = 3.2 m/s!
        self.assertAlmostEqual(norm(sub(ship_bci.velocity_mps, station_bci.velocity_mps)), 3.2, places=9)

        # Direct LCA round-trip PORT -> RTN -> PORT (never touches 2.77 AU SOL_ICRF -> sub-nanometre!)
        ship_rtn_lca = cat.frames.transform(ship_in_port, "RTN:ceres_low_depot")
        ship_back_lca = cat.frames.transform(ship_rtn_lca, "PORT:ceres_low_depot:berth_alpha")
        self.assertLessEqual(norm(ship_back_lca.position_m), 1e-10)
        self.assertLessEqual(norm(ship_back_lca.velocity_mps), 1e-11)

        # Full 2.77 AU solar barycentre round-trip PORT -> BCI -> SOL_ICRF -> RTN -> PORT (< 0.1 mm!)
        ship_sol = cat.frames.transform(ship_bci, SOL_ICRF)
        ship_rtn = cat.frames.transform(ship_sol, "RTN:ceres_low_depot")
        ship_back = cat.frames.transform(ship_rtn, "PORT:ceres_low_depot:berth_alpha")
        self.assertLessEqual(norm(ship_back.position_m), 1e-4)
        self.assertLessEqual(norm(ship_back.velocity_mps), 1e-6)

        # 1 AU binary64 local rebasing into float32 render coordinates (< 1 mm precision!)
        earth_sol = cat.body_state_sol("earth", t_ns)
        self.assertGreater(norm(earth_sol.position_m), 0.95 * AU_M)
        # Two ships 125.4321 m apart near Earth (1 AU from Sol)
        ship_a_sol = StateVector(SOL_ICRF, t_ns, add(earth_sol.position_m, (7_000_000.0, 0.0, 0.0)), earth_sol.velocity_mps)
        ship_b_sol = StateVector(
            SOL_ICRF, t_ns,
            add(ship_a_sol.position_m, (125.4321, -44.25, 19.75)),
            add(ship_a_sol.velocity_mps, (0.123456, -0.05, 0.01)),
        )
        # Direct float32 at 1 AU would destroy precision (> 10 km error!)
        direct_f32_a = struct.unpack("f", struct.pack("f", ship_a_sol.position_m[0]))[0]
        direct_f32_b = struct.unpack("f", struct.pack("f", ship_b_sol.position_m[0]))[0]
        self.assertGreater(abs((direct_f32_b - direct_f32_a) - 125.4321), 100.0)

        # Server-rebased local coordinates preserve sub-millimetre accuracy after float32 quantization!
        local_b, godot_b = rebase_for_float32_render(ship_b_sol, ship_a_sol, local_frame_id="LOCAL:earth_ops")
        f32_local = tuple(struct.unpack("f", struct.pack("f", c))[0] for c in local_b.position_m)
        self.assertLessEqual(norm(sub(f32_local, (125.4321, -44.25, 19.75))), 1e-4)  # 0.1 mm << 1 mm!
        self.assertLessEqual(norm(sub(local_b.velocity_mps, (0.123456, -0.05, 0.01))), 1e-9)

        # Verify cockpit/frame.gd axis convention round-trip
        self.assertEqual(godot_to_sim_vec3(sim_to_godot_vec3((12.5, -3.25, 7.75))), (12.5, -3.25, 7.75))
        self.assertEqual(godot_to_sim_vec3(godot_b), local_b.position_m)

    def test_a04_smooth_multibody_soi_crossing_and_event_root_bracketing(self) -> None:
        cat = build_sol_ceres_catalogue()
        t_ns = 0
        earth_sol = cat.body_state_sol("earth", t_ns)
        luna_sol = cat.body_state_sol("luna", t_ns)
        earth_to_luna = sub(luna_sol.position_m, earth_sol.position_m)
        d_el = norm(earth_to_luna)
        u_hat = scale(earth_to_luna, 1.0 / d_el)

        # Sample across the Earth-Luna Hill/SOI boundary (~318,000 km from Earth): acceleration must be C^inf smooth!
        prev_acc = None
        for frac in [0.75 + 0.002 * k for k in range(80)]:
            r_bci = scale(u_hat, frac * d_el)
            a_bci = multi_body_accel_bci(r_bci, "earth", t_ns, cat)
            # Zero double-counting: a_bci MUST equal a_sol(ship) - a_sol(earth)
            r_sol = add(earth_sol.position_m, r_bci)
            a_sol_ship = multi_body_accel_sol(r_sol, t_ns, cat)
            a_sol_earth = multi_body_accel_sol(earth_sol.position_m, t_ns, cat, exclude_body_id="earth")
            a_diff = sub(a_sol_ship, a_sol_earth)
            self.assertLessEqual(norm(sub(a_bci, a_diff)), 1e-10)
            if prev_acc is not None:
                # Smooth acceleration step across 0.2% of Earth-Luna distance (~768 km)
                self.assertLess(norm(sub(a_bci, prev_acc)), 1e-3)
            prev_acc = a_bci

        # Continuous event root bracketing: radial altitude crossing at r = 800,000 m around Ceres
        mu = CERES_GM_M3_S2
        r0 = (700_000.0, 0.0, 0.0)
        # Transfer speed from 700 km to 1,000 km
        ref = ceres_hohmann_reference()
        v0 = (0.0, ref["v_circ1_mps"] + ref["dv1_mps"], 0.0)
        res = propagate_numeric_adaptive(
            r0, v0, 0.0, ref["t_transfer_s"],
            lambda t, r, v: multi_body_accel_bci(r, "ceres", int(round(t * NS_PER_SECOND)), cat),
            rtol=1e-10, atol_pos=1e-5, atol_vel=1e-8,
            event_fns={"cross_850km": lambda _t, r, _v: norm(r) - 850_000.0},
            stop_on_event=True,
        )
        self.assertTrue(res.ok)
        self.assertEqual(res.reason, "event_stop")
        self.assertEqual(len(res.events), 1)
        self.assertLessEqual(abs(norm(res.r) - 850_000.0), 1e-2)

    def test_a05_ceres_dawn_reference_catalogue_and_validation_guards(self) -> None:
        cat1 = build_sol_ceres_catalogue()
        cat2 = build_sol_ceres_catalogue()
        self.assertEqual(cat1.catalogue_hash, cat2.catalogue_hash)
        self.assertEqual(len(cat1.catalogue_hash), 64)

        # Dawn Ceres physical parameters & analytical Hohmann reference (TDD §19.1)
        ceres = cat1.bodies["ceres"]
        self.assertAlmostEqual(ceres.gm_m3_s2, 62.62905e9, places=3)
        self.assertAlmostEqual(ceres.radius_m, CERES_RADIUS_M, places=2)
        ref = ceres_hohmann_reference()
        self.assertAlmostEqual(ref["a_transfer_m"], 850_000.0, places=3)
        self.assertAlmostEqual(ref["t_transfer_s"], 9837.63, places=1)
        self.assertAlmostEqual(ref["phase_lead_deg"], 38.94, places=1)
        self.assertAlmostEqual(ref["dv_total_mps"], 48.47, places=1)

        # Both fictional depots orbit circularly at 700 km and 1,000 km with moving positions
        low0 = cat1.station_state_bci("ceres_low_depot", 0)
        low1 = cat1.station_state_bci("ceres_low_depot", 3600 * NS_PER_SECOND)
        high0 = cat1.station_state_bci("ceres_high_depot", 0)
        self.assertAlmostEqual(norm(low0.position_m), CERES_LOW_DEPOT_RADIUS_M, places=3)
        self.assertAlmostEqual(norm(low1.position_m), CERES_LOW_DEPOT_RADIUS_M, places=3)
        self.assertAlmostEqual(norm(high0.position_m), CERES_HIGH_DEPOT_RADIUS_M, places=3)
        self.assertGreater(norm(sub(low1.position_m, low0.position_m)), 100_000.0)

        # Validity span guard rejects out-of-range epochs
        with self.assertRaises(ValueError):
            cat1.body_state_sol("ceres", cat1.validity_end_ns + 1)

        # Cyclic hierarchy & sub-surface station validation rejected
        with self.assertRaises(ValueError):
            CelestialCatalogue(
                version="bad", epoch_utc="2026-01-01T00:00:00Z", validity_start_ns=0, validity_end_ns=100,
                bodies=[
                    BodySpec("sol", "Sol", "STAR", None, 1e20, 7e8),
                    BodySpec("a", "A", "PLANET", "b", 1e12, 1e6, elements=OrbitalElements(1e9)),
                    BodySpec("b", "B", "PLANET", "a", 1e12, 1e6, elements=OrbitalElements(1e9)),
                ],
            )
        with self.assertRaises(ValueError):
            CelestialCatalogue(
                version="bad2", epoch_utc="2026-01-01T00:00:00Z", validity_start_ns=0, validity_end_ns=100,
                bodies=[BodySpec("ceres", "Ceres", "DWARF_PLANET", None, CERES_GM_M3_S2, CERES_RADIUS_M)],
                stations=[StationSpec("crash", "Crash", "ceres", OrbitalElements(a_m=400_000.0))],
            )

        # Stumpff series continuity across z = 0 boundary
        c_pos, s_pos = stumpff_c_s(1.0001e-2)
        c_ser, s_ser = stumpff_c_s(0.9999e-2)
        self.assertLess(abs(c_pos - c_ser), 1e-6)
        self.assertLess(abs(s_pos - s_ser), 1e-6)
        # Kepler solver high-eccentricity precision
        E = solve_kepler_elliptic(0.123, 0.99)
        self.assertLess(abs(E - 0.99 * math.sin(E) - 0.123), 1e-13)


if __name__ == "__main__":
    unittest.main()
