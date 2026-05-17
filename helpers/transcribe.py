"""Transcribe a video with Doubao speech recognition.

Extracts mono 16 kHz PCM audio via ffmpeg, streams it to Doubao ASR over
WebSocket, normalizes the response into the transcript schema used by the rest
of video-draft-studio, and writes:

    <edit_dir>/transcripts/<video_stem>.json

The normalized JSON keeps a top-level `words` array compatible with
pack_transcripts.py, timeline_view.py, and render.py:

    {"type": "word", "text": "...", "start": 1.23, "end": 1.56,
     "speaker_id": "speaker_0"}
    {"type": "spacing", "text": " ", "start": 1.56, "end": 2.20}

Cached: if the output file already exists, the upload is skipped.

Usage:
    python helpers/transcribe.py <video_path>
    python helpers/transcribe.py <video_path> --edit-dir /custom/edit
    python helpers/transcribe.py <video_path> --language zh
    python helpers/transcribe.py <video_path> --num-speakers 2
"""

from __future__ import annotations

import argparse
import asyncio
import math
import gzip
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DEFAULT_DOUBAO_ASR_URL = "wss://openspeech.bytedance.com/api/v3/sauc/bigmodel"
DEFAULT_DOUBAO_RESOURCE_ID = "volc.bigasr.sauc.duration"
DEFAULT_DOUBAO_MODEL = "bigmodel"
SAMPLE_RATE = 16000
SAMPLE_WIDTH_BYTES = 2
CHANNELS = 1
DEFAULT_MAX_SEGMENT_SEC = 240.0
DEFAULT_MIN_SEGMENT_SEC = 45.0
DEFAULT_SILENCE_THRESHOLD_DB = -42.0
DEFAULT_MIN_SILENCE_MS = 500
DEFAULT_SEGMENT_OVERLAP_SEC = 0.35
DEFAULT_ASR_RETRIES = 2

CONTENT_TYPE_PRESETS: dict[str, dict[str, float]] = {
    # Clean narration / training / screen-recorded talks.
    "speech": {
        "silence_threshold_db": DEFAULT_SILENCE_THRESHOLD_DB,
        "min_segment_sec": DEFAULT_MIN_SEGMENT_SEC,
        "min_silence_ms": float(DEFAULT_MIN_SILENCE_MS),
    },
    # Faster turns; shorter pauses are meaningful boundaries.
    "interview": {
        "silence_threshold_db": -40.0,
        "min_segment_sec": 35.0,
        "min_silence_ms": 350.0,
    },
    # Scenic / room tone / sparse voice; avoid over-splitting.
    "ambient": {
        "silence_threshold_db": -48.0,
        "min_segment_sec": 60.0,
        "min_silence_ms": 800.0,
    },
    # On-location recordings where background noise raises the floor.
    "noisy": {
        "silence_threshold_db": -35.0,
        "min_segment_sec": 30.0,
        "min_silence_ms": 650.0,
    },
}


def load_env() -> dict[str, str]:
    """Load repo/cwd .env plus process env. Process env wins."""
    values: dict[str, str] = {}
    for candidate in [Path(__file__).resolve().parent.parent / ".env", Path(".env")]:
        if not candidate.exists():
            continue
        for line in candidate.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    values.update({k: v for k, v in os.environ.items() if v})
    return values


def load_doubao_config() -> dict[str, str]:
    env = load_env()
    app_id = env.get("DOUBAO_ASR_APP_ID") or env.get("DOUBAO_APP_ID") or ""
    token = env.get("DOUBAO_ASR_TOKEN") or env.get("DOUBAO_TOKEN") or ""
    if not app_id:
        sys.exit("DOUBAO_ASR_APP_ID not found in .env or environment")
    if not token:
        sys.exit("DOUBAO_ASR_TOKEN not found in .env or environment")
    return {
        "url": env.get("DOUBAO_ASR_URL", DEFAULT_DOUBAO_ASR_URL),
        "app_id": app_id,
        "token": token,
        "resource_id": env.get("DOUBAO_ASR_RESOURCE_ID", DEFAULT_DOUBAO_RESOURCE_ID),
        "model": env.get("DOUBAO_ASR_MODEL", DEFAULT_DOUBAO_MODEL),
    }


def extract_audio_pcm(video_path: Path, dest: Path) -> None:
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-ac", str(CHANNELS), "-ar", str(SAMPLE_RATE),
        "-f", "s16le", "-acodec", "pcm_s16le",
        str(dest),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def audio_duration_seconds(pcm_path: Path) -> float:
    byte_count = pcm_path.stat().st_size
    bytes_per_second = SAMPLE_RATE * SAMPLE_WIDTH_BYTES * CHANNELS
    return byte_count / bytes_per_second


