"""Export and verify the signed Android ARM64 Godot 4.4.1 PU Companion APK (Track H · G-03, ADR-162).

Performs:
  1. Disk headroom preflight (`>= 4 GiB` free on output filesystem).
  2. Headless Godot debug export (`--export-debug "Android"`) using `cockpit/export_presets.cfg`.
  3. Binary `AndroidManifest.xml` (AXML) patch adding `android:usesCleartextTraffic="true"`
     (`0x010104ec`) so private ZeroTier `http://` & `ws://` connections work on Android 9-14.
  4. `zipalign -f -p 4`, `apksigner sign`, `apksigner verify`, and `aapt2 dump xmltree` verification.
  5. Launch the packaged Godot resources headlessly and verify the visible Android UI.
  6. Publish the verified APK and update SHA-256 sums (kept untracked in git).
"""
from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MIN_FREE_BYTES = 4 * 1024 * 1024 * 1024
ANDROID_PACKAGE = "com.flaxos.spaceshipsimv3"
# Certificate on the Android APKs already installed by sideload testers.
ANDROID_SIGNER_SHA256 = "49fe466d505c673c4d3115fd8390940a5768a447344d063f62a5af3344a7de8c"
ATTR_USES_CLEARTEXT_TRAFFIC = 0x010104EC
RES_XML_RESOURCE_MAP_TYPE = 0x0180
RES_STRING_POOL_TYPE = 0x0001
RES_XML_START_ELEMENT_TYPE = 0x0102
TYPE_INT_BOOLEAN = 0x12


def _read_string_pool_strings(chunk: bytes) -> list[str]:
    """Decode UTF-8 or UTF-16LE strings from an Android binary XML string pool chunk."""
    hdr_size, _chunk_size, str_count, _style_count, flags, strings_start, _styles_start = struct.unpack_from(
        "<HI5I", chunk, 2
    )
    if hdr_size < 28 or str_count == 0:
        return []
    is_utf8 = bool(flags & (1 << 8))
    offsets = struct.unpack_from(f"<{str_count}I", chunk, hdr_size)
    base = strings_start
    out: list[str] = []
    for off in offsets:
        pos = base + off
        if is_utf8:
            # skip char len (1 or 2 bytes)
            b0 = chunk[pos]
            pos += 2 if (b0 & 0x80) else 1
            b1 = chunk[pos]
            if b1 & 0x80:
                byte_len = ((b1 & 0x7F) << 8) | chunk[pos + 1]
                pos += 2
            else:
                byte_len = b1
                pos += 1
            out.append(chunk[pos : pos + byte_len].decode("utf-8", errors="replace"))
        else:
            u16_len = struct.unpack_from("<H", chunk, pos)[0]
            pos += 2
            if u16_len & 0x8000:
                u16_len = ((u16_len & 0x7FFF) << 16) | struct.unpack_from("<H", chunk, pos)[0]
                pos += 2
            out.append(chunk[pos : pos + u16_len * 2].decode("utf-16le", errors="replace"))
    return out


