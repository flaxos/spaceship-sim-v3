"""Complete versioned natural-moon catalogue for all 8 planets of Sol + Pluto (LS-03 · ADR-106).

Sources (versioned offline astronomy baseline, epoch 2026-01-01T00:00:00Z / J2000 mean elements):
- Earth (1): JPL DE440 / NASA Lunar Fact Sheet (Luna — core body).
- Mars (2): JPL MAR097 (Phobos, Deimos — core bodies).
- Jupiter (95): JPL JUP365 / NASA Jovian Satellite Fact Sheet / IAU MPC (4 core Galilean + 91 additional).
- Saturn (146): JPL SAT441 / Jacobson 2022 / Sheppard & IAU MPC 2024 (4 core major + 142 additional).
- Uranus (28): JPL URA115 / NASA Uranian Satellite Fact Sheet / IAU MPC 2024 (5 core major + 23 additional).
- Neptune (16): JPL NEP097 / NASA Neptunian Satellite Fact Sheet / IAU MPC 2024 (1 core Triton + 15 additional).
- Pluto (5): JPL PLU058 / NASA New Horizons (1 core Charon + 4 additional: Styx, Nix, Kerberos, Hydra).
- Mercury (0), Venus (0): zero confirmed natural moons.

Honest data-quality handling:
- Every moon records explicit `designation`, `moon_class`, `provenance`, `uncertainty`, and `is_gravity_perturber`.
- Minor, irregular, and provisional moons set `is_gravity_perturber=False` so N-body flight propagation
  and the 30-day Sol Economy Simulator keep identical performance and baseline accuracy while still
  propagating every moon on the shared simulation clock in parent BCI and SOL_ICRF frames.
- Physical constants that are not spacecraft-measured are explicitly tagged:
  * `WELL_DETERMINED`      — spacecraft/radar measured GM, radius, and secular orbit.
  * `GM_DENSITY_EST`       — well-tracked orbit & imaged radius; GM derived from assumed bulk density.
  * `RADIUS_ALBEDO_EST`    — named irregular moon; radius from absolute magnitude H + albedo, GM from density.
  * `PROVISIONAL_ORBIT_EST` — provisionally designated irregular moon (`S/YYYY P N`) with short-arc elements,
                              albedo-estimated radius, and density-estimated GM.
"""
from __future__ import annotations

import hashlib
import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .ephemeris import BodySpec, CelestialCatalogue

G_CONST = 6.67430e-11
TWO_PI = 2.0 * math.pi

# Authoritative metadata overlay for the 18 existing core moons in `ephemeris.py`
# (preserves exact existing core body_id, gm, radius, spin, and orbital elements!).
CORE_MOON_METADATA: dict[str, dict[str, str]] = {
    "luna": {
        "designation": "Earth I",
        "moon_class": "MAJOR",
        "provenance": "JPL DE440 / NASA Lunar Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "phobos": {
        "designation": "Mars I",
        "moon_class": "MAJOR",
        "provenance": "JPL MAR097 / NASA Mars Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "deimos": {
        "designation": "Mars II",
        "moon_class": "MAJOR",
        "provenance": "JPL MAR097 / NASA Mars Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "io": {
        "designation": "Jupiter I",
        "moon_class": "MAJOR",
        "provenance": "JPL JUP365 / NASA Jovian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "europa": {
        "designation": "Jupiter II",
        "moon_class": "MAJOR",
        "provenance": "JPL JUP365 / NASA Jovian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "ganymede": {
        "designation": "Jupiter III",
        "moon_class": "MAJOR",
        "provenance": "JPL JUP365 / NASA Jovian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "callisto": {
        "designation": "Jupiter IV",
        "moon_class": "MAJOR",
        "provenance": "JPL JUP365 / NASA Jovian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "enceladus": {
        "designation": "Saturn II",
        "moon_class": "MAJOR",
        "provenance": "JPL SAT441 / Jacobson et al. (Cassini)",
        "uncertainty": "WELL_DETERMINED",
    },
    "rhea": {
        "designation": "Saturn V",
        "moon_class": "MAJOR",
        "provenance": "JPL SAT441 / NASA Saturnian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "titan": {
        "designation": "Saturn VI",
        "moon_class": "MAJOR",
        "provenance": "JPL SAT441 / NASA Saturnian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "iapetus": {
        "designation": "Saturn VIII",
        "moon_class": "MAJOR",
        "provenance": "JPL SAT441 / NASA Saturnian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "miranda": {
        "designation": "Uranus V",
        "moon_class": "MAJOR",
        "provenance": "JPL URA115 / NASA Uranian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "ariel": {
        "designation": "Uranus I",
        "moon_class": "MAJOR",
        "provenance": "JPL URA115 / NASA Uranian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "umbriel": {
        "designation": "Uranus II",
        "moon_class": "MAJOR",
        "provenance": "JPL URA115 / NASA Uranian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "titania": {
        "designation": "Uranus III",
        "moon_class": "MAJOR",
        "provenance": "JPL URA115 / NASA Uranian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "oberon": {
        "designation": "Uranus IV",
        "moon_class": "MAJOR",
        "provenance": "JPL URA115 / NASA Uranian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "triton": {
        "designation": "Neptune I",
        "moon_class": "MAJOR",
        "provenance": "JPL NEP097 / NASA Neptunian Satellite Fact Sheet",
        "uncertainty": "WELL_DETERMINED",
    },
    "charon": {
        "designation": "Pluto I",
        "moon_class": "MAJOR",
        "provenance": "JPL PLU058 / NASA New Horizons",
        "uncertainty": "WELL_DETERMINED",
    },
}

PLANET_EXPECTED_MOON_COUNTS: dict[str, int] = {
    "mercury": 0,
    "venus": 0,
    "earth": 1,
    "mars": 2,
    "jupiter": 95,
    "saturn": 146,
    "uranus": 28,
    "neptune": 16,
    "pluto": 5,
}


def _det_angles_deg(key: str) -> tuple[float, float, float]:
    """Deterministic reproducible (raan_deg, argp_deg, m0_deg) from canonical body_id for untracked secular phases."""
    h = hashlib.sha256(key.encode("utf-8")).digest()
    raan = (int.from_bytes(h[0:2], "big") / 65536.0) * 360.0
    argp = (int.from_bytes(h[2:4], "big") / 65536.0) * 360.0
    m0 = (int.from_bytes(h[4:6], "big") / 65536.0) * 360.0
    return round(raan, 3), round(argp, 3), round(m0, 3)


def _gm_from_radius_density(radius_m: float, density_kg_m3: float) -> float:
    vol = (4.0 / 3.0) * math.pi * (float(radius_m) ** 3)
    return max(1e-2, G_CONST * vol * float(density_kg_m3))