# -------- Long-audio segmentation ------------------------------------------


@dataclass(frozen=True)
class AudioSegment:
    index: int
    start: float
    end: float
    source_start: float
    source_end: float
    split_reason: str

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def source_duration(self) -> float:
        return self.source_end - self.source_start


def _rms_dbfs(chunk: bytes) -> float:
    usable = len(chunk) - (len(chunk) % SAMPLE_WIDTH_BYTES)
    if usable <= 0:
        return -120.0

    samples = array("h")
    samples.frombytes(chunk[:usable])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        return -120.0

    mean_square = sum(sample * sample for sample in samples) / len(samples)
    if mean_square <= 0:
        return -120.0
    rms = math.sqrt(mean_square)
    return 20.0 * math.log10(max(rms, 1.0) / 32768.0)


def detect_silences_pcm(
    pcm_path: Path,
    threshold_db: float = DEFAULT_SILENCE_THRESHOLD_DB,
    min_silence_ms: int = DEFAULT_MIN_SILENCE_MS,
    window_ms: int = 100,
) -> list[tuple[float, float]]:
    """Return silent ranges in seconds from raw mono PCM."""
    bytes_per_second = SAMPLE_RATE * SAMPLE_WIDTH_BYTES * CHANNELS
    bytes_per_window = max(
        SAMPLE_WIDTH_BYTES,
        int(bytes_per_second * (window_ms / 1000.0)),
    )
    bytes_per_window -= bytes_per_window % SAMPLE_WIDTH_BYTES

    silences: list[tuple[float, float]] = []
    silence_start: float | None = None
    current_byte = 0

    with open(pcm_path, "rb") as f:
        while True:
            chunk = f.read(bytes_per_window)
            if not chunk:
                break

            start = current_byte / bytes_per_second
            current_byte += len(chunk)
            end = current_byte / bytes_per_second
            is_silent = _rms_dbfs(chunk) <= threshold_db

            if is_silent and silence_start is None:
                silence_start = start
            elif not is_silent and silence_start is not None:
                if (start - silence_start) * 1000 >= min_silence_ms:
                    silences.append((round(silence_start, 3), round(start, 3)))
                silence_start = None

    if silence_start is not None:
        end = current_byte / bytes_per_second
        if (end - silence_start) * 1000 >= min_silence_ms:
            silences.append((round(silence_start, 3), round(end, 3)))

    return silences


def _align_byte_offset(value: int) -> int:
    return value - (value % SAMPLE_WIDTH_BYTES)


def write_pcm_slice(src: Path, dest: Path, start: float, end: float) -> None:
    bytes_per_second = SAMPLE_RATE * SAMPLE_WIDTH_BYTES * CHANNELS
    start_byte = _align_byte_offset(max(0, int(start * bytes_per_second)))
    end_byte = _align_byte_offset(max(start_byte, int(end * bytes_per_second)))
    remaining = end_byte - start_byte

    with open(src, "rb") as f_in, open(dest, "wb") as f_out:
        f_in.seek(start_byte)
        while remaining > 0:
            chunk = f_in.read(min(1024 * 1024, remaining))
            if not chunk:
                break
            f_out.write(chunk)
            remaining -= len(chunk)


def plan_audio_segments(
    duration: float,
    silences: list[tuple[float, float]],
    max_segment_sec: float = DEFAULT_MAX_SEGMENT_SEC,
    min_segment_sec: float = DEFAULT_MIN_SEGMENT_SEC,
    overlap_sec: float = DEFAULT_SEGMENT_OVERLAP_SEC,
) -> list[AudioSegment]:
    if duration <= 0:
        return []
    if max_segment_sec <= 0:
        raise ValueError("--max-segment-sec must be positive")
    if min_segment_sec < 0:
        raise ValueError("--min-segment-sec cannot be negative")
    if min_segment_sec >= max_segment_sec:
        min_segment_sec = max(0.0, max_segment_sec * 0.4)

    boundaries = [0.0]
    split_reasons: list[str] = []
    cursor = 0.0

    while duration - cursor > max_segment_sec:
        target = min(duration, cursor + max_segment_sec)
        earliest = cursor + min_segment_sec
        candidates: list[tuple[float, float, float, float]] = []
        for silence_start, silence_end in silences:
            midpoint = (silence_start + silence_end) / 2.0
            if earliest <= midpoint <= target:
                # Prefer silences closest to the maximum segment length, then
                # longer silences when the timing tie is nearly identical.
                candidates.append((
                    abs(target - midpoint),
                    -(silence_end - silence_start),
                    midpoint,
                    silence_start,
                ))

        if candidates:
            _, _, boundary, silence_start = min(candidates)
            reason = f"silence@{silence_start:.2f}s"
        else:
            boundary = target
            reason = "hard-max"

        boundary = round(boundary, 3)
        if boundary <= cursor + 0.001:
            break
        boundaries.append(boundary)
        split_reasons.append(reason)
        cursor = boundary

    boundaries.append(round(duration, 3))

    segments: list[AudioSegment] = []
    for idx, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
        if end <= start:
            continue
        reason = split_reasons[idx] if idx < len(split_reasons) else "tail"
        segments.append(AudioSegment(
            index=len(segments),
            start=round(start, 3),
            end=round(end, 3),
            source_start=round(max(0.0, start - overlap_sec), 3),
            source_end=round(min(duration, end + overlap_sec), 3),
            split_reason=reason,
        ))

    return segments


