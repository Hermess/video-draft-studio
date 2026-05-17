# ElevenLabs Dependency Map and Doubao Migration Plan

This note inventories where `video-use` depends on ElevenLabs today, and what
must change when replacing that dependency with Doubao.

## Current ElevenLabs Dependency Surface

### 1. Skill instructions and install flow

- `SKILL.md`
  - Requires `ELEVENLABS_API_KEY` during setup.
  - Describes `helpers/transcribe.py` as a single-file Scribe call.
  - Treats Scribe word timestamps as the source of truth for cut boundaries.
  - Hard rules refer to "Scribe transcript" and Scribe timestamp drift.
- `install.md`
  - Describes ElevenLabs as mandatory for transcription.
  - Prompts the user for an ElevenLabs API key.
  - Validates the key with `https://api.elevenlabs.io/v1/user`.
- `README.md`
  - Public setup instructions tell the user to create `.env` with
    `ELEVENLABS_API_KEY`.
  - Explains the core pipeline as "One ElevenLabs Scribe call per source".
- `install-mac.sh`
  - Prints the manual `ELEVENLABS_API_KEY=...` setup command.

These are documentation/instruction dependencies. They do not execute the API,
but they are the user-facing contract that must be updated.

### 2. Runtime transcription implementation

- `helpers/transcribe.py`
  - `SCRIBE_URL = "https://api.elevenlabs.io/v1/speech-to-text"`
  - `load_api_key()` reads `ELEVENLABS_API_KEY` from repo `.env`, cwd `.env`, or
    environment.
  - `extract_audio()` converts video to mono 16 kHz PCM WAV.
  - `call_scribe()` uploads the WAV with:
    - `model_id = scribe_v1`
    - `diarize = true`
    - `tag_audio_events = true`
    - `timestamps_granularity = word`
    - optional `language_code`
    - optional `num_speakers`
  - `transcribe_one()` writes the raw response directly to
    `<edit>/transcripts/<video_stem>.json`.

This is the only hard API call site for ElevenLabs in the main `video-use`
skill.

### 3. Batch transcription

- `helpers/transcribe_batch.py`
  - Imports `load_api_key` and `transcribe_one` from `helpers/transcribe.py`.
  - Shares the same API key and JSON output behavior.
  - Runs multiple `transcribe_one()` calls with a thread pool.

This dependency should stay thin: once `transcribe_one()` is provider-agnostic,
batch mode should not need provider-specific logic.

### 4. Downstream JSON contract

The rest of the pipeline does not call ElevenLabs, but it assumes the transcript
JSON has a Scribe-shaped top-level `words` array.

Expected word item shape:

```json
{
  "type": "word",
  "text": "hello",
  "start": 1.23,
  "end": 1.56,
  "speaker_id": "speaker_0"
}
```

Expected silence item shape:

```json
{
  "type": "spacing",
  "text": " ",
  "start": 1.56,
  "end": 2.20
}
```

Expected audio event item shape:

```json
{
  "type": "audio_event",
  "text": "laughter",
  "start": 2.20,
  "end": 2.60,
  "speaker_id": "speaker_0"
}
```

Downstream consumers:

- `helpers/pack_transcripts.py`
  - Reads `data["words"]`.
  - Breaks phrases on `type == "spacing"` when the gap is at least 0.5 seconds.
  - Keeps `type == "word"` and `type == "audio_event"` in phrase text.
  - Uses `speaker_id` changes as phrase boundaries.
- `helpers/timeline_view.py`
  - Reads `data["words"]`.
  - Draws word labels only for `type == "word"`.
  - Finds visual silence regions by ignoring `type == "spacing"` and measuring
    gaps between kept tokens.
- `helpers/render.py`
  - Builds `master.srt` from `data["words"]`.
  - Uses only `type == "word"` entries.
  - Uses word `start` and `end` to compute output-timeline subtitle offsets.

The migration should preserve this normalized transcript shape even if Doubao's
native response is different. That keeps `pack_transcripts.py`,
`timeline_view.py`, and `render.py` stable.

## Recommended Doubao Replacement Shape

Introduce a provider boundary around transcription instead of spreading Doubao
details through the editor.

### Proposed provider-neutral contract

All providers should write the same normalized transcript JSON:

```json
{
  "provider": "doubao",
  "model": "some-doubao-asr-model",
  "language_code": "zh",
  "duration": 123.45,
  "text": "full transcript text",
  "words": [
    {
      "type": "word",
      "text": "示例",
      "start": 0.50,
      "end": 0.82,
      "speaker_id": "speaker_0"
    },
    {
      "type": "spacing",
      "text": " ",
      "start": 0.82,
      "end": 1.40
    }
  ],
  "raw": {
    "provider_response": "optional raw provider payload or compact reference"
  }
}
```

Important: keep `words` as the canonical editing surface. Store provider-native
payload under `raw` only for debugging.

### Proposed code structure

```text
helpers/
  transcribe.py                 # CLI and cache orchestration
  transcribe_batch.py           # batch orchestration, provider-neutral
  transcription/
    __init__.py
    base.py                     # TranscriptProvider protocol + normalized schema helpers
    elevenlabs.py               # old Scribe implementation
    doubao.py                   # new Doubao implementation
    normalize.py                # optional shared word/spacing normalization
```

