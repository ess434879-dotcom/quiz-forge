#!/usr/bin/env python3
"""
build_hub.py — Merge multiple quiz-forge courses (JSON banks, standalone HTMLs, or iframe-srcdoc bundles)
into a single multi-subject portal hub with shared sticker assets, live cross-subject localStorage KPIs,
"← 科目大厅" back navigation, and mobile portrait CSS polish.

Usage:
  python build_hub.py examples/sample_hub.json --out-dir ./dist-hub --serve 8765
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
import subprocess
import sys
import tempfile

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
DEFAULT_HUB_TEMPLATE = SKILL_ROOT / "resources" / "hub_template.html"
DEFAULT_QUIZ_TEMPLATE = SKILL_ROOT / "resources" / "template.html"
DEFAULT_SYNC_JS = SKILL_ROOT / "resources" / "sync.js"
DEFAULT_ASSETS_DIR = SKILL_ROOT / "resources" / "assets"
REQUIRED_STICKERS = ["idle.png", "think.png", "doubt.png", "happy.png", "combo.png", "oops.png"]
DEFAULT_ACCENTS = ["#d1242f", "#0f766e", "#2563eb", "#d97706", "#7c3aed", "#0284c7", "#db2777", "#16a34a"]

if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_quiz import normalize_questions, safe_json_embed  # noqa: E402


HUB_SUBSITE_CSS = """
  .hub-brand-row {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .hub-back-link {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 5px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--text);
    font-size: 12.5px;
    font-weight: 600;
    text-decoration: none;
    white-space: nowrap;
    flex-shrink: 0;
    transition: all 0.15s;
  }
  .hub-back-link:hover {
    border-color: var(--primary);
    color: var(--primary);
    background: var(--primary-soft);
  }
  @media (max-width: 640px) {
    .topbar { position: static !important; }
    .topbar-inner { padding: 8px 10px !important; gap: 7px !important; }
    .hub-brand-row { width: 100%; flex-wrap: nowrap; gap: 8px; min-width: 0; }
    .hub-back-link { padding: 4px 8px; font-size: 12px; }
    .brand { font-size: 14.5px !important; gap: 6px !important; min-width: 0; overflow: hidden; }
    .brand span:not(.brand-dot):not(.brand-badge) { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .brand-badge { flex-shrink: 0; font-size: 11px !important; padding: 1px 6px !important; }
    .top-right { width: 100%; gap: 6px !important; }
    .mode-group { width: 100%; overflow-x: auto; flex-wrap: nowrap !important; -webkit-overflow-scrolling: touch; scrollbar-width: none; }
    .mode-group::-webkit-scrollbar { display: none; }
    .top-right > .btn { padding: 5px 9px !important; font-size: 12px !important; white-space: nowrap; }
    .powered-by {
      position: static !important;
      display: block;
      text-align: center;
      padding: 10px 12px 22px;
      right: auto !important;
      bottom: auto !important;
      opacity: 0.65;
    }
  }
"""


def resolve_path(base_dir: pathlib.Path, raw_path: str) -> pathlib.Path:
    p = pathlib.Path(raw_path)
    return p if p.is_absolute() else (base_dir / p).resolve()


def compile_json_course(json_path: pathlib.Path, course_entry: dict, quiz_template_text: str):
    raw_payload = json.loads(json_path.read_text(encoding="utf-8-sig"))
    embedded_cfg = {}
    if isinstance(raw_payload, dict) and "questions" in raw_payload:
        embedded_cfg = dict(raw_payload.get("config") or {})
        raw_questions = raw_payload["questions"]
    elif isinstance(raw_payload, list):
        raw_questions = raw_payload
    else:
        raise ValueError(f"{json_path}: expected question list or {{config, questions}}")

    questions, errors = normalize_questions(raw_questions)
    if errors:
        preview = "\n  - ".join(errors[:10])
        raise ValueError(f"{json_path}: validation failed ({len(errors)} errors):\n  - {preview}")
    if not questions:
        raise ValueError(f"{json_path}: zero valid questions")

    cfg = {}
    cfg.update(embedded_cfg)
    cfg.update(course_entry.get("config") or {})

    title = course_entry.get("siteTitle") or cfg.get("title") or f"{course_entry['title']}刷题系统"
    subject_short = cfg.get("subjectShort") or course_entry.get("title") or "刷题"
    textbook_label = cfg.get("textbookLabel") or "解析与出处"
    version = cfg.get("version") or "V2.0"
    author_line = cfg.get("authorLine") or f"{version} · powered by quiz-forge"

    slug_seed = f"{title}:{len(questions)}:{questions[0]['stem'][:32]}".encode("utf-8")
    slug_hash = hashlib.md5(slug_seed).hexdigest()[:8]
    storage_key = course_entry.get("storageKey") or cfg.get("storageKey") or f"quiz_forge_{slug_hash}_v1"

    final_cfg = {
        "title": title,
        "subtitle": cfg.get("subtitle") or "多邻国闯关 · 表情包互动 · 错题复盘",
        "subjectShort": subject_short,
        "textbookLabel": textbook_label,
        "storageKey": storage_key,
        "version": version,
        "authorLine": author_line,
        "levelSize": cfg.get("levelSize") or 10,
        "citePrefixes": cfg.get("citePrefixes") or ["【教材", "【原文", "【参考", "【出处"],
        "changelogItems": cfg.get("changelogItems") or [],
        "unitSpecs": cfg.get("unitSpecs") or [],
    }

    doc = (
        quiz_template_text
        .replace("__QUIZ_TITLE__", html.escape(title))
        .replace("__POWERED_BY__", html.escape(author_line))
        .replace("__QUIZ_CONFIG_PLACEHOLDER__", safe_json_embed(final_cfg))
        .replace("__QUIZ_DATA_PLACEHOLDER__", safe_json_embed(questions))
    )
    unique_cnt = sum(1 for q in questions if q["isDuplicateOf"] is None)
    return doc, storage_key, unique_cnt


def extract_iframe_srcdoc(bundle_path: pathlib.Path, frame_id: str) -> str:
    txt = bundle_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r'<iframe\b([^>]*)>[\s\S]*?</iframe>',
        re.IGNORECASE
    )
    for m in pattern.finditer(txt):
        attrs = m.group(1)
        id_m = re.search(r'\bid\s*=\s*["\']([^"\']+)["\']', attrs, re.IGNORECASE)
        if not id_m or id_m.group(1) != frame_id:
            continue
        sd_m = re.search(r'\bsrcdoc\s*=\s*"([\s\S]*?)"', attrs, re.IGNORECASE)
        if not sd_m:
            sd_m = re.search(r"\bsrcdoc\s*=\s*'([\s\S]*?)'", attrs, re.IGNORECASE)
        if sd_m:
            return html.unescape(sd_m.group(1))
    raise RuntimeError(f"iframe id='{frame_id}' with srcdoc not found in {bundle_path}")


def detect_course_metadata(doc: str):
    """Best-effort detection of storageKey and unique question count from an existing quiz-forge HTML."""
    storage_key = None
    total = None

    cfg_m = re.search(r'const\s+QUIZ_CONFIG\s*=\s*(\{[\s\S]*?\});', doc)
    if cfg_m:
        try:
            cfg = json.loads(cfg_m.group(1).replace("<\\/", "</"))
            storage_key = cfg.get("storageKey")
        except Exception:
            pass

    if not storage_key:
        sk_m = re.search(r'(?:STORAGE_KEY|storageKey)\s*[:=]\s*["\']([^"\']+)["\']', doc)
        if sk_m:
            storage_key = sk_m.group(1)

    for var_name in ("QUIZ_DATA", "QUESTIONS", "RAW_QUESTIONS"):
        arr_m = re.search(rf'const\s+{var_name}\s*=\s*(\[[\s\S]*?\]);', doc)
        if arr_m:
            try:
                arr = json.loads(arr_m.group(1).replace("<\\/", "</"))
                if isinstance(arr, list) and arr:
                    total = sum(1 for q in arr if isinstance(q, dict) and q.get("isDuplicateOf") is None)
                    break
            except Exception:
                pass

    return storage_key, total


def replace_stickers_with_shared_assets(doc: str, shared_assets_prefix: str) -> str:
    """Replace relative assets/*.png or inline base64 PNGs inside STICKER_ASSETS with shared assets."""
    m = re.search(r'const\s+STICKER_ASSETS\s*=\s*\{[\s\S]*?\};', doc)
    if not m:
        return doc
    block = m.group(0)
    for mood in ("idle", "think", "doubt", "happy", "combo", "oops"):
        block = re.sub(
            rf"""({mood}\s*:\s*\{{\s*src\s*:\s*['"])([^'"]+)(['"])""",
            rf"\1{shared_assets_prefix}{mood}.png\3",
            block,
        )
    return doc[:m.start()] + block + doc[m.end():]


def inject_hub_back_button(doc: str, back_href: str, back_label: str) -> str:
    """Inject responsive ← 科目大厅 link beside .brand and enforce mobile portrait polish."""
    if 'class="hub-back-link"' in doc:
        return doc
    if "</style>" in doc:
        doc = doc.replace("</style>", HUB_SUBSITE_CSS + "\n</style>", 1)
    pat = re.compile(r'(<div class="topbar-inner">\s*)(<div class="brand"[\s\S]*?</div>)', re.M)
    m = pat.search(doc)
    if not m:
        raise RuntimeError("topbar-inner / .brand block not found in sub-site HTML")
    safe_href = html.escape(back_href, quote=True)
    safe_label = html.escape(back_label)
    replacement = (
        f'{m.group(1)}<div class="hub-brand-row">'
        f'<a class="hub-back-link" href="{safe_href}" title="返回科目大厅">{safe_label}</a>'
        f'{m.group(2)}</div>'
    )
    return doc[:m.start()] + replacement + doc[m.end():]


def inject_sync_widget(doc: str, api_base: str, keys: list, assets_prefix: str, hub_url: str) -> str:
    """Inject optional cloud sync config & shared sync.js before </body>."""
    if not api_base or 'window.QUIZ_SYNC_CONFIG' in doc:
        return doc
    sync_cfg = {
        "apiBase": api_base,
        "keys": keys,
        "hubUrl": hub_url,
    }
    snippet = (
        f'\n<script>window.QUIZ_SYNC_CONFIG = {safe_json_embed(sync_cfg)};</script>\n'
        f'<script src="{html.escape(assets_prefix, quote=True)}sync.js"></script>\n'
    )
    if "</body>" in doc:
        return doc.replace("</body>", snippet + "</body>", 1)
    return doc + snippet


def check_js_syntax(html_text: str, label: str, has_node: bool):
    if not has_node:
        return
    scripts = re.findall(r'<script>([\s\S]*?)</script>', html_text)
    if not scripts:
        raise RuntimeError(f"{label}: no inline <script> found")
    for idx, js in enumerate(scripts):
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(js)
            tmp_path = tf.name
        try:
            proc = subprocess.run(["node", "--check", tmp_path], capture_output=True, text=True)
        finally:
            pathlib.Path(tmp_path).unlink(missing_ok=True)
        if proc.returncode != 0:
            raise RuntimeError(f"{label} inline script #{idx} JS syntax error:\n{proc.stderr}")


def main():
    parser = argparse.ArgumentParser(description="Build a multi-subject quiz-forge portal hub.")
    parser.add_argument("hub_config", help="Path to hub configuration JSON file")
    parser.add_argument("--out-dir", required=True, help="Output directory for portal index.html, assets/, and <slug>/index.html")
    parser.add_argument("--assets-dir", help="Optional custom directory containing the 6 PNG stickers")
    parser.add_argument("--template", help="Optional custom hub HTML template path")
    parser.add_argument("--quiz-template", help="Optional custom single-course quiz HTML template path")
    parser.add_argument("--sync-api", help="Optional cloud sync API prefix (e.g. /api/sync) to enable multi-device sync")
    parser.add_argument("--absolute-paths", action="store_true", help="Use root-absolute /assets/ and / paths instead of portable relative paths")
    parser.add_argument("--no-js-check", action="store_true", help="Skip node --check validation on generated inline scripts")
    parser.add_argument("--serve", type=int, metavar="PORT", help="Optional HTTP port to start serving after build")
    args = parser.parse_args()

    cfg_path = pathlib.Path(args.hub_config).resolve()
    if not cfg_path.exists():
        print(f"ERROR: hub config not found: {cfg_path}", file=sys.stderr)
        sys.exit(1)

    hub_cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    raw_courses = hub_cfg.get("courses") or []
    if not isinstance(raw_courses, list) or not raw_courses:
        print("ERROR: hub config must define a non-empty 'courses' array.", file=sys.stderr)
        sys.exit(1)

    base_dir = cfg_path.parent
    out_dir = pathlib.Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    quiz_tmpl_path = pathlib.Path(args.quiz_template).resolve() if args.quiz_template else DEFAULT_QUIZ_TEMPLATE
    quiz_tmpl_text = quiz_tmpl_path.read_text(encoding="utf-8")

    hub_tmpl_path = pathlib.Path(args.template).resolve() if args.template else DEFAULT_HUB_TEMPLATE
    hub_tmpl_text = hub_tmpl_path.read_text(encoding="utf-8")

    # Copy 1 shared set of PNG stickers into <out-dir>/assets/
    src_assets = pathlib.Path(args.assets_dir).resolve() if args.assets_dir else DEFAULT_ASSETS_DIR
    dest_assets = out_dir / "assets"
    dest_assets.mkdir(parents=True, exist_ok=True)
    for fname in REQUIRED_STICKERS:
        src_file = src_assets / fname
        if src_file.exists():
            shutil.copy2(src_file, dest_assets / fname)
        elif (DEFAULT_ASSETS_DIR / fname).exists():
            shutil.copy2(DEFAULT_ASSETS_DIR / fname, dest_assets / fname)
        else:
            print(f"WARNING: missing sticker asset {fname}", file=sys.stderr)

    hub_assets_prefix = "/assets/" if args.absolute_paths else "assets/"
    subsite_assets_prefix = "/assets/" if args.absolute_paths else "../assets/"
    back_href = "/" if args.absolute_paths else "../"
    back_label = hub_cfg.get("backLabel") or "← 科目大厅"
    sync_api = str(args.sync_api or hub_cfg.get("syncApi") or "").strip().rstrip("/")
    has_node = (not args.no_js_check) and (shutil.which("node") is not None)

    if sync_api and DEFAULT_SYNC_JS.exists():
        shutil.copy2(DEFAULT_SYNC_JS, dest_assets / "sync.js")

    seen_slugs = set()
    portal_courses = []
    built_subsites = []
    total_questions_sum = 0

    for idx, entry in enumerate(raw_courses):
        slug = str(entry.get("slug") or "").strip().strip("/")
        if not slug or not re.match(r'^[a-zA-Z0-9_-]+$', slug):
            print(f"ERROR: course #{idx + 1} has invalid slug '{slug}' (use letters, digits, - or _)", file=sys.stderr)
            sys.exit(1)
        if slug in seen_slugs:
            print(f"ERROR: duplicate course slug '{slug}'", file=sys.stderr)
            sys.exit(1)
        seen_slugs.add(slug)

        detected_key = None
        detected_total = None

        if entry.get("sourceJson"):
            jpath = resolve_path(base_dir, entry["sourceJson"])
            raw_doc, detected_key, detected_total = compile_json_course(jpath, entry, quiz_tmpl_text)
        elif entry.get("sourceHtml"):
            hpath = resolve_path(base_dir, entry["sourceHtml"])
            raw_doc = hpath.read_text(encoding="utf-8")
            detected_key, detected_total = detect_course_metadata(raw_doc)
        elif entry.get("bundleHtml") and entry.get("frameId"):
            bpath = resolve_path(base_dir, entry["bundleHtml"])
            raw_doc = extract_iframe_srcdoc(bpath, str(entry["frameId"]))
            detected_key, detected_total = detect_course_metadata(raw_doc)
        else:
            print(
                f"ERROR: course '{slug}' must provide 'sourceJson', 'sourceHtml', or ('bundleHtml' + 'frameId').",
                file=sys.stderr,
            )
            sys.exit(1)

        doc = replace_stickers_with_shared_assets(raw_doc, subsite_assets_prefix)
        doc = inject_hub_back_button(doc, back_href, back_label)

        storage_key = entry.get("storageKey") or detected_key or f"quiz_forge_{slug}_v1"
        total = int(entry["total"]) if entry.get("total") is not None else int(detected_total or 0)
        total_questions_sum += total

        course_title = str(entry.get("title") or slug).strip()
        href = f"/{slug}/" if args.absolute_paths else f"{slug}/"
        portal_courses.append({
            "slug": slug,
            "href": href,
            "icon": str(entry.get("icon") or course_title[0]),
            "accent": str(entry.get("accent") or DEFAULT_ACCENTS[idx % len(DEFAULT_ACCENTS)]),
            "title": course_title,
            "desc": str(entry.get("desc") or f"共 {total} 道题 · 闯关地图与错题复盘"),
            "tags": [str(t) for t in (entry.get("tags") or [])],
            "storageKey": storage_key,
            "total": total,
            "extraNote": str(entry.get("extraNote") or ""),
        })
        built_subsites.append((slug, doc, total, storage_key))

    all_sync_keys = [c["storageKey"] for c in portal_courses]
    for slug, doc, total, storage_key in built_subsites:
        if sync_api:
            doc = inject_sync_widget(doc, sync_api, all_sync_keys, subsite_assets_prefix, back_href)
        check_js_syntax(doc, f"course:{slug}", has_node)
        sub_out = out_dir / slug / "index.html"
        sub_out.parent.mkdir(parents=True, exist_ok=True)
        sub_out.write_text(doc, encoding="utf-8")
        print(f"[quiz-hub] Built sub-site: /{slug}/ ({sub_out.stat().st_size:,} bytes, {total} questions, key={storage_key})")

    hub_title = str(hub_cfg.get("title") or "全科刷题大厅")
    hub_version = str(hub_cfg.get("version") or "").strip()
    default_badge = f"{hub_version} · {len(portal_courses)} 科 · {total_questions_sum} 题" if hub_version else f"{len(portal_courses)} 科 · {total_questions_sum} 题"
    hub_badge = str(hub_cfg.get("badge") or default_badge)
    hub_hero_title = str(hub_cfg.get("heroTitle") or f"欢迎进入{hub_title}")
    hub_hero_sub = str(
        hub_cfg.get("heroSub")
        or "多科同源独立存档，支持多邻国闯关地图、乱序错题本、做题记录与手机竖屏自适应。"
    )
    course_names = " / ".join(c["title"] for c in portal_courses)
    hub_footer = str(hub_cfg.get("footer") or f"{hub_title} · {course_names} · powered by quiz-forge")
    hub_changelog = {
        "version": hub_version,
        "subtitle": str(hub_cfg.get("changelogSubtitle") or "新功能与体验升级"),
        "items": [str(x) for x in (hub_cfg.get("changelogItems") or [])],
    }

    portal_html = (
        hub_tmpl_text
        .replace("__HUB_TITLE__", html.escape(hub_title))
        .replace("__HUB_BADGE__", html.escape(hub_badge))
        .replace("__HUB_HERO_TITLE__", html.escape(hub_hero_title))
        .replace("__HUB_HERO_SUB__", html.escape(hub_hero_sub))
        .replace("__HUB_ASSETS_PREFIX__", hub_assets_prefix)
        .replace("__HUB_FOOTER__", html.escape(hub_footer))
        .replace("__HUB_COURSES_PLACEHOLDER__", safe_json_embed(portal_courses))
        .replace("__HUB_CHANGELOG_PLACEHOLDER__", safe_json_embed(hub_changelog))
    )

    for marker in (
        "__HUB_TITLE__",
        "__HUB_BADGE__",
        "__HUB_HERO_TITLE__",
        "__HUB_HERO_SUB__",
        "__HUB_ASSETS_PREFIX__",
        "__HUB_FOOTER__",
        "__HUB_COURSES_PLACEHOLDER__",
        "__HUB_CHANGELOG_PLACEHOLDER__",
    ):
        if marker in portal_html:
            print(f"ERROR: unreplaced placeholder in hub portal: {marker}", file=sys.stderr)
            sys.exit(1)

    if sync_api:
        portal_hub_url = "/" if args.absolute_paths else "./"
        portal_html = inject_sync_widget(portal_html, sync_api, all_sync_keys, hub_assets_prefix, portal_hub_url)

    check_js_syntax(portal_html, "hub:index", has_node)
    portal_out = out_dir / "index.html"
    portal_out.write_text(portal_html, encoding="utf-8")

    print(f"[quiz-hub] Built portal: {portal_out} ({portal_out.stat().st_size:,} bytes)")
    print(f"[quiz-hub] Shared assets: {dest_assets} ({len(list(dest_assets.glob('*.png')))} PNGs)")
    if sync_api:
        print(f"[quiz-hub] Cloud sync enabled: apiBase={sync_api}, keys={len(all_sync_keys)}")
    if has_node:
        print("[quiz-hub] Inline JS syntax verified with node --check")

    if args.serve:
        os.chdir(out_dir)
        handler = http.server.SimpleHTTPRequestHandler
        with socketserver.TCPServer(("127.0.0.1", args.serve), handler) as httpd:
            print(f"[quiz-hub] Serving at http://127.0.0.1:{args.serve}/ (Ctrl+C to stop)")
            httpd.serve_forever()


if __name__ == "__main__":
    main()
