#!/usr/bin/env python3
"""
extract_doc.py — Extract plain text + answer highlight tags (<RED>...</RED>, <MARK>...</MARK>)
from .doc, .docx, .pdf, .txt, .md files so an LLM/script can parse questions & answers reliably.

Usage:
  python extract_doc.py input.doc --out extracted.txt
"""
import argparse
import pathlib
import sys
import zipfile
import xml.etree.ElementTree as ET


def detect_read_text(path: pathlib.Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def extract_docx_xml(path: pathlib.Path) -> str:
    """Parse word/document.xml directly with zero third-party deps, tagging red/highlighted runs."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(path) as zf:
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    lines = []
    for p in root.findall(".//w:body/w:p", ns):
        parts = []
        for r in p.findall(".//w:r", ns):
            texts = [t.text or "" for t in r.findall(".//w:t", ns)]
            seg = "".join(texts)
            if not seg:
                continue
            rpr = r.find("w:rPr", ns)
            is_red = False
            is_mark = False
            if rpr is not None:
                color = rpr.find("w:color", ns)
                if color is not None:
                    val = (color.attrib.get(f"{{{ns['w']}}}val") or "").upper()
                    if len(val) == 6 and all(c in "0123456789ABCDEF" for c in val):
                        rr, gg, bb = int(val[0:2], 16), int(val[2:4], 16), int(val[4:6], 16)
                        if rr >= 140 and rr > gg + 40 and rr > bb + 40:
                            is_red = True
                hl = rpr.find("w:highlight", ns)
                if hl is not None and (hl.attrib.get(f"{{{ns['w']}}}val") or "") not in ("", "none"):
                    is_mark = True
            if is_red:
                parts.append(f"<RED>{seg}</RED>")
            elif is_mark:
                parts.append(f"<MARK>{seg}</MARK>")
            else:
                parts.append(seg)
        line = "".join(parts).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def extract_doc_windows_com(path: pathlib.Path) -> str:
    """Use Microsoft Word COM on Windows to extract .doc with exact <RED> color tags."""
    import win32com.client  # type: ignore

    word = win32com.client.Dispatch("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0
    doc = None
    try:
        doc = word.Documents.Open(str(path), ReadOnly=True)
        out_lines = []
        for p in doc.Paragraphs:
            rng = p.Range
            txt = rng.Text or ""
            # Clean trailing paragraph marker
            txt = txt.rstrip("\r\n\x07")
            if not txt.strip():
                continue
            # Fast check: does paragraph have uniform color?
            fc = rng.Font.Color
            # Word wdColorRed = 255, RGB(r,g,b) = r + g*256 + b*65536
            if isinstance(fc, int) and fc != 9999999 and fc > 0:
                rr = fc & 0xFF
                gg = (fc >> 8) & 0xFF
                bb = (fc >> 16) & 0xFF
                if rr >= 140 and rr > gg + 40 and rr > bb + 40:
                    out_lines.append(f"<RED>{txt}</RED>")
                else:
                    out_lines.append(txt)
            else:
                # Mixed colors in paragraph: inspect characters
                buf = []
                in_red = False
                for i in range(1, rng.Characters.Count + 1):
                    ch_rng = rng.Characters(i)
                    ch = ch_rng.Text or ""
                    if ch in ("\r", "\n", "\x07"):
                        continue
                    cfc = ch_rng.Font.Color
                    is_r = False
                    if isinstance(cfc, int) and cfc > 0:
                        rr = cfc & 0xFF
                        gg = (cfc >> 8) & 0xFF
                        bb = (cfc >> 16) & 0xFF
                        if rr >= 140 and rr > gg + 40 and rr > bb + 40:
                            is_r = True
                    if is_r and not in_red:
                        buf.append("<RED>")
                        in_red = True
                    elif not is_r and in_red:
                        buf.append("</RED>")
                        in_red = False
                    buf.append(ch)
                if in_red:
                    buf.append("</RED>")
                out_lines.append("".join(buf))
        return "\n".join(out_lines)
    finally:
        if doc is not None:
            doc.Close(False)
        word.Quit()


def extract_pdf(path: pathlib.Path) -> str:
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(path))
        return "\n\n".join(f"--- PAGE {i+1} ---\n" + (page.extract_text() or "") for i, page in enumerate(reader.pages))
    except ImportError:
        pass
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        return "\n\n".join(f"--- PAGE {i+1} ---\n" + page.get_text() for i, page in enumerate(doc))
    except ImportError:
        pass
    raise RuntimeError("PDF extraction requires 'pypdf' or 'pymupdf' (pip install pypdf).")


def main():
    parser = argparse.ArgumentParser(description="Extract text and highlight/red answer cues from quiz documents.")
    parser.add_argument("input_file", help="Path to .doc, .docx, .pdf, .txt, .md, .csv")
    parser.add_argument("--out", help="Output text file path (defaults to stdout)")
    args = parser.parse_args()

    src = pathlib.Path(args.input_file).resolve()
    if not src.exists():
        print(f"ERROR: file not found: {src}", file=sys.stderr)
        sys.exit(1)

    ext = src.suffix.lower()
    if ext == ".docx":
        text = extract_docx_xml(src)
    elif ext == ".doc":
        try:
            text = extract_doc_windows_com(src)
        except Exception as e:
            print(f"Word COM failed ({e}), trying binary UTF-16LE fallback...", file=sys.stderr)
            raw = src.read_bytes()
            text = raw.decode("utf-16le", errors="ignore")
    elif ext == ".pdf":
        text = extract_pdf(src)
    else:
        text = detect_read_text(src)

    if args.out:
        out_p = pathlib.Path(args.out).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(text, encoding="utf-8")
        print(f"[extract_doc] Extracted {len(text):,} chars -> {out_p}")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
