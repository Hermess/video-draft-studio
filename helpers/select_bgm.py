#!/usr/bin/env python3
"""Select and cut background music for a video-draft-studio edit.

The goal is not to replace taste. The helper ranks user-supplied tracks,
creates one draft BGM file with fades and conservative volume, and writes a
plan the editor can inspect or adjust in Jianying.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any


AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".aif", ".aiff", ".mp4", ".mov"}

PROFILES: dict[str, dict[str, float]] = {
    "training": {"tempo": 88, "energy": 0.24, "busy": 0.28},
    "product": {"tempo": 96, "energy": 0.32, "busy": 0.34},
    "travel": {"tempo": 90, "energy": 0.30, "busy": 0.32},
    "parenting": {"tempo": 82, "energy": 0.22, "busy": 0.26},
    "vlog": {"tempo": 98, "energy": 0.34, "busy": 0.36},
    "upbeat": {"tempo": 124, "energy": 0.48, "busy": 0.48},
    "calm": {"tempo": 74, "energy": 0.18, "busy": 0.22},
    "narrative": {"tempo": 84, "energy": 0.24, "busy": 0.28},
}


def run_json(cmd: list[str]) -> dict[str, Any]:
    try:
        return json.loads(subprocess.check_output(cmd, text=True))
    except FileNotFoundError as exc:
        raise SystemExit(f"{cmd[0]} is required on PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Command failed: {' '.join(cmd)}\n{exc}") from exc


def ffprobe_duration(path: Path) -> float:
    data = run_json(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            str(path),
        ]
    )
    duration = data.get("format", {}).get("duration")
    if duration is None:
        raise SystemExit(f"Cannot determine duration: {path}")
    return float(duration)


def load_edl(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit(f"EDL must be a JSON object: {path}")
    return data


def edl_duration(data: dict[str, Any]) -> float:
    if data.get("total_duration_s"):
        return float(data["total_duration_s"])
    ranges = data.get("ranges") or data.get("segments") or []
    return sum(max(0.0, float(item["end"]) - float(item["start"])) for item in ranges)


def edl_chapters(data: dict[str, Any]) -> list[dict[str, Any]]:
    ranges = data.get("ranges") or data.get("segments") or []
    chapters: list[dict[str, Any]] = []
    cursor = 0.0
    for index, item in enumerate(ranges, start=1):
        duration = max(0.0, float(item["end"]) - float(item["start"]))
        chapters.append(
            {
                "index": index,
                "timeline_start_s": round(cursor, 3),
                "duration_s": round(duration, 3),
                "beat": item.get("beat") or item.get("quote") or f"clip {index:03d}",
            }
        )
        cursor += duration
    return chapters


def iter_audio_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path] if path.suffix.lower() in AUDIO_EXTS else []
    if not path.exists():
        raise SystemExit(f"Music path not found: {path}")
    return sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in AUDIO_EXTS)


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if math.isnan(out) or math.isinf(out):
        return default
    return out


def analyze_audio(path: Path, sample_sec: float) -> dict[str, Any]:
    duration = ffprobe_duration(path)
    features: dict[str, Any] = {
        "path": str(path),
        "name": path.name,
        "duration_s": duration,
        "tempo_bpm": None,
        "energy": None,
        "busy": None,
        "analysis": "ffprobe_only",
    }
    try:
        import librosa  # type: ignore
        import numpy as np  # type: ignore

        y, sr = librosa.load(str(path), sr=22050, mono=True, duration=min(sample_sec, duration))
        if len(y) == 0:
            features["analysis_warning"] = "empty audio sample"
            features["confidence"] = "low"
            return features
        tempo_value, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
        beat_times = [round(float(t), 3) for t in librosa.frames_to_time(beat_frames, sr=sr)]
        tempo = safe_float(np.median(tempo_value), 0.0)
        rms = librosa.feature.rms(y=y)[0]
        onset = librosa.onset.onset_strength(y=y, sr=sr)
        centroid = librosa.feature.spectral_centroid(y=y, sr=sr)[0]
        energy = min(1.0, safe_float(np.percentile(rms, 70) / 0.18))
        onset_norm = min(1.0, safe_float(np.percentile(onset, 70) / 4.0))
        centroid_norm = min(1.0, safe_float(np.percentile(centroid, 70) / 5000.0))
        busy = min(1.0, onset_norm * 0.55 + centroid_norm * 0.45)
        features.update(
            {
                "tempo_bpm": round(tempo, 1) if tempo else None,
                "beat_times_s": beat_times[:512],
                "phrase_times_s": beat_times[::8][:64],
                "energy": round(energy, 3),
                "busy": round(busy, 3),
                "analysis": "librosa",
            }
        )
    except Exception as exc:
        features["analysis_warning"] = str(exc)
    features["confidence"] = "high" if features.get("analysis") == "librosa" else "low"
    return features


def score_track(track: dict[str, Any], *, profile: dict[str, float], target_duration: float) -> tuple[float, list[str]]:
    score = 100.0
    reasons: list[str] = []

    tempo = track.get("tempo_bpm")
    if track.get("confidence") == "low":
        reasons.append("low confidence: librosa features unavailable; metadata fallback only")
    if tempo:
        diff = abs(float(tempo) - profile["tempo"])
        score -= min(32.0, diff * 0.55)
        reasons.append(f"tempo {tempo} bpm vs target {profile['tempo']:.0f}")
    else:
        score -= 10.0
        reasons.append("tempo unavailable")

    energy = track.get("energy")
    if energy is not None:
        diff = abs(float(energy) - profile["energy"])
        score -= min(24.0, diff * 55.0)
        reasons.append(f"energy {float(energy):.2f}")
    else:
        score -= 8.0

    busy = track.get("busy")
    if busy is not None:
        diff = max(0.0, float(busy) - profile["busy"])
        score -= min(22.0, diff * 70.0)
        reasons.append(f"busy {float(busy):.2f}")
    else:
        score -= 8.0

    duration = float(track["duration_s"])
    if duration >= target_duration:
        score += 8.0
        reasons.append("long enough for one clean cut")
    elif duration >= target_duration * 0.45:
        score -= 4.0
        reasons.append("usable with loop")
    else:
        score -= 18.0
        reasons.append("short; loop required")

    return round(score, 2), reasons


def visual_sync_points(edl_data: dict[str, Any] | None, *, target_duration: float, content_type: str) -> list[float]:
    if edl_data is None:
        return []
    points = [
        float(item["timeline_start_s"])
        for item in edl_chapters(edl_data)
        if 1.5 <= float(item["timeline_start_s"]) <= target_duration - 1.5
    ]
    if content_type in {"training", "product", "narrative"}:
        # Talking/teaching videos should not feel like a beat-cut template.
        return points[:8]
    return points[:18]


def nearest_distance(value: float, targets: list[float]) -> float:
    if not targets:
        return 999.0
    return min(abs(value - target) for target in targets)


def beat_alignment_for_start(*, beat_times: list[float], start: float, target_duration: float, sync_points: list[float]) -> dict[str, Any]:
    timeline_beats = [beat - start for beat in beat_times if 0 <= beat - start <= target_duration]
    matches: list[dict[str, float]] = []
    for point in sync_points:
        if not timeline_beats:
            break
        nearest = min(timeline_beats, key=lambda beat: abs(beat - point))
        matches.append(
            {
                "visual_time_s": round(point, 3),
                "nearest_music_beat_s": round(nearest, 3),
                "offset_s": round(nearest - point, 3),
            }
        )
    avg_error = sum(abs(item["offset_s"]) for item in matches) / len(matches) if matches else None
    tight_matches = sum(1 for item in matches if abs(item["offset_s"]) <= 0.12)
    return {
        "source_start_s": round(start, 3),
        "sync_points_used": len(sync_points),
        "average_abs_offset_s": round(avg_error, 3) if avg_error is not None else None,
        "tight_matches_120ms": tight_matches,
        "matches": matches,
    }


def choose_start(
    track_duration: float,
    target_duration: float,
    intro_skip_s: float,
    *,
    beat_times: list[float],
    sync_points: list[float],
) -> tuple[float, dict[str, Any]]:
    if track_duration <= target_duration:
        alignment = beat_alignment_for_start(
            beat_times=beat_times,
            start=0.0,
            target_duration=target_duration,
            sync_points=sync_points,
        )
        alignment["mode"] = "loop_or_short_track"
        return 0.0, alignment
    max_start = max(0.0, track_duration - target_duration)
    base_start = min(max_start, max(0.0, intro_skip_s))
    candidates = {round(base_start, 3)}
    for point in sync_points[:10]:
        for beat in beat_times[:256]:
            start = beat - point
            if 0 <= start <= max_start:
                candidates.add(round(start, 3))

    if not beat_times or not sync_points:
        alignment = beat_alignment_for_start(
            beat_times=beat_times,
            start=base_start,
            target_duration=target_duration,
            sync_points=sync_points,
        )
        alignment["mode"] = "no_beat_or_visual_sync_points"
        return round(base_start, 3), alignment

    def score(start: float) -> tuple[float, float]:
        alignment = beat_alignment_for_start(
            beat_times=beat_times,
            start=start,
            target_duration=target_duration,
            sync_points=sync_points,
        )
        avg = alignment["average_abs_offset_s"]
        miss = 999.0 if avg is None else float(avg)
        return miss, abs(start - base_start) * 0.03

    best = min(candidates, key=score)
    alignment = beat_alignment_for_start(
        beat_times=beat_times,
        start=best,
        target_duration=target_duration,
        sync_points=sync_points,
    )
    alignment["mode"] = "beat_aligned"
    alignment["base_start_without_alignment_s"] = round(base_start, 3)
    return round(best, 3), alignment


def ffmpeg_cut_bgm(
    *,
    source: Path,
    output: Path,
    target_duration: float,
    start_s: float,
    volume_db: float,
    fade_in_s: float,
    fade_out_s: float,
    source_duration: float,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    fade_out_start = max(0.0, target_duration - fade_out_s)
    filters = (
        f"atrim=0:{target_duration},asetpts=PTS-STARTPTS,"
        f"afade=t=in:st=0:d={fade_in_s},"
        f"afade=t=out:st={fade_out_start}:d={fade_out_s},"
        f"volume={volume_db}dB"
    )
    cmd = ["ffmpeg", "-hide_banner", "-y"]
    if source_duration >= target_duration:
        cmd += ["-ss", f"{start_s:.3f}", "-i", str(source)]
    else:
        cmd += ["-stream_loop", "-1", "-i", str(source)]
    cmd += [
        "-t",
        f"{target_duration:.3f}",
        "-filter:a",
        filters,
        "-ar",
        "48000",
        "-ac",
        "2",
        "-codec:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(output),
    ]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    except FileNotFoundError as exc:
        raise SystemExit("ffmpeg is required on PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"ffmpeg failed while cutting BGM:\n{exc.stderr}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Select and cut BGM for a video-draft-studio EDL")
    parser.add_argument("--music-dir", required=True, type=Path, help="Audio file or directory of candidate music")
    parser.add_argument("--edl", type=Path, help="Path to edl.json; used for duration and chapter plan")
    parser.add_argument("--target-duration", type=float, help="Target duration in seconds when no EDL is supplied")
    parser.add_argument(
        "--content-type",
        default="narrative",
        choices=sorted(PROFILES),
        help="Video/content profile used to rank BGM",
    )
    parser.add_argument("--output", type=Path, default=Path("edit/bgm.mp3"), help="Output cut BGM mp3")
    parser.add_argument("--plan", type=Path, default=Path("edit/bgm_plan.json"), help="Output BGM plan JSON")
    parser.add_argument("--candidates", type=Path, default=Path("edit/bgm_candidates.json"), help="Output ranked candidates JSON")
    parser.add_argument("--sample-sec", type=float, default=180.0, help="Seconds to analyze per music file")
    parser.add_argument("--intro-skip", type=float, default=0.0, help="Skip this many seconds from the chosen track intro")
    parser.add_argument("--volume-db", type=float, default=-16.0, help="Draft BGM gain in dB")
    parser.add_argument("--fade-in", type=float, default=1.5)
    parser.add_argument("--fade-out", type=float, default=2.5)
    args = parser.parse_args()

    if not args.edl and not args.target_duration:
        raise SystemExit("Provide --edl or --target-duration")

    edl_data: dict[str, Any] | None = None
    if args.edl:
        edl_data = load_edl(args.edl.expanduser().resolve())
        target_duration = edl_duration(edl_data)
    else:
        target_duration = float(args.target_duration)
    if target_duration <= 0:
        raise SystemExit("Target duration must be positive")

    files = iter_audio_files(args.music_dir.expanduser().resolve())
    if not files:
        raise SystemExit(f"No audio files found: {args.music_dir}")

    profile = PROFILES[args.content_type]
    ranked: list[dict[str, Any]] = []
    for file in files:
        track = analyze_audio(file, args.sample_sec)
        score, reasons = score_track(track, profile=profile, target_duration=target_duration)
        track["score"] = score
        track["reasons"] = reasons
        ranked.append(track)
    ranked.sort(key=lambda item: item["score"], reverse=True)

    selected = ranked[0]
    selected_path = Path(selected["path"])
    sync_points = visual_sync_points(edl_data, target_duration=target_duration, content_type=args.content_type)
    beat_times = [float(item) for item in selected.get("beat_times_s") or []]
    cut_start, beat_sync = choose_start(
        float(selected["duration_s"]),
        target_duration,
        args.intro_skip,
        beat_times=beat_times,
        sync_points=sync_points,
    )
    ffmpeg_cut_bgm(
        source=selected_path,
        output=args.output.expanduser().resolve(),
        target_duration=target_duration,
        start_s=cut_start,
        volume_db=args.volume_db,
        fade_in_s=args.fade_in,
        fade_out_s=args.fade_out,
        source_duration=float(selected["duration_s"]),
    )

    candidates_path = args.candidates.expanduser().resolve()
    candidates_path.parent.mkdir(parents=True, exist_ok=True)
    candidates_path.write_text(json.dumps(ranked, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    plan = {
        "tool": "video-draft-studio select_bgm.py",
        "content_type": args.content_type,
        "target_duration_s": round(target_duration, 3),
        "selected": selected,
        "bgm_output": str(args.output.expanduser().resolve()),
        "cut": {
            "source_start_s": cut_start,
            "duration_s": round(target_duration, 3),
            "fade_in_s": args.fade_in,
            "fade_out_s": args.fade_out,
            "volume_db": args.volume_db,
        },
        "beat_sync": beat_sync,
        "chapter_marks": edl_chapters(edl_data) if edl_data else [],
        "manual_review": [
            "Check key transitions against music beats; do not force every cut to hit a beat.",
            "Listen once under the main dialogue; lower volume if speech loses clarity.",
            "In Jianying, keep BGM as a separate track until final export.",
            "If the chosen track feels wrong emotionally, pick the next ranked candidate from bgm_candidates.json.",
        ],
    }
    plan_path = args.plan.expanduser().resolve()
    plan_path.parent.mkdir(parents=True, exist_ok=True)
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
