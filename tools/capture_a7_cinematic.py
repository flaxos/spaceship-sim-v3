"""Living Sol A7 Reproducible Gameplay-Derived Cinematic Capture & Encoder.

Stages all large raw replay traces and raw PNG frames strictly on tmpfs (`/dev/shm`)
outside Git and off the system SSD, runs:
  1. Deterministic isolated CS-08 Proving Grounds skirmish replay (zero PU mutation).
  2. Reproducible 12-second, 3-shot capture proof across TWO distinct camera manifests
     sharing the exact same replay SHA-256.
  3. Full 36-second, 6-shot gameplay-derived opening sequence with original in-repo
     audio stem mix (`cockpit/assets/audio/*.wav`) and original title typography
     (`cockpit/assets/fonts/*.ttf`), encoded via ffmpeg `libtheora` + `libvorbis` to
     `cockpit/assets/cinematics/a7_opening_sequence.ogv` plus compact poster fallback
     `cockpit/assets/cinematics/a7_opening_poster.png` and 3 provenance screenshots
     under `docs/persistent/a7_cinematic/`.
  4. Automatic cleanup of raw `/dev/shm` frames when finished.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from flight_lab.creation.proving_grounds import PROVING_PRESETS, run_proving_grounds  # noqa: E402

SHOT_LIST_PATH = ROOT / "docs" / "persistent" / "a7_cinematic" / "shot_list.json"
PROVENANCE_DIR = ROOT / "docs" / "persistent" / "a7_cinematic"
ASSET_DIR = ROOT / "cockpit" / "assets" / "cinematics"
AUDIO_DIR = ROOT / "cockpit" / "assets" / "audio"
FONTS_DIR = ROOT / "cockpit" / "assets" / "fonts"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _run_checked(cmd: list[str], *, env: dict[str, str] | None = None, cwd: Path | None = None) -> str:
    proc = subprocess.run(
        cmd,
        env=env,
        cwd=str(cwd or ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stdout[-3000:]}")
    return proc.stdout


def _generate_isolated_replay(work_dir: Path, spec: dict) -> tuple[Path, str, dict]:
    rs = spec["replay_source"]
    cfg = dict(PROVING_PRESETS[rs["preset_id"]])
    cfg.update({
        "seeds": 1,
        "seed_start": int(rs["seed"]),
        "max_ticks": int(rs["max_ticks"]),
        "difficulty": str(rs.get("difficulty", "spacer")),
        "save_replay": True,
        "replay_id": "a7_opening_source",
    })
    res = run_proving_grounds(cfg, content_dir=work_dir)
    if not res.get("ok"):
        raise RuntimeError(f"Proving Grounds failed: {res}")
    trace_path = Path(res["replay"]["trace_path"])
    sha = _sha256_file(trace_path)
    return trace_path, sha, res


def _render_manifest(
    *,
    godot_bin: str,
    replay_path: Path,
    manifest_key: str,
    out_dir: Path,
    report_path: Path,
    resolution: str,
    stills_dir: Path | None = None,
) -> dict:
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.setdefault("DISPLAY", ":0")
    env["A7_REPLAY_PATH"] = str(replay_path)
    env["A7_SHOT_LIST"] = str(SHOT_LIST_PATH)
    env["A7_MANIFEST_KEY"] = manifest_key
    env["A7_OUT_DIR"] = str(out_dir)
    env["A7_REPORT_PATH"] = str(report_path)
    if stills_dir is not None:
        env["A7_KEYSTILLS_DIR"] = str(stills_dir)
    else:
        env.pop("A7_KEYSTILLS_DIR", None)

    cmd = [
        godot_bin,
        "--path", str(ROOT / "cockpit"),
        "--resolution", resolution,
        "--script", "res://tools/render_a7_cinematic_frames.gd",
    ]
    out = _run_checked(cmd, env=env)
    if "A7_RENDER_OK" not in out:
        raise RuntimeError(f"Godot render did not emit A7_RENDER_OK:\n{out[-2000:]}")
    return json.loads(report_path.read_text(encoding="utf-8"))


def _build_original_soundscape(ffmpeg_bin: str, out_wav: Path, duration_s: float = 36.0) -> None:
    """Mix an original 36s space-opera soundscape strictly from in-repo cockpit/assets/audio/*.wav stems."""
    hum = AUDIO_DIR / "epstein_hum.wav"
    breath = AUDIO_DIR / "suit_breath.wav"
    torp = AUDIO_DIR / "torp_launch.wav"
    rail = AUDIO_DIR / "railgun_thump.wav"
    pdc = AUDIO_DIR / "pdc_burst.wav"
    impact = AUDIO_DIR / "hull_impact.wav"

    # Filtered atmospheric bed (silenced during Shot 5 drifting-hulk hush 25.0s..29.6s) + synced combat accents
    fc = (
        f"[0:a]aloop=loop=-1:size=88200,atrim=0:{duration_s},lowpass=f=240,"
        f"volume='if(between(t,25.2,29.6),0.04,0.22)':eval=frame,"
        f"afade=t=in:st=0:d=2.4,afade=t=out:st={duration_s - 2.4:.1f}:d=2.4[bed];"
        f"[1:a]aloop=loop=-1:size=176400,atrim=0:{duration_s},bandpass=f=420:width_type=h:w=300,"
        f"volume='if(between(t,25.0,29.8),0.14,0.06)':eval=frame,"
        f"afade=t=in:st=1.0:d=2.0,afade=t=out:st={duration_s - 2.0:.1f}:d=2.0[br];"
        f"[2:a]adelay=12500|12500,lowpass=f=900,volume=0.35[t1];"
        f"[3:a]adelay=14400|14400,lowpass=f=700,volume=0.32[r1];"
        f"[4:a]adelay=20200|20200,lowpass=f=1200,volume=0.28[p1];"
        f"[5:a]adelay=23400|23400,lowpass=f=500,volume=0.36[i1];"
        f"[bed][br][t1][r1][p1][i1]amix=inputs=6:duration=first:dropout_transition=2:normalize=0,"
        f"alimiter=limit=0.85[aout]"
    )
    _run_checked([
        ffmpeg_bin, "-y",
        "-i", str(hum),
        "-i", str(breath),
        "-i", str(torp),
        "-i", str(rail),
        "-i", str(pdc),
        "-i", str(impact),
        "-filter_complex", fc,
        "-map", "[aout]",
        "-ar", "44100",
        "-ac", "2",
        str(out_wav),
    ])


def _encode_sequence(
    ffmpeg_bin: str,
    frames_dir: Path,
    audio_wav: Path | None,
    out_ogv: Path,
    *,
    fps: int = 30,
    duration_s: float = 36.0,
    with_titles: bool = True,
    video_bitrate: str = "1250k",
) -> None:
    out_ogv.parent.mkdir(parents=True, exist_ok=True)
    font_bold = FONTS_DIR / "Quicksand-Bold.ttf"
    font_mono = FONTS_DIR / "NotoSansMono-Regular.ttf"

    v_filters = [
        "format=yuv420p",
        "fade=t=in:st=0:d=1.2",
        f"fade=t=out:st={duration_s - 1.4:.2f}:d=1.4",
    ]
    if with_titles and font_bold.exists() and font_mono.exists():
        # Clean high-contrast lower-third chapter cue + upper-sky original title reveal on Shot 6 (30.6s..34.8s)
        v_filters.extend([
            "drawbox=x=0:y=ih-66:w=iw:h=66:color=0x050912@0.58:t=fill:enable='between(t,1.0,5.6)'",
            f"drawtext=fontfile='{font_mono}':text='SOL ORBITAL CORRIDOR · ISOLATED PROVING GROUNDS REPLAY':"
            f"fontsize=18:fontcolor=0x8de4dd:x=48:y=h-42:enable='between(t,1.2,5.4)'",
            "drawbox=x=0:y=56:w=iw:h=136:color=0x050912@0.68:t=fill:enable='between(t,30.4,35.0)'",
            f"drawtext=fontfile='{font_bold}':text='IRON IN THE DUST':"
            f"fontsize=64:fontcolor=0xffb275:shadowcolor=0x000000@0.90:shadowx=2:shadowy=3:"
            f"x=(w-text_w)/2:y=72:enable='between(t,30.6,34.8)'",
            f"drawtext=fontfile='{font_mono}':text='LIVING SOL  ·  HARD-ORBIT BRIDGE SIMULATION':"
            f"fontsize=20:fontcolor=0xd6ecff:shadowcolor=0x000000@0.90:shadowx=1:shadowy=2:"
            f"x=(w-text_w)/2:y=148:enable='between(t,31.0,34.8)'",
        ])

    cmd = [
        ffmpeg_bin, "-y",
        "-framerate", str(fps),
        "-i", str(frames_dir / "frame_%05d.jpg"),
    ]
    if audio_wav is not None and audio_wav.exists():
        cmd.extend(["-i", str(audio_wav)])
    cmd.extend([
        "-vf", ",".join(v_filters),
        "-c:v", "libtheora",
        "-b:v", str(video_bitrate),
        "-pix_fmt", "yuv420p",
    ])
    if audio_wav is not None and audio_wav.exists():
        cmd.extend(["-c:a", "libvorbis", "-q:a", "4", "-shortest"])
    else:
        cmd.append("-an")
    cmd.append(str(out_ogv))
    _run_checked(cmd)


def _probe_media(ffprobe_bin: str, media_path: Path) -> dict:
    raw = _run_checked([
        ffprobe_bin, "-v", "error",
        "-show_format", "-show_streams",
        "-of", "json",
        str(media_path),
    ])
    return json.loads(raw)


def main() -> int:
    ap = argparse.ArgumentParser(description="Capture & encode Living Sol A7 cinematic opening")
    ap.add_argument("--work-dir", default="/dev/shm/ssv3-a7-build", help="Tmpfs working dir for raw replay & PNGs")
    ap.add_argument("--resolution", default="1280x720", help="Capture resolution (e.g. 1280x720 or 1920x1080)")
    ap.add_argument("--keep-raw", action="store_true", help="Keep raw /dev/shm PNGs after encoding")
    args = ap.parse_args()

    godot_bin = shutil.which("godot") or shutil.which("godot4")
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not godot_bin or not ffmpeg_bin or not ffprobe_bin:
        raise RuntimeError(f"Missing required tools: godot={godot_bin} ffmpeg={ffmpeg_bin} ffprobe={ffprobe_bin}")

    spec = json.loads(SHOT_LIST_PATH.read_text(encoding="utf-8"))
    work_dir = Path(args.work_dir)
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    PROVENANCE_DIR.mkdir(parents=True, exist_ok=True)
    ASSET_DIR.mkdir(parents=True, exist_ok=True)

    try:
        # 1. Generate deterministic isolated replay (zero live PU access)
        replay_path, replay_sha, pg_res = _generate_isolated_replay(work_dir / "replay", spec)
        print(f"[A7] Replay generated: {replay_path} sha256={replay_sha[:16]}...")

        # 2. Reproducible 12s 3-shot proof across TWO camera manifests preserving identical replay SHA-256
        proof_a_dir = work_dir / "proof_a"
        proof_b_dir = work_dir / "proof_b"
        rep_a = _render_manifest(
            godot_bin=godot_bin, replay_path=replay_path,
            manifest_key="proof_3shot_manifest", out_dir=proof_a_dir,
            report_path=work_dir / "proof_a.json", resolution=args.resolution,
        )
        sha_after_a = _sha256_file(replay_path)
        rep_b = _render_manifest(
            godot_bin=godot_bin, replay_path=replay_path,
            manifest_key="proof_3shot_alt_manifest", out_dir=proof_b_dir,
            report_path=work_dir / "proof_b.json", resolution=args.resolution,
        )
        sha_after_b = _sha256_file(replay_path)
        if sha_after_a != replay_sha or sha_after_b != replay_sha:
            raise RuntimeError("Replay state mutated across multi-manifest proof!")
        # Verify the two camera manifests produced genuinely different pixels on frame 0
        f0_a = _sha256_file(proof_a_dir / "frame_00000.jpg")
        f0_b = _sha256_file(proof_b_dir / "frame_00000.jpg")
        if f0_a == f0_b:
            raise RuntimeError("Primary and alternate camera manifests produced identical frame 0!")
        proof_ogv = work_dir / "a7_proof_12s.ogv"
        _encode_sequence(ffmpeg_bin, proof_a_dir, None, proof_ogv, fps=30, duration_s=12.0, with_titles=False, video_bitrate="1250k")
        proof_probe = _probe_media(ffprobe_bin, proof_ogv)
        shutil.rmtree(proof_a_dir, ignore_errors=True)
        shutil.rmtree(proof_b_dir, ignore_errors=True)
        print(f"[A7] 12s 3-shot multi-manifest proof OK (replay_sha identical, frame0 hashes differ: {f0_a[:10]} != {f0_b[:10]})")

        # 3. Full 36s 6-shot gameplay-derived opening sequence + 3 provenance stills + poster fallback
        master_dir = work_dir / "master_frames"
        stills_dir = work_dir / "stills"
        rep_master = _render_manifest(
            godot_bin=godot_bin, replay_path=replay_path,
            manifest_key="full_6shot_manifest", out_dir=master_dir,
            report_path=work_dir / "master.json", resolution=args.resolution,
            stills_dir=stills_dir,
        )
        if _sha256_file(replay_path) != replay_sha:
            raise RuntimeError("Replay state mutated during master capture!")

        audio_wav = work_dir / "a7_soundscape.wav"
        _build_original_soundscape(ffmpeg_bin, audio_wav, duration_s=36.0)

        out_ogv = ASSET_DIR / "a7_opening_sequence.ogv"
        _encode_sequence(ffmpeg_bin, master_dir, audio_wav, out_ogv, fps=30, duration_s=36.0, with_titles=True, video_bitrate="1250k")
        master_probe = _probe_media(ffprobe_bin, out_ogv)

        # Save 3 crisp provenance screenshots (scaled cleanly to 960x540 PNG so Git stays light & sharp)
        still_map = {
            "shot_01_planet_limb.png": stills_dir / "shot_01_planet_limb.png",
            "shot_03_torpedo_volley.png": stills_dir / "shot_03_torpedo_volley.png",
            "shot_06_title_horizon.png": stills_dir / "shot_06_title_horizon.png",
        }
        still_hashes: dict[str, str] = {}
        for dst_name, src_p in still_map.items():
            dst_p = PROVENANCE_DIR / dst_name
            _run_checked([
                ffmpeg_bin, "-y", "-i", str(src_p),
                "-vf", "scale=960:540",
                str(dst_p),
            ])
            still_hashes[dst_name] = _sha256_file(dst_p)

        # Generate compact poster fallback for reduced-motion / mobile / low-resource menu mode
        poster_path = ASSET_DIR / "a7_opening_poster.png"
        font_bold = FONTS_DIR / "Quicksand-Bold.ttf"
        font_mono = FONTS_DIR / "NotoSansMono-Regular.ttf"
        poster_src = stills_dir / "shot_06_title_horizon.png"
        _run_checked([
            ffmpeg_bin, "-y", "-i", str(poster_src),
            "-vf", (
                f"scale=960:540,"
                f"drawbox=x=0:y=40:w=iw:h=106:color=0x050912@0.68:t=fill,"
                f"drawtext=fontfile='{font_bold}':text='IRON IN THE DUST':fontsize=46:fontcolor=0xffb275:"
                f"shadowcolor=0x000000@0.90:shadowx=2:shadowy=2:x=(w-text_w)/2:y=52,"
                f"drawtext=fontfile='{font_mono}':text='LIVING SOL  ·  HARD-ORBIT BRIDGE SIMULATION':fontsize=15:fontcolor=0xd6ecff:"
                f"shadowcolor=0x000000@0.90:shadowx=1:shadowy=2:x=(w-text_w)/2:y=112"
            ),
            str(poster_path),
        ])

        provenance = {
            "replay_source": spec["replay_source"],
            "replay_sha256": replay_sha,
            "replay_stats": {
                "ticks": int(pg_res["replay"]["ticks"]),
                "alpha_railgun_fired": int(pg_res["alpha_summary"]["railgun_fired"]),
                "beta_railgun_fired": int(pg_res["beta_summary"]["railgun_fired"]),
                "alpha_torpedoes_launched": int(pg_res["alpha_summary"]["torpedoes_launched"]),
                "beta_cm_spoofs": int(pg_res["beta_summary"]["cm_spoofs"]),
            },
            "proof_12s_3shot": {
                "primary_manifest": rep_a,
                "alternate_manifest": rep_b,
                "frame0_primary_sha256": f0_a,
                "frame0_alternate_sha256": f0_b,
                "replay_unchanged": True,
                "duration_s": float(proof_probe["format"]["duration"]),
            },
            "master_36s_6shot": {
                "render_report": rep_master,
                "asset_path": "cockpit/assets/cinematics/a7_opening_sequence.ogv",
                "asset_bytes": out_ogv.stat().st_size,
                "asset_sha256": _sha256_file(out_ogv),
                "duration_s": round(float(master_probe["format"]["duration"]), 2),
                "streams": [
                    {
                        "codec_type": s.get("codec_type"),
                        "codec_name": s.get("codec_name"),
                        "width": s.get("width"),
                        "height": s.get("height"),
                        "sample_rate": s.get("sample_rate"),
                    }
                    for s in master_probe.get("streams", [])
                ],
                "poster_path": "cockpit/assets/cinematics/a7_opening_poster.png",
                "poster_bytes": poster_path.stat().st_size,
                "poster_sha256": _sha256_file(poster_path),
                "source_stills_sha256": still_hashes,
                "audio_sources": [
                    "cockpit/assets/audio/epstein_hum.wav",
                    "cockpit/assets/audio/suit_breath.wav",
                    "cockpit/assets/audio/torp_launch.wav",
                    "cockpit/assets/audio/railgun_thump.wav",
                    "cockpit/assets/audio/pdc_burst.wav",
                    "cockpit/assets/audio/hull_impact.wav",
                ],
                "font_sources": [
                    "cockpit/assets/fonts/Quicksand-Bold.ttf",
                    "cockpit/assets/fonts/NotoSansMono-Regular.ttf",
                ],
                "capture_command": f"DISPLAY=:0 python3 -m tools.capture_a7_cinematic --resolution {args.resolution}",
            },
        }
        (PROVENANCE_DIR / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
        print(
            f"[A7] Master encoded: {out_ogv} ({out_ogv.stat().st_size / 1048576.0:.2f} MiB, "
            f"{provenance['master_36s_6shot']['duration_s']}s), poster={poster_path.stat().st_size // 1024} KiB"
        )
        return 0
    finally:
        if not args.keep_raw and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