def _append_string_to_pool(pool: bytes, new_str: str) -> tuple[bytes, int]:
    """Append a string to an AXML string pool chunk and return `(new_pool, index)`."""
    ctype, hdr_size, chunk_size, str_count, style_count, flags, strings_start, styles_start = struct.unpack_from(
        "<HHI5I", pool, 0
    )
    assert ctype == RES_STRING_POOL_TYPE
    is_utf8 = bool(flags & (1 << 8))
    offsets = list(struct.unpack_from(f"<{str_count}I", pool, hdr_size))
    if style_count > 0:
        str_data_end = styles_start
        styles_bytes = pool[styles_start:chunk_size]
    else:
        str_data_end = chunk_size
        styles_bytes = b""
    str_data = bytearray(pool[strings_start:str_data_end])

    new_idx = str_count
    new_off = len(str_data)
    offsets.append(new_off)
    if is_utf8:
        enc = new_str.encode("utf-8")
        cl = len(new_str)
        bl = len(enc)
        str_data.append(cl if cl < 0x80 else 0x80)
        str_data.append(bl if bl < 0x80 else 0x80)
        str_data.extend(enc)
        str_data.append(0)
    else:
        enc = new_str.encode("utf-16le")
        str_data.extend(struct.pack("<H", len(new_str)))
        str_data.extend(enc)
        str_data.extend(b"\x00\x00")
    # Pad string data to 4-byte boundary
    while len(str_data) % 4 != 0:
        str_data.append(0)

    new_offsets_bytes = struct.pack(f"<{len(offsets)}I", *offsets)
    new_strings_start = hdr_size + len(new_offsets_bytes)
    style_offsets_len = style_count * 4
    new_strings_start += style_offsets_len
    new_styles_start = (new_strings_start + len(str_data)) if style_count > 0 else 0
    header_tail = pool[hdr_size + str_count * 4 : hdr_size + str_count * 4 + style_offsets_len]
    new_total = new_strings_start + len(str_data) + len(styles_bytes)
    # Clear SORTED_FLAG (0x01) because appending breaks alphabetical string-pool order
    new_flags = flags & ~0x01
    new_hdr = struct.pack(
        "<HHI5I", ctype, hdr_size, new_total, str_count + 1, style_count, new_flags, new_strings_start, new_styles_start
    )
    return new_hdr + new_offsets_bytes + header_tail + bytes(str_data) + styles_bytes, new_idx