# -------- Doubao binary protocol -------------------------------------------


CLIENT_FULL_REQUEST = 0x1
CLIENT_AUDIO_ONLY_REQUEST = 0x2
SERVER_FULL_RESPONSE = 0x9
SERVER_ERROR_RESPONSE = 0xF

NO_SEQUENCE = 0x0
POS_SEQUENCE = 0x1
NEG_SEQUENCE = 0x2
NEG_WITH_SEQUENCE = 0x3

SERIALIZATION_NONE = 0x0
SERIALIZATION_JSON = 0x1

COMPRESSION_NONE = 0x0
COMPRESSION_GZIP = 0x1


def build_packet(
    message_type: int,
    flags: int,
    payload: bytes,
    serialization: int,
    compression: int,
    sequence: int | None = None,
) -> bytes:
    if compression == COMPRESSION_GZIP:
        payload = gzip.compress(payload)
    header = bytes([
        (0x1 << 4) | 0x1,
        (message_type << 4) | flags,
        (serialization << 4) | compression,
        0x00,
    ])
    body = b""
    if flags & POS_SEQUENCE:
        if sequence is None:
            raise ValueError("sequence is required for sequenced Doubao packets")
        body += int(sequence).to_bytes(4, "big", signed=True)
    return header + body + len(payload).to_bytes(4, "big", signed=False) + payload


def parse_response(data: bytes) -> dict[str, Any]:
    if len(data) < 4:
        return {"message_type": None, "payload": None, "raw": data.hex()}

    header_size = (data[0] & 0x0F) * 4
    message_type = data[1] >> 4
    flags = data[1] & 0x0F
    serialization = data[2] >> 4
    compression = data[2] & 0x0F
    offset = header_size

    payload = b""
    sequence: int | None = None
    error_code: int | None = None

    if message_type == SERVER_ERROR_RESPONSE:
        if len(data) >= offset + 8:
            error_code = int.from_bytes(data[offset:offset + 4], "big", signed=False)
            payload_size = int.from_bytes(data[offset + 4:offset + 8], "big", signed=False)
            payload = data[offset + 8:offset + 8 + payload_size]
    else:
        remaining = len(data) - offset
        if flags & POS_SEQUENCE and remaining >= 8:
            sequence = int.from_bytes(data[offset:offset + 4], "big", signed=True)
            offset += 4
            remaining -= 4
        if remaining >= 4:
            first = int.from_bytes(data[offset:offset + 4], "big", signed=False)
            # Most Doubao full responses are [payload_size][payload]. Some
            # protocol variants include [sequence][payload_size][payload].
            if first <= remaining - 4:
                payload_size = first
                payload = data[offset + 4:offset + 4 + payload_size]
            elif remaining >= 8:
                sequence = int.from_bytes(data[offset:offset + 4], "big", signed=True)
                payload_size = int.from_bytes(data[offset + 4:offset + 8], "big", signed=False)
                payload = data[offset + 8:offset + 8 + payload_size]

    if payload and compression == COMPRESSION_GZIP:
        payload = gzip.decompress(payload)

    decoded: Any = payload
    if payload and serialization == SERIALIZATION_JSON:
        try:
            decoded = json.loads(payload.decode("utf-8"))
        except json.JSONDecodeError:
            decoded = payload.decode("utf-8", errors="replace")
    elif payload:
        try:
            decoded = payload.decode("utf-8")
        except UnicodeDecodeError:
            decoded = payload.hex()

    return {
        "message_type": message_type,
        "flags": flags,
        "sequence": sequence,
        "error_code": error_code,
        "payload": decoded,
    }


