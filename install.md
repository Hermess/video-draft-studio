---
name: video-draft-studio-install
description: Install video-draft-studio into the current agent and wire up ffmpeg, Doubao speech credentials, Jianying handoff, and media helpers.
---

# video-draft-studio install

中文名：视频草稿工作台。旧名 `video-use` 保留为兼容别名。

Use this file only for first-time install or reconnect. For daily editing, read `SKILL.md`. Always read `helpers/` — that's where the scripts live.

## What you're doing

You're setting up a conversation-driven video draft studio for the user. After install, the user drops raw footage into any folder, runs their agent (`claude`, `codex`, etc.) there, and asks for an edit, draft package, or Jianying handoff. You do the rest by reading `SKILL.md`.

Four things must exist on this machine:

1. The repo cloned somewhere stable. The historical local path can stay `~/Developer/video-use`.
2. `ffmpeg` on `$PATH` (plus optional `yt-dlp` for online sources).
3. The FCPXML handoff helper available for modern Jianying Pro review/import.
4. Doubao speech credentials in `.env` at the repo root (for ASR transcription and optional TTS/voice cloning).

And one thing must be true about the current agent:

5. It can discover `SKILL.md` — either via a global skills directory (`~/.claude/skills/`, `~/.codex/skills/`) or via a `CLAUDE.md` / system-prompt import.

## Default install checklist

The installer should recommend these settings up front, then verify them with
`helpers/check_install.py`.

### Required for the default skill

| Item | Why |
| --- | --- |
| `ffmpeg` / `ffprobe` | Extract audio, cut clips, render previews, cut BGM |
| Python deps from `pyproject.toml` | Transcription, timeline images, BGM tempo/beat analysis |
| `librosa` | Required for real BGM BPM/beat detection |
| Doubao ASR keys | Required for transcription |
| Skill registration | Lets Claude/Codex discover `video-draft-studio` |

Required Doubao ASR fields:

```text
DOUBAO_ASR_URL=wss://openspeech.bytedance.com/api/v3/sauc/bigmodel
DOUBAO_ASR_RESOURCE_ID=volc.bigasr.sauc.duration
DOUBAO_ASR_MODEL=bigmodel
DOUBAO_ASR_APP_ID=<required>
DOUBAO_ASR_TOKEN=<required>
```

### Recommended for the Jianying workflow

| Item | Why |
| --- | --- |
| Jianying Pro / CapCut desktop app | Manual confirmation and final export |
| `export_fcpxml.py` | Editable timeline package for modern Jianying |
| `select_bgm.py` | Choose and cut BGM from user-provided music |

### Optional, installed or configured when needed

| Item | Why |
| --- | --- |
| `yt-dlp` | Pull video/audio sources from URLs |
| Node.js + npm | HyperFrames / Remotion animation slots |
| Manim | Technical/math animation slots |
| `pyJianYingDraft` | Legacy plaintext draft export only |
| Doubao TTS key + voice id | Generate short voiceover or patched lines |
| Doubao voice clone keys + speaker id | Use cloned voice for voiceover |

Optional Doubao voice fields:

```text
DOUBAO_TTS_API_KEY=<optional until voiceover is requested>
DOUBAO_TTS_VOICE=<optional voice id>
DOUBAO_VOICE_CLONE_API_KEY=<optional until clone is requested>
DOUBAO_VOICE_CLONE_APP_ID=<optional until clone is requested>
DOUBAO_VOICE_CLONE_TOKEN=<optional until clone is requested>
DOUBAO_VOICE_CLONE_SPEAKER_ID=<optional existing cloned voice id>
```

## Install prompt contract

- Do everything yourself. Only ask the user for things you cannot generate — missing Doubao credentials, and confirmation before `brew install`.
- Prefer a stable clone path like `~/Developer/video-use` for compatibility (not `/tmp`, not `~/Downloads`).
- The skill references helpers by bare name (`transcribe.py`, `render.py`). That works because SKILL.md and `helpers/` ship together — keep them as siblings when you register the skill.
- After install, verify by running one real command against one real file. Don't declare success on file-existence checks alone.

