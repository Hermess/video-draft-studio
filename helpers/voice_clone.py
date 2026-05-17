"""Create a Doubao voice clone from a local reference audio file.

The helper prepares a small mono WAV sample, uploads it to Doubao's voice clone
training endpoint, polls status, and optionally writes the resulting speaker id
back to the repo `.env`.

Usage:
    python helpers/voice_clone.py /path/to/reference.mp3 --start 60 --duration 60
    python helpers/voice_clone.py /path/to/reference.mp3 --speaker-id S_my_voice
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import requests


HOST = "https://openspeech.bytedance.com"
UPLOAD_PATH = "/api/v1/mega_tts/audio/upload"
STATUS_PATH = "/api/v1/mega_tts/status"
MAX_SAMPLE_BYTES = 10 * 1024 * 1024
REPO_ROOT = Path(__file__).resolve().parent.parent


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
    app_id = env.get("DOUBAO_VOICE_CLONE_APP_ID") or env.get("DOUBAO_ASR_APP_ID") or env.get("DOUBAO_APP_ID")
    token = env.get("DOUBAO_VOICE_CLONE_TOKEN") or env.get("DOUBAO_ASR_TOKEN") or env.get("DOUBAO_TOKEN")
    api_key = env.get("DOUBAO_VOICE_CLONE_API_KEY") or env.get("DOUBAO_TTS_API_KEY") or env.get("DOUBAO_API_KEY")
    if not app_id:
        sys.exit("DOUBAO_VOICE_CLONE_APP_ID not found in .env or environment")
    if not token and not api_key:
        sys.exit("DOUBAO_VOICE_CLONE_TOKEN or DOUBAO_VOICE_CLONE_API_KEY not found in .env or environment")
    return {
        "app_id": app_id,
        "token": token or "",
        "api_key": api_key or "",
        "resource_id": env.get("DOUBAO_VOICE_CLONE_RESOURCE_ID", "seed-icl-2.0"),
        "model_type": env.get("DOUBAO_VOICE_CLONE_MODEL_TYPE", "4"),
    }


def safe_stem(path: Path) -> str:
    stem = re.sub(r"[^A-Za-z0-9_]+", "_", path.stem)
    return stem.strip("_")[:48] or "voice"


def default_speaker_id(path: Path) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return f"S_video_use_{safe_stem(path)}_{stamp}"[:120]


def prepare_sample(source: Path, out_dir: Path, start: float, duration: float) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{safe_stem(source)}_voice_clone_{int(duration)}s.wav"
    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{start:.3f}",
        "-t", f"{duration:.3f}",
        "-i", str(source),
        "-vn",
        "-ac", "1",
        "-ar", "24000",
        "-c:a", "pcm_s16le",
        "-af", "highpass=f=80,lowpass=f=7600,loudnorm=I=-18:TP=-2:LRA=11",
        str(out),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if out.stat().st_size > MAX_SAMPLE_BYTES:
        raise RuntimeError(f"Prepared sample is too large: {out.stat().st_size} bytes")
    return out


def encode_audio(path: Path) -> dict[str, str]:
    data = path.read_bytes()
    if len(data) > MAX_SAMPLE_BYTES:
        raise RuntimeError(f"Audio sample exceeds 10MB limit: {len(data)} bytes")
    return {
        "audio_bytes": base64.b64encode(data).decode("utf-8"),
        "audio_format": path.suffix.lstrip(".").lower(),
    }


def headers(config: dict[str, str]) -> dict[str, str]:
    result = {
        "Content-Type": "application/json",
        "Resource-Id": config["resource_id"],
    }
    if config.get("api_key"):
        result["x-api-key"] = config["api_key"]
    else:
        result["Authorization"] = f"Bearer;{config['token']}"
    return result


def raise_for_provider_error(action: str, response: requests.Response) -> dict[str, Any]:
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{action} HTTP {response.status_code}: {response.text[:500]}") from exc
    if response.status_code != 200:
        raise RuntimeError(f"{action} HTTP {response.status_code}: {data}")
    base = data.get("BaseResp") if isinstance(data, dict) else None
    if isinstance(base, dict) and base.get("StatusCode") not in (None, 0):
        raise RuntimeError(f"{action} provider error: {data}")
    return data


def upload_voice(config: dict[str, str], audio: Path, speaker_id: str) -> dict[str, Any]:
    payload = {
        "appid": config["app_id"],
        "speaker_id": speaker_id,
        "audios": [encode_audio(audio)],
        "source": 2,
        "language": 0,
        "model_type": int(config["model_type"]),
    }
    response = requests.post(HOST + UPLOAD_PATH, headers=headers(config), json=payload, timeout=120)
    return raise_for_provider_error("upload voice clone", response)


def get_status(config: dict[str, str], speaker_id: str) -> dict[str, Any]:
    payload = {
        "appid": config["app_id"],
        "speaker_id": speaker_id,
    }
    response = requests.post(HOST + STATUS_PATH, headers=headers(config), json=payload, timeout=60)
    return raise_for_provider_error("voice clone status", response)


def poll_status(config: dict[str, str], speaker_id: str, timeout_seconds: int, interval: int) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = get_status(config, speaker_id)
        status = last.get("status")
        if status in (2, 4):
            return last
        if status == 3:
            raise RuntimeError(f"voice clone training failed: {last}")
        time.sleep(interval)
    return last


def update_env_speaker_id(speaker_id: str) -> None:
    path = REPO_ROOT / ".env"
    lines = path.read_text().splitlines() if path.exists() else []
    updated = False
    out: list[str] = []
    for line in lines:
        if line.startswith("DOUBAO_VOICE_CLONE_SPEAKER_ID="):
            out.append(f"DOUBAO_VOICE_CLONE_SPEAKER_ID={speaker_id}")
            updated = True
        else:
            out.append(line)
    if not updated:
        out.append(f"DOUBAO_VOICE_CLONE_SPEAKER_ID={speaker_id}")
    path.write_text("\n".join(out).rstrip() + "\n")
    path.chmod(0o600)


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a Doubao voice clone from a local audio file")
    parser.add_argument("audio", type=Path, help="Reference audio file")
    parser.add_argument("--speaker-id", default=None, help="Unique speaker id, usually starts with S_")
    parser.add_argument("--start", type=float, default=60.0, help="Start time for sample extraction in seconds")
    parser.add_argument("--duration", type=float, default=60.0, help="Sample duration in seconds")
    parser.add_argument("--out-dir", type=Path, default=None, help="Directory for prepared sample and result JSON")
    parser.add_argument("--poll-timeout", type=int, default=600, help="Seconds to wait for training")
    parser.add_argument("--poll-interval", type=int, default=10, help="Seconds between status checks")
    parser.add_argument("--write-env", action="store_true", help="Write successful speaker id into repo .env")
    args = parser.parse_args()

    source = args.audio.expanduser().resolve()
    if not source.exists():
        sys.exit(f"audio not found: {source}")
    out_dir = (args.out_dir or (source.parent / "edit" / "voice_clone")).resolve()
    speaker_id = args.speaker_id or default_speaker_id(source)
    config = load_config()

    print(f"preparing sample from {source.name}", flush=True)
    sample = prepare_sample(source, out_dir, args.start, args.duration)
    print(f"sample: {sample} ({sample.stat().st_size / 1024 / 1024:.2f} MB)", flush=True)
    print(f"speaker_id: {speaker_id}", flush=True)

    upload_data = upload_voice(config, sample, speaker_id)
    print("upload accepted", flush=True)

    status_data = poll_status(config, speaker_id, args.poll_timeout, args.poll_interval)
    status_file = out_dir / f"{speaker_id}_status.json"
    status_file.write_text(json.dumps({
        "speaker_id": speaker_id,
        "sample": str(sample),
        "upload": upload_data,
        "status": status_data,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"status: {status_data.get('status')} saved: {status_file}", flush=True)

    if status_data.get("status") in (2, 4) and args.write_env:
        update_env_speaker_id(speaker_id)
        print("speaker id written to .env", flush=True)


if __name__ == "__main__":
    main()
