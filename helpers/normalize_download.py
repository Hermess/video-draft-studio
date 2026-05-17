#!/usr/bin/env python3
"""Normalize downloaded media into an edit-safe MP4.

Use after yt-dlp or browser downloads. WebM/H.265/odd AAC variants often work in
players but fail later during concat or Jianying/FCPXML import. This helper
creates a stable H.264/AAC copy under `downloads/normalized/` by default.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def run(cmd: list[str]) -> None:
    try:
        subprocess.run(cmd, check=True)
    except FileNotFoundError as exc:
        raise SystemExit(f"{cmd[0]} is required on PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"Command failed: {' '.join(cmd)}") from exc


def probe(path: Path) -> dict:
    try:
        return json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-print_format",
                    "json",
                    "-show_streams",
                    "-show_format",
                    str(path),
                ],
                text=True,
            )
        )
    except FileNotFoundError as exc:
        raise SystemExit("ffprobe is required on PATH") from exc
    except subprocess.CalledProcessError as exc:
        raise SystemExit(f"ffprobe failed for {path}") from exc


def default_output(input_path: Path) -> Path:
    if input_path.parent.name == "downloads":
        out_dir = input_path.parent / "normalized"
    else:
        out_dir = input_path.parent / "downloads" / "normalized"
    return out_dir / f"{input_path.stem}.mp4"


def normalize(input_path: Path, output_path: Path, crf: int, fps: float | None) -> dict:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    vf_parts = ["format=yuv420p"]
    if fps:
        vf_parts.insert(0, f"fps={fps:g}")

    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-y",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a?",
        "-vf",
        ",".join(vf_parts),
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        str(crf),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        str(output_path),
    ]
    run(cmd)
    return {
        "tool": "video-draft-studio normalize_download.py",
        "input": str(input_path),
        "output": str(output_path),
        "crf": crf,
        "fps": fps,
        "before": probe(input_path),
        "after": probe(output_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize downloaded media to H.264/AAC MP4")
    parser.add_argument("file", type=Path, help="Downloaded media file")
    parser.add_argument("-o", "--output", type=Path, help="Output MP4 path")
    parser.add_argument("--crf", type=int, default=18, help="H.264 CRF, default 18")
    parser.add_argument("--fps", type=float, default=None, help="Optional fixed output FPS")
    parser.add_argument("--manifest", type=Path, help="Optional JSON manifest path")
    args = parser.parse_args()

    input_path = args.file.expanduser().resolve()
    if not input_path.exists():
        raise SystemExit(f"file not found: {input_path}")
    output_path = (args.output.expanduser().resolve() if args.output else default_output(input_path))

    manifest = normalize(input_path, output_path, args.crf, args.fps)
    manifest_path = args.manifest.expanduser().resolve() if args.manifest else output_path.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output_path), "manifest": str(manifest_path)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