async def _connect(url: str, headers: dict[str, str]):
    try:
        import websockets
    except ImportError as exc:
        raise RuntimeError(
            "Missing dependency: websockets. Install with `pip install websockets` "
            "or `uv sync` after updating pyproject.toml."
        ) from exc

    try:
        return websockets.connect(url, additional_headers=headers, max_size=None)
    except TypeError:
        return websockets.connect(url, extra_headers=headers, max_size=None)


async def drain_responses(ws: Any, timeout: float = 0.02) -> list[dict[str, Any]]:
    responses: list[dict[str, Any]] = []
    while True:
        try:
            msg = await asyncio.wait_for(ws.recv(), timeout=timeout)
        except asyncio.TimeoutError:
            break
        except Exception as exc:
            if "ConnectionClosed" in exc.__class__.__name__:
                break
            raise
        responses.append(parse_response(msg))
    return responses


def build_request_payload(
    model: str,
    language: str | None,
    num_speakers: int | None,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "reqid": str(uuid.uuid4()),
        "model_name": model,
        "enable_itn": True,
        "enable_punc": True,
        "enable_ddc": True,
        "show_utterances": True,
    }
    if language:
        request["language"] = language
    if num_speakers:
        request["num_speakers"] = num_speakers

    return {
        "user": {"uid": "video-draft-studio"},
        "audio": {
            "format": "pcm",
            "codec": "raw",
            "rate": SAMPLE_RATE,
            "bits": SAMPLE_WIDTH_BYTES * 8,
            "channel": CHANNELS,
        },
        "request": request,
    }


async def call_doubao_asr_async(
    pcm_path: Path,
    config: dict[str, str],
    language: str | None = None,
    num_speakers: int | None = None,
    chunk_ms: int = 200,
) -> dict[str, Any]:
    request_id = str(uuid.uuid4())
    headers = {
        "X-Api-App-Key": config["app_id"],
        "X-Api-Access-Key": config["token"],
        "X-Api-Resource-Id": config["resource_id"],
        "X-Api-Request-Id": request_id,
    }

    chunk_bytes = max(
        1,
        int(SAMPLE_RATE * SAMPLE_WIDTH_BYTES * CHANNELS * (chunk_ms / 1000.0)),
    )
    responses: list[dict[str, Any]] = []

    async with await _connect(config["url"], headers) as ws:
        request_payload = build_request_payload(config["model"], language, num_speakers)
        await ws.send(build_packet(
            CLIENT_FULL_REQUEST,
            POS_SEQUENCE,
            json.dumps(request_payload, ensure_ascii=False).encode("utf-8"),
            SERIALIZATION_JSON,
            COMPRESSION_GZIP,
            sequence=1,
        ))
        responses.extend(await drain_responses(ws, timeout=0.05))

        with open(pcm_path, "rb") as f:
            sequence = 2
            while True:
                chunk = f.read(chunk_bytes)
                if not chunk:
                    break
                next_byte = f.peek(1)[:1] if hasattr(f, "peek") else b""
                flags = NEG_WITH_SEQUENCE if not next_byte else POS_SEQUENCE
                await ws.send(build_packet(
                    CLIENT_AUDIO_ONLY_REQUEST,
                    flags,
                    chunk,
                    SERIALIZATION_NONE,
                    COMPRESSION_GZIP,
                    sequence=-sequence if flags == NEG_WITH_SEQUENCE else sequence,
                ))
                sequence += 1
                responses.extend(await drain_responses(ws, timeout=0.01))

        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=3)
            except asyncio.TimeoutError:
                if any(response_result(r.get("payload")) for r in responses):
                    break
                continue
            except Exception as exc:
                if "ConnectionClosed" in exc.__class__.__name__:
                    break
                raise
            responses.append(parse_response(msg))

    for r in responses:
        if r["message_type"] == SERVER_ERROR_RESPONSE:
            raise RuntimeError(f"Doubao ASR error {r.get('error_code')}: {r.get('payload')}")

    result_payload = None
    for r in reversed(responses):
        payload = r.get("payload")
        if response_result(payload):
            result_payload = payload
            break

    if result_payload is None:
        raise RuntimeError(f"Doubao ASR returned no final result. Responses: {responses[-3:]}")

    return {
        "provider": "doubao",
        "model": config["model"],
        "raw": result_payload,
    }


