#!/usr/bin/env python3
"""
build_quiz.py — Compile normalized quiz JSON into a standalone gamified quiz web app.

Usage:
  python build_quiz.py questions.json --out-dir ./my-quiz --title "马克思主义基本原理刷题系统"
"""
import argparse
import hashlib
import html
import http.server
import json
import os
import pathlib
import re
import shutil
import socketserver
import sys

SKILL_ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE = SKILL_ROOT / "resources" / "template.html"
DEFAULT_SYNC_JS = SKILL_ROOT / "resources" / "sync.js"
DEFAULT_ASSETS_DIR = SKILL_ROOT / "resources" / "assets"
REQUIRED_STICKERS = ["idle.png", "think.png", "doubt.png", "happy.png", "combo.png", "oops.png"]


def norm_stem(s: str) -> str:
    return re.sub(r'[\s\(\)（）\.。，,、；;：:“”"\'《》？?！!]', '', s or '')


def normalize_questions(raw_list):
    seen = {}
    out = []
    errors = []

    for idx, item in enumerate(raw_list, 1):
        if not isinstance(item, dict):
            errors.append(f"Item #{idx}: expected object, got {type(item).__name__}")
            continue

        qtype = str(item.get("type", "")).strip().lower()
        if qtype in ("单选", "单选题", "choice", "single_choice"):
            qtype = "single"
        elif qtype in ("多选", "多选题", "multiple", "multi_choice"):
            qtype = "multi"
        elif qtype in ("判断", "判断题", "true_false", "tf", "boolean"):
            qtype = "judge"
        elif qtype in ("填空", "填空题", "blank", "fill_blank"):
            qtype = "fill"
        elif qtype in ("主观", "主观题", "简答", "简答题", "名解", "名词解释", "论述", "论述题", "short_answer", "subjective"):
            qtype = "essay"

        if qtype not in ("single", "multi", "judge", "fill", "essay"):
            errors.append(f"Item #{idx}: invalid type '{item.get('type')}' (must be single|multi|judge|fill|essay)")
            continue

        stem = str(item.get("stem", "")).strip()
        if not stem:
            errors.append(f"Item #{idx}: empty stem")
            continue

        qid = item.get("id")
        if not isinstance(qid, int):
            qid = idx
        orig_no = item.get("origNo")
        if not isinstance(orig_no, int):
            orig_no = qid

        chapter = str(item.get("chapter") or "综合练习").strip() or "综合练习"
        explanation = str(item.get("explanation") or "").strip()

        raw_opts = item.get("options") or []
        opts = []
        for o_idx, o in enumerate(raw_opts):
            if isinstance(o, dict):
                key = str(o.get("key") or chr(ord("A") + o_idx)).strip().upper()
                text = str(o.get("text") or "").strip()
            else:
                key = chr(ord("A") + o_idx)
                text = str(o).strip()
            if text:
                opts.append({"key": key, "text": text})

        ans = item.get("answer")
        if qtype == "single":
            if not opts:
                errors.append(f"Item #{idx} (id={qid}): single question has no options")
                continue
            valid_keys = {o["key"] for o in opts}
            if isinstance(ans, list) and len(ans) == 1:
                ans = ans[0]
            ans = str(ans or "").strip().upper()
            if ans not in valid_keys:
                errors.append(f"Item #{idx} (id={qid}): single answer '{ans}' not in options {sorted(valid_keys)}")
                continue
        elif qtype == "multi":
            if not opts:
                errors.append(f"Item #{idx} (id={qid}): multi question has no options")
                continue
            valid_keys = {o["key"] for o in opts}
            if isinstance(ans, str):
                ans = [ch for ch in re.findall(r'[A-Z]', ans.upper())]
            elif isinstance(ans, list):
                ans = [str(x).strip().upper() for x in ans if str(x).strip()]
            else:
                ans = []
            ans = sorted(dict.fromkeys(ans))
            if not ans or not all(k in valid_keys for k in ans):
                errors.append(f"Item #{idx} (id={qid}): multi answer {ans} invalid for options {sorted(valid_keys)}")
                continue
        elif qtype == "judge":
            opts = []
            if isinstance(ans, str):
                low = ans.strip().lower()
                if low in ("true", "t", "1", "yes", "y", "√", "对", "正确"):
                    ans = True
                elif low in ("false", "f", "0", "no", "n", "×", "错", "错误"):
                    ans = False
            if not isinstance(ans, bool):
                errors.append(f"Item #{idx} (id={qid}): judge answer '{ans}' must be boolean")
                continue
            if not explanation:
                explanation = "该表述正确。" if ans else "该表述错误。"
        elif qtype == "fill":
            opts = []
            if isinstance(ans, str):
                ans = [ans.strip()]
            elif isinstance(ans, list):
                cleaned = []
                for x in ans:
                    if isinstance(x, list):
                        v = [str(v).strip() for v in x if str(v).strip()]
                        if v:
                            cleaned.append(v)
                    else:
                        s = str(x).strip()
                        if s:
                            cleaned.append(s)
                ans = cleaned
            else:
                ans = []
            if not ans:
                errors.append(f"Item #{idx} (id={qid}): fill question must have at least one blank answer")
                continue
        elif qtype == "essay":
            opts = []
            ans = str(ans or "").strip()
            if not ans:
                errors.append(f"Item #{idx} (id={qid}): essay question must have reference answer text")
                continue

        key_dup = (qtype, norm_stem(stem))
        if "isDuplicateOf" in item and item["isDuplicateOf"] is not None:
            dup_of = item["isDuplicateOf"]
        elif key_dup in seen:
            dup_of = seen[key_dup]
        else:
            seen[key_dup] = qid
            dup_of = None

        rec_out = {
            "id": qid,
            "origNo": orig_no,
            "type": qtype,
            "chapter": chapter,
            "stem": stem,
            "options": opts,
            "answer": ans,
            "explanation": explanation,
            "isDuplicateOf": dup_of,
        }
        if qtype == "fill" and item.get("unordered"):
            rec_out["unordered"] = True
        if qtype == "essay":
            if item.get("cardTag"):
                rec_out["cardTag"] = str(item["cardTag"]).strip()
            if isinstance(item.get("keyPoints"), list):
                rec_out["keyPoints"] = [str(k).strip() for k in item["keyPoints"] if str(k).strip()]
        out.append(rec_out)

    return out, errors


