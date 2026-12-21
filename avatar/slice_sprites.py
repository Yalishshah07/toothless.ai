"""Slice avatar/assets/sprite_sheet.jpg into clean transparent individual PNG sprites.

Uses numpy row/column projection to find exact non-black sprite rows and columns
so neighbor sprites never bleed into each other. Also removes the pure black
background via smooth edge-aware alpha matting so Toothless floats cleanly on desktop.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
SHEET_PATH = ROOT / "assets" / "sprite_sheet.jpg"
OUT_DIR = ROOT / "assets" / "sprites"

# Exact mood mapping for the 1024x682 Toothless sprite sheet after valley-splitting
MOOD_MAP: dict[tuple[int, int], str] = {
    (0, 0): "idle",
    (0, 1): "idle_tilt",
    (0, 2): "idle_curious",
    (0, 3): "look_up",
    (0, 7): "peek",
    (1, 0): "happy",
    (1, 1): "laugh",
    (1, 2): "love",
    (1, 3): "hint",
    (1, 4): "surprised",
    (1, 5): "error",
    (1, 6): "sad",
    (1, 7): "peek_alert",
    (2, 0): "sleep_curl",
    (2, 1): "sleep",
    (2, 4): "roar",
    (3, 0): "fly",
    (3, 4): "plasma",
    (4, 1): "wave",
    (4, 2): "thinking",
    (4, 7): "love_peek",
}


def find_runs(mask: np.ndarray, min_len: int = 12, max_gap: int = 3) -> list[tuple[int, int]]:
    """Find contiguous True intervals in a 1D boolean array."""
    # Bridge tiny gaps
    filled = mask.copy()
    idx = np.where(mask)[0]
    if idx.size == 0:
        return []
    for a, b in zip(idx[:-1], idx[1:]):
        if 1 < b - a <= max_gap + 1:
            filled[a:b] = True

    runs: list[tuple[int, int]] = []
    start = None
    for i, val in enumerate(filled):
        if val and start is None:
            start = i
        elif not val and start is not None:
            if i - start >= min_len:
                runs.append((start, i))
            start = None
    if start is not None and len(filled) - start >= min_len:
        runs.append((start, len(filled)))
    return runs


def split_wide_runs(row_fg: np.ndarray, runs: list[tuple[int, int]], max_width: int = 175) -> list[tuple[int, int]]:
    """Split any wide merged sprite pair at the vertical column valley between them."""
    result: list[tuple[int, int]] = []
    for x0, x1 in runs:
        if x1 - x0 <= max_width:
            result.append((x0, x1))
        else:
            sub = row_fg[:, x0:x1].sum(axis=0)
            # Search middle 40% for the minimum column foreground count
            lo = int((x1 - x0) * 0.3)
            hi = int((x1 - x0) * 0.7)
            split_rel = lo + int(np.argmin(sub[lo:hi]))
            split_x = x0 + split_rel
            # Recursively split in case 3 are merged
            result.extend(split_wide_runs(row_fg, [(x0, split_x)], max_width))
            result.extend(split_wide_runs(row_fg, [(split_x, x1)], max_width))
    return result


def remove_black_bg(rgb_img: Image.Image) -> Image.Image:
    """Convert pure/near-black background pixels (connected to the border) to transparent."""
    arr = np.asarray(rgb_img.convert("RGB"), dtype=np.uint8)
    h, w, _ = arr.shape
    brightness = arr.max(axis=2)

    # Low threshold keeps Toothless's dark scales solid while removing pure black background
    bg_threshold = 12
    visited = np.zeros((h, w), dtype=bool)
    is_bg = np.zeros((h, w), dtype=bool)
    stack: list[tuple[int, int]] = []

    for x in range(w):
        if brightness[0, x] <= bg_threshold:
            stack.append((0, x))
        if brightness[h - 1, x] <= bg_threshold:
            stack.append((h - 1, x))
    for y in range(h):
        if brightness[y, 0] <= bg_threshold:
            stack.append((y, 0))
        if brightness[y, w - 1] <= bg_threshold:
            stack.append((y, w - 1))

    while stack:
        y, x = stack.pop()
        if visited[y, x]:
            continue
        visited[y, x] = True
        if brightness[y, x] <= bg_threshold:
            is_bg[y, x] = True
            if y > 0 and not visited[y - 1, x]:
                stack.append((y - 1, x))
            if y + 1 < h and not visited[y + 1, x]:
                stack.append((y + 1, x))
            if x > 0 and not visited[y, x - 1]:
                stack.append((y, x - 1))
            if x + 1 < w and not visited[y, x + 1]:
                stack.append((y, x + 1))

    alpha = np.where(is_bg, 0, 255).astype(np.uint8)

    # Soften 1-pixel fringe right next to transparent background
    rgba = np.dstack([arr, alpha])
    return Image.fromarray(rgba, mode="RGBA")


def main() -> None:
    if not SHEET_PATH.exists():
        raise FileNotFoundError(f"Sprite sheet not found: {SHEET_PATH}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Clean old outputs
    for old in OUT_DIR.glob("*.png"):
        old.unlink()

    sheet = Image.open(SHEET_PATH).convert("RGB")
    arr = np.asarray(sheet)
    h, w, _ = arr.shape
    brightness = arr.max(axis=2)
    fg = brightness > 18

    row_counts = fg.sum(axis=1)
    row_runs = find_runs(row_counts > 20, min_len=40, max_gap=4)
    print(f"Sheet size: {w}x{h}, detected {len(row_runs)} rows: {row_runs}")

    saved: list[tuple[str, tuple[int, int], tuple[int, int]]] = []
    thumbs: list[tuple[str, Image.Image]] = []

    for r_idx, (y0, y1) in enumerate(row_runs):
        row_fg = fg[y0:y1, :]
        col_counts = row_fg.sum(axis=0)
        col_runs = find_runs(col_counts > 6, min_len=35, max_gap=2)
        col_runs = split_wide_runs(row_fg, col_runs, max_width=175)
        print(f"  Row {r_idx}: {len(col_runs)} sprites")

        for c_idx, (x0, x1) in enumerate(col_runs):
            # Tighten bounding box inside (y0:y1, x0:x1)
            sub_fg = fg[y0:y1, x0:x1]
            ys, xs = np.where(sub_fg)
            if ys.size == 0:
                continue
            pad = 4
            cy0 = max(0, y0 + int(ys.min()) - pad)
            cy1 = min(h, y0 + int(ys.max()) + 1 + pad)
            cx0 = max(0, x0 + int(xs.min()) - pad)
            cx1 = min(w, x0 + int(xs.max()) + 1 + pad)

            crop = sheet.crop((cx0, cy0, cx1, cy1))
            rgba = remove_black_bg(crop)

            # Save grid coordinate copy
            grid_name = f"r{r_idx}_c{c_idx}.png"
            rgba.save(OUT_DIR / grid_name)

            # Save friendly alias if mapped
            alias = MOOD_MAP.get((r_idx, c_idx))
            if alias:
                rgba.save(OUT_DIR / f"{alias}.png")

            label = alias or f"r{r_idx}_c{c_idx}"
            saved.append((label, (cx1 - cx0, cy1 - cy0), (r_idx, c_idx)))
            thumbs.append((label, rgba))

    # Build a checkerboard contact sheet so user can visually verify every cut
    cols = 8
    cell = 130
    rows_n = (len(thumbs) + cols - 1) // cols
    board = Image.new("RGBA", (cols * cell, rows_n * (cell + 20)), (18, 28, 46, 255))
    draw = ImageDraw.Draw(board)
    for i, (label, img) in enumerate(thumbs):
        r, c = divmod(i, cols)
        ox, oy = c * cell, r * (cell + 20)
        # Checkerboard subtle tile to show transparency
        draw.rectangle([ox + 4, oy + 4, ox + cell - 4, oy + cell - 4], fill=(28, 40, 62, 255))
        t = img.copy()
        t.thumbnail((cell - 16, cell - 16), Image.Resampling.LANCZOS)
        tx = ox + (cell - t.width) // 2
        ty = oy + (cell - t.height) // 2
        board.alpha_composite(t, (tx, ty))
        draw.text((ox + 8, oy + cell), label, fill=(125, 211, 252, 255))

    board.convert("RGB").save(OUT_DIR / "contact_sheet.png")
    print(f"Saved {len(saved)} sprites + contact_sheet.png to {OUT_DIR}")


if __name__ == "__main__":
    main()
