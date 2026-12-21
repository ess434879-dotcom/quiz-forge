# Quiz Forge JSON Schema & Config Reference

## 1. Input Questions JSON (`questions.json`)

Either a top-level JSON array `[ ...questionObjects ]` OR `{ "config": { ... }, "questions": [ ... ] }`.

### Question Object Fields

| Field | Type | Required | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `number` | Recommended | Sequential integer `1..N` (auto-assigned if omitted). |
| `origNo` | `number` | Optional | Original question number in the source document (defaults to `id`). |
| `type` | `string` | **Yes** | `"single"`, `"multi"`, `"judge"`, `"fill"`, or `"essay"` (builder also accepts Chinese aliases like `"单选"`, `"多选"`, `"判断"`, `"填空"`, `"简答"`, `"名解"`, `"论述"`). |
| `chapter` | `string` | Recommended | Chapter or topic name, e.g. `"第一章 函数与极限"`. Drives Duolingo map units & chapter diagnostics. |
| `stem` | `string` | **Yes** | Question prompt text. |
| `options` | `array` | For `single`/`multi` | List of `{"key": "A", "text": "..."}` (or plain strings `["opt A", ...]` auto-keyed `A,B,C...`). Must be `[]` for `judge`/`fill`/`essay`. |
| `answer` | `string \| string[] \| boolean` | **Yes** | `"A"` for `single`; `["A","C","D"]` for `multi`; `true`/`false` for `judge`; `["空1|同义写法", "空2"]` for `fill`; full model answer string for `essay`. |
| `unordered` | `boolean` | Optional (`fill` only) | Set `true` when multi-blank answers may appear in any order (e.g. `"互斥性"` and `"穷尽性"`). |
| `cardTag` | `string` | Optional (`essay` only) | Display badge, e.g. `"名词解释"`, `"简答题"`, `"论述题"`. |
| `keyPoints` | `string[]` | Optional (`essay` only) | Highlighted grading key points displayed above the full model answer. |
| `explanation` | `string` | Optional | Rationale + textbook citation. Lines starting with `【教材`, `【原文`, `【参考`, `【出处`, or custom `citePrefixes` render in a highlighted citation box. |
| `isDuplicateOf` | `number \| null` | Optional | Automatically populated by `build_quiz.py` based on normalized `(type, stem)` if omitted. |

### Minimal Example

```json
[
  {
    "id": 1,
    "origNo": 1,
    "type": "single",
    "chapter": "第一章 导论",
    "stem": "下列哪一项最能体现该课程的核心观点？",
    "options": [
      { "key": "A", "text": "选项甲" },
      { "key": "B", "text": "选项乙" },
      { "key": "C", "text": "选项丙" },
      { "key": "D", "text": "选项丁" }
    ],
    "answer": "B",
    "explanation": "B 表述完整准确。\n【教材 P.12】原文依据……"
  },
  {
    "id": 2,
    "origNo": 1,
    "type": "multi",
    "chapter": "第一章 导论",
    "stem": "以下表述正确的有（ ）。",
    "options": [
      { "key": "A", "text": "要点一" },
      { "key": "B", "text": "错误干扰项" },
      { "key": "C", "text": "要点二" },
      { "key": "D", "text": "要点三" }
    ],
    "answer": ["A", "C", "D"],
    "explanation": "要点一、二、三符合教材原文。"
  },
  {
    "id": 3,
    "origNo": 1,
    "type": "judge",
    "chapter": "第二章 进阶专题",
    "stem": "该判断表述完全成立。（ ）",
    "options": [],
    "answer": true,
    "explanation": "该表述正确。"
  }
]
```

## 2. Optional `config.json` Fields

```json
{
  "title": "高等数学客观题刷题系统",
  "subtitle": "全考点关卡制 · 错题复盘",
  "subjectShort": "高数刷题",
  "textbookLabel": "教材核心定理",
  "storageKey": "gaoshu_quiz_v1",
  "version": "V1.0",
  "authorLine": "V1.0 · powered by quiz-forge",
  "levelSize": 10,
  "citePrefixes": ["【教材", "【定理", "【原文"],
  "changelogItems": [
    "覆盖全部客观题并按章节自动划分闯关单元。",
    "支持做题记录（时间/用时/正确率）、随机测验与乱序错题重刷。"
  ],
  "unitSpecs": [
    {
      "id": "u1",
      "tag": "UNIT 1 · 第一章",
      "name": "函数与极限",
      "chapters": ["第一章 函数与极限"],
      "color": "#dc2626",
      "dark": "#991b1b",
      "sizes": [10, 10, 8]
    }
  ]
}
```

> If `unitSpecs` is omitted or empty, the frontend automatically builds colored units in chapter order and splits each chapter cleanly into ~`levelSize` questions per level!

## 3. Mascot Sticker Moods (`assets/*.png`)