def _prov_id(designation: str) -> str:
    """Convert IAU provisional designation e.g. 'S/2004 S 24' -> 's_2004_s_24' matching [a-z][a-z0-9_]{1,47}."""
    return designation.lower().replace("/", "_").replace(" ", "_")


# Tuple layout for named moons:
# (body_id, name, designation, moon_class, a_km, e, i_deg, r_km, gm_m3_s2_or_None, density_kg_m3, uncertainty)

_JUPITER_NAMED: tuple[tuple[Any, ...], ...] = (
    # Inner regular (Amalthea group) — 4
    ("metis", "Metis", "Jupiter XVI", "INNER_REGULAR", 128_000.0, 0.0002, 0.06, 21.5, None, 860.0, "GM_DENSITY_EST"),
    ("adrastea", "Adrastea", "Jupiter XV", "INNER_REGULAR", 129_000.0, 0.0015, 0.03, 8.2, None, 860.0, "GM_DENSITY_EST"),
    ("amalthea", "Amalthea", "Jupiter V", "INNER_REGULAR", 181_366.0, 0.0032, 0.374, 83.5, 1.38e8, 857.0, "WELL_DETERMINED"),
    ("thebe", "Thebe", "Jupiter XIV", "INNER_REGULAR", 221_889.0, 0.0175, 1.076, 49.3, None, 860.0, "GM_DENSITY_EST"),
    # Prograde irregulars (Themisto, Himalia, Carpo, Valetudo) — 10
    ("themisto", "Themisto", "Jupiter XVIII", "IRREGULAR_PROGRADE", 7_398_500.0, 0.252, 43.8, 4.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("leda", "Leda", "Jupiter XIII", "IRREGULAR_PROGRADE", 11_146_400.0, 0.162, 28.6, 10.75, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("ersa", "Ersa", "Jupiter LXXI", "IRREGULAR_PROGRADE", 11_401_000.0, 0.116, 29.1, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("pandia", "Pandia", "Jupiter LXV", "IRREGULAR_PROGRADE", 11_481_000.0, 0.179, 29.0, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("himalia", "Himalia", "Jupiter VI", "IRREGULAR_PROGRADE", 11_440_600.0, 0.160, 28.1, 69.8, 2.8e8, 2600.0, "WELL_DETERMINED"),
    ("lysithea", "Lysithea", "Jupiter X", "IRREGULAR_PROGRADE", 11_700_800.0, 0.117, 27.2, 21.1, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("elara", "Elara", "Jupiter VII", "IRREGULAR_PROGRADE", 11_712_300.0, 0.211, 27.9, 39.95, None, 2200.0, "GM_DENSITY_EST"),
    ("dia", "Dia", "Jupiter LIII", "IRREGULAR_PROGRADE", 12_260_300.0, 0.232, 29.0, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("carpo", "Carpo", "Jupiter XLVI", "IRREGULAR_PROGRADE", 17_042_300.0, 0.416, 53.2, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("valetudo", "Valetudo", "Jupiter LXII", "IRREGULAR_PROGRADE", 18_694_200.0, 0.217, 34.5, 0.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    # Retrograde irregulars (Ananke, Carme, Pasiphae groups) — 39
    ("euporie", "Euporie", "Jupiter XXXIV", "IRREGULAR_RETROGRADE", 19_265_800.0, 0.148, 145.7, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("eupheme", "Eupheme", "Jupiter LX", "IRREGULAR_RETROGRADE", 20_768_600.0, 0.241, 148.0, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("mneme", "Mneme", "Jupiter XL", "IRREGULAR_RETROGRADE", 20_821_000.0, 0.247, 148.0, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("euanthe", "Euanthe", "Jupiter XXXIII", "IRREGULAR_RETROGRADE", 20_827_000.0, 0.239, 148.0, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("harpalyke", "Harpalyke", "Jupiter XXII", "IRREGULAR_RETROGRADE", 20_892_100.0, 0.232, 147.7, 2.2, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("orthosie", "Orthosie", "Jupiter XXXV", "IRREGULAR_RETROGRADE", 20_901_000.0, 0.299, 144.3, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("helike", "Helike", "Jupiter XLV", "IRREGULAR_RETROGRADE", 20_915_700.0, 0.153, 154.4, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("praxidike", "Praxidike", "Jupiter XXVII", "IRREGULAR_RETROGRADE", 20_935_400.0, 0.246, 148.3, 3.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("thelxinoe", "Thelxinoe", "Jupiter XLII", "IRREGULAR_RETROGRADE", 20_976_000.0, 0.228, 150.6, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("thyone", "Thyone", "Jupiter XXIX", "IRREGULAR_RETROGRADE", 20_978_000.0, 0.233, 147.5, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("ananke", "Ananke", "Jupiter XII", "IRREGULAR_RETROGRADE", 21_034_500.0, 0.237, 147.6, 14.55, None, 2200.0, "RADIUS_ALBEDO_EST"),
    ("iocaste", "Iocaste", "Jupiter XXIV", "IRREGULAR_RETROGRADE", 21_066_700.0, 0.227, 148.8, 2.6, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("hermippe", "Hermippe", "Jupiter XXX", "IRREGULAR_RETROGRADE", 21_108_500.0, 0.219, 150.2, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("philophrosyne", "Philophrosyne", "Jupiter LVIII", "IRREGULAR_RETROGRADE", 22_604_600.0, 0.229, 146.3, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("pasithee", "Pasithee", "Jupiter XXXVIII", "IRREGULAR_RETROGRADE", 22_967_900.0, 0.270, 164.6, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("chaldene", "Chaldene", "Jupiter XXI", "IRREGULAR_RETROGRADE", 23_100_400.0, 0.251, 164.7, 1.9, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("isonoe", "Isonoe", "Jupiter XXVI", "IRREGULAR_RETROGRADE", 23_180_500.0, 0.249, 164.8, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("eurydome", "Eurydome", "Jupiter XXXII", "IRREGULAR_RETROGRADE", 23_214_900.0, 0.294, 149.1, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("erinome", "Erinome", "Jupiter XXV", "IRREGULAR_RETROGRADE", 23_279_700.0, 0.265, 164.3, 1.6, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("kale", "Kale", "Jupiter XXXVII", "IRREGULAR_RETROGRADE", 23_294_500.0, 0.262, 164.6, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("aitne", "Aitne", "Jupiter XXXI", "IRREGULAR_RETROGRADE", 23_315_200.0, 0.264, 164.6, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("taygete", "Taygete", "Jupiter XX", "IRREGULAR_RETROGRADE", 23_312_400.0, 0.253, 164.7, 2.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("carme", "Carme", "Jupiter XI", "IRREGULAR_RETROGRADE", 23_348_700.0, 0.256, 164.8, 23.35, None, 2200.0, "RADIUS_ALBEDO_EST"),
    ("kalyke", "Kalyke", "Jupiter XXIII", "IRREGULAR_RETROGRADE", 23_427_600.0, 0.260, 164.8, 3.45, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("eukelade", "Eukelade", "Jupiter XLVII", "IRREGULAR_RETROGRADE", 23_483_700.0, 0.272, 163.9, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("kallichore", "Kallichore", "Jupiter XLIV", "IRREGULAR_RETROGRADE", 23_498_100.0, 0.252, 164.8, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("arche", "Arche", "Jupiter XLIII", "IRREGULAR_RETROGRADE", 23_549_400.0, 0.256, 164.6, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("herse", "Herse", "Jupiter L", "IRREGULAR_RETROGRADE", 23_400_500.0, 0.262, 164.2, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("eirene", "Eirene", "Jupiter LVII", "IRREGULAR_RETROGRADE", 23_731_800.0, 0.258, 164.6, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("cyllene", "Cyllene", "Jupiter XLVIII", "IRREGULAR_RETROGRADE", 23_809_000.0, 0.419, 146.8, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("kore", "Kore", "Jupiter XLIX", "IRREGULAR_RETROGRADE", 24_205_200.0, 0.328, 141.5, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("hegemone", "Hegemone", "Jupiter XXXIX", "IRREGULAR_RETROGRADE", 23_702_500.0, 0.343, 152.6, 1.5, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("aoede", "Aoede", "Jupiter XLI", "IRREGULAR_RETROGRADE", 23_807_600.0, 0.436, 155.7, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("sinope", "Sinope", "Jupiter IX", "IRREGULAR_RETROGRADE", 23_683_900.0, 0.264, 157.3, 17.5, None, 2200.0, "RADIUS_ALBEDO_EST"),
    ("pasiphae", "Pasiphae", "Jupiter VIII", "IRREGULAR_RETROGRADE", 23_468_200.0, 0.412, 148.4, 28.9, None, 2200.0, "RADIUS_ALBEDO_EST"),
    ("megaclite", "Megaclite", "Jupiter XIX", "IRREGULAR_RETROGRADE", 23_644_700.0, 0.422, 149.8, 2.7, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("sponde", "Sponde", "Jupiter XXXVI", "IRREGULAR_RETROGRADE", 23_808_000.0, 0.317, 151.6, 1.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("autonoe", "Autonoe", "Jupiter XXVIII", "IRREGULAR_RETROGRADE", 24_046_000.0, 0.334, 150.8, 2.0, None, 2000.0, "RADIUS_ALBEDO_EST"),
    ("callirrhoe", "Callirrhoe", "Jupiter XVII", "IRREGULAR_RETROGRADE", 24_103_000.0, 0.297, 145.1, 4.8, None, 2000.0, "RADIUS_ALBEDO_EST"),
)

# Jupiter provisional / numbered-unnamed irregulars — 38 (total Jupiter = 4 core + 53 named + 38 prov = 95!)
# Tuple layout: (designation, a_km, e, i_deg, r_km)
_JUPITER_PROVISIONAL: tuple[tuple[str, float, float, float, float], ...] = (
    ("S/2018 J 2", 11_419_700.0, 0.152, 28.3, 1.5),
    ("S/2011 J 3", 11_716_800.0, 0.192, 27.6, 1.5),
    ("S/2018 J 4", 16_328_500.0, 0.177, 50.2, 1.0),
    ("S/2003 J 2", 20_554_400.0, 0.278, 149.2, 1.0),
    ("S/2003 J 4", 22_048_600.0, 0.497, 148.2, 1.0),
    ("S/2003 J 9", 24_168_700.0, 0.169, 166.3, 0.5),
    ("S/2003 J 10", 22_896_000.0, 0.334, 163.8, 1.0),
    ("S/2003 J 12", 21_557_700.0, 0.366, 154.7, 0.5),
    ("S/2003 J 16", 20_512_500.0, 0.333, 151.3, 1.0),
    ("S/2003 J 18", 20_336_300.0, 0.090, 145.3, 1.0),
    ("S/2003 J 19", 23_156_400.0, 0.252, 165.1, 1.0),
    ("S/2003 J 23", 24_678_100.0, 0.313, 144.7, 1.0),
    ("S/2003 J 24", 23_088_000.0, 0.259, 162.1, 1.5),
    ("S/2010 J 1", 23_314_300.0, 0.320, 163.2, 1.0),
    ("S/2010 J 2", 20_307_200.0, 0.307, 150.4, 0.5),
    ("S/2011 J 1", 20_155_300.0, 0.296, 162.8, 0.5),
    ("S/2011 J 2", 23_329_700.0, 0.387, 151.9, 0.5),
    ("S/2016 J 1", 20_595_500.0, 0.141, 139.8, 0.5),
    ("S/2016 J 3", 22_213_500.0, 0.251, 164.6, 1.0),
    ("S/2016 J 4", 23_664_100.0, 0.199, 147.1, 0.5),
    ("S/2017 J 1", 23_483_900.0, 0.397, 149.2, 1.0),
    ("S/2017 J 2", 23_241_000.0, 0.236, 166.4, 1.0),
    ("S/2017 J 3", 20_639_300.0, 0.148, 147.9, 1.0),
    ("S/2017 J 5", 23_169_400.0, 0.284, 164.3, 1.0),
    ("S/2017 J 6", 22_394_700.0, 0.557, 155.2, 1.0),
    ("S/2017 J 7", 20_571_500.0, 0.215, 143.4, 1.0),
    ("S/2017 J 8", 23_174_400.0, 0.312, 164.8, 0.5),
    ("S/2017 J 9", 21_430_000.0, 0.229, 152.7, 1.0),
    ("S/2018 J 3", 22_826_600.0, 0.273, 164.9, 0.5),
    ("S/2021 J 1", 20_667_200.0, 0.246, 149.8, 0.5),
    ("S/2021 J 2", 21_140_600.0, 0.341, 150.1, 0.5),
    ("S/2021 J 3", 21_495_700.0, 0.356, 150.1, 1.0),
    ("S/2021 J 4", 22_946_700.0, 0.159, 164.5, 0.5),
    ("S/2021 J 5", 22_831_800.0, 0.200, 163.2, 1.0),
    ("S/2021 J 6", 23_427_200.0, 0.363, 166.5, 0.5),
    ("S/2022 J 1", 22_015_500.0, 0.191, 165.4, 0.5),
    ("S/2022 J 2", 22_413_200.0, 0.182, 165.4, 0.5),
    ("S/2022 J 3", 20_912_400.0, 0.272, 144.5, 0.5),
)

# Saturn named moons (excluding the 4 core major moons Enceladus, Rhea, Titan, Iapetus) — 59 named
# (4 core + 59 named + 83 provisional = 146 confirmed JPL SAT441 / IAU MPC 2024 Saturn moons!)
_SATURN_NAMED: tuple[tuple[Any, ...], ...] = (
    # Remaining 4 Major / Medium moons
    ("mimas", "Mimas", "Saturn I", "MAJOR", 185_539.0, 0.0196, 1.574, 198.2, 2.5026e9, 1149.0, "WELL_DETERMINED"),
    ("tethys", "Tethys", "Saturn III", "MAJOR", 294_619.0, 0.0001, 1.12, 531.1, 4.121e10, 984.0, "WELL_DETERMINED"),
    ("dione", "Dione", "Saturn IV", "MAJOR", 377_396.0, 0.0022, 0.019, 561.4, 7.3114e10, 1478.0, "WELL_DETERMINED"),
    ("hyperion", "Hyperion", "Saturn VII", "MAJOR", 1_481_010.0, 0.1230, 0.43, 135.0, 3.727e8, 544.0, "WELL_DETERMINED"),
    # Ring shepherds, co-orbitals, Alkyonides & Trojans — 15
    ("pan", "Pan", "Saturn XVIII", "INNER_REGULAR", 133_584.0, 0.00001, 0.0001, 14.1, 3.3e5, 420.0, "GM_DENSITY_EST"),
    ("daphnis", "Daphnis", "Saturn XXXV", "INNER_REGULAR", 136_505.0, 0.00003, 0.0036, 3.8, 5.2e3, 340.0, "GM_DENSITY_EST"),
    ("atlas", "Atlas", "Saturn XV", "INNER_REGULAR", 137_670.0, 0.0012, 0.003, 15.1, 4.4e5, 460.0, "GM_DENSITY_EST"),
    ("prometheus", "Prometheus", "Saturn XVI", "INNER_REGULAR", 139_380.0, 0.0022, 0.008, 43.1, 1.06e7, 480.0, "WELL_DETERMINED"),
    ("pandora", "Pandora", "Saturn XVII", "INNER_REGULAR", 141_720.0, 0.0042, 0.050, 40.7, 9.15e6, 490.0, "WELL_DETERMINED"),
    ("epimetheus", "Epimetheus", "Saturn XI", "TROJAN_COORBITAL", 151_422.0, 0.0098, 0.335, 58.1, 3.51e7, 640.0, "WELL_DETERMINED"),
    ("janus", "Janus", "Saturn X", "TROJAN_COORBITAL", 151_472.0, 0.0068, 0.165, 89.5, 1.265e8, 630.0, "WELL_DETERMINED"),
    ("aegaeon", "Aegaeon", "Saturn LIII", "INNER_REGULAR", 167_500.0, 0.0002, 0.001, 0.33, None, 540.0, "GM_DENSITY_EST"),
    ("methone", "Methone", "Saturn XXXII", "INNER_REGULAR", 194_440.0, 0.0001, 0.007, 1.45, None, 310.0, "GM_DENSITY_EST"),
    ("anthe", "Anthe", "Saturn XLIX", "INNER_REGULAR", 197_700.0, 0.0011, 0.1, 0.9, None, 500.0, "GM_DENSITY_EST"),
    ("pallene", "Pallene", "Saturn XXXIII", "INNER_REGULAR", 212_280.0, 0.0040, 0.181, 2.22, None, 500.0, "GM_DENSITY_EST"),
    ("telesto", "Telesto", "Saturn XIII", "TROJAN_COORBITAL", 294_619.0, 0.0002, 1.19, 12.4, None, 600.0, "GM_DENSITY_EST"),
    ("calypso", "Calypso", "Saturn XIV", "TROJAN_COORBITAL", 294_619.0, 0.0005, 1.47, 10.7, None, 600.0, "GM_DENSITY_EST"),
    ("helene", "Helene", "Saturn XII", "TROJAN_COORBITAL", 377_396.0, 0.0022, 0.199, 17.6, None, 650.0, "GM_DENSITY_EST"),
    ("polydeuces", "Polydeuces", "Saturn XXXIV", "TROJAN_COORBITAL", 377_396.0, 0.0192, 0.177, 1.3, None, 600.0, "GM_DENSITY_EST"),
    # Inuit & Gallic prograde irregulars — 9
    ("kiviuq", "Kiviuq", "Saturn XXIV", "IRREGULAR_PROGRADE", 11_307_300.0, 0.328, 46.2, 8.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("ijiraq", "Ijiraq", "Saturn XXII", "IRREGULAR_PROGRADE", 11_344_600.0, 0.316, 46.7, 6.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("paaliaq", "Paaliaq", "Saturn XX", "IRREGULAR_PROGRADE", 14_997_300.0, 0.364, 47.2, 11.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("albiorix", "Albiorix", "Saturn XXVI", "IRREGULAR_PROGRADE", 16_329_100.0, 0.478, 34.2, 14.3, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("bebhionn", "Bebhionn", "Saturn XXXVII", "IRREGULAR_PROGRADE", 17_028_900.0, 0.469, 35.0, 3.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("erriapus", "Erriapus", "Saturn XXVIII", "IRREGULAR_PROGRADE", 17_507_200.0, 0.474, 34.5, 5.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("siarnaq", "Siarnaq", "Saturn XXIX", "IRREGULAR_PROGRADE", 17_880_800.0, 0.295, 45.6, 19.65, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("tarvos", "Tarvos", "Saturn XXI", "IRREGULAR_PROGRADE", 18_215_100.0, 0.531, 33.8, 7.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("tarqeq", "Tarqeq", "Saturn LII", "IRREGULAR_PROGRADE", 17_748_200.0, 0.160, 46.1, 3.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    # Phoebe & Norse retrograde irregulars (including 2022 IAU named Norse moons) — 31
    ("phoebe", "Phoebe", "Saturn IX", "IRREGULAR_RETROGRADE", 12_947_780.0, 0.1635, 173.04, 106.5, 5.532e8, 1638.0, "WELL_DETERMINED"),
    ("skathi", "Skathi", "Saturn XXVII", "IRREGULAR_RETROGRADE", 15_575_100.0, 0.270, 152.6, 4.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("skoll", "Skoll", "Saturn XLVII", "IRREGULAR_RETROGRADE", 17_625_700.0, 0.464, 161.2, 2.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("greip", "Greip", "Saturn LI", "IRREGULAR_RETROGRADE", 18_424_000.0, 0.326, 179.8, 2.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("hyrrokkin", "Hyrrokkin", "Saturn XLIV", "IRREGULAR_RETROGRADE", 18_342_600.0, 0.333, 151.4, 4.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("mundilfari", "Mundilfari", "Saturn XXV", "IRREGULAR_RETROGRADE", 18_590_300.0, 0.210, 167.3, 3.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("jarnsaxa", "Jarnsaxa", "Saturn L", "IRREGULAR_RETROGRADE", 19_279_700.0, 0.216, 163.3, 3.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("narvi", "Narvi", "Saturn XXXI", "IRREGULAR_RETROGRADE", 19_286_500.0, 0.431, 145.8, 3.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("bergelmir", "Bergelmir", "Saturn XXXVIII", "IRREGULAR_RETROGRADE", 19_269_100.0, 0.142, 158.5, 2.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("suttungr", "Suttungr", "Saturn XXIII", "IRREGULAR_RETROGRADE", 19_391_700.0, 0.114, 175.8, 3.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("hati", "Hati", "Saturn XLIII", "IRREGULAR_RETROGRADE", 19_697_100.0, 0.372, 165.8, 2.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("bestla", "Bestla", "Saturn XXXIX", "IRREGULAR_RETROGRADE", 20_337_900.0, 0.517, 145.2, 3.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("farbauti", "Farbauti", "Saturn XL", "IRREGULAR_RETROGRADE", 20_292_500.0, 0.206, 156.4, 2.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("thrymr", "Thrymr", "Saturn XXX", "IRREGULAR_RETROGRADE", 20_326_500.0, 0.470, 175.0, 4.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("aegir", "Aegir", "Saturn XXXVI", "IRREGULAR_RETROGRADE", 20_664_600.0, 0.252, 166.7, 3.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("kari", "Kari", "Saturn XLV", "IRREGULAR_RETROGRADE", 22_029_700.0, 0.478, 156.3, 3.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("fenrir", "Fenrir", "Saturn XLI", "IRREGULAR_RETROGRADE", 22_331_800.0, 0.136, 164.9, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("surtur", "Surtur", "Saturn XLVIII", "IRREGULAR_RETROGRADE", 22_753_800.0, 0.451, 177.5, 3.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("ymir", "Ymir", "Saturn XIX", "IRREGULAR_RETROGRADE", 22_957_100.0, 0.335, 173.1, 9.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("loge", "Loge", "Saturn XLVI", "IRREGULAR_RETROGRADE", 22_984_300.0, 0.187, 167.9, 3.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("fornjot", "Fornjot", "Saturn XLII", "IRREGULAR_RETROGRADE", 24_937_300.0, 0.206, 170.4, 3.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    # 10 Norse irregulars named by IAU in 2022 (Saturn LIV..LXVI)
    ("gridr", "Gridr", "Saturn LIV", "IRREGULAR_RETROGRADE", 19_250_700.0, 0.187, 163.9, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("angrboda", "Angrboda", "Saturn LV", "IRREGULAR_RETROGRADE", 20_591_000.0, 0.216, 177.4, 1.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("skrymir", "Skrymir", "Saturn LVI", "IRREGULAR_RETROGRADE", 21_448_000.0, 0.437, 175.6, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("gerd", "Gerd", "Saturn LVII", "IRREGULAR_RETROGRADE", 20_947_500.0, 0.517, 174.4, 1.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("eggther", "Eggther", "Saturn LIX", "IRREGULAR_RETROGRADE", 19_844_700.0, 0.157, 165.0, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("beli", "Beli", "Saturn LXI", "IRREGULAR_RETROGRADE", 20_703_800.0, 0.087, 158.9, 1.5, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("gunnlod", "Gunnlod", "Saturn LXII", "IRREGULAR_RETROGRADE", 21_141_900.0, 0.251, 160.4, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("thiazzi", "Thiazzi", "Saturn LXIII", "IRREGULAR_RETROGRADE", 23_577_500.0, 0.511, 158.8, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("alvaldi", "Alvaldi", "Saturn LXV", "IRREGULAR_RETROGRADE", 22_412_200.0, 0.238, 177.4, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
    ("geirrod", "Geirrod", "Saturn LXVI", "IRREGULAR_RETROGRADE", 22_259_500.0, 0.539, 154.4, 2.0, None, 1200.0, "RADIUS_ALBEDO_EST"),
)

# Saturn confirmed provisional moons (IAU MPC / Sheppard / Ashton through 2024 baseline) — 83 provisional moons
# (4 core + 59 named + 83 provisional = 146 Saturn moons!)
_SATURN_PROVISIONAL: tuple[tuple[str, float, float, float, float], ...] = (
    # Ring moonlet in B ring
    ("S/2009 S 1", 117_000.0, 0.0001, 0.01, 0.15),
    # 2004 survey provisional irregulars (29)
    ("S/2004 S 7", 20_999_000.0, 0.530, 165.1, 3.0),
    ("S/2004 S 12", 19_878_000.0, 0.326, 164.0, 2.5),
    ("S/2004 S 13", 18_404_000.0, 0.273, 167.4, 3.0),
    ("S/2004 S 17", 19_447_000.0, 0.180, 166.6, 2.0),
    ("S/2004 S 21", 23_123_500.0, 0.394, 153.2, 1.5),
    ("S/2004 S 24", 23_338_900.0, 0.071, 37.4, 1.5),
    ("S/2004 S 26", 26_097_100.0, 0.148, 172.9, 2.0),
    ("S/2004 S 28", 21_865_900.0, 0.133, 167.9, 2.0),
    ("S/2004 S 29", 17_063_900.0, 0.440, 38.6, 2.0),
    ("S/2004 S 31", 17_497_300.0, 0.242, 48.1, 2.0),
    ("S/2004 S 34", 24_145_500.0, 0.279, 168.3, 1.5),
    ("S/2004 S 36", 23_430_300.0, 0.625, 153.3, 1.5),
    ("S/2004 S 37", 15_940_400.0, 0.447, 158.2, 2.0),
    ("S/2004 S 39", 23_195_400.0, 0.101, 165.9, 1.5),
    ("S/2004 S 40", 16_075_600.0, 0.297, 169.2, 2.0),
    ("S/2004 S 41", 18_095_000.0, 0.300, 165.7, 2.0),
    ("S/2004 S 42", 18_240_800.0, 0.158, 165.7, 2.0),
    ("S/2004 S 43", 18_935_000.0, 0.432, 171.1, 2.0),
    ("S/2004 S 44", 19_515_400.0, 0.129, 167.7, 2.5),
    ("S/2004 S 45", 19_693_600.0, 0.551, 154.0, 2.0),
    ("S/2004 S 46", 20_513_000.0, 0.249, 177.2, 1.5),
    ("S/2004 S 47", 16_050_600.0, 0.291, 160.9, 2.0),
    ("S/2004 S 48", 22_136_700.0, 0.374, 161.9, 2.0),
    ("S/2004 S 49", 22_399_700.0, 0.453, 159.7, 2.0),
    ("S/2004 S 50", 22_346_000.0, 0.450, 164.0, 1.5),
    ("S/2004 S 51", 25_208_200.0, 0.201, 171.2, 2.0),
    ("S/2004 S 52", 26_448_100.0, 0.292, 165.3, 1.5),
    ("S/2004 S 53", 23_279_800.0, 0.240, 162.6, 2.0),
    # 2005–2007 survey provisional irregulars (23)
    ("S/2005 S 4", 11_324_500.0, 0.315, 48.0, 2.5),
    ("S/2005 S 5", 21_366_200.0, 0.588, 169.5, 1.5),
    ("S/2006 S 1", 18_745_000.0, 0.081, 155.2, 3.0),
    ("S/2006 S 3", 22_096_000.0, 0.471, 150.8, 3.0),
    ("S/2006 S 9", 14_406_600.0, 0.248, 173.0, 1.5),
    ("S/2006 S 10", 18_979_900.0, 0.151, 161.6, 1.5),
    ("S/2006 S 11", 19_711_900.0, 0.144, 174.1, 1.5),
    ("S/2006 S 12", 19_569_800.0, 0.542, 38.6, 2.0),
    ("S/2006 S 13", 19_953_800.0, 0.313, 162.0, 2.0),
    ("S/2006 S 14", 21_062_100.0, 0.060, 166.7, 1.5),
    ("S/2006 S 15", 21_799_400.0, 0.117, 161.1, 2.0),
    ("S/2006 S 16", 21_720_700.0, 0.204, 164.1, 1.5),
    ("S/2006 S 17", 22_384_900.0, 0.425, 168.7, 2.0),
    ("S/2006 S 18", 22_760_700.0, 0.131, 169.5, 2.0),
    ("S/2006 S 19", 23_801_100.0, 0.467, 175.5, 2.0),
    ("S/2006 S 20", 13_193_800.0, 0.206, 173.1, 2.5),
    ("S/2007 S 2", 16_055_000.0, 0.237, 176.7, 3.0),
    ("S/2007 S 3", 19_614_000.0, 0.150, 177.2, 2.5),
    ("S/2007 S 5", 15_835_700.0, 0.104, 158.4, 2.0),
    ("S/2007 S 6", 18_544_900.0, 0.169, 166.5, 1.5),
    ("S/2007 S 7", 15_931_700.0, 0.217, 169.2, 2.0),
    ("S/2007 S 8", 17_049_000.0, 0.490, 36.2, 2.0),
    ("S/2007 S 9", 20_174_600.0, 0.360, 159.3, 2.0),
    # 2019–2020 CFHT/Subaru Ashton-Gladman provisional irregulars (30)
    ("S/2019 S 1", 11_245_400.0, 0.384, 49.5, 3.0),
    ("S/2019 S 2", 16_559_900.0, 0.279, 173.3, 1.5),
    ("S/2019 S 3", 17_077_200.0, 0.249, 166.9, 2.0),
    ("S/2019 S 4", 17_956_700.0, 0.409, 170.1, 1.5),
    ("S/2019 S 5", 19_076_900.0, 0.215, 158.8, 1.5),
    ("S/2019 S 6", 18_198_700.0, 0.119, 41.3, 2.0),
    ("S/2019 S 7", 20_181_300.0, 0.232, 174.2, 2.0),
    ("S/2019 S 8", 20_284_400.0, 0.311, 172.8, 2.0),
    ("S/2019 S 9", 20_359_000.0, 0.433, 159.5, 2.0),
    ("S/2019 S 10", 20_713_400.0, 0.249, 163.9, 1.5),
    ("S/2019 S 11", 20_663_700.0, 0.513, 144.6, 2.0),
    ("S/2019 S 12", 20_904_500.0, 0.476, 167.1, 2.0),
    ("S/2019 S 13", 20_965_800.0, 0.318, 177.3, 1.5),
    ("S/2019 S 14", 17_853_000.0, 0.172, 46.2, 2.0),
    ("S/2019 S 15", 21_189_700.0, 0.257, 157.7, 1.5),
    ("S/2019 S 16", 23_266_700.0, 0.250, 162.0, 1.5),
    ("S/2019 S 17", 22_724_100.0, 0.546, 155.5, 2.0),
    ("S/2019 S 18", 23_140_700.0, 0.509, 154.6, 1.5),
    ("S/2019 S 19", 23_047_200.0, 0.458, 151.8, 1.5),
    ("S/2019 S 20", 23_678_600.0, 0.354, 156.1, 1.5),
    ("S/2019 S 21", 26_439_000.0, 0.155, 171.9, 2.0),
    ("S/2020 S 1", 11_338_700.0, 0.337, 48.2, 2.0),
    ("S/2020 S 2", 17_869_300.0, 0.152, 170.7, 1.5),
    ("S/2020 S 3", 18_054_700.0, 0.144, 46.1, 1.5),
    ("S/2020 S 4", 18_235_500.0, 0.495, 40.1, 1.5),
    ("S/2020 S 5", 18_391_300.0, 0.220, 48.2, 1.5),
    ("S/2020 S 6", 21_265_300.0, 0.481, 166.9, 1.5),
    ("S/2020 S 7", 17_400_000.0, 0.500, 161.5, 1.5),
    ("S/2020 S 8", 21_966_700.0, 0.252, 161.8, 1.5),
    ("S/2020 S 9", 25_434_100.0, 0.531, 161.4, 2.0),
    ("S/2020 S 10", 25_314_800.0, 0.295, 165.6, 1.5),
)

# Uranus moons (excluding the 5 core major moons Miranda, Ariel, Umbriel, Titania, Oberon) — 22 named + 1 provisional = 23
# (5 core + 22 named + 1 provisional = 28 Uranus moons!)
_URANUS_NAMED: tuple[tuple[Any, ...], ...] = (
    # Inner regular moons — 13
    ("cordelia", "Cordelia", "Uranus VI", "INNER_REGULAR", 49_752.0, 0.00026, 0.085, 20.1, None, 1300.0, "GM_DENSITY_EST"),
    ("ophelia", "Ophelia", "Uranus VII", "INNER_REGULAR", 53_764.0, 0.00992, 0.104, 21.4, None, 1300.0, "GM_DENSITY_EST"),
    ("bianca", "Bianca", "Uranus VIII", "INNER_REGULAR", 59_166.0, 0.00092, 0.193, 25.7, None, 1300.0, "GM_DENSITY_EST"),
    ("cressida", "Cressida", "Uranus IX", "INNER_REGULAR", 61_767.0, 0.00036, 0.006, 39.8, None, 860.0, "GM_DENSITY_EST"),
    ("desdemona", "Desdemona", "Uranus X", "INNER_REGULAR", 62_658.0, 0.00013, 0.113, 32.0, None, 1300.0, "GM_DENSITY_EST"),
    ("juliet", "Juliet", "Uranus XI", "INNER_REGULAR", 64_358.0, 0.00066, 0.065, 46.8, None, 1300.0, "GM_DENSITY_EST"),
    ("portia", "Portia", "Uranus XII", "INNER_REGULAR", 66_097.0, 0.00005, 0.059, 67.6, None, 1300.0, "GM_DENSITY_EST"),
    ("rosalind", "Rosalind", "Uranus XIII", "INNER_REGULAR", 69_927.0, 0.00011, 0.279, 36.0, None, 1300.0, "GM_DENSITY_EST"),
    ("cupid", "Cupid", "Uranus XXVII", "INNER_REGULAR", 74_392.0, 0.0013, 0.10, 9.0, None, 1300.0, "GM_DENSITY_EST"),
    ("belinda", "Belinda", "Uranus XIV", "INNER_REGULAR", 75_256.0, 0.00007, 0.031, 45.0, None, 1300.0, "GM_DENSITY_EST"),
    ("perdita", "Perdita", "Uranus XXV", "INNER_REGULAR", 76_417.0, 0.0012, 0.04, 15.0, None, 1300.0, "GM_DENSITY_EST"),
    ("puck", "Puck", "Uranus XV", "INNER_REGULAR", 86_004.0, 0.00012, 0.319, 81.0, None, 1300.0, "GM_DENSITY_EST"),
    ("mab", "Mab", "Uranus XXVI", "INNER_REGULAR", 97_736.0, 0.0025, 0.134, 12.0, None, 1300.0, "GM_DENSITY_EST"),
    # Outer irregulars — 9 (Margaret prograde, 8 retrograde)
    ("francisco", "Francisco", "Uranus XXII", "IRREGULAR_RETROGRADE", 4_275_700.0, 0.146, 145.2, 11.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("caliban", "Caliban", "Uranus XVI", "IRREGULAR_RETROGRADE", 7_167_000.0, 0.181, 141.5, 21.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("stephano", "Stephano", "Uranus XX", "IRREGULAR_RETROGRADE", 7_951_400.0, 0.229, 143.8, 16.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("trinculo", "Trinculo", "Uranus XXI", "IRREGULAR_RETROGRADE", 8_505_200.0, 0.220, 167.0, 9.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("sycorax", "Sycorax", "Uranus XVII", "IRREGULAR_RETROGRADE", 12_193_200.0, 0.522, 159.4, 78.5, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("margaret", "Margaret", "Uranus XXIII", "IRREGULAR_PROGRADE", 14_425_000.0, 0.642, 56.6, 10.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("prospero", "Prospero", "Uranus XVIII", "IRREGULAR_RETROGRADE", 16_221_000.0, 0.445, 152.0, 25.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("setebos", "Setebos", "Uranus XIX", "IRREGULAR_RETROGRADE", 17_519_800.0, 0.591, 158.2, 23.5, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("ferdinand", "Ferdinand", "Uranus XXIV", "IRREGULAR_RETROGRADE", 20_421_400.0, 0.399, 169.8, 10.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
)

_URANUS_PROVISIONAL: tuple[tuple[str, float, float, float, float], ...] = (
    ("S/2023 U 1", 7_976_600.0, 0.250, 143.9, 4.0),
)

# Neptune moons (excluding core Triton) — 13 named + 2 provisional = 15
# (1 core + 13 named + 2 provisional = 16 Neptune moons!)
_NEPTUNE_NAMED: tuple[tuple[Any, ...], ...] = (
    # Inner regular — 7
    ("naiad", "Naiad", "Neptune III", "INNER_REGULAR", 48_224.0, 0.0047, 4.691, 30.2, None, 800.0, "GM_DENSITY_EST"),
    ("thalassa", "Thalassa", "Neptune IV", "INNER_REGULAR", 50_074.0, 0.0018, 0.135, 40.7, None, 1200.0, "GM_DENSITY_EST"),
    ("despina", "Despina", "Neptune V", "INNER_REGULAR", 52_526.0, 0.0004, 0.068, 78.0, None, 1200.0, "GM_DENSITY_EST"),
    ("galatea", "Galatea", "Neptune VI", "INNER_REGULAR", 61_953.0, 0.0001, 0.034, 87.4, None, 750.0, "GM_DENSITY_EST"),
    ("larissa", "Larissa", "Neptune VII", "INNER_REGULAR", 73_548.0, 0.0012, 0.205, 97.0, None, 1200.0, "GM_DENSITY_EST"),
    ("hippocamp", "Hippocamp", "Neptune XIV", "INNER_REGULAR", 105_283.0, 0.0005, 0.064, 17.4, None, 1300.0, "GM_DENSITY_EST"),
    ("proteus", "Proteus", "Neptune VIII", "MAJOR", 117_647.0, 0.0005, 0.075, 210.0, 2.9e9, 1300.0, "GM_DENSITY_EST"),
    # Outer irregulars — 6
    ("nereid", "Nereid", "Neptune II", "IRREGULAR_PROGRADE", 5_504_000.0, 0.749, 5.8, 178.5, None, 1500.0, "GM_DENSITY_EST"),
    ("halimede", "Halimede", "Neptune IX", "IRREGULAR_RETROGRADE", 16_590_500.0, 0.521, 119.6, 31.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("sao", "Sao", "Neptune XI", "IRREGULAR_PROGRADE", 22_239_900.0, 0.296, 50.2, 22.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("laomedeia", "Laomedeia", "Neptune XII", "IRREGULAR_PROGRADE", 23_499_900.0, 0.436, 36.9, 21.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("psamathe", "Psamathe", "Neptune X", "IRREGULAR_RETROGRADE", 47_615_100.0, 0.414, 137.4, 20.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
    ("neso", "Neso", "Neptune XIII", "IRREGULAR_RETROGRADE", 49_895_300.0, 0.455, 136.4, 30.0, None, 1500.0, "RADIUS_ALBEDO_EST"),
)

_NEPTUNE_PROVISIONAL: tuple[tuple[str, float, float, float, float], ...] = (
    ("S/2002 N 5", 23_414_700.0, 0.433, 46.3, 19.0),
    ("S/2021 N 1", 50_700_200.0, 0.503, 135.2, 12.5),
)

# Pluto small moons (excluding core Charon) — 4 named -> 5 Pluto moons total!
_PLUTO_NAMED: tuple[tuple[Any, ...], ...] = (
    ("styx", "Styx", "Pluto V", "INNER_REGULAR", 42_656.0, 0.0058, 0.81, 5.25, None, 1300.0, "GM_DENSITY_EST"),
    ("nix", "Nix", "Pluto II", "INNER_REGULAR", 48_694.0, 0.0020, 0.13, 19.0, 3.0e6, 1370.0, "WELL_DETERMINED"),
    ("kerberos", "Kerberos", "Pluto IV", "INNER_REGULAR", 57_783.0, 0.0033, 0.39, 6.0, None, 1300.0, "GM_DENSITY_EST"),
    ("hydra", "Hydra", "Pluto III", "INNER_REGULAR", 64_738.0, 0.0059, 0.24, 21.5, 3.2e6, 1220.0, "WELL_DETERMINED"),
)


def build_sol_additional_moons() -> list[BodySpec]:
    """Instantiate all 275 additional Sol natural moons (non-perturber catalogue entries)."""
    from .ephemeris import BodySpec, OrbitalElements

    out: list[BodySpec] = []

    def _add_named_group(
        rows: tuple[tuple[Any, ...], ...],
        parent_id: str,
        region_id: str,
        provenance: str,
    ) -> None:
        for bid, name, desig, mclass, a_km, ecc, i_deg, r_km, gm_val, rho, unc in rows:
            rad_m = float(r_km) * 1_000.0
            gm_use = float(gm_val) if gm_val is not None else _gm_from_radius_density(rad_m, float(rho))
            raan_d, argp_d, m0_d = _det_angles_deg(f"{parent_id}:{bid}")
            out.append(
                BodySpec(
                    body_id=str(bid),
                    name=str(name),
                    kind="MOON",
                    parent_id=parent_id,
                    gm_m3_s2=round(gm_use, 4) if gm_use < 1e7 else gm_use,
                    radius_m=rad_m,
                    spin_rate_rad_s=0.0,
                    elements=OrbitalElements(
                        a_m=float(a_km) * 1_000.0,
                        e=float(ecc),
                        i_rad=round(math.radians(float(i_deg)), 6),
                        raan_rad=round(math.radians(raan_d), 6),
                        argp_rad=round(math.radians(argp_d), 6),
                        m0_rad=round(math.radians(m0_d), 6),
                    ),
                    citation=provenance,
                    region_id=region_id,
                    reference_frame=f"BCI:{parent_id}",
                    designation=str(desig),
                    moon_class=str(mclass),
                    provenance=provenance,
                    uncertainty=str(unc),
                    is_gravity_perturber=False,
                )
            )

    def _add_provisional_group(
        rows: tuple[tuple[str, float, float, float, float], ...],
        parent_id: str,
        region_id: str,
        provenance: str,
        density_kg_m3: float,
    ) -> None:
        for desig, a_km, ecc, i_deg, r_km in rows:
            bid = _prov_id(desig)
            rad_m = float(r_km) * 1_000.0
            gm_use = _gm_from_radius_density(rad_m, density_kg_m3)
            raan_d, argp_d, m0_d = _det_angles_deg(f"{parent_id}:{bid}")
            out.append(
                BodySpec(
                    body_id=bid,
                    name=str(desig),
                    kind="MOON",
                    parent_id=parent_id,
                    gm_m3_s2=round(gm_use, 4) if gm_use < 1e7 else gm_use,
                    radius_m=rad_m,
                    spin_rate_rad_s=0.0,
                    elements=OrbitalElements(
                        a_m=float(a_km) * 1_000.0,
                        e=float(ecc),
                        i_rad=round(math.radians(float(i_deg)), 6),
                        raan_rad=round(math.radians(raan_d), 6),
                        argp_rad=round(math.radians(argp_d), 6),
                        m0_rad=round(math.radians(m0_d), 6),
                    ),
                    citation=provenance,
                    region_id=region_id,
                    reference_frame=f"BCI:{parent_id}",
                    designation=str(desig),
                    moon_class="PROVISIONAL",
                    provenance=provenance,
                    uncertainty="PROVISIONAL_ORBIT_EST",
                    is_gravity_perturber=False,
                )
            )

    _add_named_group(_JUPITER_NAMED, "jupiter", "jupiter", "JPL JUP365 / NASA Jovian Satellite Fact Sheet")
    _add_provisional_group(_JUPITER_PROVISIONAL, "jupiter", "jupiter", "JPL JUP365 / Sheppard & IAU MPC 2024", 2000.0)
    _add_named_group(_SATURN_NAMED, "saturn", "saturn", "JPL SAT441 / Jacobson 2022 / IAU Working Group")
    _add_provisional_group(_SATURN_PROVISIONAL, "saturn", "saturn", "JPL SAT441 / Sheppard, Ashton & IAU MPC 2024", 1200.0)
    _add_named_group(_URANUS_NAMED, "uranus", "uranus", "JPL URA115 / NASA Uranian Satellite Fact Sheet")
    _add_provisional_group(_URANUS_PROVISIONAL, "uranus", "uranus", "JPL URA115 / Sheppard & IAU MPC 2024", 1500.0)
    _add_named_group(_NEPTUNE_NAMED, "neptune", "neptune", "JPL NEP097 / NASA Neptunian Satellite Fact Sheet")
    _add_provisional_group(_NEPTUNE_PROVISIONAL, "neptune", "neptune", "JPL NEP097 / Sheppard & IAU MPC 2024", 1500.0)
    _add_named_group(_PLUTO_NAMED, "pluto", "pluto_outer", "JPL PLU058 / NASA New Horizons")
    return out


def sol_moon_catalogue_summary(cat: CelestialCatalogue) -> dict[str, Any]:
    """Return structured counts of bodies, natural moons per parent, classes, uncertainties, and perturbers."""
    by_parent: dict[str, int] = {}
    by_class: dict[str, int] = {}
    by_uncertainty: dict[str, int] = {}
    provisional_count = 0
    named_moon_count = 0
    perturber_count = 0
    for b in cat.bodies.values():
        if b.is_gravity_perturber:
            perturber_count += 1
        if b.kind == "MOON":
            pid = str(b.parent_id or "")
            by_parent[pid] = by_parent.get(pid, 0) + 1
            mc = str(b.moon_class or "MAJOR")
            by_class[mc] = by_class.get(mc, 0) + 1
            unc = str(b.uncertainty or "WELL_DETERMINED")
            by_uncertainty[unc] = by_uncertainty.get(unc, 0) + 1
            if mc == "PROVISIONAL":
                provisional_count += 1
            else:
                named_moon_count += 1
    for p in ("mercury", "venus", "earth", "mars", "jupiter", "saturn", "uranus", "neptune", "pluto"):
        if p in cat.bodies:
            by_parent.setdefault(p, 0)
    return {
        "version": cat.version,
        "catalogue_hash": cat.catalogue_hash,
        "total_bodies": len(cat.bodies),
        "total_stations": len(cat.stations),
        "total_moons": named_moon_count + provisional_count,
        "named_moons": named_moon_count,
        "provisional_moons": provisional_count,
        "gravity_perturber_count": perturber_count,
        "moons_by_parent": dict(sorted(by_parent.items())),
        "moons_by_class": dict(sorted(by_class.items())),
        "moons_by_uncertainty": dict(sorted(by_uncertainty.items())),
    }
