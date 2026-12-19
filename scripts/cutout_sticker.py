#!/usr/bin/env python3
"""
cutout_sticker.py — Convert solid-white / light-backdrop meme photos into 360x360 transparent PNG stickers.

Usage:
  python cutout_sticker.py --map "idle=a.jpg,think=b.jpg,doubt=c.jpg,happy=d.jpg,combo=e.jpg,oops=f.jpg" --out-dir ./my-quiz/assets
  python cutout_sticker.py input.jpg output.png
"""
import argparse
import pathlib
from collections import deque
import sys
import numpy as np
from PIL import Image, ImageFilter


def cutout_one(src_path: pathlib.Path, out_path: pathlib.Path, size: int = 360):
    im = Image.open(src_path).convert("RGB")
    im.thumbnail((520, 520), Image.Resampling.LANCZOS)
    arr = np.array(im, dtype=np.int16)
    h, w, _ = arr.shape

    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    sat = mx - mn

    # Light, low-saturation connected background + subtle bottom watermark tolerance
    bg_cand = (sat < 28) & (mn > 175)
    wm_band = np.zeros((h, w), dtype=bool)
    wm_band[int(h * 0.90):, :] = True
    bg_cand = bg_cand | (wm_band & (sat < 22) & (mn > 140))

    visited = np.zeros((h, w), dtype=bool)
    q = deque()

    for x in range(w):
        for y in (0, h - 1):
            if bg_cand[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))
    for y in range(h):
        for x in (0, w - 1):
            if bg_cand[y, x] and not visited[y, x]:
                visited[y, x] = True
                q.append((y, x))

    # Enclosed pure-white gaps in lower region (e.g. between feet)
    lower_white = (mn > 242) & (sat < 12)
    lower_white[:int(h * 0.65), :] = False
    ys, xs = np.where(lower_white)
    for y, x in zip(ys, xs):
        if not visited[y, x]:
            visited[y, x] = True
            q.append((int(y), int(x)))

    while q:
        cy, cx = q.popleft()
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and bg_cand[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    fg_mask = ~visited

    # Strip tiny detached islands (e.g. watermark glyphs)
    seen_cc = np.zeros((h, w), dtype=bool)
    for y in range(h):
        for x in range(w):
            if fg_mask[y, x] and not seen_cc[y, x]:
                comp = []
                cq = deque([(y, x)])
                seen_cc[y, x] = True
                while cq:
                    cy, cx = cq.popleft()
                    comp.append((cy, cx))
                    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < h and 0 <= nx < w and fg_mask[ny, nx] and not seen_cc[ny, nx]:
                            seen_cc[ny, nx] = True
                            cq.append((ny, nx))
                if len(comp) < 120:
                    for cy, cx in comp:
                        fg_mask[cy, cx] = False

    alpha = fg_mask.astype(np.uint8) * 255
    alpha_img = Image.fromarray(alpha, mode="L").filter(ImageFilter.GaussianBlur(radius=0.8))
    alpha_arr = np.array(alpha_img, dtype=np.float32)
    alpha_arr = np.clip((alpha_arr - 50.0) * (255.0 / 180.0), 0, 255).astype(np.uint8)

    rgba = np.dstack([arr.astype(np.uint8), alpha_arr])
    out_im = Image.fromarray(rgba, mode="RGBA")
    bbox = out_im.getbbox()
    if bbox:
        out_im = out_im.crop(bbox)
    cw, ch = out_im.size
    side = max(cw, ch)
    pad = int(side * 0.04)
    canvas = Image.new("RGBA", (side + pad * 2, side + pad * 2), (0, 0, 0, 0))
    canvas.paste(out_im, ((canvas.width - cw) // 2, (canvas.height - ch) // 2), out_im)
    canvas.thumbnail((size, size), Image.Resampling.LANCZOS)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, "PNG", optimize=True)
    print(f"[cutout_sticker] {src_path.name} -> {out_path} ({canvas.size}, {out_path.stat().st_size:,} bytes)")


def main():
    parser = argparse.ArgumentParser(description="Cut out light backgrounds into transparent PNG mascot stickers.")
    parser.add_argument("positional", nargs="*", help="Optional <input_image> <output_png>")
    parser.add_argument("--map", help="Comma-separated mood=path pairs, e.g. idle=a.jpg,happy=b.png")
    parser.add_argument("--out-dir", help="Destination folder when using --map")
    parser.add_argument("--size", type=int, default=360, help="Max PNG dimension (default: 360)")
    args = parser.parse_args()

    if args.map:
        if not args.out_dir:
            print("ERROR: --out-dir is required with --map", file=sys.stderr)
            sys.exit(1)
        out_dir = pathlib.Path(args.out_dir).resolve()
        for pair in args.map.split(","):
            if "=" not in pair:
                continue
            mood, src_str = pair.split("=", 1)
            mood = mood.strip()
            if not mood.endswith(".png"):
                mood += ".png"
            cutout_one(pathlib.Path(src_str.strip()).resolve(), out_dir / mood, args.size)
    elif len(args.positional) == 2:
        cutout_one(pathlib.Path(args.positional[0]).resolve(), pathlib.Path(args.positional[1]).resolve(), args.size)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
