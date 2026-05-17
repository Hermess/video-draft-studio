#!/bin/bash
# video-draft-studio Mac 本机一键安装脚本
# 复制到 Mac 终端运行即可

set -e

REPO_URL="${VIDEO_DRAFT_STUDIO_REPO_URL:-https://github.com/Hermess/video-draft-studio.git}"
REPO_DIR="${VIDEO_DRAFT_STUDIO_HOME:-$HOME/Developer/video-use}"

echo "=== video-draft-studio（视频草稿工作台）Mac 安装 ==="

mkdir -p "$(dirname "$REPO_DIR")"
if [ ! -d "$REPO_DIR/.git" ]; then
    echo "📦 下载技能包到 $REPO_DIR ..."
    command -v git >/dev/null 2>&1 || {
        echo "缺少 git。请先安装 Xcode Command Line Tools: xcode-select --install"
        exit 1
    }
    git clone "$REPO_URL" "$REPO_DIR"
else
    echo "📦 更新已有技能包..."
    git -C "$REPO_DIR" pull --ff-only || true
fi

cd "$REPO_DIR"

# 1. Python 依赖
echo "🐍 安装 Python 依赖..."
if command -v uv >/dev/null 2>&1; then
    uv sync
elif command -v pip3 >/dev/null 2>&1; then
    pip3 install -e . || true
fi
python3 -m pip install --user \
    requests websockets "librosa>=0.10,<0.12" matplotlib pillow numpy pyJianYingDraft

# 2. ffmpeg
echo "🎬 检查 ffmpeg..."
command -v ffmpeg >/dev/null 2>&1 || brew install ffmpeg

# 3. yt-dlp (可选)
echo "📥 检查 yt-dlp..."
command -v yt-dlp >/dev/null 2>&1 || brew install yt-dlp

# 4. 剪映导入工作流
echo "✂️ 准备剪映 FCPXML 导入工作流..."
if [ ! -d "/Applications/剪映专业版.app" ] && [ ! -d "/Applications/VideoFusion-macOS.app" ] && [ ! -d "$HOME/Applications/剪映专业版.app" ] && [ ! -d "$HOME/Applications/VideoFusion-macOS.app" ] && [ ! -d "/Applications/CapCut.app" ]; then
    echo "⚠️ 未检测到剪映专业版/CapCut。可继续安装 skill，但需要安装剪映才能人工确认和导出。"
fi

# 5. 注册 skill
echo "🔗 注册 skill..."
mkdir -p "$HOME/.claude/skills"
ln -sfn "$REPO_DIR" "$HOME/.claude/skills/video-use"
ln -sfn "$REPO_DIR" "$HOME/.claude/skills/video-draft-studio"
mkdir -p "${CODEX_HOME:-$HOME/.codex}/skills"
ln -sfn "$REPO_DIR" "${CODEX_HOME:-$HOME/.codex}/skills/video-use"
ln -sfn "$REPO_DIR" "${CODEX_HOME:-$HOME/.codex}/skills/video-draft-studio"

# 6. 验证
python3 "$REPO_DIR/helpers/timeline_view.py" --help >/dev/null && echo "✅ helpers OK"
python3 "$REPO_DIR/helpers/render.py" --help >/dev/null && echo "✅ renderer OK"
python3 "$REPO_DIR/helpers/export_fcpxml.py" --help >/dev/null && echo "✅ Jianying FCPXML exporter OK"
python3 "$REPO_DIR/helpers/select_bgm.py" --help >/dev/null && echo "✅ BGM selector OK"
python3 "$REPO_DIR/helpers/normalize_download.py" --help >/dev/null && echo "✅ download normalizer OK"
python3 "$REPO_DIR/helpers/activate_edl.py" --help >/dev/null && echo "✅ EDL activation OK"
python3 "$REPO_DIR/helpers/check_install.py" || true
ffmpeg -version 2>&1 | head -1

echo ""
echo "=== 安装完成! ==="
echo "接下来配置豆包语音参数（ASR 为必填，TTS/声音复刻为可选）:"
echo "  cp ~/Developer/video-use/.env.example ~/Developer/video-use/.env"
echo "  \$EDITOR ~/Developer/video-use/.env && chmod 600 ~/Developer/video-use/.env"
echo ""
echo "必填:"
echo "  DOUBAO_ASR_APP_ID"
echo "  DOUBAO_ASR_TOKEN"
echo "  DOUBAO_ASR_URL"
echo ""
echo "需要 AI 旁白/声音复刻时再填:"
echo "  DOUBAO_TTS_API_KEY / DOUBAO_TTS_VOICE"
echo "  DOUBAO_VOICE_CLONE_API_KEY / DOUBAO_VOICE_CLONE_APP_ID / DOUBAO_VOICE_CLONE_TOKEN / DOUBAO_VOICE_CLONE_SPEAKER_ID"
echo ""
echo "🚀 使用: cd 到视频目录 → 运行 claude → 输入 \"edit these into a launch video\""
echo "🧭 人工调整: 初剪会导出 FCPXML，剪映导入后即可继续调整；字幕/旁白作为独立素材一并交付"
