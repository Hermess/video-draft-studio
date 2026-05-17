"""Export a video-draft-studio EDL into an editable Jianying/CapCut draft.

This is the human review handoff for users who prefer to confirm and adjust
cuts inside Jianying instead of learning another timeline tool. The draft keeps
assets on separate tracks:

  - main video clips from edl.json
  - editable SRT subtitles
  - optional generated voiceover audio
  - optional BGM
  - optional location/title cards

Example:
    python helpers/export_jianying_draft.py \
      --edl edit/edl.json \
      --subtitles edit/subtitle_draft.srt \
      --cards edit/location_cards_draft.md \
      --name "AI 初剪确认版" \
      --replace
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

try:
    import pyJianYingDraft as draft
except Exception as exc:  # pragma: no cover - exercised by install checks
    print(
        "pyJianYingDraft is required. Install with: "
        "python3 -m pip install pyJianYingDraft",
        file=sys.stderr,
    )
    raise SystemExit(2) from exc


SEC = 1_000_000
DEFAULT_DRAFT_ROOT = (
    Path.home() / "Movies/JianyingPro/User Data/Projects/com.lveditor.draft"
)


def micro(seconds: float) -> int:
    return int(round(seconds * SEC))


def safe_draft_name(name: str) -> str:
    cleaned = re.sub(r"[/:*?\"<>|\\]+", "_", name).strip()
    return cleaned or f"video-draft-studio-{int(time.time())}"


def ffprobe_stream(path: Path) -> dict[str, Any]:
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,r_frame_rate",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    streams = json.loads(out.stdout).get("streams") or []
    if not streams:
        raise ValueError(f"No video stream found in {path}")
    return streams[0]


def parse_fps(value: str | None) -> int:
    if not value or value == "0/0":
        return 30
    if "/" in value:
        num, den = value.split("/", 1)
        fps = float(num) / float(den)
    else:
        fps = float(value)
    return max(1, int(round(fps)))


def parse_canvas(value: str | None, first_source: Path) -> tuple[int, int, int]:
    stream = ffprobe_stream(first_source)
    width = int(stream["width"])
    height = int(stream["height"])
    fps = parse_fps(stream.get("r_frame_rate"))

    if value:
        match = re.fullmatch(r"(\d+)x(\d+)", value.lower().strip())
        if not match:
            raise ValueError("--canvas must look like 1920x1080")
        width, height = int(match.group(1)), int(match.group(2))
    return width, height, fps


def load_edl(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        edl = json.load(f)
    if "ranges" not in edl:
        raise ValueError("EDL must contain a 'ranges' array")
    if "sources" not in edl:
        edl["sources"] = {}
    return edl


def resolve_source(edl: dict[str, Any], source_ref: str, base: Path) -> Path:
    sources = edl.get("sources", {})
    source = sources.get(source_ref, source_ref)
    path = Path(source)
    if not path.is_absolute():
        path = (base / path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"Source not found for {source_ref}: {path}")
    return path


def prepare_output_root(root: Path, name: str, replace: bool) -> tuple[Path, str]:
    root.mkdir(parents=True, exist_ok=True)
    draft_name = safe_draft_name(name)
    draft_path = root / draft_name
    if draft_path.exists() and not replace:
        suffix = time.strftime("%Y%m%d-%H%M%S")
        draft_name = safe_draft_name(f"{draft_name}-{suffix}")
        draft_path = root / draft_name
    if draft_path.exists() and replace:
        shutil.rmtree(draft_path)
    return draft_path, draft_name


def parse_srt_time(value: str) -> float:
    hms, ms = value.strip().split(",")
    hours, minutes, seconds = [int(part) for part in hms.split(":")]
    return hours * 3600 + minutes * 60 + seconds + int(ms) / 1000


def parse_cards(path: Path) -> list[dict[str, Any]]:
    """Parse location/title cards from JSON or a light markdown checklist.

    JSON format:
      [{"start": 6, "duration": 3, "title": "蒋村港", "subtitle": "08:40 上船"}]

    Markdown format:
      - 00:06 蒋村港 / 08:40 上船
    """
    if not path.exists():
        raise FileNotFoundError(path)
    if path.suffix.lower() == ".json":
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        cards = data.get("cards", data) if isinstance(data, dict) else data
        if not isinstance(cards, list):
            raise ValueError("cards JSON must be a list or contain a 'cards' list")
        return cards

    cards: list[dict[str, Any]] = []
    pattern = re.compile(r"^\s*[-*]\s*(\d{1,2}:\d{2}(?::\d{2})?)\s+(.+?)\s*$")
    for line in path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if not match:
            continue
        stamp, text = match.groups()
        parts = [int(part) for part in stamp.split(":")]
        if len(parts) == 2:
            start = parts[0] * 60 + parts[1]
        else:
            start = parts[0] * 3600 + parts[1] * 60 + parts[2]
        title, _, subtitle = text.partition("/")
        cards.append(
            {
                "start": float(start),
                "duration": 3.2,
                "title": title.strip(),
                "subtitle": subtitle.strip(),
            }
        )
    return cards


def add_video_track(
    script: Any,
    edl: dict[str, Any],
    edl_path: Path,
    source_volume: float,
) -> tuple[float, list[dict[str, Any]]]:
    script.add_track(draft.TrackType.video, "AI 初剪主轨")

    material_cache: dict[Path, Any] = {}
    timeline = 0.0
    manifest: list[dict[str, Any]] = []
    base = edl_path.parent

    for idx, item in enumerate(edl["ranges"]):
        source_path = resolve_source(edl, item["source"], base)
        if source_path not in material_cache:
            material_cache[source_path] = draft.VideoMaterial(str(source_path))
        material = material_cache[source_path]

        start = float(item["start"])
        end = float(item["end"])
        duration = max(0.01, end - start)

        source_start_us = micro(start)
        duration_us = micro(duration)
        if source_start_us + duration_us > material.duration:
            duration_us = max(1, material.duration - source_start_us)
            duration = duration_us / SEC

        segment = draft.VideoSegment(
            material,
            draft.Timerange(micro(timeline), duration_us),
            source_timerange=draft.Timerange(source_start_us, duration_us),
            volume=source_volume,
        )
        segment.add_fade("0.03s", "0.03s")
        script.add_segment(segment, "AI 初剪主轨")

        manifest.append(
            {
                "index": idx,
                "source": str(source_path),
                "source_start": start,
                "source_end": start + duration,
                "timeline_start": timeline,
                "timeline_end": timeline + duration,
                "beat": item.get("beat", ""),
                "reason": item.get("reason", ""),
            }
        )
        timeline += duration

    return timeline, manifest


def add_subtitles(script: Any, srt_path: Path) -> None:
    style = draft.TextStyle(
        size=5.0,
        bold=False,
        color=(1.0, 1.0, 1.0),
        align=1,
        auto_wrapping=True,
        max_line_width=0.82,
    )
    clip = draft.ClipSettings(transform_y=-0.78)
    script.import_srt(str(srt_path), "字幕稿（可编辑）", text_style=style, clip_settings=clip)


def add_cards(script: Any, cards_path: Path, total_duration: float) -> list[dict[str, Any]]:
    cards = parse_cards(cards_path)
    if not cards:
        return []

    script.add_track(draft.TrackType.text, "地点字卡 / 标题卡")
    style = draft.TextStyle(
        size=5.8,
        bold=True,
        color=(1.0, 1.0, 1.0),
        align=0,
        auto_wrapping=True,
        max_line_width=0.48,
    )
    border = draft.TextBorder(width=24.0, color=(0.0, 0.0, 0.0), alpha=0.9)
    clip = draft.ClipSettings(transform_x=-0.58, transform_y=0.68)

    normalized: list[dict[str, Any]] = []
    for card in cards:
        start = float(card.get("start", 0.0))
        if start >= total_duration:
            continue
        duration = min(float(card.get("duration", 3.2)), total_duration - start)
        title = str(card.get("title", "")).strip()
        subtitle = str(card.get("subtitle", "")).strip()
        text = title if not subtitle else f"{title}\n{subtitle}"
        if not text:
            continue
        segment = draft.TextSegment(
            text,
            draft.Timerange(micro(start), micro(duration)),
            style=style,
            clip_settings=clip,
            border=border,
        )
        script.add_segment(segment, "地点字卡 / 标题卡")
        normalized.append({"start": start, "duration": duration, "text": text})
    return normalized


def add_audio(
    script: Any,
    path: Path,
    track_name: str,
    total_duration: float,
    volume: float,
) -> dict[str, Any]:
    script.add_track(draft.TrackType.audio, track_name)
    material = draft.AudioMaterial(str(path))
    duration_us = min(material.duration, micro(total_duration))
    segment = draft.AudioSegment(
        material,
        draft.Timerange(0, duration_us),
        source_timerange=draft.Timerange(0, duration_us),
        volume=volume,
    )
    segment.add_fade("0.03s", "0.03s")
    script.add_segment(segment, track_name)
    return {
        "path": str(path),
        "track": track_name,
        "duration": duration_us / SEC,
        "volume": volume,
    }


def patch_meta(draft_path: Path, draft_name: str, duration_s: float) -> None:
    meta_path = draft_path / "draft_meta_info.json"
    if not meta_path.exists():
        return
    with meta_path.open(encoding="utf-8") as f:
        meta = json.load(f)
    now = int(time.time())
    meta["draft_name"] = draft_name
    meta["tm_duration"] = micro(duration_s)
    meta["tm_draft_create"] = meta.get("tm_draft_create") or now
    meta["tm_draft_modified"] = now
    with meta_path.open("w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def build_draft(args: argparse.Namespace) -> dict[str, Any]:
    edl_path = Path(args.edl).expanduser().resolve()
    edl = load_edl(edl_path)
    first_range = edl["ranges"][0]
    first_source = resolve_source(edl, first_range["source"], edl_path.parent)
    width, height, fps = parse_canvas(args.canvas, first_source)

    default_name = edl.get("project") or edl_path.parent.parent.name or "video-draft-studio-ai-cut"
    draft_path, draft_name = prepare_output_root(
        Path(args.draft_root).expanduser(), args.name or default_name, args.replace
    )

    folder = draft.DraftFolder(str(draft_path.parent))
    script = folder.create_draft(
        draft_name,
        width,
        height,
        fps=fps,
        maintrack_adsorb=True,
        allow_replace=args.replace,
    )

    total_duration, ranges_manifest = add_video_track(
        script, edl, edl_path, args.source_volume
    )

    tracks: dict[str, Any] = {
        "video": {"segments": len(ranges_manifest), "duration": total_duration},
    }

    if args.subtitles:
        subtitles = Path(args.subtitles).expanduser().resolve()
        add_subtitles(script, subtitles)
        tracks["subtitles"] = {"path": str(subtitles)}

    if args.cards:
        cards = Path(args.cards).expanduser().resolve()
        cards_manifest = add_cards(script, cards, total_duration)
        tracks["cards"] = {"path": str(cards), "items": cards_manifest}

    if args.voiceover:
        voiceover = Path(args.voiceover).expanduser().resolve()
        tracks["voiceover"] = add_audio(
            script, voiceover, "AI 旁白 / 配音", total_duration, args.voiceover_volume
        )

    if args.bgm:
        bgm = Path(args.bgm).expanduser().resolve()
        tracks["bgm"] = add_audio(script, bgm, "BGM / 氛围音乐", total_duration, args.bgm_volume)

    script.save()
    patch_meta(draft_path, draft_name, total_duration)

    manifest = {
        "tool": "video-draft-studio export_jianying_draft.py",
        "backend": "pyJianYingDraft",
        "draft_name": draft_name,
        "draft_path": str(draft_path),
        "canvas": {"width": width, "height": height, "fps": fps},
        "duration": total_duration,
        "edl": str(edl_path),
        "tracks": tracks,
        "ranges": ranges_manifest,
    }

    manifest_path = edl_path.parent / "jianying_draft_manifest.json"
    with manifest_path.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export video-draft-studio EDL/subtitles/voiceover to a Jianying draft"
    )
    parser.add_argument("--edl", required=True, help="Path to video-draft-studio edl.json")
    parser.add_argument("--subtitles", help="Optional SRT file to place on an editable text track")
    parser.add_argument("--voiceover", help="Optional generated narration audio file")
    parser.add_argument("--bgm", help="Optional background music file")
    parser.add_argument("--cards", help="Optional JSON/Markdown location-card file")
    parser.add_argument("--name", help="Draft name shown in Jianying")
    parser.add_argument("--canvas", help="Canvas size, e.g. 1920x1080. Defaults to first source")
    parser.add_argument(
        "--draft-root",
        default=str(DEFAULT_DRAFT_ROOT),
        help="Jianying draft root directory",
    )
    parser.add_argument("--replace", action="store_true", help="Replace same-named draft")
    parser.add_argument("--source-volume", type=float, default=1.0)
    parser.add_argument("--voiceover-volume", type=float, default=1.0)
    parser.add_argument("--bgm-volume", type=float, default=0.18)

    args = parser.parse_args()
    manifest = build_draft(args)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