def safe_json_embed(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def main():
    parser = argparse.ArgumentParser(description="Build standalone interactive quiz web app from JSON.")
    parser.add_argument("input_json", help="Path to normalized quiz JSON (list or {config, questions})")
    parser.add_argument("--out-dir", required=True, help="Output directory for index.html and assets/")
    parser.add_argument("--config", help="Optional JSON config file overriding title/units/version/etc.")
    parser.add_argument("--title", help="Quiz web app title (default: 客观题智能刷题系统)")
    parser.add_argument("--subject", help="Short subject label for summary & meme lines (default: 刷题)")
    parser.add_argument("--textbook-label", help="Label for textbook/source notes in meme lines (default: 解析与出处)")
    parser.add_argument("--author", help="Bottom-right watermark text (default: V2.0 · powered by quiz-forge)")
    parser.add_argument("--version", default="V2.0", help="Version tag (default: V2.0)")
    parser.add_argument("--level-size", type=int, default=10, help="Target questions per Duolingo level (default: 10)")
    parser.add_argument("--assets-dir", help="Custom directory containing PNG stickers (idle,think,doubt,happy,combo,oops)")
    parser.add_argument("--template", help="Custom HTML template path")
    parser.add_argument("--sync-api", help="Optional cloud sync API prefix (e.g. /api/sync) to enable multi-device sync")
    parser.add_argument("--serve", type=int, metavar="PORT", help="Optional HTTP port to start serving after build")
    args = parser.parse_args()

    in_path = pathlib.Path(args.input_json).resolve()
    if not in_path.exists():
        print(f"ERROR: input JSON not found: {in_path}", file=sys.stderr)
        sys.exit(1)

    raw_payload = json.loads(in_path.read_text(encoding="utf-8-sig"))
    embedded_cfg = {}
    if isinstance(raw_payload, dict) and "questions" in raw_payload:
        embedded_cfg = dict(raw_payload.get("config") or {})
        raw_questions = raw_payload["questions"]
    elif isinstance(raw_payload, list):
        raw_questions = raw_payload
    else:
        print("ERROR: input JSON must be a list of questions or {'config': ..., 'questions': [...]}", file=sys.stderr)
        sys.exit(1)

    ext_cfg = {}
    if args.config:
        ext_cfg = json.loads(pathlib.Path(args.config).resolve().read_text(encoding="utf-8-sig"))

    questions, errors = normalize_questions(raw_questions)
    if errors:
        print(f"Validation failed with {len(errors)} error(s):", file=sys.stderr)
        for e in errors[:20]:
            print("  -", e, file=sys.stderr)
        if len(errors) > 20:
            print(f"  ... and {len(errors) - 20} more", file=sys.stderr)
        sys.exit(1)

    if not questions:
        print("ERROR: zero valid questions after normalization.", file=sys.stderr)
        sys.exit(1)

    cfg = {}
    cfg.update(embedded_cfg)
    cfg.update(ext_cfg)

    title = args.title or cfg.get("title") or "客观题智能刷题系统"
    subject_short = args.subject or cfg.get("subjectShort") or title.replace("客观题刷题系统", "").replace("刷题系统", "").strip() or "刷题"
    textbook_label = args.textbook_label or cfg.get("textbookLabel") or "解析与出处"
    version = args.version if args.version != "V2.0" or "version" not in cfg else cfg.get("version", "V2.0")
    author_line = args.author or cfg.get("authorLine") or f"{version} · powered by quiz-forge"

    slug_seed = f"{title}:{len(questions)}:{questions[0]['stem'][:32]}".encode("utf-8")
    slug_hash = hashlib.md5(slug_seed).hexdigest()[:8]
    storage_key = cfg.get("storageKey") or f"quiz_forge_{slug_hash}_v1"

    final_cfg = {
        "title": title,
        "subtitle": cfg.get("subtitle") or "多邻国闯关 · 表情包互动 · 错题复盘",
        "subjectShort": subject_short,
        "textbookLabel": textbook_label,
        "storageKey": storage_key,
        "version": version,
        "authorLine": author_line,
        "levelSize": args.level_size or cfg.get("levelSize") or 10,
        "citePrefixes": cfg.get("citePrefixes") or ["【教材", "【原文", "【参考", "【出处"],
        "changelogItems": cfg.get("changelogItems") or [],
        "unitSpecs": cfg.get("unitSpecs") or [],
    }

    tmpl_path = pathlib.Path(args.template).resolve() if args.template else DEFAULT_TEMPLATE
    tmpl_text = tmpl_path.read_text(encoding="utf-8")

    safe_title = html.escape(title)
    safe_author = html.escape(author_line)

    out_html = (
        tmpl_text
        .replace("__QUIZ_TITLE__", safe_title)
        .replace("__POWERED_BY__", safe_author)
        .replace("__QUIZ_CONFIG_PLACEHOLDER__", safe_json_embed(final_cfg))
        .replace("__QUIZ_DATA_PLACEHOLDER__", safe_json_embed(questions))
    )

    for marker in ("__QUIZ_TITLE__", "__POWERED_BY__", "__QUIZ_CONFIG_PLACEHOLDER__", "__QUIZ_DATA_PLACEHOLDER__"):
        if marker in out_html:
            print(f"ERROR: unreplaced placeholder remaining: {marker}", file=sys.stderr)
            sys.exit(1)

    sync_api = str(args.sync_api or cfg.get("syncApi") or "").strip().rstrip("/")
    if sync_api:
        sync_cfg = {"apiBase": sync_api, "keys": [storage_key], "hubUrl": "./"}
        snippet = (
            f'\n<script>window.QUIZ_SYNC_CONFIG = {safe_json_embed(sync_cfg)};</script>\n'
            f'<script src="assets/sync.js"></script>\n'
        )
        out_html = out_html.replace("</body>", snippet + "</body>", 1) if "</body>" in out_html else (out_html + snippet)

    out_dir = pathlib.Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_index = out_dir / "index.html"
    out_index.write_text(out_html, encoding="utf-8")

    src_assets = pathlib.Path(args.assets_dir).resolve() if args.assets_dir else DEFAULT_ASSETS_DIR
    dest_assets = out_dir / "assets"
    dest_assets.mkdir(parents=True, exist_ok=True)
    if sync_api and DEFAULT_SYNC_JS.exists():
        shutil.copy2(DEFAULT_SYNC_JS, dest_assets / "sync.js")
    for fname in REQUIRED_STICKERS:
        src_file = src_assets / fname
        if src_file.exists():
            shutil.copy2(src_file, dest_assets / fname)
        elif (DEFAULT_ASSETS_DIR / fname).exists():
            shutil.copy2(DEFAULT_ASSETS_DIR / fname, dest_assets / fname)
        else:
            print(f"WARNING: missing sticker asset {fname}", file=sys.stderr)

    unique_cnt = sum(1 for q in questions if q["isDuplicateOf"] is None)
    by_type = {t: sum(1 for q in questions if q["type"] == t and q["isDuplicateOf"] is None) for t in ("single", "multi", "judge", "fill", "essay") if any(q["type"] == t for q in questions)}
    chapters = list(dict.fromkeys(q["chapter"] for q in questions if q["isDuplicateOf"] is None))

    print(f"[quiz-forge] Built: {out_index} ({out_index.stat().st_size:,} bytes)")
    print(f"[quiz-forge] Title: {title} | StorageKey: {storage_key}")
    print(f"[quiz-forge] Questions: {len(questions)} total, {unique_cnt} unique -> {by_type}")
    print(f"[quiz-forge] Chapters ({len(chapters)}): {', '.join(chapters[:8])}{' ...' if len(chapters) > 8 else ''}")
    print(f"[quiz-forge] Assets copied to: {dest_assets}")

    if args.serve:
        os.chdir(out_dir)
        handler = http.server.SimpleHTTPRequestHandler
        with socketserver.TCPServer(("127.0.0.1", args.serve), handler) as httpd:
            print(f"[quiz-forge] Serving at http://127.0.0.1:{args.serve}/ (Ctrl+C to stop)")
            httpd.serve_forever()


if __name__ == "__main__":
    main()
