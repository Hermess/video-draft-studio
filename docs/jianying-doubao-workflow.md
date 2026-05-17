# Doubao + Jianying Review Workflow

这份说明是 `video-draft-studio` 的默认工作流：先用豆包完成语音能力，先出可确认的剪辑版本，再把可调整的时间线、字幕、旁白和音乐一起交给剪映。

如果要给普通用户看，先用更短的图文版：[video-draft-studio 使用手册](./video-draft-studio-user-manual-zh.md)。

## 目标

`video-draft-studio` 不再尝试直接写入现代剪映专业版的本地草稿目录。剪映 6+/10.x 的草稿文件是加密格式，直接生成 `draft_info.json` / `draft_content.json` 很容易出现“看得到草稿、时间线是空的”的问题。

新的交付方式是：

1. `video-draft-studio` 负责策略、转写、粗剪、字幕稿、旁白和素材包。
2. `export_fcpxml.py` 生成 FCPXML 时间线导入包。
3. 剪映负责导入 FCPXML 并生成自己的有效草稿。
4. 用户在剪映里人工确认、拖动字幕、调整音频、最后导出。

## 两种运行模式

### 1. 分阶段确认模式

适合不确定素材节奏、需要先看 AI 判断是否靠谱的项目。

- 先出剪辑方案。
- 同时确认用户想要的输出方式。
- 用户确认后生成无字幕初剪。
- 用户确认初剪后生成字幕、旁白、BGM 和剪映导入包。
- 最后在剪映里人工确认和导出。

### 2. 一键生成草稿模式

适合用户已经给出完整导演稿、剪辑表、字幕文案或旁白方向的项目。

当用户明确说“一键生成”“按这个方案直接剪”“直接出剪映包”时，`video-draft-studio` 可以把用户指令视为已确认导演稿，一次性生成：

- 剪辑好的视频预览；
- 可导入剪映的 FCPXML 时间线；
- 字幕 SRT；
- 豆包旁白或补句音频，如果需要；
- BGM 或音频素材，如果提供；
- `audio_import_plan.json`；
- `JIANying_IMPORT_README.md`。

一键生成的是“可调整草稿包”，不是最终成片。字幕不提前烧录，音频保持独立轨道，最终确认和导出放在剪映里完成。

如果用户没有说清楚输出方式，一键生成前仍然要先确认一次。

## 输出方式确认

每个项目开始剪之前，都要向用户确认这次要交付哪一种：

- **剪辑预览版**：只输出无字幕或临时字幕预览视频，方便先看节奏。
- **剪映可调草稿包**：输出 FCPXML、预览视频、字幕、音频和导入说明，让用户进剪映确认。
- **字幕包**：只生成字幕稿/SRT，暂不烧录。
- **音频包**：生成豆包旁白、补句、BGM 放置计划，暂不合成最终视频。
- **最终 MP4**：在用户明确确认后，才生成烧录字幕/混音后的最终视频。
- **多版本**：例如先给剪映草稿包，再给一个低清预览 MP4。

默认推荐输出是“剪辑预览版 + 剪映可调草稿包”。如果用户已经明确要最终 MP4，再进入烧字幕和混音导出。

## 默认阶段

1. **剪辑方案设计**
   - 先看素材、转写、抽取关键画面。
   - 输出 4-8 句剪辑策略，等待用户确认。

2. **豆包 ASR 转写**
   - 默认使用豆包大模型流式 ASR。
   - 长视频自动分段：静音检测、分段重试、时间轴合并。
   - 输出标准化 JSON 到 `edit/transcripts/`，继续兼容 `takes_packed.md`、`timeline_view.py` 和 `render.py`。

3. **先出无字幕剪辑预览**
   - 先生成 `edl.json` 和 cut-only `preview.mp4`。
   - 这个版本用于判断节奏、画面顺序、内容取舍。
   - 不在这个阶段烧录字幕。

4. **字幕稿**
   - 生成 `master.srt` 或 `subtitle_draft.srt`。
   - 字幕作为单独文件交给剪映导入，保持可编辑。
   - 只有用户确认后，才在最终视频里烧录字幕或由剪映导出字幕版本。