def response_result(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return None
    if payload.get("result"):
        return payload["result"]
    if payload.get("text") or payload.get("utterances"):
        return payload
    return None


def call_doubao_asr(
    pcm_path: Path,
    config: dict[str, str],
    language: str | None = None,
    num_speakers: int | None = None,
    chunk_ms: int = 200,
) -> dict[str, Any]:
    return asyncio.run(call_doubao_asr_async(
        pcm_path=pcm_path,
        config=config,
        language=language,
        num_speakers=num_speakers,
        chunk_ms=chunk_ms,
    ))


# -------- Normalization -----------------------------------------------------


def _collect_utterances(raw_result: Any) -> tuple[str, list[dict[str, Any]]]:
    result = response_result(raw_result.get("raw")) or raw_result.get("raw") or {}
    if isinstance(result, dict) and isinstance(result.get("result"), dict):
        result = result["result"]
    if not isinstance(result, dict):
        return "", []
    text = str(result.get("text") or "")
    utterances = result.get("utterances") or result.get("utterance") or []
    if isinstance(utterances, dict):
        utterances = [utterances]
    return text, [u for u in utterances if isinstance(u, dict)]


def _raw_time(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_doubao_response(
    raw_result: dict[str, Any],
    audio_duration: float,
    language: str | None,
) -> dict[str, Any]:
    full_text, utterances = _collect_utterances(raw_result)
    raw_word_items: list[dict[str, Any]] = []

    for u_idx, utt in enumerate(utterances):
        speaker = utt.get("speaker_id") or utt.get("speaker") or utt.get("additions", {}).get("speaker")
        speaker_id = f"speaker_{speaker}" if speaker is not None and not str(speaker).startswith("speaker_") else speaker
        speaker_id = speaker_id or "speaker_0"

        words = utt.get("words") or []
        if isinstance(words, list) and words:
            for w in words:
                if not isinstance(w, dict):
                    continue
                text = w.get("text") or w.get("word") or w.get("content") or ""
                start = _raw_time(w.get("start_time", w.get("start", w.get("begin_time"))))
                end = _raw_time(w.get("end_time", w.get("end", w.get("stop_time"))))
                if str(text).strip() and start is not None and end is not None:
                    raw_word_items.append({
                        "type": "word",
                        "text": str(text).strip(),
                        "start_raw": start,
                        "end_raw": end,
                        "speaker_id": str(speaker_id),
                    })
        else:
            text = utt.get("text") or ""
            start = _raw_time(utt.get("start_time", utt.get("start", utt.get("begin_time"))))
            end = _raw_time(utt.get("end_time", utt.get("end", utt.get("stop_time"))))
            if str(text).strip() and start is not None and end is not None:
                raw_word_items.append({
                    "type": "word",
                    "text": str(text).strip(),
                    "start_raw": start,
                    "end_raw": end,
                    "speaker_id": str(speaker_id),
                })

    if not raw_word_items and full_text:
        raw_word_items.append({
            "type": "word",
            "text": full_text,
            "start_raw": 0.0,
            "end_raw": audio_duration,
            "speaker_id": "speaker_0",
        })

    max_end = max((w["end_raw"] for w in raw_word_items), default=0.0)
    scale = 0.001 if audio_duration and max_end > audio_duration * 1.5 else 1.0

    normalized_words: list[dict[str, Any]] = []
    for w in sorted(raw_word_items, key=lambda x: (x["start_raw"], x["end_raw"])):
        start = max(0.0, round(w["start_raw"] * scale, 3))
        end = max(0.0, round(w["end_raw"] * scale, 3))
        if end <= start:
            end = round(start + 0.05, 3)
        if normalized_words:
            prev = normalized_words[-1]
            prev_end = float(prev.get("end", 0.0))
            if start - prev_end > 0.03:
                normalized_words.append({
                    "type": "spacing",
                    "text": " ",
                    "start": round(prev_end, 3),
                    "end": round(start, 3),
                })
        normalized_words.append({
            "type": "word",
            "text": w["text"],
            "start": start,
            "end": end,
            "speaker_id": w["speaker_id"],
        })

    return {
        "provider": "doubao",
        "model": raw_result.get("model"),
        "language_code": language,
        "duration": round(audio_duration, 3),
        "text": full_text or "".join(w.get("text", "") for w in normalized_words if w.get("type") == "word"),
        "words": normalized_words,
        "raw": raw_result.get("raw"),
    }


def call_doubao_asr_with_retries(
    pcm_path: Path,
    config: dict[str, str],
    language: str | None,
    num_speakers: int | None,
    chunk_ms: int,
    retries: int,
    label: str,
    verbose: bool,
) -> dict[str, Any]:
    attempts = max(1, retries + 1)
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            if verbose and attempt > 1:
                print(f"    retrying {label} (attempt {attempt}/{attempts})", flush=True)
            return call_doubao_asr(
                pcm_path=pcm_path,
                config=config,
                language=language,
                num_speakers=num_speakers,
                chunk_ms=chunk_ms,
            )
        except Exception as exc:
            last_error = exc
            if attempt >= attempts:
                break
            time.sleep(min(8.0, 1.5 * attempt))

    raise RuntimeError(f"{label} failed after {attempts} attempts: {last_error}") from last_error


def _offset_segment_words(
    payload: dict[str, Any],
    segment: AudioSegment,
    is_last: bool,
) -> list[dict[str, Any]]:
    words: list[dict[str, Any]] = []
    include_end = segment.end + (0.001 if is_last else 0.0)

    for item in payload.get("words", []):
        if item.get("type") != "word":
            continue
        try:
            start = float(item["start"]) + segment.source_start
            end = float(item["end"]) + segment.source_start
        except (KeyError, TypeError, ValueError):
            continue

        midpoint = (start + end) / 2.0
        if midpoint < segment.start or midpoint >= include_end:
            continue

        if end <= start:
            end = start + 0.05
        copied = {
            "type": "word",
            "text": str(item.get("text", "")),
            "start": round(max(0.0, start), 3),
            "end": round(max(0.0, end), 3),
            "speaker_id": str(item.get("speaker_id") or "speaker_0"),
        }
        if copied["text"].strip():
            words.append(copied)

    return words


def _with_spacing(words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    spaced: list[dict[str, Any]] = []
    for word in sorted(words, key=lambda item: (float(item["start"]), float(item["end"]))):
        start = float(word["start"])
        end = float(word["end"])
        if spaced:
            prev = spaced[-1]
            prev_end = float(prev.get("end", 0.0))
            if start - prev_end > 0.03:
                spaced.append({
                    "type": "spacing",
                    "text": " ",
                    "start": round(prev_end, 3),
                    "end": round(start, 3),
                })
        word["start"] = round(start, 3)
        word["end"] = round(max(end, start + 0.01), 3)
        spaced.append(word)
    return spaced


def merge_segment_payloads(
    segment_payloads: list[tuple[AudioSegment, dict[str, Any]]],
    duration: float,
    language: str | None,
    model: str | None,
    silences: list[tuple[float, float]],
    strategy: dict[str, Any],
) -> dict[str, Any]:
    merged_words: list[dict[str, Any]] = []
    segment_meta: list[dict[str, Any]] = []

    for idx, (segment, payload) in enumerate(segment_payloads):
        segment_words = _offset_segment_words(
            payload,
            segment,
            is_last=idx == len(segment_payloads) - 1,
        )
        merged_words.extend(segment_words)
        segment_meta.append({
            "index": segment.index,
            "start": segment.start,
            "end": segment.end,
            "duration": round(segment.duration, 3),
            "source_start": segment.source_start,
            "source_end": segment.source_end,
            "source_duration": round(segment.source_duration, 3),
            "split_reason": segment.split_reason,
            "word_count": len(segment_words),
            "text": payload.get("text", ""),
        })

    words_with_spacing = _with_spacing(merged_words)
    text = "".join(
        w.get("text", "")
        for w in words_with_spacing
        if w.get("type") == "word"
    )

    return {
        "provider": "doubao",
        "model": model,
        "language_code": language,
        "duration": round(duration, 3),
        "text": text,
        "words": words_with_spacing,
        "asr_strategy": {
            **strategy,
            "mode": "segmented",
            "segment_count": len(segment_meta),
            "detected_silence_count": len(silences),
        },
        "asr_segments": segment_meta,
        "raw": {
            "segmented": True,
            "segment_count": len(segment_meta),
            "segments": segment_meta,
        },
    }


def transcribe_segmented_audio(
    audio: Path,
    duration: float,
    config: dict[str, str],
    language: str | None,
    num_speakers: int | None,
    chunk_ms: int,
    max_segment_sec: float,
    min_segment_sec: float,
    silence_threshold_db: float,
    min_silence_ms: int,
    segment_overlap_sec: float,
    retries: int,
    content_type: str,
    verbose: bool,
    tmp_dir: Path,
) -> dict[str, Any]:
    silences = detect_silences_pcm(
        audio,
        threshold_db=silence_threshold_db,
        min_silence_ms=min_silence_ms,
    )
    segments = plan_audio_segments(
        duration=duration,
        silences=silences,
        max_segment_sec=max_segment_sec,
        min_segment_sec=min_segment_sec,
        overlap_sec=segment_overlap_sec,
    )
    if not segments:
        return {
            "provider": "doubao",
            "model": config["model"],
            "language_code": language,
            "duration": round(duration, 3),
            "text": "",
            "words": [],
            "asr_strategy": {"mode": "empty"},
            "raw": {"segmented": True, "segment_count": 0},
        }

    if verbose:
        print(
            f"  detected {len(silences)} silence windows; ASR split into {len(segments)} segments",
            flush=True,
        )

    segment_payloads: list[tuple[AudioSegment, dict[str, Any]]] = []
    for segment in segments:
        part = tmp_dir / f"segment_{segment.index:03d}.pcm"
        write_pcm_slice(audio, part, segment.source_start, segment.source_end)
        part_duration = audio_duration_seconds(part)
        if verbose:
            print(
                "    "
                f"[{segment.index + 1}/{len(segments)}] "
                f"{segment.start:.1f}-{segment.end:.1f}s "
                f"(source {segment.source_start:.1f}-{segment.source_end:.1f}s, "
                f"{part_duration:.1f}s, {segment.split_reason})",
                flush=True,
            )

        raw_payload = call_doubao_asr_with_retries(
            pcm_path=part,
            config=config,
            language=language,
            num_speakers=num_speakers,
            chunk_ms=chunk_ms,
            retries=retries,
            label=f"segment {segment.index + 1}/{len(segments)}",
            verbose=verbose,
        )
        segment_payloads.append((
            segment,
            normalize_doubao_response(raw_payload, part_duration, language),
        ))

    return merge_segment_payloads(
        segment_payloads=segment_payloads,
        duration=duration,
        language=language,
        model=config["model"],
        silences=silences,
        strategy={
            "max_segment_sec": max_segment_sec,
            "min_segment_sec": min_segment_sec,
            "silence_threshold_db": silence_threshold_db,
            "min_silence_ms": min_silence_ms,
            "segment_overlap_sec": segment_overlap_sec,
            "retries": retries,
            "content_type": content_type,
        },
    )


def transcribe_one(
    video: Path,
    edit_dir: Path,
    language: str | None = None,
    num_speakers: int | None = None,
    verbose: bool = True,
    force: bool = False,
    chunk_ms: int = 200,
    max_segment_sec: float = DEFAULT_MAX_SEGMENT_SEC,
    min_segment_sec: float = DEFAULT_MIN_SEGMENT_SEC,
    silence_threshold_db: float = DEFAULT_SILENCE_THRESHOLD_DB,
    min_silence_ms: int = DEFAULT_MIN_SILENCE_MS,
    retries: int = DEFAULT_ASR_RETRIES,
    segment_overlap_sec: float = DEFAULT_SEGMENT_OVERLAP_SEC,
    no_segment: bool = False,
    content_type: str = "speech",
) -> Path:
    """Transcribe a single video. Returns path to normalized transcript JSON."""
    transcripts_dir = edit_dir / "transcripts"
    transcripts_dir.mkdir(parents=True, exist_ok=True)
    out_path = transcripts_dir / f"{video.stem}.json"

    if out_path.exists() and not force:
        if verbose:
            print(f"cached: {out_path.name}")
        return out_path

    config = load_doubao_config()
    if verbose:
        print(f"  extracting PCM audio from {video.name}", flush=True)

    t0 = time.time()
    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / f"{video.stem}.pcm"
        extract_audio_pcm(video, audio)
        size_mb = audio.stat().st_size / (1024 * 1024)
        duration = audio_duration_seconds(audio)
        if verbose:
            print(f"  prepared {video.stem}.pcm ({size_mb:.1f} MB, {duration:.1f}s)", flush=True)
        should_segment = (not no_segment) and duration > max_segment_sec
        if should_segment:
            payload = transcribe_segmented_audio(
                audio=audio,
                duration=duration,
                config=config,
                language=language,
                num_speakers=num_speakers,
                chunk_ms=chunk_ms,
                max_segment_sec=max_segment_sec,
                min_segment_sec=min_segment_sec,
                silence_threshold_db=silence_threshold_db,
                min_silence_ms=min_silence_ms,
                segment_overlap_sec=segment_overlap_sec,
                retries=retries,
                content_type=content_type,
                verbose=verbose,
                tmp_dir=Path(tmp),
            )
        else:
            if verbose:
                mode = "one-shot forced" if no_segment else "one-shot"
                print(f"  streaming {duration:.1f}s to Doubao ({mode})", flush=True)
            raw_payload = call_doubao_asr_with_retries(
                pcm_path=audio,
                config=config,
                language=language,
                num_speakers=num_speakers,
                chunk_ms=chunk_ms,
                retries=retries,
                label="full audio",
                verbose=verbose,
            )
            payload = normalize_doubao_response(raw_payload, duration, language)
            payload["asr_strategy"] = {
                "mode": "one-shot",
                "max_segment_sec": max_segment_sec,
                "retries": retries,
                "no_segment": no_segment,
                "content_type": content_type,
            }

    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    dt = time.time() - t0

    if verbose:
        kb = out_path.stat().st_size / 1024
        print(f"  saved: {out_path.name} ({kb:.1f} KB) in {dt:.1f}s")
        print(f"    words: {sum(1 for w in payload.get('words', []) if w.get('type') == 'word')}")

    return out_path


def main() -> None:
    ap = argparse.ArgumentParser(description="Transcribe a video with Doubao ASR")
    ap.add_argument("video", type=Path, help="Path to video file")
    ap.add_argument(
        "--edit-dir",
        type=Path,
        default=None,
        help="Edit output directory (default: <video_parent>/edit)",
    )
    ap.add_argument(
        "--language",
        type=str,
        default=None,
        help="Optional language code, e.g. zh. Omit to auto-detect.",
    )
    ap.add_argument(
        "--num-speakers",
        type=int,
        default=None,
        help="Optional number of speakers when known.",
    )
    ap.add_argument(
        "--force",
        action="store_true",
        help="Re-transcribe even if the cached transcript already exists.",
    )
    ap.add_argument(
        "--chunk-ms",
        type=int,
        default=200,
        help="PCM audio chunk size in milliseconds for WebSocket streaming.",
    )
    ap.add_argument(
        "--max-segment-sec",
        type=float,
        default=DEFAULT_MAX_SEGMENT_SEC,
        help="Auto-split audio longer than this many seconds before ASR.",
    )
    ap.add_argument(
        "--content-type",
        choices=sorted(CONTENT_TYPE_PRESETS),
        default="speech",
        help="Preset for silence splitting: speech, interview, ambient, or noisy.",
    )
    ap.add_argument(
        "--min-segment-sec",
        type=float,
        default=None,
        help="Override preset: do not split before this segment length unless it is the tail.",
    )
    ap.add_argument(
        "--silence-threshold-db",
        type=float,
        default=None,
        help="Override preset: dBFS threshold used for local silence detection.",
    )
    ap.add_argument(
        "--min-silence-ms",
        type=int,
        default=None,
        help="Override preset: minimum silent window, in milliseconds, eligible for a split.",
    )
    ap.add_argument(
        "--segment-overlap-sec",
        type=float,
        default=DEFAULT_SEGMENT_OVERLAP_SEC,
        help="Audio context overlap added around each ASR segment.",
    )
    ap.add_argument(
        "--retry",
        type=int,
        default=DEFAULT_ASR_RETRIES,
        help="Retries per full audio/segment after transient ASR failure.",
    )
    ap.add_argument(
        "--no-segment",
        action="store_true",
        help="Disable automatic long-audio segmentation.",
    )
    args = ap.parse_args()

    video = args.video.resolve()
    if not video.exists():
        sys.exit(f"video not found: {video}")

    edit_dir = (args.edit_dir or (video.parent / "edit")).resolve()
    split_preset = CONTENT_TYPE_PRESETS[args.content_type]
    min_segment_sec = (
        float(args.min_segment_sec)
        if args.min_segment_sec is not None
        else split_preset["min_segment_sec"]
    )
    silence_threshold_db = (
        float(args.silence_threshold_db)
        if args.silence_threshold_db is not None
        else split_preset["silence_threshold_db"]
    )
    min_silence_ms = (
        int(args.min_silence_ms)
        if args.min_silence_ms is not None
        else int(split_preset["min_silence_ms"])
    )

    transcribe_one(
        video=video,
        edit_dir=edit_dir,
        language=args.language,
        num_speakers=args.num_speakers,
        force=args.force,
        chunk_ms=args.chunk_ms,
        max_segment_sec=args.max_segment_sec,
        min_segment_sec=min_segment_sec,
        silence_threshold_db=silence_threshold_db,
        min_silence_ms=min_silence_ms,
        retries=args.retry,
        segment_overlap_sec=args.segment_overlap_sec,
        no_segment=args.no_segment,
        content_type=args.content_type,
    )


if __name__ == "__main__":
    main()
