# LOOM · 视频与宣传图 / Films and artwork

[中文首页](../../README.zh-CN.md) · [English](../../README.md)

## 项目结构 / Architecture

| 阅读顺序 / Guide | 中文 | English |
| --- | --- | --- |
| 仓库环境、题型适配与统一基建 / Shared infrastructure | [浅色](system-zh.svg) · [深色](system-zh-dark.svg) | [Light](system-en.svg) · [Dark](system-en-dark.svg) |
| 候选、验收、交付与退修 / Review and revision paths | [浅色](rounds-zh.svg) · [深色](rounds-zh-dark.svg) | [Light](rounds-en.svg) · [Dark](rounds-en-dark.svg) |

[手机竖版](rounds-zh-mobile.svg) · [手机深色版](rounds-zh-mobile-dark.svg) · [Mobile](rounds-en-mobile.svg) · [Mobile dark](rounds-en-mobile-dark.svg)

在根目录运行 `python3 assets/render_rounds.py` 可生成流程图并更新校验值。实线表示交接，虚线表示需要修订的路径。静态阅读可打开[中文版](rounds-zh.svg#still)或[英文版](rounds-en.svg#still)。

[Edit the workflow source](../../assets/render_rounds.py) and run `python3 assets/render_rounds.py` from the repository root. Check all eight SVGs and their entries in the manifest with `python3 assets/render_rounds.py --check`. Solid lines show handoffs and dashed lines show revisions. The diagram remains complete with reduced motion enabled.

## 影片 / Films

| 内容 / Film | 中文 | English | 时长 / Length |
| --- | --- | --- | --- |
| 通用数据基建与评估适配机制 / Did the patch hold? | [短片](overview-zh.mp4?raw=true) · [字幕](overview-zh.vtt) · [动图](overview-zh.gif) | [Overview](overview-en.mp4?raw=true) · [Captions](overview-en.vtt) · [GIF](overview-en.gif) | 0:22 / 0:28 |
| 以 gorilla/handlers 演示全流程 / From repository to delivery | [流程](workflow-zh.mp4?raw=true) · [字幕](workflow-zh.vtt) | [Workflow](workflow-en.mp4?raw=true) · [Captions](workflow-en.vtt) | 0:22 / 0:24 |
| 同一题包，三份答卷 / One task, three submissions | [详解](story-zh.mp4?raw=true) · [字幕](story-zh.vtt) · [封面](story-poster-zh.jpg) | [Walkthrough](story-en.mp4?raw=true) · [Captions](story-en.vtt) · [Cover](story-poster-en.jpg) | 1:36 |

视频采用 1600 × 900、24 帧每秒的 H.264，配有原创器乐与画面解说；其中 `overview-zh.mp4` 为 1600 × 900、30 fps（22 秒），`workflow-zh.mp4` 为 1440 × 756 工作流动画导出（22 秒）。可以静音观看。需要外挂字幕时，把同名 WebVTT 文件和 MP4 放在一起。

Each film includes on-screen explanations, chapters and an original instrumental score. The MP4 files use H.264 at 1600 × 900 and 24 fps. For separate text captions, keep each WebVTT file beside its matching video.

## 宣传图 / Posters

| 语言 / Language | 1920 × 1080 | 矢量 / Vector | 头图 / Banner | 短片封面 / Still |
| --- | --- | --- | --- | --- |
| 中文 | [PNG](poster-zh.png) | [SVG](poster-zh.svg) | [浅色](hero-zh.svg) · [深色](hero-zh-dark.svg) | [JPG](overview-poster-zh.jpg) |
| English | [PNG](poster-en.png) | [SVG](poster-en.svg) | [Light](hero-en.svg) · [Dark](hero-en-dark.svg) | [JPG](overview-poster-en.jpg) |

[![LOOM 中文宣传图](poster-zh.png)](poster-zh.svg)

[![LOOM poster in English](poster-en.png)](poster-en.svg)

## 数据与署名 / Sources

- 压缩协商演示来自[可复跑示例](../../examples/quickstart/README.zh-CN.md)。三份答卷在同一套八项检查中分别通过四、五、八项。这个教学示例单独计数。
- [The example](../../examples/quickstart/README.md) is separate from the [2026-12-26 snapshot](../data/snapshot.json). Counts come from the [task table](../data/pipelines.csv). The 7,001 training sessions include 6,796 delivered attempts and 205 additional reverified submissions.
- NewMoon AI 提供字标、月面版画、星轨和图标。视觉素材使用组织品牌库的 `4d67a62` 版本。项目名称、标志和品牌图形沿用 NewMoon AI 的使用规则。
- NewMoon AI artwork and wordmarks retain their brand terms. The films use Tinos, Lato, Noto Sans CJK SC and DejaVu Sans Mono. The diagrams use system font fallbacks. The animations and scores were produced for LOOM. The soundtracks were generated with Sound. No voice recording or production trace is included.
- [SHA-256](SHA256SUMS) covers the 38 files listed in the media manifest. Use `sha256sum -c SHA256SUMS` from this folder to check a local copy.
