#!/usr/bin/env python3
"""Preflight check for video-draft-studio install/config state."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_TOOLS = ["ffmpeg", "ffprobe"]
OPTIONAL_TOOLS = {
    "yt-dlp": "download online video/audio sources",
    "node": "HyperFrames/Remotion animation slots",
    "npm": "HyperFrames/Remotion animation slots",
}
REQUIRED_PYTHON_MODULES = {
    "requests": "HTTP APIs",
    "websockets": "Doubao streaming ASR",
    "numpy": "audio/video analysis",
    "matplotlib": "timeline view waveform",
    "PIL": "timeline thumbnails and image helpers",
    "librosa": "BGM tempo/beat analysis",
}
OPTIONAL_PYTHON_MODULES = {
    "pyJianYingDraft": "legacy plaintext Jianying/CapCut draft export",
}

ASR_KEYS = ["DOUBAO_ASR_APP_ID", "DOUBAO_ASR_TOKEN", "DOUBAO_ASR_URL"]
TTS_KEYS = ["DOUBAO_TTS_API_KEY", "DOUBAO_TTS_VOICE"]
VOICE_CLONE_KEYS = ["DOUBAO_VOICE_CLONE_API_KEY", "DOUBAO_VOICE_CLONE_APP_ID", "DOUBAO_VOICE_CLONE_TOKEN"]


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for candidate in [REPO_ROOT / ".env", Path(".env")]:
        if not candidate.exists():
            continue
        for raw in candidate.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    values.update({k: v for k, v in os.environ.items() if v})
    return values


def module_ok(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def app_exists() -> bool:
    candidates = [
        Path("/Applications/剪映专业版.app"),
        Path("/Applications/VideoFusion-macOS.app"),
        Path("/Applications/CapCut.app"),
        Path.home() / "Applications/剪映专业版.app",
        Path.home() / "Applications/VideoFusion-macOS.app",
        Path.home() / "Applications/CapCut.app",
    ]
    if any(path.exists() for path in candidates):
        return True
    try:
        import subprocess

        found = subprocess.check_output(
            ["mdfind", 'kMDItemCFBundleIdentifier == "com.lemon.lvpro"'],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        return bool(found)
    except Exception:
        return False


def check() -> dict[str, Any]:
    env = load_env()
    required_tools = {tool: bool(shutil.which(tool)) for tool in REQUIRED_TOOLS}
    optional_tools = {tool: {"ok": bool(shutil.which(tool)), "use": use} for tool, use in OPTIONAL_TOOLS.items()}
    required_modules = {
        name: {"ok": module_ok(name), "use": use} for name, use in REQUIRED_PYTHON_MODULES.items()
    }
    optional_modules = {
        name: {"ok": module_ok(name), "use": use} for name, use in OPTIONAL_PYTHON_MODULES.items()
    }
    asr = {key: bool(env.get(key)) for key in ASR_KEYS}
    tts = {key: bool(env.get(key)) for key in TTS_KEYS}
    voice_clone = {key: bool(env.get(key)) for key in VOICE_CLONE_KEYS}
    voice_clone["DOUBAO_VOICE_CLONE_SPEAKER_ID"] = bool(env.get("DOUBAO_VOICE_CLONE_SPEAKER_ID"))
    return {
        "repo_root": str(REPO_ROOT),
        "required_tools": required_tools,
        "optional_tools": optional_tools,
        "required_python_modules": required_modules,
        "optional_python_modules": optional_modules,
        "doubao_asr_required": asr,
        "doubao_tts_optional": tts,
        "doubao_voice_clone_optional": voice_clone,
        "jianying_or_capcut_app_found": app_exists(),
    }


def print_human(report: dict[str, Any]) -> None:
    print("video-draft-studio install preflight")
    print(f"repo: {report['repo_root']}")
    print("")
    print("Required tools:")
    for tool, ok in report["required_tools"].items():
        print(f"  {'OK' if ok else 'MISSING'} {tool}")
    print("")
    print("Required Python modules:")
    for name, item in report["required_python_modules"].items():
        print(f"  {'OK' if item['ok'] else 'MISSING'} {name} - {item['use']}")
    print("")
    print("Required Doubao ASR keys:")
    for key, ok in report["doubao_asr_required"].items():
        print(f"  {'OK' if ok else 'MISSING'} {key}")
    print("")
    print("Optional tools/plugins:")
    print(f"  {'OK' if report['jianying_or_capcut_app_found'] else 'MISSING'} Jianying Pro / CapCut app")
    for tool, item in report["optional_tools"].items():
        print(f"  {'OK' if item['ok'] else 'OPTIONAL'} {tool} - {item['use']}")
    for name, item in report["optional_python_modules"].items():
        print(f"  {'OK' if item['ok'] else 'OPTIONAL'} {name} - {item['use']}")
    print("")
    print("Optional Doubao voice keys:")
    for key, ok in report["doubao_tts_optional"].items():
        print(f"  {'OK' if ok else 'OPTIONAL'} {key}")
    for key, ok in report["doubao_voice_clone_optional"].items():
        print(f"  {'OK' if ok else 'OPTIONAL'} {key}")


def has_required_failures(report: dict[str, Any]) -> bool:
    if not all(report["required_tools"].values()):
        return True
    if not all(item["ok"] for item in report["required_python_modules"].values()):
        return True
    if not all(report["doubao_asr_required"].values()):
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Check video-draft-studio install dependencies and Doubao config")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero when required items are missing")
    args = parser.parse_args()
    report = check()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_human(report)
    return 1 if args.strict and has_required_failures(report) else 0


if __name__ == "__main__":
    sys.exit(main())