def patch_axml_uses_cleartext_traffic(axml: bytes) -> bytes:
    """Ensure `<application>` in binary `AndroidManifest.xml` has `android:usesCleartextTraffic=\"true\"`."""
    magic, total_size = struct.unpack_from("<II", axml, 0)
    if magic != 0x00080003:
        raise ValueError(f"Unsupported AXML magic: {magic:#x}")
    pos = 8
    chunks: list[tuple[int, bytes]] = []
    pool_idx = -1
    resmap_idx = -1
    while pos < len(axml):
        ctype, _hdr_sz, csize = struct.unpack_from("<HHI", axml, pos)
        if csize <= 0:
            break
        raw = axml[pos : pos + csize]
        if ctype == RES_STRING_POOL_TYPE and pool_idx < 0:
            pool_idx = len(chunks)
        elif ctype == RES_XML_RESOURCE_MAP_TYPE and resmap_idx < 0:
            resmap_idx = len(chunks)
        chunks.append((ctype, raw))
        pos += csize

    if pool_idx < 0 or resmap_idx < 0:
        raise ValueError("AXML missing string pool or resource map chunk")

    pool_bytes = chunks[pool_idx][1]
    resmap_bytes = chunks[resmap_idx][1]
    strings = _read_string_pool_strings(pool_bytes)
    res_ids = list(struct.unpack_from(f"<{(len(resmap_bytes) - 8) // 4}I", resmap_bytes, 8))

    # Locate or create string + resource ID mapping for usesCleartextTraffic
    if ATTR_USES_CLEARTEXT_TRAFFIC in res_ids:
        attr_name_idx = res_ids.index(ATTR_USES_CLEARTEXT_TRAFFIC)
    else:
        pool_bytes, attr_name_idx = _append_string_to_pool(pool_bytes, "usesCleartextTraffic")
        chunks[pool_idx] = (RES_STRING_POOL_TYPE, pool_bytes)
        strings.append("usesCleartextTraffic")
        while len(res_ids) < attr_name_idx:
            res_ids.append(0)
        res_ids.append(ATTR_USES_CLEARTEXT_TRAFFIC)
        new_rm_payload = struct.pack(f"<{len(res_ids)}I", *res_ids)
        chunks[resmap_idx] = (
            RES_XML_RESOURCE_MAP_TYPE,
            struct.pack("<HHI", RES_XML_RESOURCE_MAP_TYPE, 8, 8 + len(new_rm_payload)) + new_rm_payload,
        )

    android_ns_idx = strings.index("http://schemas.android.com/apk/res/android")
    app_name_idx = strings.index("application")

    # Patch <application> START_ELEMENT chunk
    patched = False
    for idx, (ctype, raw) in enumerate(chunks):
        if ctype != RES_XML_START_ELEMENT_TYPE:
            continue
        _t, _hs, csz, line_no, comment, ns, name, attr_start, attr_size, attr_count, id_i, cls_i, sty_i = struct.unpack_from(
            "<HHIIIIIHHHHHH", raw, 0
        )
        if name != app_name_idx:
            continue
        attrs_off = 16 + attr_start
        # Check if already present
        for ai in range(attr_count):
            a_off = attrs_off + ai * attr_size
            a_ns, a_name, _a_raw, _a_sz, _a_res0, _a_type, _a_data = struct.unpack_from("<IIIHBBI", raw, a_off)
            if a_name == attr_name_idx:
                buf = bytearray(raw)
                struct.pack_into("<HBBI", buf, a_off + 12, 8, 0, TYPE_INT_BOOLEAN, 0xFFFFFFFF)
                chunks[idx] = (ctype, bytes(buf))
                patched = True
                break
        if not patched:
            # Attribute table MUST remain sorted by resource ID per Android AAPT rules
            attrs = [raw[attrs_off + ai * attr_size : attrs_off + (ai + 1) * attr_size] for ai in range(attr_count)]
            new_attr = struct.pack(
                "<IIIHBBI", android_ns_idx, attr_name_idx, 0xFFFFFFFF, 8, 0, TYPE_INT_BOOLEAN, 0xFFFFFFFF
            )
            insert_at = len(attrs)
            for ai, ab in enumerate(attrs):
                _, an, _, _, _, _, _ = struct.unpack_from("<IIIHBBI", ab, 0)
                rid = res_ids[an] if an < len(res_ids) else 0xFFFFFFFF
                if rid > ATTR_USES_CLEARTEXT_TRAFFIC:
                    insert_at = ai
                    break
            attrs.insert(insert_at, new_attr)
            if id_i > insert_at:
                id_i += 1
            if cls_i > insert_at:
                cls_i += 1
            if sty_i > insert_at:
                sty_i += 1
            new_body = b"".join(attrs)
            new_csz = 16 + attr_start + len(new_body)
            new_hdr = struct.pack(
                "<HHIIIIIHHHHHH", ctype, 16, new_csz, line_no, comment, ns, name, attr_start, attr_size, len(attrs), id_i, cls_i, sty_i
            )
            chunks[idx] = (ctype, new_hdr + raw[36:attrs_off] + new_body)
            patched = True
        break

    if not patched:
        raise ValueError("AXML missing <application> element")
    body = b"".join(c for _, c in chunks)
    return struct.pack("<II", magic, 8 + len(body)) + body


def _godot_major_minor(godot_bin: str) -> str:
    try:
        out = subprocess.check_output([godot_bin, "--version"], text=True, timeout=10).strip()
        m = re.match(r"(\d+\.\d+)", out)
        if m:
            return m.group(1)
    except Exception:
        pass
    return "4.4"


