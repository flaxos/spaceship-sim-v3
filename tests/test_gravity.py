import unittest

from flight_lab.gravity import GravitySource, circular_orbit_speed, gravity_accel, specific_orbital_energy
from flight_lab.motion import Motion, ZERO


class GravityVerletTests(unittest.TestCase):
    def test_verlet_circular_orbit_energy_conservation_and_flat_parity(self):
        # Symplectic Verlet preserves orbital energy across 36,000 ticks (10 minutes)
        mu = 1.6e9
        src = GravitySource(id="ceres_rock", position_m=(0.0, 0.0, 0.0), mu=mu, radius_m=1500.0, soi_radius_m=50_000.0)
        r0 = 6000.0
        v0 = circular_orbit_speed(r0, mu)
        m = Motion(position=(r0, 0.0, 0.0), velocity=(0.0, v0, 0.0), inertia_diag=(420.0, 950.0, 950.0))
        e0 = specific_orbital_energy(m.position, m.velocity, (src,))

        dt = 1.0 / 60.0
        accel_fn = lambda pos: gravity_accel(pos, (src,))
        for _ in range(36_000):
            m.advance_verlet(dt, ZERO, 1000.0, ZERO, accel_fn=accel_fn)

        e1 = specific_orbital_energy(m.position, m.velocity, (src,))
        rel_drift = abs(e1 - e0) / abs(e0)
        self.assertLess(rel_drift, 1e-4, f"Verlet orbital energy drifted: e0={e0} e1={e1}")
        r_end = (m.position[0] ** 2 + m.position[1] ** 2) ** 0.5
        self.assertLess(abs(r_end - r0) / r0, 1e-3)

        # When gravity sources are empty (flat patch), advance_verlet matches advance_rigid identically
        m_a = Motion(position=(10.0, -5.0, 2.0), velocity=(4.0, 1.0, -0.5))
        m_b = Motion(position=(10.0, -5.0, 2.0), velocity=(4.0, 1.0, -0.5))
        for _ in range(120):
            m_a.advance_rigid(dt, (250.0, -40.0, 10.0), 950.0, (5.0, -12.0, 30.0))
            m_b.advance_verlet(dt, (250.0, -40.0, 10.0), 950.0, (5.0, -12.0, 30.0), accel_fn=None)
        self.assertEqual(m_a.position, m_b.position)
        self.assertEqual(m_a.velocity, m_b.velocity)
        self.assertEqual(m_a.q, m_b.q)
