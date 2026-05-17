---
name: video-draft-studio
description: Use when editing raw video into reviewable drafts, Jianying/CapCut import packages, subtitles, voiceover, BGM, long-to-short cuts, or when the user mentions video-use or video-draft-studio.
---

# Video Draft Studio

中文名：视频草稿工作台。旧名 `video-use` 保留为兼容别名。

## Principle

1. **LLM reasons from raw transcript + on-demand visuals.** The only derived artifact that earns its keep is a packed phrase-level transcript (`takes_packed.md`). Everything else — filler tagging, retake detection, shot classification, emphasis scoring — you derive at decision time.
2. **Audio is primary, visuals follow.** Cut candidates come from speech boundaries and silence gaps. Drill into visuals only at decision points.
3. **Ask → confirm → execute → iterate → persist.** Never touch the cut until the user has confirmed the strategy in plain English. If the user provides a complete shot list / script / edit brief and explicitly asks for one-click generation, treat that brief as the confirmed strategy.
4. **Generalize.** Do not assume what kind of video this is. Look at the material, ask the user, then edit.
5. **Artistic freedom is the default.** Every specific value, preset, font, color, duration, pitch structure, and technique in this document is a *worked example* from one proven video — not a mandate. Read them to understand what's possible and why each worked. Then make your own taste calls based on what the material actually is and what the user actually wants. **The only things you MUST do are in the Hard Rules section below.** Everything else is yours.
6. **Invent freely.** If the material calls for a technique not described here — split-screen, picture-in-picture, lower-third identity cards, reaction cuts, speed ramps, freeze frames, crossfades, match cuts, L-cuts, J-cuts, speed ramps over breath, whatever — build it. The helpers are ffmpeg and PIL. They can do anything the format supports. Do not wait for permission.
7. **Verify your own output before showing it to the user.** If you wouldn't ship it, don't present it.
8. **"Complete directive" has a strict boundary.** One-click generation is only complete when the user has provided all three: (a) target duration or aspect ratio; (b) output shape, such as preview, Jianying package, or final burned render; (c) explicit subtitle / voiceover / BGM intent, including "yes", "no", or "decide later". If any one is missing, ask the smallest clarifying question before editing.

## Hard Rules (production correctness — non-negotiable)

These are the things where deviation produces silent failures or broken output. They are not taste, they are correctness. Memorize them.

1. **Subtitles are applied LAST in the filter chain**, after every overlay. Otherwise overlays hide captions. Silent failure.
2. **Per-segment extract → lossless `-c copy` concat**, not single-pass filtergraph. Otherwise you double-encode every segment when overlays are added.
3. **30ms audio fades at every segment boundary** (`afade=t=in:st=0:d=0.03,afade=t=out:st={dur-0.03}:d=0.03`). Otherwise audible pops at every cut.
4. **Overlays use `setpts=PTS-STARTPTS+T/TB`** to shift the overlay's frame 0 to its window start. Otherwise you see the middle of the animation during the overlay window.
5. **Master SRT uses output-timeline offsets**: `output_time = word.start - segment_start + segment_offset`. Otherwise captions misalign after segment concat.
6. **Never cut inside a word.** Snap every cut edge to a word boundary from the normalized ASR transcript. If padding would cross into a word, the word boundary wins.
7. **Pad every cut edge.** Working window: 30–200ms. ASR timestamps can drift 50–100ms — padding absorbs the drift. Tighter for fast-paced, looser for cinematic. If Rule 6 and padding conflict, shrink padding down to 15ms. If a cut needs less than 15ms pad, record that risk in `project.md`.
8. **Word-level verbatim ASR only.** Never SRT/phrase mode (loses sub-second gap data). Never normalized fillers (loses editorial signal).
9. **Cache transcripts per source.** Never re-transcribe unless the source file itself changed.
10. **Parallel sub-agents for multiple animations.** Never sequential. Spawn N at once via the `Agent` tool; total wall time ≈ slowest one. If a slot fails or times out, mark only that slot as `PENDING`, merge the rest, and report the failure reason without blocking the whole draft.
11. **Strategy confirmation before execution.** Never touch the cut until the user has approved the plain-English plan. Exception: when the user supplies a complete directive and says to generate in one pass, the directive itself is the approval for the draft package, not for final burn/export.
12. **All session outputs in `<videos_dir>/edit/`.** Never write inside the skill project directory.

