"""Track H · G-03 verification: Android ARM64 PU Companion APK preset, AXML patcher, mobile guards & headless smoke (ADR-162)."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.export_android_apk import (  # noqa: E402
    ATTR_USES_CLEARTEXT_TRAFFIC,
    RES_STRING_POOL_TYPE,
    RES_XML_RESOURCE_MAP_TYPE,
    RES_XML_START_ELEMENT_TYPE,
    TYPE_INT_BOOLEAN,
    _read_string_pool_strings,
    patch_axml_uses_cleartext_traffic,
)


def _build_minimal_axml() -> bytes:
    """Build a valid minimal binary AndroidManifest.xml with <manifest><application android:label="x"/></manifest>."""
    strings = [
        "http://schemas.android.com/apk/res/android",
        "label",
        "manifest",
        "application",
        "x",
    ]
    res_ids = [0, 0x01010001]  # label has resource ID 0x01010001

    str_data = bytearray()
    offsets = []
    for s in strings:
        offsets.append(len(str_data))
        enc = s.encode("utf-16le")
        str_data.extend(struct.pack("<H", len(s)))
        str_data.extend(enc)
        str_data.extend(b"\x00\x00")
    while len(str_data) % 4 != 0:
        str_data.append(0)
    hdr_sz = 28
    off_bytes = struct.pack(f"<{len(offsets)}I", *offsets)
    strings_start = hdr_sz + len(off_bytes)
    pool_total = strings_start + len(str_data)
    # Deliberately set SORTED_FLAG (0x01) to prove patcher clears it after appending.
    pool = struct.pack("<HHI5I", RES_STRING_POOL_TYPE, hdr_sz, pool_total, len(strings), 0, 0x01, strings_start, 0) + off_bytes + bytes(str_data)

    rm_payload = struct.pack(f"<{len(res_ids)}I", *res_ids)
    resmap = struct.pack("<HHI", RES_XML_RESOURCE_MAP_TYPE, 8, 8 + len(rm_payload)) + rm_payload

    # <manifest> start (36-byte ResXMLTree_node + ResXMLTree_attrExt)
    m_start = struct.pack("<HHIIIIIHHHHHH", RES_XML_START_ELEMENT_TYPE, 16, 36, 1, 0xFFFFFFFF, 0xFFFFFFFF, 2, 20, 20, 0, 0, 0, 0)
    # <application android:label="x"> start (one attribute with resource ID 0x01010001 < 0x010104EC)
    attr_label = struct.pack("<IIIHBBI", 0, 1, 4, 8, 0, 0x03, 4)
    a_start = struct.pack("<HHIIIIIHHHHHH", RES_XML_START_ELEMENT_TYPE, 16, 36 + len(attr_label), 2, 0xFFFFFFFF, 0xFFFFFFFF, 3, 20, 20, 1, 0, 0, 0) + attr_label
    # </application>, </manifest> end tags (0x0103)
    a_end = struct.pack("<HHIIII", 0x0103, 16, 24, 2, 0xFFFFFFFF, 3)
    m_end = struct.pack("<HHIIII", 0x0103, 16, 24, 1, 0xFFFFFFFF, 2)

    body = pool + resmap + m_start + a_start + a_end + m_end
    return struct.pack("<II", 0x00080003, 8 + len(body)) + body


def _parse_app_attrs(axml: bytes) -> tuple[list[int], list[tuple[int, int, int, int]], int]:
    magic, total = struct.unpack_from("<II", axml, 0)
    assert magic == 0x00080003
    assert total == len(axml)
    pos = 8
    strings: list[str] = []
    res_ids: list[int] = []
    pool_flags = 0
    app_attrs: list[tuple[int, int, int, int]] = []
    while pos < len(axml):
        ctype, _hs, csize = struct.unpack_from("<HHI", axml, pos)
        raw = axml[pos : pos + csize]
        if ctype == RES_STRING_POOL_TYPE:
            pool_flags = struct.unpack_from("<I", raw, 16)[0]
            strings = _read_string_pool_strings(raw)
        elif ctype == RES_XML_RESOURCE_MAP_TYPE:
            res_ids = list(struct.unpack_from(f"<{(len(raw) - 8) // 4}I", raw, 8))
        elif ctype == RES_XML_START_ELEMENT_TYPE:
            _t, _hs2, _csz, _ln, _cm, _ns, name, attr_start, attr_size, attr_count, *_ = struct.unpack_from("<HHIIIIIHHHHHH", raw, 0)
            if strings[name] == "application":
                base = 16 + attr_start
                for i in range(attr_count):
                    a_ns, a_name, _a_raw, _a_sz, _r0, a_type, a_data = struct.unpack_from("<IIIHBBI", raw, base + i * attr_size)
                    rid = res_ids[a_name] if a_name < len(res_ids) else 0xFFFFFFFF
                    app_attrs.append((rid, a_ns, a_type, a_data))
        pos += csize
    return res_ids, app_attrs, pool_flags


class TestG03AndroidCompanion(unittest.TestCase):
    def test_01_export_preset_and_mobile_guards(self) -> None:
        preset = (ROOT / "cockpit" / "export_presets.cfg").read_text(encoding="utf-8")
        for expected in (
            'platform="Android"',
            "architectures/arm64-v8a=true",
            'package/unique_name="com.flaxos.spaceshipsimv3"',
            "permissions/internet=true",
            'permissions/access_network_state=true',
            'exclude_filter="tests/test_*"',
            'command_line/extra_args=""',
        ):
            self.assertIn(expected, preset)
        m_extra = re.search(r'(?m)^command_line/extra_args="([^"]*)"$', preset)
        self.assertIsNotNone(m_extra)
        self.assertNotIn("--", m_extra.group(1))
        for gd in sorted((ROOT / "cockpit").rglob("*.gd")):
            if "tests" in gd.parts:
                continue
            self.assertIsNone(
                re.search(r'preload\(\s*"res://tests/', gd.read_text(encoding="utf-8", errors="ignore")),
                f"Non-test script must not preload res://tests/: {gd}",
            )
        for key in (
            "keystore/debug",
            "keystore/debug_user",
            "keystore/debug_password",
            "keystore/release",
            "keystore/release_user",
            "keystore/release_password",
        ):
            self.assertRegex(preset, rf'(?m)^{re.escape(key)}=""$')
        self.assertNotIn("/home/", preset)

        proj = (ROOT / "cockpit" / "project.godot").read_text(encoding="utf-8")
        for expected in (
            'renderer/rendering_method.mobile="gl_compatibility"',
            'window/stretch/mode.mobile="canvas_items"',
            "window/handheld/orientation=0",
            "lights_and_shadows/directional_shadow/size.mobile=1024",
        ):
            self.assertIn(expected, proj)

        self.assertIn('OS.has_feature("mobile")', (ROOT / "cockpit" / "pu_client.gd").read_text(encoding="utf-8"))
        self.assertIn('OS.has_feature("mobile")', (ROOT / "cockpit" / "creator_api_client.gd").read_text(encoding="utf-8"))
        self.assertGreaterEqual(
            (ROOT / "cockpit" / "menu" / "main_menu.gd").read_text(encoding="utf-8").count('OS.has_feature("mobile")'),
            2,
        )
        self.assertIn('OS.has_feature("mobile")', (ROOT / "cockpit" / "helm.gd").read_text(encoding="utf-8"))

        mobile_hud = (ROOT / "cockpit" / "mobile_pu_hud.gd").read_text(encoding="utf-8")
        for mode in ('"HOLD"', '"INTERCEPT"', '"STRAFE"', '"BOTH"'):
            self.assertIn(mode, mobile_hud)
        self.assertNotIn('"AUTO"', mobile_hud)

    def test_02_axml_cleartext_patcher_idempotent(self) -> None:
        raw = _build_minimal_axml()
        once = patch_axml_uses_cleartext_traffic(raw)
        twice = patch_axml_uses_cleartext_traffic(once)

        res_ids_1, attrs_1, flags_1 = _parse_app_attrs(once)
        self.assertIn(ATTR_USES_CLEARTEXT_TRAFFIC, res_ids_1)
        self.assertEqual(flags_1 & 0x01, 0, "SORTED_FLAG must be cleared after appending string")
        rids_1 = [a[0] for a in attrs_1]
        self.assertEqual(rids_1, sorted(rids_1), "Application attributes must stay sorted by resource ID")
        cleartext_entries = [a for a in attrs_1 if a[0] == ATTR_USES_CLEARTEXT_TRAFFIC]
        self.assertEqual(len(cleartext_entries), 1)
        self.assertEqual(cleartext_entries[0][2], TYPE_INT_BOOLEAN)
        self.assertEqual(cleartext_entries[0][3], 0xFFFFFFFF)

        res_ids_2, attrs_2, _ = _parse_app_attrs(twice)
        self.assertEqual(res_ids_1, res_ids_2)
        self.assertEqual(attrs_1, attrs_2)
        self.assertEqual(once, twice)

    def test_03_godot_mobile_ui_loopback_pu_smoke(self) -> None:
        godot = shutil.which("godot")
        if not godot:
            self.skipTest("godot binary unavailable")
        with tempfile.TemporaryDirectory(prefix="ssv3_g03_") as td:
            gw = _start_ephemeral_gw(Path(td) / "ceres_pu.db")
            try:
                tok = gw.creds["accounts"]["captain"]["token"]
                cmd = [
                    "timeout", "30", godot,
                    "--headless",
                    "--rendering-method", "gl_compatibility",
                    "--path", str(ROOT / "cockpit"),
                    "--quit-after", "4",
                    "--",
                    "--mobile-ui", "1",
                    "--pu-url", gw.url,
                    "--pu-token", tok,
                    "--pu-ship", "hesper_01",
                ]
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=35, check=False)
                combined = proc.stdout + "\n" + proc.stderr
                self.assertEqual(proc.returncode, 0, f"Godot mobile smoke failed:\n{combined}")
                self.assertNotIn("SCRIPT ERROR", combined)
                self.assertNotIn("Shader compilation failed", combined)
            finally:
                gw.stop()


def _start_ephemeral_gw(db_path: Path):
    from tests.test_pu37_sector_crises_arbitrage_and_mining_charters import _LiveGwThread

    gw = _LiveGwThread(db_path)
    gw.start()
    return gw


if __name__ == "__main__":
    unittest.main()