`helpers/transcribe.py` should become:

- parse `--provider {doubao,elevenlabs}` with default from env/config;
- extract audio once;
- call provider implementation;
- normalize to the canonical `words` schema;
- cache the normalized JSON exactly where current code writes it.

### Env/config rename

Move from:

```text
ELEVENLABS_API_KEY=...
```

to something provider-neutral plus provider-specific keys:

```text
VIDEO_USE_TRANSCRIBE_PROVIDER=doubao
DOUBAO_API_KEY=...
DOUBAO_ASR_MODEL=...
DOUBAO_BASE_URL=...
```

If ElevenLabs remains as fallback:

```text
ELEVENLABS_API_KEY=...
```

can stay supported but should no longer be required by install docs.

## Files to Update During Migration

### Must update

- `helpers/transcribe.py`
  - Replace hard-coded Scribe URL and key lookup with provider selection.
  - Keep current CLI flags: `--language`, `--num-speakers`, `--edit-dir`.
  - Add `--provider` and possibly `--model`.
- `helpers/transcribe_batch.py`
  - Pass provider/model args through to `transcribe_one()`.
  - Avoid loading API keys in batch code directly.
- `SKILL.md`
  - Replace ElevenLabs setup requirement with Doubao setup.
  - Replace Scribe-specific language in hard rules with normalized transcript
    language, while preserving the rule intent.
- `install.md`
  - Replace API-key prompt and sanity check with Doubao equivalent.
- `README.md`
  - Replace setup instructions and pipeline explanation.
- `install-mac.sh`
  - Replace printed key setup command.

### Should update

- `helpers/pack_transcripts.py`
  - Update docstrings from "Scribe transcripts" to "normalized transcripts".
  - Keep behavior unchanged if the normalized schema is preserved.
- `helpers/timeline_view.py`
  - Update comments/help text from transcript/Scribe assumptions to normalized
    transcript assumptions.
- `helpers/render.py`
  - Update comments around `build_master_srt`; behavior can remain unchanged.

### Optional cleanup

- `skills/manim-video/SKILL.md`
  - Mentions "ElevenLabs / Qwen3-TTS" as optional TTS. This is separate from
    `video-use` transcription and only matters if replacing optional voiceover
    guidance too.
- `video-editing-skill/REMOTION_VOICEOVER.md`
  - Mentions an ElevenLabs TTS template as an external reference. Not part of
    the main `video-use` runtime path.

## Migration Risks

1. **Word timestamps**
   - The editor's cut precision depends on per-word `start` and `end`.
   - If Doubao only returns sentence-level timestamps for the chosen endpoint,
     the main hard rule "never cut inside a word" becomes weaker.

2. **Spacing tokens**
   - ElevenLabs provides or enables explicit spacing-style gap detection.
   - If Doubao does not, create `spacing` entries locally by sorting word tokens
     and inserting gaps between adjacent words when `next.start > prev.end`.

3. **Speaker diarization**
   - `pack_transcripts.py` uses `speaker_id` changes for phrase boundaries.
   - If Doubao diarization is unavailable, default all words to `speaker_0`
     and document the downgrade.

4. **Audio events**
   - Current pipeline can keep `(laughter)`, `(applause)`, etc.
   - If Doubao does not emit audio events, omit them; editor quality drops a bit
     for reaction-heavy material but core cutting still works.

5. **Language code differences**
   - Current CLI accepts values like `en`.
   - Doubao may require different locale strings. Map CLI language values to
     provider-specific values inside `doubao.py`, not in the rest of the skill.

6. **Async job APIs**
   - If Doubao ASR is asynchronous, `transcribe_one()` should poll internally
     and still return only after the normalized JSON is ready.

## Verification Checklist After Replacement

Use one short Chinese clip and one longer training clip.

1. Run:

```bash
python helpers/transcribe.py <clip.mp4> --provider doubao --language zh
```

2. Confirm output JSON has:

- top-level `words`;
- word entries with `type`, `text`, `start`, `end`;
- inserted `spacing` entries for gaps;
- `speaker_id` present or explicitly defaulted.

3. Run:

```bash
python helpers/pack_transcripts.py --edit-dir <clip_parent>/edit
python helpers/timeline_view.py <clip.mp4> 0 20
python helpers/render.py <edl.json> -o <out.mp4> --build-subtitles
```

4. Confirm:

- `takes_packed.md` is readable and grouped correctly;
- timeline PNG shows word labels and silence shading;
- generated `master.srt` aligns after segment cuts;
- cache behavior still skips existing transcript JSON;
- no ElevenLabs key is required for Doubao mode.

## Suggested Implementation Order

1. Add the provider abstraction and move current ElevenLabs logic into
   `helpers/transcription/elevenlabs.py` unchanged.
2. Add a fixture-based test for the normalized transcript contract.
3. Implement `helpers/transcription/doubao.py`.
4. Normalize Doubao output into the current `words` schema.
5. Update docs and install flow.
6. Run end-to-end checks on a real video.