## Steps

### 1. Clone to a stable path

```bash
test -d ~/Developer/video-use || git clone https://github.com/Hermess/video-draft-studio.git ~/Developer/video-use
cd ~/Developer/video-use
```

If the repo is already there, `git pull --ff-only` and continue.

### 2. Install Python deps

```bash
# Prefer uv if available; fall back to pip.
command -v uv >/dev/null && uv sync || pip install -e .
```

`pyproject.toml` lists `requests`, `websockets`, `librosa`, `matplotlib`, `pillow`, `numpy`, and optional legacy `pyJianYingDraft`. `librosa` is needed for BGM tempo/beat analysis; without it `select_bgm.py` can still cut audio, but beat alignment will fall back to a weaker plan. No console scripts — helpers are invoked directly as `python helpers/<name>.py`.

If the editable install is blocked by an older system Python, install the helper
dependencies directly:

```bash
python3 -m pip install --user \
  requests websockets "librosa>=0.10,<0.12" matplotlib pillow numpy pyJianYingDraft
```

### 3. Install ffmpeg + Jianying handoff (+ optional yt-dlp)

`ffmpeg` and `ffprobe` are hard requirements. Modern Jianying Pro imports the AI cut via FCPXML so Jianying creates its own valid encrypted draft. `pyJianYingDraft` is kept only as a legacy plaintext draft helper. `yt-dlp` is only needed if the user wants to pull sources from URLs. Animation engines such as HyperFrames, Remotion, and Manim are installed lazily the first time a project actually needs them.

```bash
# macOS
command -v ffmpeg >/dev/null || brew install ffmpeg
python3 -m pip show pyJianYingDraft >/dev/null 2>&1 || python3 -m pip install pyJianYingDraft  # optional legacy
command -v yt-dlp >/dev/null || brew install yt-dlp     # optional

# Debian / Ubuntu
# sudo apt-get update && sudo apt-get install -y ffmpeg
# pip install yt-dlp

# Arch
# sudo pacman -S ffmpeg yt-dlp
```

If `brew` / `apt` / `pacman` requires a sudo prompt, tell the user the exact command and wait. Do not invent a password.

### 4. Register the skill with the current agent

Figure out which agent you are running under, and register once. A symlink of the whole repo directory is the right shape — helpers/ needs to sit next to SKILL.md.

- **Claude Code** (`~/.claude/` present):

    ```bash
    mkdir -p ~/.claude/skills
    ln -sfn ~/Developer/video-use ~/.claude/skills/video-draft-studio
    ln -sfn ~/Developer/video-use ~/.claude/skills/video-use  # legacy alias
    ```

- **Codex** (`$CODEX_HOME` set, or `~/.codex/` present):

    ```bash
    mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
    ln -sfn ~/Developer/video-use "${CODEX_HOME:-$HOME/.codex}/skills/video-draft-studio"
    ln -sfn ~/Developer/video-use "${CODEX_HOME:-$HOME/.codex}/skills/video-use"  # legacy alias
    ```

- **Hermes / Openclaw / another agent with a skills directory**: symlink `~/Developer/video-use` into that agent's skills directory under the name `video-draft-studio`, and optionally `video-use` as a legacy alias. If the agent has no skills directory, add a line to its system prompt / config pointing at `~/Developer/video-use/SKILL.md` (e.g. an `@~/Developer/video-use/SKILL.md` import in a `CLAUDE.md`-equivalent).

If you can't tell which agent you're in, ask the user once: "which agent am I running under — Claude Code, Codex, or something else?" Then pick the right target.

### 5. Doubao speech credentials

Doubao ASR does transcription. Without app id and token, nothing transcribes.

1. Check existing state in this order and stop at the first hit:

    ```bash
    # a) env vars already exported
    [ -n "$DOUBAO_ASR_APP_ID" ] && [ -n "$DOUBAO_ASR_TOKEN" ] && echo "env"
    # b) .env at repo root already has them
    grep -q '^DOUBAO_ASR_APP_ID=..' ~/Developer/video-use/.env 2>/dev/null \
      && grep -q '^DOUBAO_ASR_TOKEN=..' ~/Developer/video-use/.env 2>/dev/null \
      && echo "dotenv"
    ```