def _read_godot_android_settings(godot_bin: str | None = None) -> dict[str, str]:
    cfg_root = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")) / "godot"
    mm = _godot_major_minor(godot_bin) if godot_bin else "4.4"
    candidates = [
        cfg_root / f"editor_settings-{mm}.tres",
        cfg_root / "editor_settings-4.4.tres",
    ]
    settings_path = next((p for p in candidates if p.exists()), candidates[0])
    out = {
        "sdk": os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME") or str(Path.home() / "Android" / "Sdk"),
        "keystore": str(Path.home() / ".local" / "share" / "godot" / "keystores" / "debug.keystore"),
        "keystore_pass": "android",
        "keystore_alias": "androiddebugkey",
    }
    if settings_path.exists():
        txt = settings_path.read_text(encoding="utf-8", errors="ignore")
        for key, field in (
            ("export/android/android_sdk_path", "sdk"),
            ("export/android/debug_keystore", "keystore"),
            ("export/android/debug_keystore_pass", "keystore_pass"),
        ):
            m = re.search(rf'{re.escape(key)}\s*=\s*"([^"]+)"', txt)
            if m:
                out[field] = m.group(1)
    if os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME"):
        out["sdk"] = os.environ.get("ANDROID_SDK_ROOT") or os.environ["ANDROID_HOME"]
    if os.environ.get("ANDROID_KEYSTORE_PATH"):
        out["keystore"] = os.environ["ANDROID_KEYSTORE_PATH"]
    if os.environ.get("ANDROID_KEYSTORE_PASS"):
        out["keystore_pass"] = os.environ["ANDROID_KEYSTORE_PASS"]
    return out


def _resolve_build_tools_dir(sdk_root: Path) -> Path:
    bt_parent = sdk_root / "build-tools"
    if bt_parent.is_dir():
        def _ver_key(p: Path) -> tuple[int, ...]:
            return tuple(int(tok) for tok in re.findall(r"\d+", p.name)) or (0,)
        valid = [
            p for p in bt_parent.iterdir()
            if p.is_dir() and all((p / tool).exists() for tool in ("zipalign", "apksigner", "aapt2"))
        ]
        if valid:
            return sorted(valid, key=_ver_key)[-1]
    return bt_parent / "34.0.0"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _update_sha256sums(release_dir: Path, apk_path: Path) -> str:
    digest = _sha256_file(apk_path)
    sums_path = release_dir / "SHA256SUMS.txt"
    lines = []
    if sums_path.exists():
        lines = [ln for ln in sums_path.read_text(encoding="utf-8").splitlines() if not ln.endswith(f"  {apk_path.name}")]
    lines.append(f"{digest}  {apk_path.name}")
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return digest


def _apk_identity(apk: Path, aapt2: Path, apksigner: Path, env: dict[str, str]) -> tuple[int, str]:
    badging = subprocess.check_output([str(aapt2), "dump", "badging", str(apk)], text=True, env=env)
    package = re.search(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging, re.M)
    if package is None or package[1] != ANDROID_PACKAGE:
        raise RuntimeError(f"Unexpected Android package in {apk}")
    if "native-code: 'arm64-v8a'" not in badging.splitlines():
        raise RuntimeError(f"Expected only Android ARM64 native code in {apk}")

    signing = subprocess.check_output([str(apksigner), "verify", "--print-certs", str(apk)], text=True, env=env)
    certs = re.findall(r"^Signer #\d+ certificate SHA-256 digest: (\w+)$", signing, re.M)
    if certs != [ANDROID_SIGNER_SHA256]:
        raise RuntimeError(f"APK signing certificate does not match the installed release: {certs}")
    return int(package[2]), package[3]


def verify_packaged_mobile_hud(apk: Path, godot: str, scratch: Path, version: str) -> None:
    # Android mounts assets/ as res://. Make the same resource root loadable by the host Godot binary.
    pack = scratch / "android-assets.zip"
    with zipfile.ZipFile(apk) as source, zipfile.ZipFile(pack, "w") as dest:
        for item in source.infolist():
            if item.filename.startswith("assets/") and not item.is_dir():
                dest.writestr(item.filename.removeprefix("assets/"), source.read(item))

    env = dict(os.environ, XDG_DATA_HOME=str(scratch / "data"), SSV3_EXPECTED_ANDROID_VERSION=version)
    # Run away from the source project so its files cannot satisfy missing packaged resources.
    proc = subprocess.run(
        [godot, "--headless", "--rendering-method", "gl_compatibility", "--main-pack", str(pack),
         "--script", str(ROOT / "tools" / "test_android_apk_hud.gd"), "--quit-after", "120", "--", "--mobile-ui", "1"],
        cwd=scratch, env=env, capture_output=True, text=True, timeout=45,
    )
    if proc.returncode or "APK_MOBILE_HUD_OK " not in proc.stdout or "SCRIPT ERROR" in proc.stderr:
        raise RuntimeError(f"Packaged Android HUD verification failed:\n{proc.stdout}{proc.stderr}")
    print(proc.stdout.strip())