5. **旁白和音频**
   - 默认 TTS/声音复刻只使用豆包。
   - 原始真人音频优先；豆包复刻声音更适合补句、开头、结尾和短旁白。
   - 长旁白要按自然呼吸分段合成，避免一整段干声直接铺上去。
   - 如果用户提供音乐文件夹，先从候选音乐中选择最合适的 BGM，再按视频时长裁剪、淡入淡出、降低音量。
   - BGM 要尽量让重要转场、情绪抬升和结尾落在拍点或乐句上；培训/产品讲解类只做克制卡点，旅行/vlog/切片类可以更明显。

6. **剪映导入包**
   - FCPXML 承载剪辑时间线。
   - SRT 单独导入为字幕。
   - voiceover/BGM 如果提供，会写入 FCPXML 音频轨；同时生成 `audio_import_plan.json` 作为手动放置兜底。

## 导出命令

剪辑确认后，或用户明确要求一键生成草稿包时，生成剪映导入包：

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

如果暂时没有旁白或 BGM，可以省略 `--voiceover` / `--bgm`。脚本仍会生成完整 README 和清单。

## 交付文件

`edit/jianying_import_package/` 里会包含：

- `*_jianying_import.fcpxml`：先导入剪映的时间线文件。
- `*_jianying_import.manifest.json`：机器可读清单。
- `JIANying_IMPORT_README.md`：给人工导入用的步骤说明。
- `audio_import_plan.json`：音频轨放置计划；剪映没读到 FCPXML 音频轨时按它手动拖放。
- `master.srt` 或 `subtitle_draft.srt`：字幕稿，单独导入剪映。
- `voiceover.mp3`：旁白音频，如果提供。
- `bgm.mp3`：背景音乐，如果提供。
- `bgm_plan.json`：BGM 选择、裁剪和卡点计划，如果生成。
- `bgm_candidates.json`：候选音乐排序，如果用户提供多首音乐。
- `preview.mp4`：AI 初剪参考视频，用来对照时间线是否导入正确。
- `location_cards_draft.md`：地点字卡或标题卡说明，如果提供。

## 剪映导入顺序

1. 打开剪映专业版，回到项目首页或新建项目入口。
2. 导入 FCPXML 文件，让剪映生成可编辑时间线，也就是视频草稿。
3. 对照 `preview.mp4`，确认片段顺序和时长。
4. 在字幕/文本面板导入 SRT，不要把字幕提前烧死。
5. 检查旁白和 BGM 是否已经跟着 FCPXML 进入轨道。
6. 如果音频没有出现，按 `audio_import_plan.json` 手动导入并拖到指定起点。
7. 在剪映里调整字幕断句、位置、音量、封面和转场。
8. 用户确认后再由剪映导出最终视频，或把确认后的 EDL/反馈交回 `video-draft-studio` 继续自动渲染。

## 字幕设计

字幕默认原则：

- 先生成可编辑 SRT，不先烧录。
- 每条字幕短一点，适合移动端阅读。
- 口播类视频用自然断句；旅行/亲子类视频可用 8-14 字左右的温和字幕。
- 字幕位置略高，避开平台水印、DJI 水印和底部 UI。
- 最终烧录前必须重新检查字幕是否被贴纸、字卡或画面元素挡住。

## 音频设计

音频默认原则：

- 原始人声优先，AI 旁白只用于补充。
- 旁白单独轨道，BGM 单独轨道，方便剪映里手动调。
- BGM 起点默认 `00:00:00.000`，初始建议约 `-16 dB`，再根据人声调整。
- 用户提供多首音乐时，先生成 `bgm_candidates.json` 和 `bgm_plan.json`，说明为什么选这首、怎么剪、哪些画面点和拍点对齐。
- 卡点是为了让视频更自然，不是让每个剪辑点都撞鼓点。
- AI 旁白听起来假时，优先检查：复刻样本质量、文本标点、语速、呼吸分段、环境底噪和混音，而不是只换导出参数。

## 豆包能力边界

`video-draft-studio` 默认需要植入这些豆包能力：

- **ASR 转写**：本地视频抽音频后走豆包大模型流式 ASR，输出标准化 word JSON。
- **TTS 合成**：使用豆包 TTS / ICL TTS 生成补充旁白。
- **声音复刻**：用已训练或已开通的 speaker id 生成短旁白和补句。

不再把 ElevenLabs 作为默认依赖；如需保留，只能作为显式 legacy/provider fallback，不能进入默认技能流程。
