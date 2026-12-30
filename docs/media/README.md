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

为保持代码仓库克隆轻量化，完整 H.264 演示影片与动图已移出 Git 主分支；本目录保留全部矢量交互架构图（SVG）与宣传封面。

To keep repository clones lightweight, full H.264 demo films and GIFs are archived outside the main Git tree; all animated SVG architecture diagrams and posters remain in this folder.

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
- [SHA-256](SHA256SUMS) covers the 22 files listed in the media manifest. Use `sha256sum -c SHA256SUMS` from this folder to check a local copy.
