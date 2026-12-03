#!/usr/bin/env python3
"""Edit docs/DEMO video IRL.MOV and docs/DEMO video screen share.mp4 into one
crisp, synchronized, presentation-ready demo video: docs/GazeVoice_Live_VR_Demo.mp4.

Key engineering choices:
- Proper HDR10/HLG (bt2020/arib-std-b67) -> SDR Rec.709 tone-mapping for the iPhone IRL footage.
- Zoomed Unity VR Game View (1920x870 inside a 1920x1080 widescreen frame) so the sofa,
  aqua gaze reticle, and floating VR HUD are large and legible from the back of a lecture hall.
- Synced bottom-left IRL Picture-in-Picture (440x248 with crisp border) tucked over empty floor
  so it never obscures the sofa, gaze dot, or VR HUD.
- Zoomed GazeVoice Control Center dashboard proof shots with highlight box proving voice
  transcription accuracy and multi-deictic gaze target detection (Seat_Cushion_3/2/1).
- Clean audio keeping only the user's real spoken commands and reaction ("Ooh, cool!"),
  filtering out off-camera side chatter, encoded as universal H.264 yuv420p + AAC 48 kHz MP4.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
IRL_PATH = ROOT / "docs/DEMO video IRL.MOV"
SCR_PATH = ROOT / "docs/DEMO video screen share.mp4"
OUT_VIDEO = ROOT / "docs/GazeVoice_Live_VR_Demo.mp4"
OUT_POSTER = ROOT / "docs/report_figures/demo_video_poster.png"
WORK_DIR = Path(
    "/Users/ghanibhutigogoi/.gemini/antigravity/brain/6f118ae3-21c7-4c17-a87e-509b77ee428d/scratch/video_build"
)

FONT_BOLD = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
FONT_REG = "/System/Library/Fonts/Supplemental/Arial.ttf"

# Exact HDR HLG -> SDR Rec.709 tone-map chain for iPhone 17 MOV
TONEMAP = (
    "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
    "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
)

# Exact Unity VR Game View crop inside 2558x1598 screen share
VR_CROP = "crop=1720:780:318:152,scale=1920:870:flags=lanczos"
# Exact GazeVoice Control Center dashboard crop inside 2558x1598 screen share
DASH_CROP = "crop=1920:1080:320:220,scale=1920:1080:flags=lanczos"


def esc(text: str) -> str:
    """Escape text for ffmpeg drawtext (used with expansion=none so % renders literally)."""
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\u2019")
    )


def run(cmd: list[str]) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed:\n{' '.join(cmd)}\nSTDERR:\n{res.stderr}")


def encode_seg(out_path: Path, args: list[str]) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        *args,
        "-r",
        "30",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(out_path),
    ]
    run(cmd)


def make_vr_pip_segment(
    out_path: Path,
    scr_start: float,
    irl_start: float,
    dur: float,
    header_text: str,
    footer_text: str,
    keep_audio: bool,
    audio_window: tuple[float, float] | None = None,
) -> None:
    """Build a 1920x1080 segment: dark slate canvas, top header bar, zoomed VR Game View,
    synced bottom-left IRL PiP with border, and bottom caption/subtitle bar."""
    # Frame layout:
    # - Canvas: 1920x1080 (#0F172A)
    # - Top bar: y=0..105 (header badge)
    # - VR Game View: 1920x870 at y=105..975
    # - Bottom bar: y=975..1080 (spoken subtitle / caption)
    # - IRL PiP: 440x248 with 4px white border (448x256) placed cleanly in bottom-left at x=24, y=706
    vf = (
        f"[0:v]{VR_CROP},setsar=1[vr];"
        f"[1:v]{TONEMAP},scale=440:248:flags=lanczos,"
        f"pad=448:256:4:4:color=white,setsar=1[pip];"
        f"color=c=0x0F172A:s=1920x1080:r=30:d={dur:.3f}[bg];"
        f"[bg][vr]overlay=0:105:shortest=1[v1];"
        f"[v1][pip]overlay=24:706:shortest=1,"
        # Accent line under header
        f"drawbox=x=0:y=101:w=1920:h=4:color=0x114CB7:t=fill,"
        # Top header text
        f"drawtext=fontfile='{FONT_BOLD}':text='{esc(header_text)}':"
        f"x=36:y=32:fontsize=34:fontcolor=white,"
        # Small IRL label above PiP
        f"drawbox=x=24:y=674:w=172:h=32:color=0x114CB7@0.92:t=fill,"
        f"drawtext=fontfile='{FONT_BOLD}':text='REAL-LIFE VIEW':"
        f"x=36:y=681:fontsize=17:fontcolor=white,"
        # Bottom caption text centered
        f"drawtext=fontfile='{FONT_BOLD if keep_audio else FONT_REG}':text='{esc(footer_text)}':"
        f"x=(w-text_w)/2:y=1010:fontsize=31:fontcolor=0xF8FAFC"
        f"[vout]"
    )

    if keep_audio:
        if audio_window is not None:
            # Gate audio cleanly to exact window [a0, a1] relative to segment start
            a0, a1 = audio_window
            af = (
                f"[1:a]highpass=f=90,volume=2.6,"
                f"volume=enable='lt(t,{a0:.2f})+gt(t,{a1:.2f})':volume=0,"
                f"afade=t=in:st={a0:.2f}:d=0.15,afade=t=out:st={max(a0, a1-0.2):.2f}:d=0.20,"
                f"alimiter=limit=0.92[aout]"
            )
        else:
            af = (
                f"[1:a]highpass=f=90,volume=2.6,"
                f"afade=t=in:st=0:d=0.15,afade=t=out:st={max(0.1, dur-0.25):.2f}:d=0.25,"
                f"alimiter=limit=0.92[aout]"
            )
        args = [
            "-ss", f"{scr_start:.3f}", "-t", f"{dur:.3f}", "-i", str(SCR_PATH),
            "-ss", f"{irl_start:.3f}", "-t", f"{dur:.3f}", "-i", str(IRL_PATH),
            "-filter_complex", f"{vf};{af}",
            "-map", "[vout]", "-map", "[aout]",
        ]
    else:
        args = [
            "-ss", f"{scr_start:.3f}", "-t", f"{dur:.3f}", "-i", str(SCR_PATH),
            "-ss", f"{irl_start:.3f}", "-t", f"{dur:.3f}", "-i", str(IRL_PATH),
            "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
            "-filter_complex", vf,
            "-map", "[vout]", "-map", "2:a",
        ]

    encode_seg(out_path, args)


def make_dashboard_segment(
    out_path: Path,
    scr_start: float,
    dur: float,
    header_text: str,
    footer_text: str,
    highlight_box: tuple[int, int, int, int],
) -> None:
    """Build a crisp zoomed GazeVoice Dashboard proof shot with a clean highlight box."""
    hx, hy, hw, hh = highlight_box
    vf = (
        f"[0:v]{DASH_CROP},setsar=1,"
        # Highlight box around the exact voice + gaze detection card
        f"drawbox=x={hx}:y={hy}:w={hw}:h={hh}:color=0x38BDF8@0.95:t=5,"
        # Sleek top header strip
        f"drawbox=x=0:y=0:w=1920:h=86:color=0x0F172A@0.94:t=fill,"
        f"drawbox=x=0:y=86:w=1920:h=4:color=0x114CB7:t=fill,"
        f"drawtext=fontfile='{FONT_BOLD}':text='{esc(header_text)}':"
        f"x=36:y=25:fontsize=33:fontcolor=white,"
        # Sleek bottom takeaway strip
        f"drawbox=x=0:y=994:w=1920:h=86:color=0x0F172A@0.94:t=fill,"
        f"drawtext=fontfile='{FONT_BOLD}':expansion=none:text='{esc(footer_text)}':"
        f"x=(w-text_w)/2:y=1022:fontsize=30:fontcolor=0xFDE68A"
        f"[vout]"
    )
    args = [
        "-ss", f"{scr_start:.3f}", "-t", f"{dur:.3f}", "-i", str(SCR_PATH),
        "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
        "-filter_complex", vf,
        "-map", "[vout]", "-map", "1:a",
    ]
    encode_seg(out_path, args)


def make_intro_segment(out_path: Path, irl_start: float, dur: float) -> None:
    """Full-screen crisp tone-mapped IRL intro showing user putting on Quest Pro VR headset."""
    vf = (
        f"[0:v]{TONEMAP},scale=1920:1080:flags=lanczos,setsar=1,"
        f"drawbox=x=0:y=0:w=1920:h=96:color=0x0F172A@0.86:t=fill,"
        f"drawbox=x=0:y=96:w=1920:h=4:color=0x114CB7:t=fill,"
        f"drawtext=fontfile='{FONT_BOLD}':text='LIVE VR DEMO   •   GazeVoice in Unity 6 + Meta Quest Pro':"
        f"x=36:y=30:fontsize=34:fontcolor=white,"
        f"drawbox=x=0:y=990:w=1920:h=90:color=0x0F172A@0.86:t=fill,"
        f"drawtext=fontfile='{FONT_REG}':text='Look at what you mean, hold controller button, and speak — no keyboard or menus needed':"
        f"x=(w-text_w)/2:y=1020:fontsize=29:fontcolor=0xF8FAFC"
        f"[vout]"
    )
    args = [
        "-ss", f"{irl_start:.3f}", "-t", f"{dur:.3f}", "-i", str(IRL_PATH),
        "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
        "-filter_complex", vf,
        "-map", "[vout]", "-map", "1:a",
    ]
    encode_seg(out_path, args)


def main() -> None:
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True)

    segs: list[Path] = []

    # Seg 1: Real-life VR headset intro (3.2 s)
    s1 = WORK_DIR / "seg01_intro.mp4"
    print("Rendering Seg 1: IRL VR Intro...")
    make_intro_segment(s1, irl_start=10.5, dur=3.2)
    segs.append(s1)

    # Seg 2: Command 1 — Speak & gaze at sofa back (5.8 s, real voice audio!)
    # Synced offset verified: t_irl - t_scr = +12.8 s (SCR 11.2..17.0 <-> IRL 24.0..29.8)
    s2 = WORK_DIR / "seg02_cmd1_speak.mp4"
    print("Rendering Seg 2: Command 1 Speak + Gaze (Rotate Sofa)...")
    make_vr_pip_segment(
        s2,
        scr_start=11.2,
        irl_start=24.0,
        dur=5.8,
        header_text="1. SPEAK & GAZE IN VR   •   Rotating the Sofa",
        footer_text="“Can you turn this sofa to face towards me?”",
        keep_audio=True,
    )
    segs.append(s2)

    # Seg 3: Dashboard proof of accurate voice capture + gaze target (3.8 s)
    # In dash_crop (1920x1080), the command card sits at x=82..1810, y=540..692
    s3 = WORK_DIR / "seg03_cmd1_dash.mp4"
    print("Rendering Seg 3: Dashboard Proof (Voice Capture + Gaze Pick)...")
    make_dashboard_segment(
        s3,
        scr_start=29.2,
        dur=3.8,
        header_text="VOICE CAPTURE & GAZE GROUNDING   •   Control Center",
        footer_text="Accurate Whisper STT + Gaze picked “this” → Back (in Sofa) (91%)",
        highlight_box=(82, 540, 1732, 152),
    )
    segs.append(s3)

    # Seg 4: Live sofa rotation inside VR (4.2 s, SCR 42.6..46.8 <-> IRL 55.4..59.6)
    s4 = WORK_DIR / "seg04_cmd1_rotate.mp4"
    print("Rendering Seg 4: Live Sofa Rotation in VR...")
    make_vr_pip_segment(
        s4,
        scr_start=42.6,
        irl_start=55.4,
        dur=4.2,
        header_text="2. LIVE EXECUTION IN VR   •   Zero Domain Reload (Roslyn C#)",
        footer_text="Sofa rotates in place to face the user inside Unity VR Play mode",
        keep_audio=False,
    )
    segs.append(s4)

    # Seg 5: Command 2 — Multi-deictic gaze across 3 cushions in 1 sentence (9.7 s, real voice!)
    # Synced offset verified: SCR 50.7..60.4 <-> IRL 63.5..73.2
    s5 = WORK_DIR / "seg05_cmd2_speak.mp4"
    print("Rendering Seg 5: Command 2 Multi-Deictic Gaze Across 3 Cushions...")
    make_vr_pip_segment(
        s5,
        scr_start=50.7,
        irl_start=63.5,
        dur=9.7,
        header_text="3. MULTI-TARGET GAZE + VOICE   •   3 Cushions in 1 Sentence",
        footer_text="“Color this part red, this part yellow, this part blue, and the rest green.”",
        keep_audio=True,
    )
    segs.append(s5)

    # Seg 6: Dashboard proof of all 3 gaze targets detected simultaneously (5.2 s)
    # In dash_crop_76s (1920x1080), the active command card sits at x=82..1814, y=528..690
    s6 = WORK_DIR / "seg06_cmd2_dash.mp4"
    print("Rendering Seg 6: Dashboard Proof (All 3 Cushion Gaze Targets)...")
    make_dashboard_segment(
        s6,
        scr_start=74.2,
        dur=5.2,
        header_text="MULTI-DEICTIC GAZE DETECTION   •   Control Center",
        footer_text="Gaze bound all 3 “this” targets: Cushion 3 (100%) · Cushion 2 (100%) · Cushion 1 (98%)",
        highlight_box=(82, 526, 1732, 166),
    )
    segs.append(s6)

    # Seg 7: Live multi-part recolor in VR + user reaction "Ooh, cool!" (5.0 s)
    # SCR 90.6..95.6 (color pops at +1.4 s) <-> IRL 103.0..108.0 ("Ooh, cool!" at +1.4..+2.95 s)
    s7 = WORK_DIR / "seg07_cmd2_color.mp4"
    print("Rendering Seg 7: Live Multi-Part Recoloring in VR + Reaction...")
    make_vr_pip_segment(
        s7,
        scr_start=90.6,
        irl_start=103.0,
        dur=5.0,
        header_text="4. LIVE MULTI-PART VR EDIT   •   Independent Materials Applied",
        footer_text="Red, yellow, and blue cushions + green sofa frame — “Ooh, cool!”",
        keep_audio=True,
        audio_window=(1.1, 2.95),
    )
    segs.append(s7)

    # Concatenate all 7 segments cleanly (identical codec, 1920x1080, 30 fps, 48 kHz stereo)
    # Add short 0.25s fade-in at start and 0.4s fade-out at end
    concat_list = WORK_DIR / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p}'" for p in segs) + "\n")
    raw_concat = WORK_DIR / "raw_concat.mp4"
    run([
        "ffmpeg", "-y", "-v", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(raw_concat),
    ])

    # Measure total duration and apply clean fade-in/out + faststart moov atom for PowerPoint!
    dur_str = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(raw_concat)
    ], text=True).strip()
    total_dur = float(dur_str)

    print(f"Finalizing {OUT_VIDEO} (total duration: {total_dur:.2f} s)...")
    run([
        "ffmpeg", "-y", "-v", "error",
        "-i", str(raw_concat),
        "-vf", f"fade=t=in:st=0:d=0.3,fade=t=out:st={total_dur-0.45:.2f}:d=0.45",
        "-af", f"afade=t=out:st={total_dur-0.45:.2f}:d=0.45",
        "-c:v", "libx264", "-profile:v", "high", "-level:v", "4.1",
        "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(OUT_VIDEO),
    ])

    # Extract a super compelling poster thumbnail (at the vibrant colored sofa + IRL PiP moment!)
    poster_t = total_dur - 2.0
    run([
        "ffmpeg", "-y", "-v", "error",
        "-ss", f"{poster_t:.2f}", "-i", str(OUT_VIDEO),
        "-frames:v", "1", str(OUT_POSTER),
    ])

    size_mb = OUT_VIDEO.stat().st_size / (1024 * 1024)
    print(f"DONE! Saved {OUT_VIDEO} ({size_mb:.2f} MB, {total_dur:.2f} s)")
    print(f"Poster saved to {OUT_POSTER}")


if __name__ == "__main__":
    main()
