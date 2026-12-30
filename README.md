# quiz-forge

把任意课程题库（`.doc` / `.docx` / `.pdf` / `.txt` / `.md` / `.csv` / `.json`）和可选教材参考书，一键转化为带 **多邻国风格闯关地图、魔性表情包动态反馈、Web Audio 音效、错题本、做题记录** 的单页纯静态刷题网站（可零依赖打开或直接部署到 Nginx / GitHub Pages / Vercel / Cloudflare Pages）。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

---

## 效果预览

<p align="center">
  <a href="./docs/demo/launch-video.mp4">
    <img src="./docs/demo/launch-video-poster.jpg" alt="quiz-forge 21 秒发布视频（点击播放）" width="88%" />
  </a>
  <br />
  <sub><strong>▶ <a href="./docs/demo/launch-video.mp4">点击查看 21 秒发布视频（1080p · 含配乐与音效）</a></strong> · Music: Sascha Ende, <a href="https://ende.app/en">ende.app</a> (CC BY 4.0) · SFX: <a href="https://kenney.nl/">Kenney</a> (CC0)</sub>
</p>

<table>
  <tr>
    <td width="50%" align="center">
      <img src="./docs/screenshots/01-map-hero.png" alt="多邻国风格闯关地图首页" /><br />
      <sub><strong>闯关地图首页</strong>：分章节自动编排单元关卡、星级与 XP 统计</sub>
    </td>
    <td width="50%" align="center">
      <img src="./docs/screenshots/02-stage-gameplay.png" alt="闯关答题与表情包即时反馈" /><br />
      <sub><strong>沉浸式闯关答题</strong>：透明抠图表情包动态反馈 + 原文出处提示</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="./docs/screenshots/03-essay-flashcard.png" alt="主观背诵自评卡与疑虑表情" /><br />
      <sub><strong>名解 / 简答 / 论述背诵卡</strong>：提纲草稿区 + 采分点高亮 + 一键自评入错题本</sub>
    </td>
    <td width="50%" align="center">
      <img src="./docs/screenshots/04-dark-history.png" alt="夜间模式与做题历史记录" /><br />
      <sub><strong>夜间模式 & 做题记录</strong>：自动保存每次时间、用时与正确率</sub>
    </td>
  </tr>
</table>

---

## 核心特性

1. **全题型通吃（五类题型全覆盖）**：
   - **单选题 / 多选题 / 判断题**：即时判分或测验统一交卷；
   - **填空题（`fill`）**：支持单空/多空输入，内置 `|` 同义词兼容、`unordered: true` 不限空序判分，以及回车快捷提交；
   - **主观背诵自评卡（`essay`）**：完美适配 **名词解释 / 简答题 / 论述题**，支持先写提纲自测、展开核心采分点与背诵范文、手动自评「已背熟 / 没记住（自动入错题本）」。
2. **多邻国风格关卡地图**：按章节自动聚簇并分配单元主题色，每关默认 ~10 题，全关卡开放，支持星级（★/★★/★★★）、连击火焰、经验值 XP 与通关彩带粒子动效。
3. **六大刷题模式 + 全模式断点续答**：
   - **闯关地图**：分章节趣味挑战；答到一半点击「✕ 暂存退出」、刷新或切设备都会按关自动保存断点（题号、已答、连击、XP），回到地图会显示 **「⏸ 继续第 X 关」** 快捷条与节点「继续 N/M」气泡，直接接着答，也支持随时「↺ 重开」；
   - **顺序刷题**：自动记住上次停留的精确题号（未记过位置时默认跳到第一道未答题），进度本地持久化，支持「重新开始」（重开前自动归档上轮记录）；
   - **随机测验**：乱序抽题、模拟交卷判分，未交卷前自动保存抽题顺序与已选答案，离开回来直接继续答完；
   - **背题模式**：直接展开答案与教材页码/原文出处，自动记住上次浏览题号；
   - **错题本**：支持断点续刷未完成的本轮错题（点「重新洗牌」才重置），可一键移出已掌握题目；
   - **收藏夹** + **题型筛选** + **自动去重** + **实时搜索**。
4. **表情包互动与 6 种 CSS 动效**：内置 6 张透明抠图表情包（`idle` / `think` / `doubt` / `happy` / `combo` / `oops`），支持多选或测验待确认时的「真的假的？」歪头互动，并可一键切换「热梗 / 助学」台词与静音开关。
5. **做题记录 & AI 复盘导出**：
   - **做题记录**：自动记录每次闯关、随机测验交卷、顺序重开及错题重刷的时间、用时与正确率，支持按模式筛选及随时点击「保存当前成绩」打卡；
   - **本轮总结**：分题型、分章节正确率诊断，支持一键复制格式化错题报告发给 AI 复盘。
6. **手机竖屏深度适配**：针对 `≤640px` 小屏优化了顶栏空间占用——模式标签栏采用单行横向平滑滚动、品牌标题自动截断不折行、底部角标改为静态居中排布，彻底杜绝遮挡答题卡按钮或横向溢出。
7. **多科合集大厅（Multi-Subject Hub）**：自带 `scripts/build_hub.py` 与 `resources/hub_template.html`，可将多门课程的 JSON 题库、独立 `quiz-forge` HTML 或 `<iframe srcdoc>` 合集一键打包成带统一门户（跨科汇总已刷题数 / 错题数 / 总 XP / 做题记录）、共享去重表情包资源及 `← 科目大厅` 导航的静态多科网站。
8. **可选多端云同步（Multi-Device Cloud Sync）**：自带零第三方依赖的 `scripts/sync_server.py`（Python 标准库 + SQLite WAL）与 `resources/sync.js`——构建时传入 `--sync-api /api/sync` 即可启用「☁ 云同步」，免注册一键生成随机 12 位专属同步码（支持复制一键绑定链接），在电脑、平板、手机间自动按字段智能合并星级、错题本（含移出同步）、收藏与做题记录；纯静态构建默认零侵入隐藏。
9. **一键提取与自定义扩展**：
   - 自带 Word 红色字答案 / 高亮标注自动提取脚本（`.doc` / `.docx` / `.pdf`）；
   - 自带白底图片批量抠图脚本，可将 6 张表情包换成任意你喜欢的形象。

