"""Sprint 30 verification: procedural PCM .wav audio manifest and <= 3 MiB budget."""
from __future__ import annotations

from pathlib import Path
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
AUDIO_DIR = ROOT / "cockpit" / "assets" / "audio"

EXPECTED_WAVS = (
    "epstein_hum.wav",
    "rcs_hiss.wav",
    "railgun_thump.wav",
    "pdc_burst.wav",
    "torp_launch.wav",
    "hull_impact.wav",
    "suit_breath.wav",
    "heartbeat_g.wav",
    "alert_klaxon.wav",
)


class Sprint30AudioAssetTests(unittest.TestCase):
    def test_all_wav_assets_valid_and_within_budget(self) -> None:
        total_bytes = 0
        for fname in EXPECTED_WAVS:
            path = AUDIO_DIR / fname
            self.assertTrue(path.is_file(), f"Missing audio asset: {path}")
            total_bytes += path.stat().st_size
            with wave.open(str(path), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                self.assertEqual(wf.getframerate(), 22050)
                self.assertGreater(wf.getnframes(), 2000)
        self.assertLessEqual(total_bytes, 3 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