Everything else in this document is a worked example. Deviate whenever the material calls for it.

## Directory layout

The skill lives in the `video-draft-studio` package. The local repo may still be at `~/Developer/video-use` for compatibility. User footage lives wherever they put it. All session outputs go into `<videos_dir>/edit/`.

```
<videos_dir>/
├── <source files, untouched>
└── edit/
    ├── project.md               ← memory; appended every session
    ├── project_summary.json      ← optional cold-start index of historical Strategy fields
    ├── takes_packed.md          ← phrase-level transcripts, the LLM's primary reading view
    ├── edl.json                 ← cut decisions
    ├── edl_confirmed.json       ← user-approved cut decisions, if reviewed externally
    ├── edl_active.json          ← render contract; symlink/copy to edl.json or edl_confirmed.json
    ├── edl_history/edl_vN.json  ← archived EDL versions for rollback
    ├── <project>_jianying_import.fcpxml ← Jianying FCPXML import timeline
    ├── <project>_jianying_import.manifest.json ← Jianying import summary
    ├── audio_import_plan.json   ← fallback manual audio placement plan
    ├── bgm_candidates.json      ← ranked user-provided music choices
    ├── bgm_plan.json            ← selected/cut/beat-alignment BGM plan
    ├── bgm.mp3                  ← draft BGM cut to the video duration
    ├── JIANying_IMPORT_README.md ← human import instructions for Jianying
    ├── jianying_draft_manifest.json ← legacy Jianying/CapCut draft export summary
    ├── losslesscut_<source>.csv ← optional LosslessCut review handoff
    ├── transcripts/<name>.json  ← cached normalized Doubao ASR JSON
    ├── animations/slot_<id>/    ← per-animation source + render + reasoning
    ├── clips_graded/            ← per-segment extracts with grade + fades
    ├── master.srt               ← output-timeline subtitles
    ├── downloads/               ← yt-dlp outputs
    ├── downloads/normalized/    ← h264/aac edit-safe copies
    ├── verify/                  ← debug frames / timeline PNGs
    ├── preview.mp4
    └── final.mp4
```

`render.py` reads `edl_active.json` when you pass the `edit/` directory. If there is no active file it falls back to `edl_confirmed.json`, then `edl.json`. Use `activate_edl.py` after manual review and `restore_edl.py --version N` when reverting.

## Setup

First-time install lives in `install.md` (clone, deps, ffmpeg, skill registration, API key). Don't re-run it every session; on cold start just verify:

- Run `python helpers/check_install.py` if setup status is uncertain. It reports required tools, Python modules, Doubao ASR keys, optional TTS/voice-clone keys, and Jianying/CapCut app presence without printing secret values.
- Doubao speech config resolves — `DOUBAO_ASR_APP_ID`, `DOUBAO_ASR_TOKEN`, and `DOUBAO_ASR_URL` either in the environment or in `.env` at the skill repo root. If missing, ask the user for the missing values and write them to `.env` (never to the user's `<videos_dir>`).
- `ffmpeg` + `ffprobe` on PATH.
- Jianying handoff path understood:
  - Current Jianying Pro 6+/10.x encrypts local draft files. Use `export_fcpxml.py` as the default review handoff so Jianying imports the timeline and creates its own valid encrypted draft.
  - `pyJianYingDraft`/`export_jianying_draft.py` is legacy fallback only for old Jianying/CapCut plaintext draft workflows, not the default on modern macOS Jianying.
- Python deps installed (`uv sync` or `pip install -e .` inside the repo).
- Node.js + npm available if the session needs HyperFrames or Remotion slots. HyperFrames currently requires Node.js 22+.
- `yt-dlp`, HyperFrames, Remotion, Manim installed only on first use.
- First-use animation setup happens inside the slot directory, never at the skill repo root. HyperFrames can be invoked with `npx --yes hyperframes ...`; Remotion can be scaffolded with `npx create-video@latest` or installed as a project-local dependency before using its `remotion render` command.
- This skill vendors `skills/manim-video/`. Read its SKILL.md when building a Manim slot.

Helpers (`helpers/transcribe.py`, `helpers/render.py`, etc.) live alongside this SKILL.md. Resolve their paths relative to the directory containing this file — the skill is typically symlinked at `~/.claude/skills/video-draft-studio/` or `~/.codex/skills/video-draft-studio/`. Legacy `video-use` symlinks may also point here.

## Helpers

- **`normalize_download.py <file>`** — normalizes yt-dlp/browser downloads into `downloads/normalized/<name>.mp4` with H.264/AAC, yuv420p, 48k audio, and `+faststart`. Run before transcription when source media came from the web or uses uncertain codecs.
- **`transcribe.py <video>`** — single-file Doubao ASR normalized to the shared transcript schema. Automatically splits long audio on detected silence, retries segments, then merges back to the original timeline. Use `--content-type speech|interview|ambient|noisy` for preset split thresholds; override with `--silence-threshold-db`, `--min-segment-sec`, and `--min-silence-ms` when needed. `--num-speakers N` optional. Cached.
- **`transcribe_batch.py <videos_dir>`** — 4-worker parallel transcription. Use for multi-take.
- **`pack_transcripts.py --edit-dir <dir>`** — `transcripts/*.json` → `takes_packed.md` (phrase-level, break on silence ≥ 0.5s).
- **`timeline_view.py <video> <start> <end>`** — filmstrip + waveform PNG. On-demand visual drill-down during human/editor decisions. The self-eval pass may call it programmatically at every cut boundary; that is validation, not exploratory scanning.
- **`activate_edl.py --edit-dir <edit> --source edl_confirmed.json`** — archives the previous active EDL and points `edl_active.json` to the chosen version.
- **`restore_edl.py --edit-dir <edit> --version N`** — restores `edl_history/edl_vN.json` to `edl.json` and activates it.
- **`render.py <edit_dir|edl.json> -o <out>`** — per-segment extract → concat → overlays (PTS-shifted) → subtitles LAST. Passing the edit directory uses `edl_active.json`. `--preview` for 720p fast. `--build-subtitles` to generate master.srt inline. Default subtitle style is Chinese-friendly; use `--subtitle-style bold-overlay` for the original launch-video look.
- **`select_bgm.py --music-dir <dir> --edl <edl.json>`** — ranks user-provided music, picks a fitting track by content type, cuts `bgm.mp3` to the video duration, fades it, lowers volume, and writes beat-alignment metadata for key transitions. If librosa is available it uses tempo/energy/busyness from the waveform. If not, it falls back to ffprobe/file metadata and marks the candidate confidence as low.
- **`export_fcpxml.py --edl <edl.json>`** — default modern Jianying handoff. Exports an editable FCPXML timeline from the EDL; optional `--subtitles`, `--voiceover`, `--bgm`, `--cards`, `--preview`, and `--package-dir` produce a complete Jianying import package with README and audio placement plan. Jianying imports it and writes its own valid encrypted draft.
- **`export_jianying_draft.py --edl <edl.json>`** — legacy plaintext draft exporter for older Jianying/CapCut workflows only.
- **`losslesscut_edl.py export/import`** — optional fallback for precise cut-boundary debugging via LosslessCut CSV.
- **`grade.py <in> -o <out>`** — ffmpeg filter chain grade. Presets + `--filter '<raw>'` for custom.

For animations, create `<edit>/animations/slot_<id>/` with `Bash` and spawn a sub-agent via the `Agent` tool.

## The process

1. **Inventory.** `ffprobe` every source. `transcribe_batch.py` on the directory. `pack_transcripts.py` to produce `takes_packed.md`. Sample one or two `timeline_view`s for a visual first impression.
2. **Pre-scan for problems.** One pass over `takes_packed.md` to note verbal slips, obvious mis-speaks, or phrasings to avoid. Plain list, feed into the editor brief.
3. **Converse with a minimum required set.** Describe what you see in plain English. Ask questions *shaped by the material*. Blocking questions: target length or aspect, output use/platform, and output shape. Optional questions when the footage does not reveal them: content type and subtitle/audio needs. Do not ask about exact fonts, colors, easing, or other aesthetic details unless the user has a strong brand constraint; make a tasteful proposal in the strategy instead.
4. **Branch the workflow.**
   - If the user provides a complete directive and explicitly asks for one-click generation, record it in `project.md` as the confirmed director brief and enter Step 7.
   - Otherwise, propose a strategy in 4–8 sentences: shape, take choices, cut direction, animation plan, grade direction, subtitle style, length estimate, and output plan. **Wait for confirmation**, then enter Step 5.
5. **Execute cut-only first in stepwise mode.** Produce `edl.json` via the editor sub-agent brief. Drill into `timeline_view` at ambiguous moments. Build only required cut/grade assets. Render a no-subtitle preview with `render.py <edit> --preview --no-subtitles`.
6. **Human review gate in stepwise mode.** Show the cut-only preview first. Do not burn subtitles yet. If the user wants a manual workbench, export a Jianying package with `export_fcpxml.py` so the timeline opens as editable source clips. Once the user confirms an EDL, copy/save it as `edl_confirmed.json` and activate it with `activate_edl.py`.
7. **One-click draft package mode.** Produce the cut preview, editable subtitles, optional Doubao voiceover/BGM, and Jianying package in one run. Still keep subtitles/audio editable and do not treat the package as final approval. If any optional component fails, record it in `project.md`, package the successful parts, and report the missing lane.
8. **Subtitles and audio package.** After the cut is approved in stepwise mode, or immediately in one-click draft package mode, generate subtitle draft or `master.srt`, then generate/collect voiceover and BGM. If the user provides a folder of music, run `select_bgm.py` before packaging:

   ```bash
   python helpers/select_bgm.py \
     --music-dir <music_dir> \
     --edl <edit>/edl.json \
     --content-type travel \
     --output <edit>/bgm.mp3 \
     --plan <edit>/bgm_plan.json \
     --candidates <edit>/bgm_candidates.json
   ```

   BGM selection should consider emotional fit, tempo, energy, busyness under speech, duration, and beat alignment. Important visual transitions should land near music beats/phrases when the genre benefits from it; do not force every cut to hit a beat in training/product videos.

   Package them with the FCPXML:

   ```bash
   python helpers/export_fcpxml.py \
     --edl <edit>/edl.json \
     --subtitles <edit>/master.srt \
     --voiceover <edit>/voiceover.mp3 \
     --bgm <edit>/bgm.mp3 \
     --bgm-plan <edit>/bgm_plan.json \
     --bgm-candidates <edit>/bgm_candidates.json \
     --cards <edit>/location_cards_draft.md \
     --preview <edit>/preview.mp4 \
     --package-dir <edit>/jianying_import_package \
     --name "<project>_AI初剪_FCPXML导入版"
   ```

   FCPXML carries the cut and optional audio lanes. SRT stays separate so Jianying imports it as editable subtitles. The package always includes `JIANying_IMPORT_README.md` and `audio_import_plan.json`; use them if Jianying skips audio lanes during import.
9. **Self-eval (before showing the user).** Run `timeline_view` on the **rendered output** (not the sources) at every cut boundary (±1.5s window). Check each image for:
   - Visual discontinuity / flash / jump at the cut
   - Waveform spike at the boundary (audio pop that slipped past the 30ms fade)
   - Subtitle hidden behind an overlay (Rule 1 violation)
   - Overlay misaligned or showing wrong frames (Rule 4 violation)

   Also sample: first 2s, last 2s, and 2–3 mid-points — check grade consistency, subtitle readability, overall coherence. Run `ffprobe` on the output to verify duration matches the EDL expectation.

   If anything fails: fix → re-render → re-eval. **Cap at 3 self-eval passes** — if issues remain after 3, flag them to the user rather than looping forever. Only present the preview once the self-eval passes.
10. **Iterate + persist.** Natural-language feedback, re-plan, re-render. Never re-transcribe. Final render on confirmation. Append to `project.md`.

## Cut craft (techniques)

- **Audio-first.** Candidate cuts from word boundaries and silence gaps.
- **Preserve peaks.** Laughs, punchlines, emphasis beats. Extend past punchlines to include reactions — the laugh IS the beat.
- **Speaker handoffs** benefit from air between utterances. Common values: 400–600ms. Less for fast-paced, more for cinematic. Taste call.
- **Audio events as signals.** `(laughs)`, `(sighs)`, `(applause)` mark beats. Extend past them.
- **Silence gaps are cut candidates.** The launch-video reference used ≥400ms as clean, 150–400ms as usable with visual check, and <150ms as unsafe. Treat those as examples, not universal law: interviews often cut well at 200–400ms, while noisy events may need 600ms+. Read the actual pause distribution from `takes_packed.md` and the transcript JSON.
- **Use B-roll to protect continuity.** If the user provides B-roll or cutaway footage, inventory it separately with ffprobe (duration, fps, orientation). It does not need transcription. When the main speech track would visually jump, bridge with B-roll over the audio instead of forcing a worse silence cut.
- **Example cut padding** (the launch video shipped with this): 50ms before the first kept word, 80ms after the last. Tighter for montage energy, looser for documentary. Stay in the 30–200ms working window (Hard Rule 7).
- **Never reason audio and video independently.** Every cut must work on both tracks.

## The packed transcript (primary reading view)

`pack_transcripts.py` reads all `transcripts/*.json` and produces one markdown file where each take is a list of phrase-level lines, each prefixed with its `[start-end]` time range. Phrases break on any silence ≥ 0.5s OR speaker change. This is the artifact the editor sub-agent reads to pick cuts — it gives word-boundary precision from text alone at 1/10 the tokens of raw JSON.

Example line:
```
## C0103  (duration: 43.0s, 8 phrases)
  [002.52-005.36] S0 Ninety percent of what a web agent does is completely wasted.
  [006.08-006.74] S0 We fixed this.
```

## Editor sub-agent brief (for multi-take selection)

When the task is "pick the best take of each beat across many clips," spawn a dedicated sub-agent with a brief shaped like this. The structure is load-bearing; the pitch-shape example is not.

```
You are editing a <type> video. Pick the best take of each beat and 
assemble them chronologically by beat, not by source clip order.

INPUTS:
  - takes_packed.md (time-annotated phrase-level transcripts of all takes)
  - Product/narrative context: <2 sentences from the user>
  - Speaker(s): <name, role, delivery style note>
  - Expected structure: <pick an archetype or invent one>
  - Verbal slips to avoid: <list from the pre-scan pass>
  - Target runtime: <seconds>

Common structural archetypes (pick, adapt, or invent):
  - Tech launch / demo:   HOOK → PROBLEM → SOLUTION → BENEFIT → EXAMPLE → CTA
  - Tutorial:             INTRO → SETUP → STEPS → GOTCHAS → RECAP
  - Interview:            (QUESTION → ANSWER → FOLLOWUP) repeat
  - Travel / event:       ARRIVAL → HIGHLIGHTS → QUIET MOMENTS → DEPARTURE
  - Documentary:          THESIS → EVIDENCE → COUNTERPOINT → CONCLUSION
  - Music / performance:  INTRO → VERSE → CHORUS → BRIDGE → OUTRO
  - Or invent your own.

RULES:
  - Start/end times must fall on word boundaries from the transcript.
  - Pad cut boundaries (working window 30–200ms).
  - Prefer silences ≥ 400ms as cut targets.
  - Unavoidable slips are kept if no better take exists. Note them in "reason".
  - If over budget, revise: drop a beat or trim tails. Report total and self-correct.

OUTPUT (JSON array, no prose):
  [{"source": "C0103", "start": 2.42, "end": 6.85, "beat": "HOOK",
    "quote": "...", "reason": "..."}, ...]

Return the final EDL and a one-line total runtime check.
```

## Color grade (when requested)

Your job is to **reason about the image**, not apply a preset. Look at a frame (via `timeline_view`), decide what's wrong, adjust one thing, look again.

Mental model is ASC CDL. Per channel: `out = (in * slope + offset) ** power`, then global saturation. `slope` → highlights, `offset` → shadows, `power` → midtones.

**Example filter chains** (`grade.py` has `--list-presets`; use them as starting points or mix your own):

- **`warm_cinematic`** — retro/technical, subtle teal/orange split, desaturated. Shipped in a real launch video. Safe for talking heads.
- **`neutral_punch`** — minimal corrective: contrast bump + gentle S-curve. No hue shifts.
- **`none`** — straight copy. Default when the user hasn't asked.

For anything else — portraiture, nature, product, music video, documentary — invent your own chain. `grade.py --filter '<raw ffmpeg>'` accepts any filter string.

Hard rules: apply **per-segment during extraction** (not post-concat, which re-encodes twice). Never go aggressive without testing skin tones.

## Subtitles (when requested)

Subtitles have three dimensions worth reasoning about: **chunking** (1/2/3/sentence per line), **case** (UPPER/Title/Natural), and **placement** (margin from bottom). The right combo depends on content.

For Chinese subtitles, default to a calm review-draft style:

- Break at Chinese punctuation first: `。` / `，` / `、` / `；` / `：` / natural pauses.
- Do not split inside a Chinese word, number, English token, product name, or timestamp.
- Horizontal 16:9: keep each line roughly ≤16 Chinese characters.
- Vertical 9:16: keep each line roughly ≤10 Chinese characters.
- Chinese captions need about 20% more font size than English captions for the same visual weight.
- Font fallback order: user-specified font → PingFang SC / Microsoft YaHei / Noto Sans CJK → system sans-serif. Record the actual font in `project.md` when burning captions.
- Recommended baseline: `FontName=PingFang SC,FontSize=22,Bold=1`, white text, thin black outline, bottom safe-zone margin high enough to avoid DJI/Jianying/social UI overlays.

**Worked styles** — pick, adapt, or invent:

**`bold-overlay`** — short-form tech launch, fast-paced social. 2-word chunks, UPPERCASE, break on punctuation, Helvetica 18 Bold, white-on-outline. Use `render.py --subtitle-style bold-overlay`.

```
FontName=Helvetica,FontSize=18,Bold=1,
PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BackColour=&H00000000,
BorderStyle=1,Outline=2,Shadow=0,
Alignment=2,MarginV=90
```

**`chinese-natural`** — Chinese narration, training, travel, documentary. Natural punctuation chunks, no shouty uppercase transformation, CJK-safe font fallback, `FontSize≈22`, `MarginV≈90`. This is the `render.py` default.

Invent a third style if neither fits. Hard rules: subtitles LAST (Rule 1), output-timeline offsets (Rule 5).

## Animations (when requested)

Animations match the content and the brand. **Get the palette, font, and visual language from the conversation** — never assume a default. If the user hasn't told you, propose a palette in the strategy phase and wait for confirmation before building anything.

**Tool options:**

Pick the engine per animation slot. Do not default to Remotion just because the animation is web-adjacent.

- **HyperFrames** — Browser-native HTML/CSS/GSAP video compositions: product UI motion, website-to-video or mockup-to-video captures, kinetic typography, landing-page/storyboard promos, data-driven UI states, transparent WebM overlays, and clips that need deterministic frame capture plus HyperFrames lint/validate/render checks. Best when the animation should be authored and verified like a web composition instead of a React component tree.
- **Remotion** — React/CSS compositions with component state, reusable React primitives, or an existing Remotion brand system. Best when the user specifically asks for React/Remotion or when React composition is the simpler authoring model.
- **Manim** — formal diagrams, state machines, equation derivations, graph morphs. Read `skills/manim-video/SKILL.md` and its references for depth.
- **PIL + PNG sequence + ffmpeg** — simple overlay cards: counters, typewriter text, single bar reveals, progressive draws. Fast to iterate, any aesthetic you want. The launch video used this.

For HyperFrames slots, scaffold the slot inside `edit/animations/slot_<id>/` with `npx --yes hyperframes init . --example blank --non-interactive --skip-skills`, build the HTML composition there, run the HyperFrames checks that fit the slot (`lint`, `validate`, and a draft render when practical), then produce the final overlay video with `npx --yes hyperframes render . -o render.mp4` or `--format webm -o render.webm` when alpha is required. Point the EDL overlay `file` at the actual rendered path.

For Remotion slots, keep the Remotion project isolated inside the same slot directory, scaffold with `npx create-video@latest` or install Remotion locally there, render the composition to `render.mp4` with the project-local `remotion render` command, and verify duration and dimensions with `ffprobe`.

None is mandatory. Invent hybrids if useful (e.g., PIL background with a HyperFrames or Remotion layer on top).

Boundary rule: choose HyperFrames when alpha WebM, HTML-native layout, website capture, or HyperFrames lint/validate would reduce risk. Choose Remotion when the user explicitly asks for React/Remotion, the team already has a Remotion component library, or React state/component composition is clearly simpler. If neither applies, default to HyperFrames because the toolchain is lighter for isolated overlay slots.

**Duration rules of thumb, context-dependent:**

- **Sync-to-narration explanations.** A viewer needs to parse the content at 1×. Rough floor 3s, typical 5–7s for simple cards, 8–14s for complex diagrams. The launch video shipped at 5–7s per simple card.
- **Beat-synced accents** (music video, fast montage). 0.5–2s is fine — they're visual accents, not information. The "readable at 1×" rule becomes *"recognizable at 1×"*, not *"fully parseable."*
- **Hold the final frame ≥ 1s** before the cut (universal).
- **Over voiceover:** total duration ≥ `narration_length + 1s` (universal).
- **Never parallel-reveal independent elements** — the eye can't track two new things at once. One thing, pause, next thing.

**Animation payoff timing (rule for sync-to-narration):** get the payoff word's timestamp. Start the overlay `reveal_duration` seconds earlier so the landing frame coincides with the spoken payoff word. Without this sync the animation feels disconnected.

**Easing** (universal — never `linear`, it looks robotic):

```python
def ease_out_cubic(t):    return 1 - (1 - t) ** 3
def ease_in_out_cubic(t):
    if t < 0.5: return 4 * t ** 3
    return 1 - (-2 * t + 2) ** 3 / 2
```

`ease_out_cubic` for single reveals (slow landing). `ease_in_out_cubic` for continuous draws.

Cross-engine equivalents:

| Intent | Python | CSS | GSAP | Remotion |
| --- | --- | --- | --- | --- |
| Ease-out reveal | `ease_out_cubic` | `cubic-bezier(0.33,1,0.68,1)` | `power3.out` | `spring({ stiffness: 100, damping: 20 })` |
| Ease-in-out draw | `ease_in_out_cubic` | `cubic-bezier(0.65,0,0.35,1)` | `power2.inOut` | `interpolate(..., { easing: Easing.inOut(Easing.cubic) })` |

**Typing text anchor trick:** center on the FULL string's width, not the partial-string width — otherwise text slides left during reveal.

**Example palette** (the launch video — one aesthetic among infinite):
- Background `(10, 10, 10)` near-black
- Accent `#FF5A00` / `(255, 90, 0)` orange
- Labels `(110, 110, 110)` dim gray
- Font: Menlo Bold at `/System/Library/Fonts/Menlo.ttc` (index 1)
- ≤ 2 accent colors, ~40% empty space, minimal chrome
- Result: terminal / retro tech feel

This is one style. If the brand is warm and serif, use that. If it's colorful and playful, use that. If the user handed you a style guide, follow it. If they didn't, propose one and confirm.

**Parallel sub-agent brief** — each animation is one sub-agent spawned via the `Agent` tool. Each prompt is self-contained (sub-agents have no parent context). Include:

1. One-sentence goal: *"Build ONE animation: [spec]. Nothing else."*
2. Absolute output path (`<edit>/animations/slot_<id>/render.mp4`)
3. Exact technical spec: resolution, fps, codec, pix_fmt, CRF, duration
4. Style palette as concrete values (RGB tuples, hex, or reference to a design system)
5. Font path with index
6. Frame-by-frame timeline (what happens when, with easing)
7. Anti-list ("no chrome, no extras, no titles unless specified")
8. Code pattern reference (copy helpers inline, don't import across slots)
9. Deliverable checklist (script, render, `ffprobe render.mp4` to `verify/slot_<id>_probe.json`, report)
10. **"Do not ask questions. If anything is ambiguous, pick the most obvious interpretation and proceed."**

One sub-agent = one file (unique filenames, parallel agents don't overwrite each other). The main flow must read each `verify/slot_<id>_probe.json` and cross-check duration, resolution, codec, and alpha/pix_fmt expectations. If any field is impossible or missing, mark that slot failed/PENDING and continue without hallucinating a path.

## Output spec

Match the source unless the user asked for something specific. Common targets: `1920×1080@24` cinematic, `1920×1080@30` screen content, `1080×1920@30` vertical social, `3840×2160@24` 4K cinema, `1080×1080@30` square. `render.py` defaults the scale to 1080p from any source; pass `--filter` or edit the extract command for other targets. Worth asking the user which delivery format matters.

## EDL format

```json
{
  "version": 1,
  "sources": {"C0103": "/abs/path/C0103.MP4", "C0108": "/abs/path/C0108.MP4"},
  "ranges": [
    {"source": "C0103", "start": 2.42, "end": 6.85,
     "beat": "HOOK", "quote": "...", "reason": "Cleanest delivery, stops before slip at 38.46."},
    {"source": "C0108", "start": 14.30, "end": 28.90,
     "beat": "SOLUTION", "quote": "...", "reason": "Only take without the false start."}
  ],
  "grade": "warm_cinematic",
  "overlays": [
    {"file": "edit/animations/slot_1/render.mp4", "start_in_output": 0.0, "duration": 5.0}
  ],
  "subtitles": "edit/master.srt",
  "total_duration_s": 87.4
}
```

`grade` is a preset name or raw ffmpeg filter. `overlays` are rendered animation clips. `subtitles` is optional and applied LAST.

## Open-source workbench

Do not build a custom editing UI unless a specific workflow cannot be handled by
existing tools. Prefer mature open-source editors:

- **FCPXML handoff to Jianying Pro** for the user's default manual confirmation
  flow on modern macOS Jianying. This preserves the AI cut as editable source
  clips while letting Jianying create its own valid encrypted draft.
- **Jianying/CapCut plaintext draft export via `pyJianYingDraft`** only for
  old plaintext draft workflows. Do not promise this for Jianying Pro 6+/10.x.
- **OpenCut (`opencut-app/opencut`)** for a full CapCut-like timeline workbench
  when the user needs visual/manual track editing, captions, music, or overlays.
- **LosslessCut (`mifi/lossless-cut`)** only as a fallback for precise
  cut-boundary debugging and CSV EDL round trips.

Default handoff:

```bash
python helpers/export_fcpxml.py \
  --edl <edit>/edl.json \
  --subtitles <edit>/master.srt \
  --voiceover <edit>/voiceover.mp3 \
  --bgm <edit>/bgm.mp3 \
  --bgm-plan <edit>/bgm_plan.json \
  --bgm-candidates <edit>/bgm_candidates.json \
  --cards <edit>/location_cards_draft.md \
  --preview <edit>/preview.mp4 \
  --package-dir <edit>/jianying_import_package \
  --name "<project>_AI初剪_FCPXML导入版" \
  --width 1920 \
  --height 1080 \
  --fps 30
```

Then hand the user the package directory. The user imports the FCPXML in
Jianying first, imports SRT through the subtitle panel, and checks/places
voiceover/BGM using `audio_import_plan.json` if necessary. Jianying creates the
real draft. After the user exports from Jianying or confirms the imported
timeline, continue with final render/burn-in only if they still want an
agent-rendered version.

## Memory — `project.md`

Append one section per session at `<edit>/project.md`:

```markdown
## Session N — YYYY-MM-DD

**Strategy:** one paragraph describing the approach
**Decisions:** take choices, cuts, grades, animations + why
**Reasoning log:** one-line rationale for non-obvious decisions
**Outstanding:** deferred items
```

On startup, do not blindly read the entire file if it has grown large. Read the last full Session block plus the `Strategy` field from older blocks. If the file is already long, generate or refresh `<edit>/project_summary.json` as a small decision index and use that for cold start. Raw transcripts and EDL JSON remain the source of truth; `project.md` is memory, not evidence.

Before overwriting `edl.json`, archive the current version into `edl_history/edl_vN.json`. To roll back, run:

```bash
python helpers/restore_edl.py --edit-dir <edit> --version N
```

## Anti-patterns

Things that consistently fail regardless of style:

- **Hierarchical pre-computed codec formats** with USABILITY / tone tags / shot layers. Over-engineering. Derive from the transcript at decision time.
- **Hand-tuned moment-scoring functions.** The LLM picks better than any heuristic you'll write.
- **Whisper SRT / phrase-level output.** Loses sub-second gap data. Always word-level verbatim.
- **Running Whisper locally on CPU.** Slow and it normalizes fillers. Use hosted word-level ASR.
- **Burning subtitles into base before compositing overlays.** Overlays hide them. (Hard Rule 1.)
- **Single-pass filtergraph when you have overlays.** Double re-encodes. Use per-segment extract → concat.
- **Linear animation easing.** Looks robotic. Always cubic.
- **Hard audio cuts at segment boundaries.** Audible pops. (Hard Rule 3.)
- **Typing text centered on the partial string.** Text slides left as it grows.
- **Sequential sub-agents for multiple animations.** Always parallel.
- **Editing before confirming the strategy.** Never.
- **Re-transcribing cached sources.** Immutable outputs of immutable inputs.
- **Assuming what kind of video it is.** Look first, ask second, edit last.
- **Modifying ASR transcript JSON.** The transcript is a factual capture. If the recognizer is wrong, note the correction in `project.md` or subtitle drafts; do not rewrite the raw ASR file.
- **Assuming a source exists.** A file path must be verified with `ffprobe` before it appears in EDL `sources`, B-roll inventory, or a Jianying package.
- **Inferring exact timestamps from `takes_packed.md`.** Packed transcripts are for reading. Precise cut boundaries must come from `transcripts/*.json` word timings.
- **Letting sub-agents import parent helpers or invent paths.** Slot prompts must include needed code snippets or explicit setup commands; verify every returned asset with `ffprobe`.
