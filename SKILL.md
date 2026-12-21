---
name: quiz-forge
description: >-
  Convert any raw question bank (.doc, .docx, .pdf, .txt, .md, .csv, .json) and optional textbook/reference PDF
  into a standalone interactive quiz web app (index.html + transparent PNG sticker assets). Features a Duolingo-style
  chapter-level map, sequential practice, random exam, recite mode, shuffled wrong-question drill, favorites,
  automatic attempt history records (timestamp, duration, score), Web Audio SFX, responsive dark/light UI,
  and 6 meme stickers with pre-submit "真的假的" doubt reactions. Use when a user provides a question bank or
  review document and wants to turn it into an interactive quiz / exam-prep web application.
---

# Quiz Forge (`quiz-forge`)

Build a polished, single-directory interactive objective-question quiz web app from any user-provided question bank.

## Bundled Files

- Template frontend: [resources/template.html](./resources/template.html) (mobile-portrait responsive: horizontal-scroll mode tabs, compact header, static non-occluding footer)
- Multi-subject portal template: [resources/hub_template.html](./resources/hub_template.html)
- Optional multi-device cloud sync widget: [resources/sync.js](./resources/sync.js) (inactive unless `--sync-api` / `syncApi` is set)
- Default 6 transparent PNG meme stickers: [resources/assets/](./resources/assets) (`idle.png`, `think.png`, `doubt.png`, `happy.png`, `combo.png`, `oops.png`)
- Document extractor (`.doc` / `.docx` / `.pdf` / `.txt` / `.md`): [scripts/extract_doc.py](./scripts/extract_doc.py)
- Custom sticker cutout tool: [scripts/cutout_sticker.py](./scripts/cutout_sticker.py)
- Single-course quiz compiler & local server: [scripts/build_quiz.py](./scripts/build_quiz.py)
- Multi-subject portal hub builder: [scripts/build_hub.py](./scripts/build_hub.py)
- Zero-dependency Python + SQLite cloud sync backend: [scripts/sync_server.py](./scripts/sync_server.py)
- JSON schema & hub config options: [references/schema.md](./references/schema.md)

---

## Workflow

### Step 1: Collect Inputs & Preferences

Check what files the user supplied:
1. **Question bank** (required): `.doc`, `.docx`, `.pdf`, `.txt`, `.md`, `.csv`, or structured `.json`.
2. **Textbook / reference PDF** (optional): If provided, verify answer keys against the textbook and extract exact citations (`【教材 P.X】...`).
3. **Custom meme stickers** (optional): If omitted, `build_quiz.py` automatically bundles the 6 ready-to-use transparent Nailong PNGs. If the user uploads 6 custom images, map them to `idle`, `think`, `doubt`, `happy`, `combo`, `oops` and cut out backgrounds via Step 4.
4. **Branding** (optional): Title (e.g. `高等数学客观题刷题系统`), short name (`高数刷题`), bottom-right version/credit line, output directory.

### Step 2: Extract Text & Color Answer Cues

Many Word review materials mark correct answers or true/false error spans in **red font** or **highlight** rather than typing answer letters separately.

Run:
```bash
python "<SKILL_DIR>/scripts/extract_doc.py" "<input_file>" --out extracted.txt
```
- On Windows with Microsoft Word installed, `.doc` extracts paragraph & character `<RED>...</RED>` tags via Word COM.
- `.docx` parses `word/document.xml` directly and emits `<RED>...</RED>` and `<MARK>...</MARK>` tags.
- `.pdf` extracts page-indexed text (`--- PAGE N ---`).

### Step 3: Parse, Deduplicate, Tag Chapters & Verify

Write a small parsing script (or normalize directly) producing `questions.json` following [references/schema.md](./references/schema.md):
- Allowed `type`: `"single"` | `"multi"` | `"judge"` | `"fill"` (single or multi-blank auto-graded with `|` synonym support and optional `"unordered": true`) | `"essay"` (flashcard with `"cardTag": "名词解释|简答题|论述题"`, `"keyPoints"`, and self-rating buttons feeding XP, wrong book & history).
- Clean merged numbers, missing `A/B/C/D` prefixes, and full-width whitespace; report any malformed items before continuing.
- Assign a meaningful `"chapter"` string to every question (e.g. `"第一章 ..."`). Chapters control both the Duolingo map units and the per-chapter weakness diagnostics.
- **If a textbook PDF/reference was provided**:
  - Cross-check questions against the textbook text. Fix clear errata (and mention them to the user!) instead of blindly propagating answer typos from Word banks.
  - Append a citation line starting with `【教材 P.X】...` (or custom prefix) into `"explanation"` so Recite Mode (`背题模式`) and feedback cards display the highlighted source quote.
