# Open-Source Review Workbench

`video-draft-studio` should not build a custom editor UI when a mature open-source editor
can do the review job better.

Current preferred tools:

| Tool | Role | Why |
| --- | --- | --- |
| `export_fcpxml.py` + Jianying import | Default modern Jianying bridge | Avoids encrypted local draft internals; Jianying creates the valid draft after import |
| `pyJianYingDraft` | Legacy plaintext draft bridge | Useful only for old Jianying/CapCut draft formats that still read JSON directly |
| `opencut-app/opencut` | Optional full web timeline workbench | MIT, high-star open-source CapCut alternative, web-first editor |
| `mifi/lossless-cut` | Fallback cut-point review | Mature desktop app, imports/exports CSV EDL, fast lossless trimming |

## Default Review Flow

1. `video-draft-studio` designs the edit strategy and waits for user approval.
   If the user supplies a complete director brief and explicitly asks for
   one-click generation, treat that brief as the approved strategy for a draft
   package.
   Before cutting, confirm the output shape: preview only, Jianying editable
   package, subtitle package, audio package, final burned-caption MP4, or
   multiple versions.
2. Render a cut-only preview first:

   ```bash
   python helpers/render.py edit/edl.json -o edit/preview_no_subtitles.mp4 --preview --no-subtitles
   ```

3. Generate subtitles/voiceover/cards as separate artifacts when requested.
   Subtitles stay as SRT; voiceover and BGM stay as audio files.
4. Export the cut into an FCPXML timeline and keep adjacent import assets:

   ```bash
   python helpers/export_fcpxml.py \
     --edl edit/edl.json \
     --subtitles edit/master.srt \
     --voiceover edit/voiceover.mp3 \
     --bgm edit/bgm.mp3 \
     --cards edit/location_cards_draft.md \
     --preview edit/preview_no_subtitles.mp4 \
     --package-dir edit/jianying_import_package \
     --name "项目名_AI初剪_FCPXML导入版" \
     --width 1920 \
     --height 1080 \
     --fps 30
   ```

5. The user imports the `.fcpxml` in Jianying first. This creates the editable
   video draft/timeline. Then they import `master.srt` through the subtitle
   panel, check voiceover/BGM lanes, and use `audio_import_plan.json` for manual
   placement if Jianying skips audio lanes. Jianying writes the real encrypted
   draft and becomes the manual adjustment surface. If they still want an
   agent-rendered MP4, continue from the confirmed EDL/artifacts.

## OpenCut Integration Direction

Use OpenCut when the user needs a richer visual timeline, tracks, captions,
text, music, or overlay adjustment. Do not duplicate OpenCut's editor UI inside
`video-draft-studio`.

The local OpenCut setup is larger than a helper script because its web app uses
Bun and optionally Docker for database/Redis. Keep it as an external workbench:

```bash
git clone https://github.com/opencut-app/opencut.git ~/Developer/opencut
cd ~/Developer/opencut
cp apps/web/.env.example apps/web/.env.local
docker compose up -d db redis serverless-redis-http
bun install
bun dev:web
```

When OpenCut exposes a stable project import format/API for timeline ranges,
add a converter next to `helpers/losslesscut_edl.py`. Until then, FCPXML import
is the practical Jianying bridge on modern macOS, and LosslessCut CSV is only
the fallback bridge for narrow cut-boundary debugging.

## Jianying 6+/10.x Note

Do not write modern Jianying draft folders directly. Current Jianying Pro stores
`draft_info.json`, `template-2.tmp`, and timeline files in an encrypted format.
Open-source projects such as `pyJianYingDraft`, `capcut-cli`, and `capcut-mate`
primarily manipulate plaintext `draft_content.json` / `draft_info.json`; they
are useful references, but they do not produce a reliable local draft for
Jianying Pro 10.x on macOS. Use FCPXML so Jianying imports and converts the
timeline itself.

## Voiceover Quality Note

If synthesized voice sounds fake, treat it as a provider/workflow issue rather
than a rendering issue:

- short or noisy clone samples make cloned voices flat;
- default TTS voices sound less natural than a trained speaker ID;
- punctuation and line breaks strongly affect rhythm;
- uniform speed/pitch sounds synthetic;
- long narration should be split into natural breath groups, then lightly mixed
  with room tone instead of pasted as one clean, dry track.

For product/training videos, prefer original human audio whenever possible.
Use cloned voice only for short corrections, intros, or patched lines unless
the cloned voice has been evaluated against the target style.