2. If neither is set, ask the user exactly once:

    > I need Doubao ASR credentials for transcription (`DOUBAO_ASR_APP_ID` and `DOUBAO_ASR_TOKEN`). Paste the missing values here — I'll write them to `~/Developer/video-use/.env`. Or if you already have them exported, say "use env" and I'll skip.

    When the user pastes a key, write it to `~/Developer/video-use/.env`:

    ```bash
    cp ~/Developer/video-use/.env.example ~/Developer/video-use/.env
    $EDITOR ~/Developer/video-use/.env
    chmod 600 ~/Developer/video-use/.env
    ```

    Never echo the key back in tool output. Never commit `.env`.

3. Sanity check with one short real transcription when the user provides a clip. Avoid printing secrets.

    ```bash
    python ~/Developer/video-use/helpers/transcribe.py /path/to/short_clip.mp4 --force --language zh
    ```

### 6. Verify end-to-end

Run one real thing. Prefer the lightest verification that still proves the pipeline is wired up:

```bash
python ~/Developer/video-use/helpers/timeline_view.py --help >/dev/null && echo "helpers OK"
python ~/Developer/video-use/helpers/render.py --help >/dev/null && echo "renderer OK"
python ~/Developer/video-use/helpers/export_fcpxml.py --help >/dev/null && echo "fcpxml exporter OK"
python ~/Developer/video-use/helpers/select_bgm.py --help >/dev/null && echo "bgm helper OK"
python ~/Developer/video-use/helpers/normalize_download.py --help >/dev/null && echo "normalizer OK"
python ~/Developer/video-use/helpers/activate_edl.py --help >/dev/null && echo "edl activation OK"
python ~/Developer/video-use/helpers/check_install.py
ffprobe -version | head -1
```

Full transcription test is optional at install time because it consumes ASR quota. Better to wait until the user hands you their first clip.

### 7. Hand off

Tell the user, in one short message:

- Where the skill is installed (`~/Developer/video-use`).
- That they should `cd` into their footage folder and start their agent there (e.g. `claude`).
- That a good first message is: *"edit these into a launch video"* or *"inventory these takes and propose a strategy."*
- That all outputs land in `<videos_dir>/edit/` — the repo stays clean.
- That AI cuts can be exported as FCPXML for Jianying import, with subtitles, voiceover, BGM, and cards beside it as separate editable/importable assets.

## Keeping the skill current

- `cd ~/Developer/video-use && git pull --ff-only` pulls the latest code. The symlink auto-picks it up on the next run.
- If `pyproject.toml` changed deps, re-run `uv sync` / `pip install -e .` after pulling.

## Cold-start reminders

- Symlink the **whole directory**, not just `SKILL.md`. The helpers need to sit next to it.
- If `.env` exists but the key is empty, treat it the same as missing — don't assume existence means validity.
- `ffmpeg` from static builds works fine. Any modern (≥ 4.x) build is enough.
- FCPXML import into Jianying is the default manual adjustment surface on modern macOS Jianying. Plaintext draft export is legacy only. LosslessCut remains an optional fallback for narrow cut-boundary debugging, but do not make the user learn it for normal review.
- `yt-dlp` is optional. Don't block install on it; install lazily the first time a user asks to pull from a URL.
- Node.js/npm are only needed for HyperFrames or Remotion slots. HyperFrames currently requires Node.js 22+.
- HyperFrames, Remotion, and Manim are optional animation engines. Don't install or prefer one globally during setup; pick the engine per animation slot in `SKILL.md`. HyperFrames can run through `npx --yes hyperframes ...` in the slot directory. Remotion can be scaffolded with `npx create-video@latest` or installed inside the slot before rendering.
- Never run transcription as part of install verification unless the user explicitly asks — hosted ASR costs real money.
- If the user is on Linux without a package manager Claude recognizes, print the manual `ffmpeg` install URL and wait rather than guessing.