---

## 安装给你的 AI Agent 使用

支持 **Antigravity、Claude Code、Codex、Cursor、OpenCode** 等兼容 `.agents/skills` / `SKILL.md` 规范的 Agent：

### 方式 A：CLI 一键安装（推荐）

```bash
npx skills add ess434879-dotcom/quiz-forge
```

### 方式 B：Git Clone 到全局或项目 Skills 目录

```bash
# 安装到全局 skills 目录（Windows PowerShell）
git clone https://github.com/ess434879-dotcom/quiz-forge.git "$env:USERPROFILE\.agents\skills\quiz-forge"

# 安装到全局 skills 目录（macOS / Linux）
git clone https://github.com/ess434879-dotcom/quiz-forge.git ~/.agents/skills/quiz-forge
```

安装完成后，把题库文件（和可选教材 PDF）丢给 Agent 并发送：

> “用 `quiz-forge` 技能，把这份题库做成闯关刷题网站（有教材 PDF 时对照核对答案并附原文页码出处）。”

---

## 本地快速试用（手动命令行）

依赖：Python 3.9+（无需额外前端打包工具）。

```bash
# 1. 用自带示例题库生成单科网站并启动本地预览（http://127.0.0.1:8765/）
python scripts/build_quiz.py examples/sample_questions.json --out-dir ./dist --title "计算机网络刷题系统" --serve 8765

# 2. 用自带双科示例生成多科刷题大厅（门户 + 共享贴图 + 子科路由）
python scripts/build_hub.py examples/sample_hub.json --out-dir ./dist-hub --serve 8766

# 3. （可选）启用多端云同步：构建时传入 --sync-api 并启动零依赖同步服务
python scripts/build_hub.py examples/sample_hub.json --out-dir ./dist-hub --sync-api /api/sync
python scripts/sync_server.py --host 127.0.0.1 --port 8787 --db ./quiz_sync.db
# 配合 Nginx 添加 location /api/sync/ { proxy_pass http://127.0.0.1:8787/api/sync/; } 即可同源使用
```

提取带红字答案标注的 `.doc` / `.docx` 或 `.pdf` 文本：

```bash
python scripts/extract_doc.py your_bank.docx --out extracted.txt
```

使用自己的 6 张浅底表情包图替换默认贴图：

```bash
pip install pillow numpy
python scripts/cutout_sticker.py --map "idle=1.jpg,think=2.jpg,doubt=3.jpg,happy=4.jpg,combo=5.jpg,oops=6.jpg" --out-dir ./dist/assets
```

---

## 部署生成后的刷题网站

执行 `build_quiz.py`（单科）或 `build_hub.py`（多科大厅）后，输出目录只包含纯静态文件：

```text
# 单科输出（build_quiz.py）
dist/
├── index.html
└── assets/
    ├── idle.png / think.png / doubt.png
    └── happy.png / combo.png / oops.png

# 多科大厅输出（build_hub.py）
dist-hub/
├── index.html          # 多科门户首页（实时聚合各科 localStorage 进度）
├── assets/             # 全站共享 6 张去重透明贴图
├── networks/index.html # 子科 1（自动注入「← 科目大厅」与手机端优化）
└── os/index.html       # 子科 2
```

可以直接托管到任何静态服务器或云平台（**GitHub Pages、Cloudflare Pages、Vercel、Nginx / 腾讯云 Lighthouse** `/var/www/...` 等）。

---

## 目录说明

- `SKILL.md`：Agent 主运行手册
- `references/schema.md`：标准题库 JSON、`config.json` 与多科大厅 `hub.json` 配置说明
- `resources/template.html`：通用响应式单科前端模板（含手机竖屏布局优化）
- `resources/hub_template.html`：多科刷题大厅门户模板
- `resources/sync.js`：可选多端云同步前端组件（随机同步码 + 一键绑定链接 + 自动防抖同步）
- `resources/assets/*.png`：内置 6 张透明抠图表情包素材
- `scripts/extract_doc.py`：`.doc` / `.docx` / `.pdf` / `.txt` 文本与红字标注提取工具
- `scripts/cutout_sticker.py`：透明 PNG 表情包批处理抠图工具
- `scripts/build_quiz.py`：单科题库验证、去重、分关与构建脚本
- `scripts/build_hub.py`：多科合集门户打包脚本（支持 JSON、独立 HTML 与 `iframe srcdoc` 合集）
- `scripts/sync_server.py`：零依赖 Python + SQLite 多端云同步后端（SHA-256 哈希存码 + 字段级 LWW 合并）
- `examples/sample_questions.json` / `examples/sample_os_questions.json` / `examples/sample_hub.json`：单科与多科大厅示例

## License

[MIT](./LICENSE)

<sub>Note: The demo video soundtrack in `docs/demo/launch-video.mp4` ("Happy Beats / Business Moves Vol. 1" by Sascha Ende, [ende.app](https://ende.app/en)) is licensed under [CC BY 4.0](https://ende.app/en/standard-license) and is not covered by the MIT license.</sub>