| Filename | Mood | CSS Animation | When Shown |
| :--- | :--- | :--- | :--- |
| `idle.png` | Idle / Recite / 1-2★ Clear | `mFloat` (2.8s float loop) | Map hero (0 cleared), recite mode, 1-2★ clear |
| `think.png` | Thinking | `mFloat` (2.8s float loop) | Unanswered normal question |
| `doubt.png` | Pending Pick ("真的假的？") | `mTilt` (0.55s x2 tilt) | Option(s) picked before final submit (exam / multi-select) |
| `happy.png` | Correct | `mBounce` (0.65s x2 bounce) | Correct answer (combo < 2) |
| `combo.png` | Streak / 3★ Clear / Returning Hero | `mFlex` (0.45s x1 pop) | Streak >= 2, returning map hero, 100% 3★ clear, wrong-book mastery |
| `oops.png` | Wrong / Wrong-Book | `mWobble` (0.55s x2 wobble) | Wrong answer, wrong-book question, 0★ fail |

## 4. Multi-Subject Hub Config (`hub.json`)

Used by `scripts/build_hub.py` to generate a unified portal (`index.html`) + shared `assets/*.png` + `/<slug>/index.html` sub-sites with live cross-subject `localStorage` KPIs and `← 科目大厅` navigation.

```json
{
  "title": "期末全科刷题大厅",
  "badge": "2 科 · 120 题",
  "heroTitle": "欢迎进入多科刷题大厅",
  "heroSub": "多科同源独立存档，支持闯关地图、错题本、做题记录与手机竖屏适配。",
  "backLabel": "← 科目大厅",
  "footer": "期末全科刷题大厅 · powered by quiz-forge",
  "courses": [
    {
      "slug": "networks",
      "icon": "网",
      "accent": "#d1242f",
      "title": "计算机网络",
      "desc": "单选 / 多选 / 判断 / 填空 / 简答全题型",
      "tags": ["五类全题型", "含主观背诵卡"],
      "sourceJson": "./sample_questions.json"
    },
    {
      "slug": "existing-course",
      "icon": "历",
      "accent": "#0f766e",
      "title": "已有单科站点",
      "desc": "直接并入已生成的 quiz-forge HTML，保留原 localStorage 存档",
      "tags": ["原存档无缝保留"],
      "sourceHtml": "../existing-quiz/index.html"
    },
    {
      "slug": "from-bundle",
      "icon": "合",
      "accent": "#2563eb",
      "title": "从 iframe 合集拆分",
      "desc": "自动抽离 srcdoc 并去重内联 base64 贴图为共享 PNG",
      "tags": ["自动去重体积"],
      "bundleHtml": "../merged-bundle.html",
      "frameId": "frame-course-1",
      "extraNote": "+ 20 主观"
    }
  ]
}
```

### Course Entry Source Modes (pick one per course)

| Mode | Required Fields | Behavior |
| :--- | :--- | :--- |
| Compile JSON | `sourceJson` (+ optional `config`) | Compiles via `resources/template.html` and auto-extracts `storageKey` & unique `total`. |
| Merge HTML | `sourceHtml` | Reads standalone `index.html`, rewrites stickers to shared `assets/*.png`, injects `← 科目大厅` + mobile CSS polish, auto-detects `storageKey` & `total`. |
| Split Bundle | `bundleHtml` + `frameId` | Unescapes `<iframe id="<frameId>" srcdoc="...">`, strips duplicate base64 stickers to shared `assets/*.png`, injects `← 科目大厅` + mobile CSS polish. |

## 5. Optional Multi-Device Cloud Sync (`sync_server.py` + `sync.js`)

Set `"syncApi": "/api/sync"` in `hub.json` / `config.json` (or pass `--sync-api /api/sync` to `build_quiz.py` / `build_hub.py`) to enable the topbar **「☁ 云同步」** widget.

### HTTP API (`scripts/sync_server.py`)

| Endpoint | Method | Body / Response |
| :--- | :--- | :--- |
| `/api/sync/health` | `GET` | `{"ok": true, "service": "quiz-forge-sync", "version": "1.0"}` |
| `/api/sync/create` | `POST` | Body `{ "courses": {...}, "meta": {...} }` → generates random `XXXX-XXXX-XXXX` code, stores SHA-256 hash in SQLite WAL DB, returns `{ "ok": true, "code", "revision", "updatedAt" }`. |
| `/api/sync/pull` | `POST` | Body `{ "code": "XXXX-XXXX-XXXX" }` → verifies vault exists (`404` on unknown code), returns `{ "ok": true, "revision", "updatedAt", "courses", "meta" }`. |
| `/api/sync/push` | `POST` | Body `{ "code", "courses", "meta", "mode": "merge" \| "overwrite" }` → runs field-level smart merge (or explicit overwrite) inside SQLite transaction and returns canonical merged state. |

### Smart Merge Rules (`mode: "merge"`)
- `levels`: per-level `cleared = OR`, `stars = max`, `bestRate = max`.
- `answers`: per-question Last-Write-Wins via client diff timestamps (ties prefer `correct: true`).
- `wrongs` & `favs`: LWW-Element-Set so removing mastered questions or unfavoriting propagates cleanly across devices.
- `history`: deduplicated union sorted by `timestamp` descending (up to 120 records).
- `xp` & `bestStreak`: `max(cloud, local)`.
- `resume`: per-level paused stage checkpoints merged by `updatedAt` (auto-cleared when another device finishes/discards the level via `stageClearedAt`), plus LWW merge for unfinished `exam` / `wrong` sessions and classic mode `positions`.
- Extra course-specific objects (e.g. subjective self-test `recall`): preserved via shallow key merge.
- Per-device `theme` and `sound` preferences remain independent on each device during normal merges.