def export_apk(*, output_dir: Path | None = None, upgrade_from: Path | None = None) -> Path:
    preset = configparser.ConfigParser(interpolation=None)
    preset.read(ROOT / "cockpit" / "export_presets.cfg", encoding="utf-8")
    options = preset["preset.0.options"]
    version_code = options.getint("version/code")
    version = json.loads(options["version/name"])
    release_dir = (output_dir or ROOT / "build" / "release").resolve()
    release_dir.mkdir(parents=True, exist_ok=True)
    free_b = shutil.disk_usage(release_dir).free
    if free_b < MIN_FREE_BYTES:
        raise RuntimeError(f"Insufficient disk space: {free_b / (1024**3):.2f} GiB free (< 4.00 GiB floor)")

    godot = shutil.which("godot") or str(Path.home() / "bin" / "godot")
    cfg = _read_godot_android_settings(godot)
    bt_dir = _resolve_build_tools_dir(Path(cfg["sdk"]))
    zipalign = bt_dir / "zipalign"
    apksigner = bt_dir / "apksigner"
    aapt2 = bt_dir / "aapt2"
    out_apk = release_dir / f"spaceship-sim-v3-{version}-android-arm64-vc{version_code}.apk"

    env = dict(os.environ)
    java_home = Path.home() / "jdk-21.0.2"
    if java_home.exists() and "JAVA_HOME" not in env:
        env["JAVA_HOME"] = str(java_home)
        env["PATH"] = f"{java_home / 'bin'}:{env.get('PATH', '')}"
    if upgrade_from is not None:
        previous_code, previous_version = _apk_identity(upgrade_from, aapt2, apksigner, env)
        if version_code <= previous_code or version == previous_version:
            raise RuntimeError(f"Bump both Android version fields after {previous_version} ({previous_code})")

    with tempfile.TemporaryDirectory(prefix="ssv3_apk_", dir=release_dir) as td:
        scratch = Path(td)
        raw_apk = scratch / "raw.apk"
        patched_apk = scratch / "patched.apk"
        aligned_apk = scratch / "aligned.apk"
        signed_apk = scratch / out_apk.name
        cmd = [godot, "--headless", "--path", str(ROOT / "cockpit"), "--export-debug", "Android", str(raw_apk)]
        proc = subprocess.run(cmd, timeout=120, check=False, capture_output=True, text=True)
        if proc.returncode != 0 or not raw_apk.exists():
            raise RuntimeError(f"Godot export failed (rc={proc.returncode}): {proc.stdout}\n{proc.stderr}")

        # Re-pack stripping old META-INF signatures and patching AndroidManifest.xml
        with zipfile.ZipFile(raw_apk, "r") as zin, zipfile.ZipFile(patched_apk, "w") as zout:
            for item in zin.infolist():
                if item.filename.startswith("META-INF/") and item.filename.endswith((".SF", ".RSA", ".DSA", ".EC", "MANIFEST.MF")):
                    continue
                data = zin.read(item.filename)
                if item.filename == "AndroidManifest.xml":
                    data = patch_axml_uses_cleartext_traffic(data)
                zout.writestr(item, data)

        subprocess.run([str(zipalign), "-f", "-p", "4", str(patched_apk), str(aligned_apk)], check=True, env=env)
        subprocess.run([
            str(apksigner), "sign",
            "--ks", cfg["keystore"],
            "--ks-pass", f"pass:{cfg['keystore_pass']}",
            "--ks-key-alias", cfg["keystore_alias"],
            "--key-pass", f"pass:{cfg['keystore_pass']}",
            "--v4-signing-enabled", "false",
            "--out", str(signed_apk),
            str(aligned_apk),
        ], check=True, env=env)

        identity = _apk_identity(signed_apk, aapt2, apksigner, env)
        if identity != (version_code, version):
            raise RuntimeError(f"APK version {identity} does not match Android preset {(version_code, version)}")
        dump = subprocess.check_output(
            [str(aapt2), "dump", "xmltree", str(signed_apk), "--file", "AndroidManifest.xml"], text=True, env=env,
        )
        if "usesCleartextTraffic" not in dump or "android.permission.INTERNET" not in dump:
            raise RuntimeError("Manifest verification failed: missing usesCleartextTraffic or INTERNET permission")
        verify_apk_runtime_integrity(signed_apk)
        verify_packaged_mobile_hud(signed_apk, godot, scratch, identity[1])
        signed_apk.replace(out_apk)

    digest = _update_sha256sums(release_dir, out_apk)
    print(f"APK_READY path={out_apk} size={out_apk.stat().st_size} sha256={digest}")
    return out_apk


