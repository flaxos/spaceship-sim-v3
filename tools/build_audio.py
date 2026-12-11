"""Generate deterministic procedural 16-bit PCM .wav assets for Spaceship Sim V3."""
from __future__ import annotations

import math
from pathlib import Path
import random
import struct
import wave

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "cockpit" / "assets" / "audio"
SAMPLE_RATE = 22_050


def _write_wav(path: Path, samples: list[float]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = bytearray()
    for s in samples:
        clamped = max(-1.0, min(1.0, float(s)))
        pcm.extend(struct.pack("<h", int(clamped * 32767.0)))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(pcm))
    return path.stat().st_size


def _gen_epstein_hum() -> list[float]:
    n = SAMPLE_RATE  # 1.0s clean integer-cycle loop
    return [
        (0.50 * math.sin(math.tau * 46.0 * (i / SAMPLE_RATE))
         + 0.30 * math.sin(math.tau * 92.0 * (i / SAMPLE_RATE))
         + 0.15 * math.sin(math.tau * 138.0 * (i / SAMPLE_RATE))) * 0.72
        for i in range(n)
    ]


def _gen_rcs_hiss() -> list[float]:
    rng = random.Random(3001)
    n = int(0.35 * SAMPLE_RATE)
    lp = 0.0
    out = []
    for i in range(n):
        t = i / n
        env = math.sin(math.pi * t) ** 0.7
        lp = lp * 0.55 + rng.uniform(-1.0, 1.0) * 0.45
        out.append(lp * env * 0.65)
    return out


def _gen_railgun_thump() -> list[float]:
    n = int(0.40 * SAMPLE_RATE)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 180.0 * math.exp(-t * 14.0) + 48.0
        env = math.exp(-t * 9.5)
        click = (1.0 - t * 40.0) * 0.45 if t < 0.025 else 0.0
        out.append((math.sin(math.tau * freq * t) * 0.85 + click) * env * 0.85)
    return out


def _gen_pdc_burst() -> list[float]:
    rng = random.Random(3002)
    n = int(0.30 * SAMPLE_RATE)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        shot_phase = (t * 20.0) % 1.0
        env = math.exp(-shot_phase * 7.0) * (1.0 - (i / n) * 0.35)
        body = math.sin(math.tau * 220.0 * t) * 0.45 + rng.uniform(-0.55, 0.55)
        out.append(body * env * 0.75)
    return out


def _gen_torp_launch() -> list[float]:
    rng = random.Random(3003)
    n = int(0.45 * SAMPLE_RATE)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.sin(math.pi * min(1.0, i / n)) ** 0.6
        sweep = 90.0 + 260.0 * (i / n)
        sig = math.sin(math.tau * sweep * t) * 0.5 + rng.uniform(-0.35, 0.35)
        out.append(sig * env * 0.72)
    return out


def _gen_hull_impact() -> list[float]:
    rng = random.Random(3004)
    n = int(0.40 * SAMPLE_RATE)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        env = math.exp(-t * 8.0)
        clang = math.sin(math.tau * 310.0 * t) * 0.45 + math.sin(math.tau * 465.0 * t) * 0.35 + math.sin(math.tau * 74.0 * t) * 0.6
        noise = rng.uniform(-0.4, 0.4) * math.exp(-t * 28.0)
        out.append((clang + noise) * env * 0.72)
    return out


def _gen_suit_breath() -> list[float]:
    rng = random.Random(3005)
    n = int(2.0 * SAMPLE_RATE)
    lp = 0.0
    out = []
    for i in range(n):
        phase = i / n
        in_env = math.sin(math.pi * phase / 0.45) ** 1.4 if phase < 0.45 else 0.0
        ex_env = math.sin(math.pi * (phase - 0.50) / 0.45) ** 1.6 if 0.50 <= phase < 0.95 else 0.0
        lp = lp * 0.84 + rng.uniform(-1.0, 1.0) * 0.16
        out.append(lp * (in_env * 0.55 + ex_env * 0.38))
    return out


def _gen_heartbeat_g() -> list[float]:
    n = SAMPLE_RATE
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        lub = math.exp(-((t - 0.12) / 0.035) ** 2) if t < 0.25 else 0.0
        dub = math.exp(-((t - 0.32) / 0.030) ** 2) * 0.75 if 0.20 < t < 0.48 else 0.0
        pulse = math.sin(math.tau * 56.0 * t) * (lub + dub)
        out.append(pulse * 0.85)
    return out


def _gen_alert_klaxon() -> list[float]:
    n = int(0.60 * SAMPLE_RATE)
    out = []
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 540.0 if (int(t * 6.0) % 2 == 0) else 410.0
        env = math.sin(math.pi * min(1.0, i / n)) ** 0.4
        sig = math.sin(math.tau * freq * t) * 0.65 + math.sin(math.tau * freq * 1.5 * t) * 0.22
        out.append(sig * env * 0.68)
    return out


def main() -> None:
    generators = {
        "epstein_hum.wav": _gen_epstein_hum,
        "rcs_hiss.wav": _gen_rcs_hiss,
        "railgun_thump.wav": _gen_railgun_thump,
        "pdc_burst.wav": _gen_pdc_burst,
        "torp_launch.wav": _gen_torp_launch,
        "hull_impact.wav": _gen_hull_impact,
        "suit_breath.wav": _gen_suit_breath,
        "heartbeat_g.wav": _gen_heartbeat_g,
        "alert_klaxon.wav": _gen_alert_klaxon,
    }
    total = 0
    for name, fn in generators.items():
        sz = _write_wav(OUT_DIR / name, fn())
        total += sz
        print(f"Built cockpit/assets/audio/{name} ({sz:,} bytes)")
    print(f"Total audio assets: {len(generators)} files, {total / (1024 * 1024):.3f} MiB")


if __name__ == "__main__":
    main()
