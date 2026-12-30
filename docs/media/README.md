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
| 通用数据基建与评估适配机制 / Shared infrastructure and adapters | [短片](overview-zh.mp4?raw=true) · [字幕](overview-zh.vtt) · [动图](overview-zh.gif) | [Overview](overview-en.mp4?raw=true) · [Captions](overview-en.vtt) · [GIF](overview-en.gif) | 0:25 |
| 以 gorilla/handlers 演示全流程 / From repository to task | [流程](workflow-zh.mp4?raw=true) · [字幕](workflow-zh.vtt) | [Workflow](workflow-en.mp4?raw=true) · [Captions](workflow-en.vtt) | 0:22 |
| 通用基建完整介绍 / LOOM walkthrough | [详解](story-zh.mp4?raw=true) · [字幕](story-zh.vtt) · [封面](story-poster-zh.jpg) | [Walkthrough](story-en.mp4?raw=true) · [Captions](story-en.vtt) · [Cover](story-poster-en.jpg) | 1:16 |

所有影片均采用 H.264 编码：概览与完整介绍为 1600 × 900、30 帧每秒，工作流动画为 1440 × 756；配原创合成配乐与画面解说，可静音观看。需要外挂字幕时，把同名 WebVTT 文件和 MP4 放在一起。概览短片由 NewMoon AI 品牌镜头（`codestorm`、`thread`、`wordring`、`moon`）填入 LOOM 源码剪辑而成；动图为 720 × 405、5 帧每秒的轻量循环预览。

All films use H.264 encoding: overview and walkthrough are 1600 × 900 at 30 fps, and workflow animations are 1440 × 756. Each includes an original synthesized score and on-screen explanations so it can be watched muted. Keep each WebVTT file beside its matching MP4 for external captions. The overview film is cut from NewMoon AI studio shots (`codestorm`, `thread`, `wordring`, `moon`) fed with LOOM source code; its README GIF is a lightweight 720 × 405, 5 fps looping preview.

## 宣传图 / Posters

| 语言 / Language | 1920 × 1080 | 头图 / Banner | 短片封面 / Still |
| --- | --- | --- | --- |
| 中文 | [PNG](poster-zh.png) | [浅色](hero-zh.svg) · [深色](hero-zh-dark.svg) | [JPG](overview-poster-zh.jpg) |
| English | [PNG](poster-en.png) | [Light](hero-en.svg) · [Dark](hero-en-dark.svg) | [JPG](overview-poster-en.jpg) |

[![LOOM 中文宣传图](poster-zh.png)](poster-zh.png)

[![LOOM poster in English](poster-en.png)](poster-en.png)

## 数据与署名 / Sources

- NewMoon AI 提供字标、月面版画、星轨和图标。项目名称、标志和品牌图形沿用 NewMoon AI 的使用规则。
- NewMoon AI artwork and wordmarks retain their brand terms. The films use Tinos, Lato and system CJK/monospace fallbacks. Scores are synthesized with the brand toolkit's `tone.py`. No voice recording or production trace is included.
- [SHA-256](SHA256SUMS) covers the 36 files listed in the media manifest. Use `sha256sum -c SHA256SUMS` from this folder to check a local copy.
