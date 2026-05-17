<p align="center">
  <img src="static/video-use-banner.png" alt="video-draft-studio" width="100%">
</p>

# video-draft-studio

中文名：**视频草稿工作台**。Formerly `video-use`.

Introducing **video-draft-studio** — turn raw footage into an editable video draft package with Claude Code/Codex.

Drop raw footage in a folder, chat with Claude Code, get `final.mp4` back. Works for any content — talking heads, montages, tutorials, travel, interviews — without presets or menus.

## What it does

- **Cuts out filler words** (`umm`, `uh`, false starts) and dead space between takes
- **Auto color grades** every segment (warm cinematic, neutral punch, or any custom ffmpeg chain)
- **30ms audio fades** at every cut so you never hear a pop
- **Handles long recordings more safely** with silence-based auto segmentation, retries, and content-type presets (`speech`, `interview`, `ambient`, `noisy`)
- **Generates editable subtitles** and can burn them only after approval — style and chunking are fully customizable
- **Selects BGM from your music files** and cuts it to the video, with fades, speech-safe volume, and beat-alignment notes for key transitions
- **Generates animation overlays** via [HyperFrames](https://github.com/heygen-com/hyperframes), [Remotion](https://www.remotion.dev/), [Manim](https://www.manim.community/), or PIL — spawned in parallel sub-agents, one per animation
- **Exports Jianying-ready review packages** so modern Jianying Pro imports the AI cut as editable timeline clips, with SRT subtitles, voiceover, BGM, card notes, preview video, and an audio placement plan beside it
- **Supports one-click draft generation** when you provide a complete director brief — it creates the edited video draft package, not a locked final export
- **Keeps EDL versions reviewable** with `edl_active.json`, `edl_confirmed.json`, and `edl_history/` rollback helpers
- **Self-evaluates the rendered output** at every cut boundary before showing you anything
- **Persists session memory** in `project.md` so next week's session picks up where you left off

## Setup prompt

Paste into Claude Code, Codex, Hermes, Openclaw, or any agent with shell access:

```text
Set up video-draft-studio from https://github.com/Hermess/video-draft-studio for me.

Read install.md first to install this repo, wire up ffmpeg and the Jianying FCPXML handoff, register the skill with whichever agent you're running under, and set up the Doubao speech credentials — ask me to paste missing values when you need them. Then read SKILL.md for daily usage, and always read helpers/ because that's where the editing scripts live. After install, don't transcribe anything on your own — just tell me it's ready and wait for me to drop footage into a folder.
```

The agent handles the clone, dependencies, skill registration, and prompts you once for your Doubao speech credentials when they are not already present in `.env`.

Then point your agent at a folder of raw takes:

```bash
cd /path/to/your/videos
claude    # or codex, hermes, etc.
```

And in the session:

> edit these into a launch video

It inventories the sources, proposes a strategy, waits for your OK, then produces the output you confirmed: a preview, a Jianying editable package, subtitles/audio assets, a final MP4, or several versions. All outputs live in `<videos_dir>/edit/` — the skill directory stays clean.

If you already have a full shot list, script, subtitle direction, or table-like edit plan, tell the agent to generate in one pass. It will treat your brief as the confirmed strategy and produce a Jianying import package with editable timeline, subtitles, and audio assets for manual confirmation in Jianying.

Before cutting, the agent should confirm what you want back: preview only, Jianying editable package, subtitles, voiceover/BGM package, final MP4, or several versions. A one-click brief is only complete when it includes target duration/aspect, output shape, and clear subtitle/voiceover/BGM intent. The recommended default is a cut preview plus a Jianying editable package.

## Manual install

Fast macOS install:

```bash
curl -fsSL https://raw.githubusercontent.com/Hermess/video-draft-studio/main/install-mac.sh | bash
```

If you'd rather do it by hand:

```bash
# 1. Clone and symlink into your agent's skills directory
git clone https://github.com/Hermess/video-draft-studio.git ~/Developer/video-use
ln -sfn ~/Developer/video-use ~/.claude/skills/video-draft-studio        # Claude Code
ln -sfn ~/Developer/video-use ~/.claude/skills/video-use                 # legacy alias
# ln -sfn ~/Developer/video-use ~/.codex/skills/video-draft-studio       # Codex
# ln -sfn ~/Developer/video-use ~/.codex/skills/video-use                # legacy alias

# 2. Install deps
cd ~/Developer/video-use
uv sync                         # or: pip install -e .
brew install ffmpeg             # required
python3 -m pip install pyJianYingDraft  # optional legacy plaintext draft export
brew install yt-dlp             # optional, for downloading online sources

# 3. Add your Doubao speech credentials
cp .env.example .env
$EDITOR .env                    # DOUBAO_ASR_APP_ID=..., DOUBAO_ASR_TOKEN=...

# 4. Check required keys, tools, and optional plugins
python helpers/check_install.py
```

## How it works

The LLM never watches the video. It **reads** it — through two layers that together give it everything it needs to cut with word-boundary precision.

<p align="center">
  <img src="static/timeline-view.svg" alt="timeline_view composite — filmstrip + speaker track + waveform + word labels + silence-gap cut candidates" width="100%">
</p>

**Layer 1 — Audio transcript (always loaded).** One Doubao ASR call per source gives word-level timestamps and speaker information when available. All takes pack into a single ~12KB `takes_packed.md` — the LLM's primary reading view.

```
## C0103  (duration: 43.0s, 8 phrases)
  [002.52-005.36] S0 Ninety percent of what a web agent does is completely wasted.
  [006.08-006.74] S0 We fixed this.
```

**Layer 2 — Visual composite (on demand).** `timeline_view` produces a filmstrip + waveform + word labels PNG for any time range. Called only at decision points — ambiguous pauses, retake comparisons, cut-point sanity checks.

> Naive approach: 30,000 frames × 1,500 tokens = **45M tokens of noise**.
> Video Draft Studio: **12KB text + a handful of PNGs**.

Same idea as browser-use giving an LLM a structured DOM instead of a screenshot — but for video.

## Pipeline

```
Transcribe ──> Pack ──> LLM Reasons ──> EDL ──> Cut Preview ──> Jianying FCPXML Review ──> Final Render ──> Self-Eval
                                                                                                      │
                                                                                                      └─ issue? fix + re-render (max 3)
```

The self-eval loop runs `timeline_view` on the _rendered output_ at every cut boundary — catches visual jumps, audio pops, hidden subtitles. You see the preview only after it passes.

## Jianying review package

For modern Jianying Pro, `video-draft-studio` uses FCPXML instead of writing local draft JSON files. The package flow is:

```bash
python helpers/export_fcpxml.py \
  --edl edit/edl.json \
  --subtitles edit/master.srt \
  --voiceover edit/voiceover.mp3 \
  --bgm edit/bgm.mp3 \
  --bgm-plan edit/bgm_plan.json \
  --bgm-candidates edit/bgm_candidates.json \
  --cards edit/location_cards_draft.md \
  --preview edit/preview.mp4 \
  --package-dir edit/jianying_import_package \
  --name "项目名_AI初剪_FCPXML导入版"
```

Import the FCPXML into Jianying first, import SRT through the subtitle panel, then check the separate voiceover/BGM tracks. See [`docs/video-draft-studio-user-manual-zh.md`](./docs/video-draft-studio-user-manual-zh.md) for the simple Chinese user manual, and [`docs/jianying-doubao-workflow.md`](./docs/jianying-doubao-workflow.md) for the full Doubao + Jianying workflow.

## Design principles

1. **Text + on-demand visuals.** No frame-dumping. The transcript is the surface.
2. **Audio is primary, visuals follow.** Cuts come from speech boundaries and silence gaps.
3. **Ask → confirm → execute → self-eval → persist.** Never touch the cut without strategy approval.
4. **Zero assumptions about content type.** Look, ask, then edit.
5. **12 hard rules, artistic freedom elsewhere.** Production-correctness is non-negotiable. Taste isn't.

See [`SKILL.md`](./SKILL.md) for the full production rules and editing craft.