def verify_apk_runtime_integrity(apk_path: Path) -> None:
    """Assert zero stripped preload() paths and no poisoned `--` separator before engine flags in `assets/_cl_`."""
    with zipfile.ZipFile(apk_path, "r") as zf:
        names = set(zf.namelist())
        missing: list[tuple[str, str]] = []
        cockpit_root = ROOT / "cockpit"
        for gd in sorted(cockpit_root.rglob("*.gd")):
            if "tests" in gd.parts:
                continue
            txt = gd.read_text(encoding="utf-8", errors="ignore")
            for m in re.finditer(r'preload\(\s*"res://([^"]+)"\s*\)', txt):
                rel = m.group(1)
                candidates = (
                    f"assets/{rel}",
                    f"assets/{rel}c",
                    f"assets/{rel}.import",
                    f"assets/{rel}.remap",
                )
                if not any(c in names for c in candidates):
                    missing.append((str(gd.relative_to(ROOT)), f"res://{rel}"))
        if missing:
            raise RuntimeError(f"APK missing preloaded resources: {missing}")
        if "assets/_cl_" in names:
            raw_cl = zf.read("assets/_cl_")
            if len(raw_cl) >= 4:
                cnt = struct.unpack_from("<I", raw_cl, 0)[0]
                pos = 4
                toks: list[str] = []
                for _ in range(cnt):
                    if pos + 4 > len(raw_cl):
                        break
                    sln = struct.unpack_from("<I", raw_cl, pos)[0]
                    pos += 4
                    toks.append(raw_cl[pos : pos + sln].decode("utf-8", errors="replace"))
                    pos += sln
                if "--" in toks:
                    dd_idx = toks.index("--")
                    trailing = set(toks[dd_idx + 1 :])
                    engine_flags = {"--xr_mode_regular", "--xr-mode", "--fullscreen"} & trailing
                    if engine_flags:
                        raise RuntimeError(
                            f"APK assets/_cl_ has bare '--' before Android engine flags: {sorted(engine_flags)} (tokens={toks})"
                        )
    print("APK_INTEGRITY_OK missing_preloads=0 cl_clean=true")


def main() -> int:
    ap = argparse.ArgumentParser(description="Build & verify Spaceship Sim V3 Android ARM64 Companion APK")
    ap.add_argument("--verify", action="store_true", help="Compatibility flag (verification always runs)")
    ap.add_argument("--output-dir", type=Path, help="Write the APK and checksums to a separate release directory")
    ap.add_argument("--upgrade-from", type=Path, help="Require a higher version code than this installed release APK")
    args = ap.parse_args()
    export_apk(output_dir=args.output_dir, upgrade_from=args.upgrade_from)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
