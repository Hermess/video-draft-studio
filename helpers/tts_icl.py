"""Synthesize speech with Doubao ICL cloned voice TTS.

This endpoint uses an existing cloned voice id. It does not create/train a
voice clone; for that, use helpers/voice_clone.py once the account has training
license enabled.

Usage:
    python helpers/tts_icl.py --voice-id S_xxx --text "豆包语音" -o out.mp3
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import uuid
from pathlib import Path
from typing import Any

import requests


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "https://openspeech.bytedance.com/api/v1/tts"
DEFAULT_CLUSTER = "volcano_icl"


def load_env() -> dict[str, str]:
    values: dict[str, str] = {}
    for candidate in [REPO_ROOT / ".env", Path(".env")]:
        if not candidate.exists():
            continue
        for line in candidate.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    values.update({k: v for k, v in os.environ.items() if v})
    return values


def load_config() -> dict[str, str]:
    env = load_env()
    api_key = env.get("DOUBAO_TTS_API_KEY") or env.get("DOUBAO_VOICE_CLONE_API_KEY") or env.get("DOUBAO_API_KEY")
    if not api_key:
        sys.exit("DOUBAO_TTS_API_KEY not found in .env or environment")
    return {
        "api_key": api_key,
        "url": env.get("DOUBAO_ICL_TTS_URL", DEFAULT_URL),
        "cluster": env.get("DOUBAO_ICL_TTS_CLUSTER", DEFAULT_CLUSTER),
        "voice_id": env.get("DOUBAO_VOICE_CLONE_SPEAKER_ID") or env.get("DOUBAO_TTS_VOICE") or "",
    }


def parse_response(data: dict[str, Any]) -> bytes:
    code = data.get("code")
    success = code in (None, 0, 3000) and str(data.get("message", "")).lower() in ("", "success")
    if not success:
        raise RuntimeError(f"Doubao ICL TTS error: {data}")
    payload = data.get("data")
    if not payload:
        raise RuntimeError(f"Doubao ICL TTS returned no audio data: {data}")
    if isinstance(payload, str):
        return base64.b64decode(payload)
    if isinstance(payload, dict):
        for key in ("audio", "audio_data", "data"):
            value = payload.get(key)
            if isinstance(value, str) and value:
                return base64.b64decode(value)
    raise RuntimeError(f"Unrecognized Doubao ICL TTS response shape: {data}")


def synthesize(text: str, voice_id: str, output: Path, encoding: str, speed_ratio: float) -> None:
    config = load_config()
    voice = voice_id or config["voice_id"]
    if not voice:
        sys.exit("voice id missing: pass --voice-id or set DOUBAO_VOICE_CLONE_SPEAKER_ID")

    payload = {
        "app": {"cluster": config["cluster"]},
        "user": {"uid": "video-draft-studio"},
        "audio": {
            "voice_type": voice,
            "encoding": encoding,
            "speed_ratio": speed_ratio,
        },
        "request": {
            "reqid": uuid.uuid4().hex,
            "text": text,
            "operation": "query",
        },
    }
    headers = {
        "x-api-key": config["api_key"],
        "Content-Type": "application/json",
    }
    response = requests.post(config["url"], headers=headers, json=payload, timeout=120)
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Doubao ICL TTS HTTP {response.status_code}: {response.text[:500]}") from exc
    if response.status_code != 200:
        raise RuntimeError(f"Doubao ICL TTS HTTP {response.status_code}: {data}")

    audio = parse_response(data)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(audio)


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthesize speech with Doubao ICL cloned voice TTS")
    parser.add_argument("--text", required=True, help="Text to synthesize")
    parser.add_argument("--voice-id", default="", help="Cloned voice id, e.g. S_xxx")
    parser.add_argument("-o", "--output", type=Path, default=Path("doubao_icl_tts.mp3"))
    parser.add_argument("--encoding", default="mp3")
    parser.add_argument("--speed-ratio", type=float, default=1.0)
    args = parser.parse_args()

    synthesize(args.text, args.voice_id, args.output.resolve(), args.encoding, args.speed_ratio)
    print(f"saved: {args.output.resolve()}")


if __name__ == "__main__":
    main()
