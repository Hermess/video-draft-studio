# Doubao Speech Provider Configuration

This file records the current `video-draft-studio` provider decision after replacing
the previous speech provider.

## Chosen ASR Endpoint

For local video editing, use Doubao big-model streaming ASR:

```text
DOUBAO_ASR_URL=wss://openspeech.bytedance.com/api/v3/sauc/bigmodel
DOUBAO_ASR_RESOURCE_ID=volc.bigasr.sauc.duration
DOUBAO_ASR_MODEL=bigmodel
```

Reason: `video-draft-studio` transcribes local files. The standard recording-file API is
useful when an audio/video URL is already hosted, but it adds upload/OSS
handling. WebSocket streaming can test and process local footage directly.

Runtime status:

- `helpers/transcribe.py` extracts mono 16 kHz PCM with ffmpeg.
- It sends Doubao binary WebSocket packets with sequence flags.
- It normalizes the returned result into the existing top-level `words` schema.
- Long audio is no longer sent as one fragile stream by default. If the audio
  exceeds `--max-segment-sec` (default 240s), the helper scans local PCM energy
  for silence, splits near silent windows, retries each segment independently,
  then merges words back onto the original video timeline.
- Verified on an 8-second forced-segmentation clip and a 576-second training
  recording: normalized JSON transcripts and `takes_packed.md` were generated
  successfully.

## Long-Video ASR Strategy

Default command:

```bash
python helpers/transcribe.py /path/to/video.mp4 --language zh
```

The default strategy is:

- extract one mono 16 kHz PCM file locally;
- detect silence with a 100 ms analysis window, default threshold `-42 dBFS`;
- split audio longer than 240 seconds into segments, snapping boundaries to
  silence after each segment has reached at least 45 seconds;
- add 0.35 seconds of ASR context overlap around each segment;
- retry each full-audio or segment request twice after transient failure;
- merge only word entries back to the original timeline and rebuild spacing
  gaps, so `pack_transcripts.py`, `timeline_view.py`, and `render.py` still see
  the same canonical `words` field.

Useful controls:

```bash
python helpers/transcribe.py video.mp4 \
  --max-segment-sec 180 \
  --min-segment-sec 30 \
  --silence-threshold-db -45 \
  --min-silence-ms 600 \
  --retry 3
```

Use `--no-segment` only when deliberately testing the original one-shot stream.
The JSON output includes `asr_strategy` and `asr_segments` metadata for audit,
while keeping the old transcript schema backward-compatible.

## TTS

Default text-to-speech provider is Doubao only:

```text
VIDEO_USE_TTS_PROVIDER=doubao
DOUBAO_TTS_API_KEY=
DOUBAO_TTS_RESOURCE_ID=seed-tts-2.0
DOUBAO_TTS_MODEL=seed-tts-2.0
DOUBAO_TTS_VOICE=
DOUBAO_ICL_TTS_URL=https://openspeech.bytedance.com/api/v1/tts
DOUBAO_ICL_TTS_CLUSTER=volcano_icl
```

No non-Doubao TTS fallback should be used by default.

For cloned-voice synthesis, use `helpers/tts_icl.py`. It calls the `/api/v1/tts`
endpoint with `app.cluster=volcano_icl` and requires an existing cloned
`voice_type` / `speaker_id`.

## Voice Cloning

Voice cloning is configured as a separate Doubao capability:

```text
VIDEO_USE_VOICE_CLONE_PROVIDER=doubao
DOUBAO_VOICE_CLONE_API_KEY=
DOUBAO_VOICE_CLONE_APP_ID=
DOUBAO_VOICE_CLONE_TOKEN=
DOUBAO_VOICE_CLONE_RESOURCE_ID=seed-icl-2.0
DOUBAO_VOICE_CLONE_TTS_RESOURCE_ID=seed-icl-2.0
DOUBAO_VOICE_CLONE_MODEL=seed-icl-2.0
DOUBAO_VOICE_CLONE_MODEL_TYPE=4
DOUBAO_VOICE_CLONE_SPEAKER_ID=
```

For cloned-voice synthesis, keep the `seed-icl-*` resource id aligned with the
cloned voice model opened in the Volcengine console.

The provided ASR app id/token and voice-clone API key have also been wired into
the local `.env`. Do not print those values in logs or commits.

Voice cloning cannot be end-to-end tested from config alone. It needs one of:

- a clean voice sample to train/import; or
- an existing `speaker_id` to use during TTS synthesis.

Once `speaker_id` exists, TTS can synthesize with the cloned voice.
