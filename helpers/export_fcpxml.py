#!/usr/bin/env python3
"""Export a video-draft-studio EDL as an FCPXML timeline for Jianying/CapCut import.

Modern Jianying Pro stores its local draft files encrypted, so writing
draft_info.json/draft_content.json directly is unreliable on current macOS
versions. FCPXML lets Jianying create the encrypted draft itself while
preserving the AI cut as editable timeline clips.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.etree import ElementTree as ET


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise SystemExit(f"EDL must be a JSON object: {path}")
    return data


def ffprobe_json(path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]
    try:
        return json.loads(subprocess.check_output(cmd, text=True))
    except FileNotFoundError as exc:
        raise SystemExit("ffprobe is required on PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"ffprobe failed for {path}: {exc}") from exc


def media_info(path: Path) -> dict[str, Any]:
    info = ffprobe_json(path)
    streams = info.get("streams", [])
    return {
        "duration": media_duration_s_from_info(path, info),
        "has_video": any(stream.get("codec_type") == "video" for stream in streams),
        "has_audio": any(stream.get("codec_type") == "audio" for stream in streams),
        "audio_channels": next(
            (int(stream.get("channels", 2)) for stream in streams if stream.get("codec_type") == "audio"),
            2,
        ),
        "audio_rate": next(
            (str(stream.get("sample_rate", "48000")) for stream in streams if stream.get("codec_type") == "audio"),
            "48000",
        ),
    }


def media_duration_s(path: Path) -> float:
    return media_duration_s_from_info(path, ffprobe_json(path))


def media_duration_s_from_info(path: Path, info: dict[str, Any]) -> float:
    duration = info.get("format", {}).get("duration")
    if duration is None:
        for stream in info.get("streams", []):
            duration = stream.get("duration")
            if duration is not None:
                break
    if duration is None:
        raise SystemExit(f"Cannot determine media duration: {path}")
    return float(duration)


def file_url(path: Path) -> str:
    return "file://" + quote(str(path.resolve()))


def seconds_to_time(value: float) -> str:
    # FCPXML accepts rational seconds. Microsecond precision is enough for
    # video-draft-studio EDL boundaries and avoids float formatting drift.
    micros = max(0, int(round(value * 1_000_000)))
    if micros == 0:
        return "0s"
    return f"{micros}/1000000s"


def safe_name(value: str, fallback: str) -> str:
    cleaned = "".join(ch if ch not in "/\0" else "_" for ch in value).strip()
    return cleaned or fallback


def source_asset_id(index: int) -> str:
    return f"r{index + 2}"


def audio_asset_id(base_index: int) -> str:
    return f"r{base_index}"


def add_media_asset(resources: ET.Element, *, asset_id: str, media_path: Path) -> dict[str, Any]:
    info = media_info(media_path)
    attrs = {
        "id": asset_id,
        "name": media_path.name,
        "start": "0s",
        "duration": seconds_to_time(float(info["duration"])),
    }
    if info["has_video"]:
        attrs["hasVideo"] = "1"
    if info["has_audio"]:
        attrs.update(
            {
                "hasAudio": "1",
                "audioSources": "1",
                "audioChannels": str(info["audio_channels"]),
                "audioRate": str(info["audio_rate"]),
            }
        )
    asset = ET.SubElement(resources, "asset", attrs)
    ET.SubElement(asset, "media-rep", {"kind": "original-media", "src": file_url(media_path)})
    return info


def add_audio_lane(
    spine: ET.Element,
    *,
    name: str,
    ref: str,
    lane: int,
    start: float,
    duration: float,
    role: str,
    volume_db: float | None,
) -> None:
    clip = ET.SubElement(
        spine,
        "asset-clip",
        {
            "name": name,
            "ref": ref,
            "offset": seconds_to_time(start),
            "start": "0s",
            "duration": seconds_to_time(duration),
            "lane": str(lane),
            "audioRole": role,
        },
    )
    if volume_db is not None:
        ET.SubElement(clip, "adjust-volume", {"amount": f"{volume_db:.1f}dB"})


def build_fcpxml(
    edl: dict[str, Any],
    *,
    name: str,
    width: int,
    height: int,
    fps: int,
    voiceover: Path | None = None,
    bgm: Path | None = None,
    voiceover_start: float = 0.0,
    bgm_start: float = 0.0,
    voiceover_volume_db: float | None = None,
    bgm_volume_db: float | None = -16.0,
) -> tuple[ET.ElementTree, dict[str, Any]]:
    ranges = edl.get("ranges") or edl.get("segments")
    sources = edl.get("sources")
    if not isinstance(ranges, list) or not ranges:
        raise SystemExit("EDL must contain a non-empty ranges list")
    if not isinstance(sources, dict):
        raise SystemExit("EDL must contain a sources mapping")

    used_source_keys: list[str] = []
    for item in ranges:
        key = item.get("source")
        if key not in sources:
            raise SystemExit(f"Range references missing source key: {key!r}")
        if key not in used_source_keys:
            used_source_keys.append(key)

    fcpxml = ET.Element("fcpxml", {"version": "1.10"})
    resources = ET.SubElement(fcpxml, "resources")
    frame_duration = f"1/{fps}s"
    ET.SubElement(
        resources,
        "format",
        {
            "id": "r1",
            "name": f"FFVideoFormat{height}p{fps}",
            "frameDuration": frame_duration,
            "width": str(width),
            "height": str(height),
            "colorSpace": "1-1-1 (Rec. 709)",
        },
    )

    asset_refs: dict[str, str] = {}
    for index, key in enumerate(used_source_keys):
        media_path = Path(sources[key]).expanduser()
        if not media_path.exists():
            raise SystemExit(f"Source media not found: {media_path}")
        asset_id = source_asset_id(index)
        asset_refs[key] = asset_id
        add_media_asset(resources, asset_id=asset_id, media_path=media_path)

    library = ET.SubElement(fcpxml, "library")
    event = ET.SubElement(library, "event", {"name": name})
    project = ET.SubElement(event, "project", {"name": name})

    offset = 0.0
    durations: list[float] = []
    for item in ranges:
        start = float(item["start"])
        end = float(item["end"])
        duration = max(0.0, end - start)
        if duration <= 0:
            raise SystemExit(f"Invalid range duration: {item}")
        durations.append(duration)
        offset += duration
    total_duration = float(edl.get("total_duration_s") or sum(durations))

    sequence = ET.SubElement(
        project,
        "sequence",
        {
            "format": "r1",
            "duration": seconds_to_time(total_duration),
            "tcStart": "0s",
            "tcFormat": "NDF",
            "audioLayout": "stereo",
            "audioRate": "48k",
        },
    )
    spine = ET.SubElement(sequence, "spine")

    timeline = 0.0
    for index, item in enumerate(ranges, start=1):
        source_key = item["source"]
        start = float(item["start"])
        duration = max(0.0, float(item["end"]) - start)
        beat = safe_name(str(item.get("beat") or item.get("quote") or f"clip {index:03d}"), f"clip {index:03d}")
        ET.SubElement(
            spine,
            "asset-clip",
            {
                "name": f"{index:03d} {beat}",
                "ref": asset_refs[source_key],
                "offset": seconds_to_time(timeline),
                "start": seconds_to_time(start),
                "duration": seconds_to_time(duration),
                "format": "r1",
                "tcFormat": "NDF",
                "audioRole": "dialogue",
            },
        )
        timeline += duration

    audio_plan: dict[str, Any] = {
        "strategy": "如果提供旁白和 BGM，脚本会先写入 FCPXML 连接音频轨；如果剪映导入时跳过音频轨，请按本文件手动导入和放置。",
        "tracks": [],
    }
    next_asset_index = len(used_source_keys) + 2
    if voiceover:
        voice_info = add_media_asset(resources, asset_id=audio_asset_id(next_asset_index), media_path=voiceover)
        voice_duration = min(float(voice_info["duration"]), max(0.0, total_duration - voiceover_start))
        add_audio_lane(
            spine,
            name=f"AI旁白 {voiceover.name}",
            ref=audio_asset_id(next_asset_index),
            lane="-1",
            start=voiceover_start,
            duration=voice_duration,
            role="voiceover",
            volume_db=voiceover_volume_db,
        )
        audio_plan["tracks"].append(
            {
                "kind": "voiceover",
                "path": str(voiceover),
                "timeline_start_s": voiceover_start,
                "duration_s": voice_duration,
                "fcpxml_lane": -1,
                "volume_db": voiceover_volume_db,
                "manual_import": "作为音频导入剪映，拖到独立旁白轨；默认起点 00:00:00.000，除非 timeline_start_s 另有设置。",
            }
        )
        next_asset_index += 1
    if bgm:
        bgm_info = add_media_asset(resources, asset_id=audio_asset_id(next_asset_index), media_path=bgm)
        bgm_duration = min(float(bgm_info["duration"]), max(0.0, total_duration - bgm_start))
        add_audio_lane(
            spine,
            name=f"BGM {bgm.name}",
            ref=audio_asset_id(next_asset_index),
            lane="-2",
            start=bgm_start,
            duration=bgm_duration,
            role="music",
            volume_db=bgm_volume_db,
        )
        audio_plan["tracks"].append(
            {
                "kind": "bgm",
                "path": str(bgm),
                "timeline_start_s": bgm_start,
                "duration_s": bgm_duration,
                "fcpxml_lane": -2,
                "volume_db": bgm_volume_db,
                "manual_import": "作为音频导入剪映，拖到主视频下方的 BGM 轨；默认起点 00:00:00.000，先降低音量，保证人声清晰。",
            }
        )

    return ET.ElementTree(fcpxml), audio_plan


def indent_xml(tree: ET.ElementTree) -> None:
    try:
        ET.indent(tree, space="  ")  # Python 3.9+
    except AttributeError:
        pass


def write_manifest(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def optional_path(value: str | None) -> Path | None:
    if not value:
        return None
    path = Path(value).expanduser().resolve()
    if not path.exists():
        raise SystemExit(f"File not found: {path}")
    return path


def copy_optional(path: Path | None, package_dir: Path) -> str | None:
    if path is None:
        return None
    dest = package_dir / path.name
    if path.resolve() != dest.resolve():
        shutil.copy2(path, dest)
    return str(dest)


def write_import_readme(
    path: Path,
    *,
    project_name: str,
    fcpxml_path: Path,
    subtitles: Path | None,
    voiceover: Path | None,
    bgm: Path | None,
    bgm_plan: Path | None,
    bgm_candidates: Path | None,
    cards: Path | None,
    preview: Path | None,
) -> None:
    lines = [
        "# 剪映导入包",
        "",
        f"项目：{project_name}",
        "",
        "## 导入顺序",
        "",
        "1. 打开剪映专业版，回到项目首页或新建项目入口。",
        "2. 先导入 FCPXML 时间线/项目文件，让剪映生成可编辑视频草稿：",
        f"   `{fcpxml_path}`",
        "3. 对照预览视频，确认导入后的时间线片段顺序和时长正确。",
        "4. 再导入字幕文件，保持字幕可编辑，不要提前烧录成死字幕。",
        "5. 检查旁白和 BGM 是否进入音频轨；没有进入时按 `audio_import_plan.json` 手动放置。",
        "6. 在剪映里人工调整字幕、音量、转场和封面，确认后再由剪映导出最终视频。",
        "",
        "## 字幕",
        "",
    ]
    if subtitles:
        lines.extend(
            [
                f"- 文件：`{subtitles}`",
                "- 在剪映的字幕/文本面板使用本地字幕或 SRT 导入入口。",
                "- 用户确认剪辑前，字幕保持可编辑。",
                "- 最终确认后再烧录字幕或由剪映导出字幕版。",
            ]
        )
    else:
        lines.append("- 这次导入包没有提供字幕文件。")

    lines.extend(["", "## 音频", ""])
    if voiceover:
        lines.extend(
            [
                f"- 旁白：`{voiceover}`",
                "- 默认起点：00:00:00.000，除非 manifest 或 audio_import_plan 里另有说明。",
                "- 保持单独旁白轨，方便调节时间和音量。",
            ]
        )
    else:
        lines.append("- 这次导入包没有提供旁白文件。")
    if bgm:
        lines.extend(
            [
                f"- BGM：`{bgm}`",
                "- 默认起点：00:00:00.000。",
                "- 建议初始音量约 -16 dB，再根据人声清晰度微调。",
            ]
        )
    else:
        lines.append("- 这次导入包没有提供 BGM 文件。")
    if bgm_plan:
        lines.append(f"- BGM 选择和卡点计划：`{bgm_plan}`")
    if bgm_candidates:
        lines.append(f"- BGM 候选排序：`{bgm_candidates}`")

    lines.extend(["", "## 确认素材", ""])
    if preview:
        lines.append(f"- AI 初剪预览：`{preview}`")
    if cards:
        lines.append(f"- 地点/标题字卡说明：`{cards}`")
    if not preview and not cards:
        lines.append("- 这次导入包没有提供额外确认素材。")

    lines.extend(
        [
            "",
            "## 说明",
            "",
            "- 一键生成的是可调整草稿包，不是最终锁定成片。",
            "- 现代剪映专业版会加密本地草稿内部文件，不要把生成的 JSON 草稿目录直接复制进剪映草稿目录。",
            "- FCPXML 是稳定桥接方式：剪映导入后会自己写入有效草稿。",
            "- 如果剪映导入了剪辑但跳过音频轨，请按 `audio_import_plan.json` 手动放置音频。",
        ]
    )
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Export video-draft-studio EDL to FCPXML for Jianying import")
    parser.add_argument("--edl", required=True, type=Path, help="Path to edl.json")
    parser.add_argument("--output", type=Path, help="Output .fcpxml path")
    parser.add_argument("--package-dir", type=Path, help="Optional directory for a Jianying import package")
    parser.add_argument("--name", help="Project name inside FCPXML")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--subtitles", help="Editable subtitle file, usually .srt, copied into the package/readme")
    parser.add_argument("--voiceover", help="Voiceover audio to add as an FCPXML audio lane and package asset")
    parser.add_argument("--bgm", help="Background music to add as an FCPXML audio lane and package asset")
    parser.add_argument("--bgm-plan", help="BGM selection/cut/beat-alignment plan JSON to package")
    parser.add_argument("--bgm-candidates", help="Ranked BGM candidates JSON to package")
    parser.add_argument("--cards", help="Location/title card notes or assets to package")
    parser.add_argument("--preview", help="Cut-only preview video for human comparison")
    parser.add_argument("--voiceover-start", type=float, default=0.0)
    parser.add_argument("--bgm-start", type=float, default=0.0)
    parser.add_argument("--voiceover-volume-db", type=float, default=None)
    parser.add_argument("--bgm-volume-db", type=float, default=-16.0)
    args = parser.parse_args()

    edl_path = args.edl.expanduser().resolve()
    edl = load_json(edl_path)
    project_name = safe_name(args.name or str(edl.get("project") or edl_path.parent.parent.name), "video-draft-studio-edit")
    package_dir = args.package_dir.expanduser().resolve() if args.package_dir else None
    if package_dir:
        package_dir.mkdir(parents=True, exist_ok=True)
    output_base = package_dir if package_dir else edl_path.parent
    output = args.output.expanduser().resolve() if args.output else output_base / f"{project_name}_jianying_import.fcpxml"
    output.parent.mkdir(parents=True, exist_ok=True)

    subtitles = optional_path(args.subtitles)
    voiceover = optional_path(args.voiceover)
    bgm = optional_path(args.bgm)
    bgm_plan = optional_path(args.bgm_plan)
    bgm_candidates = optional_path(args.bgm_candidates)
    cards = optional_path(args.cards)
    preview = optional_path(args.preview)

    if package_dir:
        subtitles_out = copy_optional(subtitles, package_dir)
        voiceover_out = copy_optional(voiceover, package_dir)
        bgm_out = copy_optional(bgm, package_dir)
        bgm_plan_out = copy_optional(bgm_plan, package_dir)
        bgm_candidates_out = copy_optional(bgm_candidates, package_dir)
        cards_out = copy_optional(cards, package_dir)
        preview_out = copy_optional(preview, package_dir)
    else:
        subtitles_out = str(subtitles) if subtitles else None
        voiceover_out = str(voiceover) if voiceover else None
        bgm_out = str(bgm) if bgm else None
        bgm_plan_out = str(bgm_plan) if bgm_plan else None
        bgm_candidates_out = str(bgm_candidates) if bgm_candidates else None
        cards_out = str(cards) if cards else None
        preview_out = str(preview) if preview else None

    fcpxml_voiceover = Path(voiceover_out) if voiceover_out else None
    fcpxml_bgm = Path(bgm_out) if bgm_out else None

    tree, audio_plan = build_fcpxml(
        edl,
        name=project_name,
        width=args.width,
        height=args.height,
        fps=args.fps,
        voiceover=fcpxml_voiceover,
        bgm=fcpxml_bgm,
        voiceover_start=args.voiceover_start,
        bgm_start=args.bgm_start,
        voiceover_volume_db=args.voiceover_volume_db,
        bgm_volume_db=args.bgm_volume_db,
    )
    indent_xml(tree)
    tree.write(output, encoding="utf-8", xml_declaration=True)

    audio_plan_path = output.with_name("audio_import_plan.json")
    write_manifest(audio_plan_path, audio_plan)
    readme_path = output.with_name("JIANying_IMPORT_README.md")
    write_import_readme(
        readme_path,
        project_name=project_name,
        fcpxml_path=output,
        subtitles=Path(subtitles_out) if subtitles_out else None,
        voiceover=Path(voiceover_out) if voiceover_out else None,
        bgm=Path(bgm_out) if bgm_out else None,
        bgm_plan=Path(bgm_plan_out) if bgm_plan_out else None,
        bgm_candidates=Path(bgm_candidates_out) if bgm_candidates_out else None,
        cards=Path(cards_out) if cards_out else None,
        preview=Path(preview_out) if preview_out else None,
    )

    manifest = {
        "tool": "video-draft-studio export_fcpxml.py",
        "project": project_name,
        "fcpxml_path": str(output),
        "edl_path": str(edl_path),
        "package_dir": str(package_dir) if package_dir else None,
        "format": {"width": args.width, "height": args.height, "fps": args.fps},
        "ranges": len(edl.get("ranges") or []),
        "expected_duration_s": edl.get("total_duration_s"),
        "subtitles": subtitles_out,
        "voiceover": voiceover_out,
        "bgm": bgm_out,
        "bgm_plan": bgm_plan_out,
        "bgm_candidates": bgm_candidates_out,
        "cards": cards_out,
        "preview": preview_out,
        "audio_import_plan": str(audio_plan_path),
        "readme": str(readme_path),
        "import_note": "先在剪映导入 FCPXML 生成可编辑视频草稿，再通过字幕面板导入 SRT；旁白/BGM 如未随 FCPXML 进入轨道，按 audio_import_plan.json 手动放置。",
    }
    manifest_path = output.with_suffix(".manifest.json")
    write_manifest(manifest_path, manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