- `build_quiz.py` automatically computes `isDuplicateOf` from normalized `(type, stem)` while preserving both unique (`自动去重`) and full views.

### Step 4: (Optional) Prepare Custom Stickers

Skip this step to use the bundled transparent Nailong PNGs. If the user provides custom images (JPG/PNG on white/light backgrounds):
```bash
python "<SKILL_DIR>/scripts/cutout_sticker.py" --map "idle=1.jpg,think=2.jpg,doubt=3.jpg,happy=4.jpg,combo=5.jpg,oops=6.jpg" --out-dir "<out-dir>/assets"
```
Inspect the generated PNGs visually before bundling.

### Step 5: Build the Quiz Web App

Run:
```bash
python "<SKILL_DIR>/scripts/build_quiz.py" questions.json --out-dir "<out-dir>" --title "课程名称客观题刷题系统" --subject "课程简称"
```
Optional flags:
- `--config config.json` for custom `unitSpecs` (colors/level splits), `citePrefixes`, `storageKey`, or `changelogItems`
- `--author "V1.0 · powered by <name>"` to customize the bottom-right clickable changelog badge
- `--level-size 10` to adjust questions per Duolingo level
- `--assets-dir <dir>` to override default stickers
- `--serve 8765` to immediately launch `http://127.0.0.1:8765/`

### Step 6: (Optional) Merge Multiple Courses into a Portal Hub

When the user wants to host multiple courses under one domain/server with a unified entry dashboard (live cross-subject `localStorage` KPIs, shared `assets/*.png` deduplicating inline base64 images, `← 科目大厅` back link, and unified mobile portrait CSS polish), create a `hub.json` (see [references/schema.md](./references/schema.md#4-multi-subject-hub-config-hubjson)) and run:

```bash
python "<SKILL_DIR>/scripts/build_hub.py" hub.json --out-dir "<hub-out-dir>"
```

Each course entry in `hub.json` can point to:
- `sourceJson`: a normalized `questions.json` (compiled automatically via `template.html`),
- `sourceHtml`: an already-built standalone `quiz-forge` `index.html`, or
- `bundleHtml` + `frameId`: an `<iframe id="..." srcdoc="...">` sub-app inside a single-file merged HTML export.

Use `--absolute-paths` if deploying strictly at a domain root (`/`, `/assets/`), or keep the default relative paths (`../`, `../assets/`) so the hub works on both root servers and GitHub Pages subpaths.

### Step 7: (Optional) Enable Multi-Device Cloud Sync

When deploying on a server you control (e.g. Nginx + Lighthouse/VPS), pass `--sync-api /api/sync` to `build_quiz.py` or `build_hub.py` (or set `"syncApi": "/api/sync"` in `hub.json` / `config.json`) to bundle `assets/sync.js`, then run the zero-dependency Python + SQLite backend:

```bash
python3 "<SKILL_DIR>/scripts/sync_server.py" --host 127.0.0.1 --port 8787 --db /var/lib/quiz-sync/sync.db
```

Proxy `location /api/sync/ { proxy_pass http://127.0.0.1:8787/api/sync/; }` in Nginx. Users click **「☁ 云同步」** to generate a random 12-char sync code (`XXXX-XXXX-XXXX`, stored SHA-256 hashed) or copy a one-click bind link (`?sync=...`); progress across devices merges automatically at field granularity (max level stars, LWW wrong-book & favorites removals, deduplicated attempt history, and lossless custom fields). Pure static builds without `--sync-api` omit `sync.js` entirely.

### Step 8: Validate & Verify

Before delivering to the user:
1. Confirm `build_quiz.py` (or `build_hub.py`) exited cleanly with 0 validation errors and generated `<out-dir>/index.html` + all 6 `<out-dir>/assets/*.png` files (and `<out-dir>/<slug>/index.html` for hubs).
2. Verify inline `<script>` syntax (`node --check` if Node is available; `build_hub.py` runs this automatically).
3. Serve via HTTP (`python -m http.server <port> --directory "<out-dir>"`) — never rely on `file://` for relative `assets/*.png` and clipboard API verification — and confirm zero console errors, all 6 stickers load HTTP 200, mobile portrait (`390×844`) has zero horizontal overflow or footer occlusion, and saving an attempt populates **「做题记录」**.
