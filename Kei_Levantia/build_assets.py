#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build the Kei/Levantia character assets in crisp WORLD OF HORROR pixel-art style.

Scheme A (Pro Ink-Separation + 2x2 Checkerboard Pipeline):
1. Generate clean high-contrast manga/anime PNGs in Gemini (solid ``#00FF00``
   green screen or transparent background) with accent colours only where desired.
2. Place them in ``_raw_gemini/`` (or pass ``--input-dir DIR``) and run:

    python build_assets.py --one portrait_a
    python build_assets.py --input-dir _raw_gemini2

How this pipeline achieves hand-pixelled WORLD OF HORROR quality:
- Extracts pure black ink strokes at FULL high resolution BEFORE downscaling,
  then downscales ink coverage with area averaging + non-maximum suppression so
  every outline, hair strand, finger, fold, and facial feature becomes an
  unbroken 1px solid ``#000000`` pixel line (never broken dotted lines).
- Replaces noisy 4x4 scattered dot soup with clean, hand-pixelled 2x2 diagonal
  checkerboard (50% halftone) for mid-tones and shadows, spotless pure white
  for skin/highlights, and crisp vivid spot colours (pink/red/teal) with
  accent+black checkerboard for deep accent shadows.
- Strips green-screen anti-aliasing fringes strictly along the outer boundary
  (never affecting interior teal eyes), adds a crisp 1px white outer outline,
  and flattens onto opaque ``#00FF00`` (or white-card black-corner 18x18 icon).
"""

from __future__ import annotations

import argparse
import colorsys
import shutil
import sys
import tempfile
from collections import Counter, deque
from pathlib import Path
from typing import Callable, Dict, Iterable, Mapping

from PIL import Image, ImageChops, ImageDraw, ImageFilter


HERE = Path(__file__).resolve().parent
RAW = HERE / "_raw_gemini"
OUT = HERE / "character" / "char_kei"
CUSTOM_SPRITES = HERE / "custom" / "kei_sprites"

SIZES: Mapping[str, tuple[int, int]] = {
    "portrait_a": (195, 164),
    "portrait_b": (195, 164),
    "back": (256, 288),
    "home": (171, 214),
    "chibi": (105, 57),
}
MAIN_KEYS = tuple(SIZES)
PERK_SIZE = (170, 96)
EVENT_SIZE = (195, 164)
PERK_KEYS = ("perk_01", "perk_02", "perk_03", "perk_04")
ITEM_KEYS = ("weapon_01", "weapon_02", "item_01")
EVENT_KEYS = ("evt_01", "evt_02", "evt_03", "evt_04")
CARD_KEYS = PERK_KEYS + ITEM_KEYS
SINGLE_KEYS = MAIN_KEYS + CARD_KEYS + EVENT_KEYS
STATUS_KEYS = (
    "low_stamina", "low_reason", "ritual_mask", "karukosa", "crestfallen",
    "cursed_sign", "broken_nose", "insumasu", "slit_mouth", "hunger",
)
STATUS_BASE = "portrait_a"
GAME_GREEN = (0, 255, 0, 255)
ICON_BLACK = (0, 0, 0, 255)
MAX_INPUT_SIDE = 8192

STYLE_CHOICES = ("woh", "bw", "raw")
DEFAULT_STYLE = "woh"

# Crisp vivid retro spot-colour palette for selective accent mode ("woh")
SPOT_PINK_MAIN = (252, 148, 186)   # Crisp vivid pastel pink (inner hair / ribbons / petals)
SPOT_PINK_DEEP = (236, 78, 136)    # Rich vivid rose pink (deeper pink accents / folds)
SPOT_RED = (224, 36, 62)           # Vivid crimson red (Levantia eyes / trim)
SPOT_TEAL = (42, 188, 180)         # Crisp vivid lake-blue / teal (Kei eyes)

_RESAMPLING = getattr(Image, "Resampling", Image)
LANCZOS = _RESAMPLING.LANCZOS
NEAREST = _RESAMPLING.NEAREST
BOX = _RESAMPLING.BOX


def _near_rgb(a: tuple[int, int, int], b: tuple[int, int, int], tolerance: int) -> bool:
    return all(abs(x - y) <= tolerance for x, y in zip(a, b))


def _is_green(rgb: tuple[int, int, int]) -> bool:
    r, g, b = rgb
    return g >= 145 and g >= r + 40 and g >= b + 40 and r <= 140 and b <= 140


def _is_green_fringe(rgb: tuple[int, int, int]) -> bool:
    """Detect green-screen anti-aliasing halo strictly on border-adjacent pixels."""
    r, g, b = rgb
    return g >= 100 and g >= r + 22 and g >= b + 22


def _edge_pixels(im: Image.Image) -> Iterable[tuple[int, int, int, int]]:
    px = im.load()
    w, h = im.size
    for x in range(w):
        yield px[x, 0]
        if h > 1:
            yield px[x, h - 1]
    for y in range(1, h - 1):
        yield px[0, y]
        if w > 1:
            yield px[w - 1, y]


def _background_predicate(
    im: Image.Image, tolerance: int
) -> Callable[[tuple[int, int, int, int]], bool] | None:
    """Choose a border-connected background colour predicate."""

    opaque_edges = [p for p in _edge_pixels(im) if p[3] > 0]
    if not opaque_edges:
        return None
    if any(_is_green(p[:3]) for p in opaque_edges):
        return lambda p: p[3] > 0 and _is_green(p[:3])
    bins = Counter((p[0] // 16, p[1] // 16, p[2] // 16) for p in opaque_edges)
    br, bg, bb = bins.most_common(1)[0][0]
    background = (br * 16 + 8, bg * 16 + 8, bb * 16 + 8)
    return lambda p: p[3] > 0 and _near_rgb(p[:3], background, tolerance)


def _strip_green_fringe(im: Image.Image, passes: int = 2) -> Image.Image:
    """Remove green anti-aliasing halos strictly adjacent to transparent pixels.

    Because only border-adjacent pixels are inspected, interior colours such as
    teal/green eyes are never affected.
    """

    px = im.load()
    w, h = im.size

    def has_transparent_neighbor(x: int, y: int) -> bool:
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and px[nx, ny][3] == 0:
                return True
        return False

    for _ in range(passes):
        to_clear: list[tuple[int, int]] = []
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if a == 0:
                    continue
                if has_transparent_neighbor(x, y):
                    if a < 180 or _is_green_fringe((r, g, b)):
                        to_clear.append((x, y))
        if not to_clear:
            break
        for x, y in to_clear:
            r, g, b, _ = px[x, y]
            px[x, y] = (r, g, b, 0)

    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a > 0 and has_transparent_neighbor(x, y):
                if g > max(r, b) + 8:
                    px[x, y] = (r, max(r, b), b, a)
    return im


def remove_bg(im: Image.Image, tolerance: int = 36) -> Image.Image:
    """Remove a border-connected green/solid background cleanly.

    Existing alpha is preserved. Flood fill and border-only fringe stripping
    avoid deleting interior character pixels (such as teal eyes).
    """

    im = im.convert("RGBA")
    im.load()
    w, h = im.size
    alpha_extrema = im.getchannel("A").getextrema()
    if alpha_extrema[0] == 0:
        return _strip_green_fringe(im, passes=2)

    is_background = _background_predicate(im, tolerance)
    if is_background is None:
        return im
    is_green_bg = any(_is_green(p[:3]) for p in _edge_pixels(im) if p[3] > 0)

    px = im.load()
    seen = bytearray(w * h)
    queue: deque[tuple[int, int]] = deque()

    def enqueue(x: int, y: int) -> None:
        index = y * w + x
        if not seen[index] and is_background(px[x, y]):
            seen[index] = 1
            queue.append((x, y))

    for x in range(w):
        enqueue(x, 0)
        if h > 1:
            enqueue(x, h - 1)
    for y in range(1, h - 1):
        enqueue(0, y)
        if w > 1:
            enqueue(w - 1, y)

    while queue:
        x, y = queue.popleft()
        r, g, b, _ = px[x, y]
        px[x, y] = (r, g, b, 0)
        if x:
            enqueue(x - 1, y)
        if x + 1 < w:
            enqueue(x + 1, y)
        if y:
            enqueue(x, y - 1)
        if y + 1 < h:
            enqueue(x, y + 1)

    if is_green_bg:
        im = _strip_green_fringe(im, passes=2)
    return im


def _extract_highres_ink_mask(cropped: Image.Image) -> Image.Image:
    """Extract pure black lineart & solid black fills at full resolution in C speed.

    Excludes saturated dark accents (e.g., deep crimson irises or teal eyes)
    so only genuine black ink and solid black garments enter the ink mask.
    """

    rgb = cropped.convert("RGB")
    lum = rgb.convert("L")
    alpha = cropped.getchannel("A")
    _, sat, val = rgb.convert("HSV").split()

    dark_mask = lum.point(lambda p: 255 if p < 68 else 0)
    opaque_mask = alpha.point(lambda p: 255 if p >= 128 else 0)
    # Saturated vivid colours (S > 55%, V > 28%) should stay in the accent layer
    vivid_sat = sat.point(lambda p: 255 if p > 140 else 0)
    vivid_val = val.point(lambda p: 255 if p > 71 else 0)
    vivid_mask = ImageChops.darker(vivid_sat, vivid_val)

    ink = ImageChops.darker(dark_mask, opaque_mask)
    return ImageChops.subtract(ink, vivid_mask)


def _match_spot_color(
    r: int, g: int, b: int, *, checker: bool, allow_teal: bool = True
) -> tuple[int, int, int] | None:
    """Return a crisp retro spot colour (or accent+black checkerboard) for accent hues."""

    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    h_deg = h * 360.0
    chroma = max(r, g, b) - min(r, g, b)

    # 1. Pink / Magenta / Rose / Crimson-Red accents
    if (h_deg >= 312.0 or h_deg <= 14.0) and v >= 0.26 and chroma >= 34:
        # Exclude warm peach skin blush / shadows and dark warm brown hair
        if h_deg <= 14.0 and s < 0.40:
            return None
        if h_deg <= 20.0 and v < 0.55 and s < 0.45:
            return None
        if s >= 0.26:
            if (h_deg >= 342.0 or h_deg <= 14.0) and v < 0.68 and s >= 0.45:
                return SPOT_RED
            if s >= 0.52 and v < 0.85:
                if v >= 0.55:
                    return SPOT_PINK_DEEP
                return SPOT_PINK_DEEP if checker else (0, 0, 0)
            return SPOT_PINK_MAIN

    # 2. Teal / Lake-blue eyes (Kei), carefully separated from blue denim (~210-230 deg)
    if allow_teal and 148.0 <= h_deg <= 204.0 and s >= 0.28 and v >= 0.20 and chroma >= 25:
        return SPOT_TEAL

    return None


def _add_white_outline(im: Image.Image) -> Image.Image:
    """Add a crisp 1px opaque white outline around the opaque silhouette."""

    w, h = im.size
    src = im.load()
    out = im.copy()
    dst = out.load()

    for y in range(h):
        for x in range(w):
            if src[x, y][3] > 0:
                continue
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < w and 0 <= ny < h and src[nx, ny][3] > 0:
                    dst[x, y] = (255, 255, 255, 255)
                    break
    return out


def render_sprite(
    cleaned: Image.Image,
    size: tuple[int, int],
    *,
    style: str = DEFAULT_STYLE,
    allow_teal: bool = True,
    white_outline: bool = True,
    is_pixel_input: bool = False,
    offset: tuple[int, int] = (0, 0),
) -> Image.Image:
    """Fit and stylize a transparent sprite into crisp WORLD OF HORROR pixel art."""

    tw, th = size
    alpha_bbox = cleaned.getchannel("A").getbbox()
    if alpha_bbox is None:
        raise ValueError("输入图抠底后没有可见人物")
    cropped = cleaned.crop(alpha_bbox)
    cw, ch = cropped.size

    reserve_outline = white_outline and style != "raw"
    pad_x = 1 if (reserve_outline and tw > 4) else 0
    pad_top = 1 if (reserve_outline and th > 4) else 0
    avail_w = tw - pad_x * 2
    avail_h = th - pad_top

    scale = min(avail_w / cw, avail_h / ch)
    nw, nh = max(1, round(cw * scale)), max(1, round(ch * scale))
    ox = pad_x + (avail_w - nw) // 2 + offset[0]
    oy = th - nh + offset[1]

    if style == "raw":
        scaled = cropped.resize((nw, nh), NEAREST if is_pixel_input else LANCZOS)
        canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        canvas.paste(scaled, (ox, oy), scaled)
        return canvas

    # 1. High-resolution black ink extraction -> crisp 1px thinned pixel lineart
    ink_hi = _extract_highres_ink_mask(cropped)
    ink_cov = ink_hi.resize((nw, nh), NEAREST if is_pixel_input else BOX)
    icpx = ink_cov.load()

    fill_lo = cropped.resize((nw, nh), NEAREST if is_pixel_input else LANCZOS)
    fpx = fill_lo.load()
    alpha_lo = cropped.getchannel("A").resize((nw, nh), NEAREST if is_pixel_input else BOX)
    apx = alpha_lo.load()

    is_ink = [[False] * nw for _ in range(nh)]
    for y in range(nh):
        for x in range(nw):
            if apx[x, y] < 128:
                continue
            c = icpx[x, y]
            if c >= 105:
                is_ink[y][x] = True
            elif c >= 42:
                left = icpx[x - 1, y] if x > 0 else 0
                right = icpx[x + 1, y] if x + 1 < nw else 0
                up = icpx[x, y - 1] if y > 0 else 0
                down = icpx[x, y + 1] if y + 1 < nh else 0
                if (c >= left and c >= right) or (c >= up and c >= down):
                    is_ink[y][x] = True

    # 2. Compose crisp lineart + clean 2x2 checkerboard tones + vivid spot colours
    canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
    dst = canvas.load()

    for y in range(nh):
        for x in range(nw):
            if apx[x, y] < 128:
                continue
            gx, gy = ox + x, oy + y
            if not (0 <= gx < tw and 0 <= gy < th):
                continue
            if is_ink[y][x]:
                dst[gx, gy] = (0, 0, 0, 255)
                continue

            r, g, b, _ = fpx[x, y]
            checker = ((gx + gy) & 1) == 0

            if style == "woh":
                spot = _match_spot_color(r, g, b, checker=checker, allow_teal=allow_teal)
                if spot is not None:
                    dst[gx, gy] = (*spot, 255)
                    continue

            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if lum >= 216.0:
                dst[gx, gy] = (255, 255, 255, 255)
            elif lum >= 102.0:
                dst[gx, gy] = (255, 255, 255, 255) if checker else (0, 0, 0, 255)
            elif lum >= 74.0:
                dst[gx, gy] = (
                    (255, 255, 255, 255) if ((gx & 1) == 0 and (gy & 1) == 0) else (0, 0, 0, 255)
                )
            else:
                dst[gx, gy] = (0, 0, 0, 255)

    if white_outline:
        canvas = _add_white_outline(canvas)
    return canvas


def _load_input(key: str, raw_dir: Path = RAW) -> Image.Image:
    """Validate and load one raw Gemini image."""

    if key not in SINGLE_KEYS:
        raise ValueError(f"未知素材名：{key}")
    if not raw_dir.is_dir():
        raise FileNotFoundError(f"找不到输入目录：{raw_dir}")
    src = raw_dir / f"{key}.png"
    if not src.is_file():
        raise FileNotFoundError(f"缺少 {src.name}，请先把 Gemini 生成的图片放入 {raw_dir}")
    try:
        with Image.open(src) as raw:
            if raw.format not in {"PNG", "WEBP", "JPEG"}:
                raise ValueError(f"格式为 {raw.format or '未知'}，需为 PNG/WEBP/JPEG")
            if raw.width <= 0 or raw.height <= 0:
                raise ValueError("尺寸为空")
            if raw.width > MAX_INPUT_SIDE or raw.height > MAX_INPUT_SIDE:
                raise ValueError(f"尺寸超过 {MAX_INPUT_SIDE}px 限制")
            image = raw.convert("RGBA")
            image.load()
        return image
    except Exception as exc:
        raise ValueError(f"{src.name} 无法读取：{exc}") from exc


def _load_inputs(raw_dir: Path = RAW) -> Dict[str, Image.Image]:
    """Validate all five raw inputs before a complete build."""

    errors: list[str] = []
    inputs: Dict[str, Image.Image] = {}
    for key in MAIN_KEYS:
        try:
            inputs[key] = _load_input(key, raw_dir=raw_dir)
        except (FileNotFoundError, ValueError) as exc:
            errors.append(str(exc))
    if errors:
        raise ValueError("完整构建的输入预检失败：\n  - " + "\n  - ".join(errors))
    return inputs


def _flatten_for_game(im: Image.Image, background=GAME_GREEN) -> Image.Image:
    bg = Image.new("RGBA", im.size, background)
    return Image.alpha_composite(bg, im.convert("RGBA"))


def _validate_png(path: Path, size: tuple[int, int]) -> None:
    try:
        with Image.open(path) as image:
            image.load()
            if image.format != "PNG":
                raise ValueError(f"{path.name} 不是 PNG")
            if image.mode != "RGBA":
                raise ValueError(f"{path.name} 模式为 {image.mode}，应为 RGBA")
            if image.size != size:
                raise ValueError(f"{path.name} 尺寸为 {image.size}，应为 {size}")
            if image.getchannel("A").getextrema() != (255, 255):
                raise ValueError(f"{path.name} 含透明像素，游戏资源应为不透明绿幕")
    except Exception as exc:
        if isinstance(exc, ValueError):
            raise
        raise ValueError(f"无法读取输出 {path}: {exc}") from exc


def _write_game_png(im: Image.Image, path: Path, size: tuple[int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _flatten_for_game(im).save(path, format="PNG", optimize=True)
    _validate_png(path, size)


def process_raw(
    key: str,
    raw: Image.Image,
    stage: Path,
    *,
    style: str = DEFAULT_STYLE,
    white_outline: bool = True,
) -> Image.Image:
    # Align portrait_b's face scale and position to match portrait_a so the
    # 10 green-screen status overlays fit both outfits pixel-for-pixel.
    src = raw
    offset = (0, 0)
    if key == "portrait_b" and raw.width == raw.height:
        src = raw.crop((0, 0, raw.width, int(raw.height * 0.85)))
        offset = (5, 2)

    cleaned = remove_bg(src)
    is_pixel_input = key == "chibi" and raw.width <= SIZES["chibi"][0] * 2
    allow_teal = key in ("portrait_a", "home")
    styled = render_sprite(
        cleaned,
        SIZES[key],
        style=style,
        allow_teal=allow_teal,
        white_outline=white_outline,
        is_pixel_input=is_pixel_input,
        offset=offset,
    )
    _write_game_png(styled, stage / f"para_{key}.png", SIZES[key])
    print(f"[ok]  {key:12s} -> para_{key}.png {SIZES[key]} (style={style})")
    return styled


def derive_icon(base: Image.Image, stage: Path, *, style: str = DEFAULT_STYLE) -> None:
    """Derive an opaque 18x18 character-select icon (white card + 1px black corners)."""

    w, h = base.size
    face = base.crop((int(w * 0.24), int(h * 0.02), int(w * 0.76), int(h * 0.54)))
    if face.getchannel("A").getbbox() is None:
        raise ValueError("portrait_a 的脸部裁剪区域为空，无法生成 icon")
    if style != "raw":
        face = render_sprite(
            face,
            (16, 16),
            style=style,
            allow_teal=True,
            white_outline=False,
        )
    else:
        face = face.resize((16, 16), LANCZOS)
    icon = Image.new("RGBA", (18, 18), (255, 255, 255, 255))
    icon.alpha_composite(face, (1, 1))
    px = icon.load()
    for cx, cy in ((0, 0), (17, 0), (0, 17), (17, 17)):
        px[cx, cy] = ICON_BLACK
    path = stage / "para_icon.png"
    icon.save(path, format="PNG", optimize=True)
    _validate_png(path, (18, 18))
    print("[ok]  icon -> para_icon.png 18x18")


def derive_status(base: Image.Image, stage: Path) -> None:
    """Create the ten WORLD OF HORROR green-screen status overlays.

    WORLD OF HORROR composites status sprites directly on top of portrait_a or
    portrait_b using ``#00FF00`` as the transparent colour key. Each overlay
    therefore draws ONLY the facial status effect aligned to the shared face
    coordinates of portrait_a and portrait_b:
      - left eye  ~(81, 54)   right eye ~(103, 52)
      - nose      ~(89, 61)   mouth     ~(93, 68)   chin ~(93, 75)
    """

    del base  # Overlays are pure green-screen layers independent of outfit
    w, h = SIZES["portrait_a"]
    BLK = (0, 0, 0, 255)
    WHT = (255, 255, 255, 255)
    PNK = (*SPOT_PINK_DEEP, 255)
    RED = (*SPOT_RED, 255)

    def new_layer() -> tuple[Image.Image, ImageDraw.ImageDraw]:
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        return im, ImageDraw.Draw(im, "RGBA")

    def save(name: str, image: Image.Image) -> None:
        _write_game_png(image, stage / f"para_{name}.png", (w, h))
        print(f"[ok]  status {name} (overlay)")

    def draw_checker_poly(im: Image.Image, poly: list[tuple[int, int]], color=BLK) -> None:
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon(poly, fill=255)
        mpx = mask.load()
        px = im.load()
        for y in range(h):
            for x in range(w):
                if mpx[x, y] and ((x + y) & 1) == 0:
                    px[x, y] = color

    # 1. low_stamina (inspired by char_pie): organic battle-damage scuffs & crimson/black blood splatters
    #    Keeps the character's eyes and beauty intact while adding dramatic injury streaks.
    im, d = new_layer()

    def draw_splat(pts: list[tuple[int, int]], *, accent: bool = True) -> None:
        for idx, (px_x, px_y) in enumerate(pts):
            if 0 <= px_x < w and 0 <= px_y < h:
                col = RED if (accent and (idx % 3 == 1)) else BLK
                im.putpixel((px_x, px_y), col)

    # Fine cheek scuff marks (left & right cheeks)
    d.line([(74, 59), (77, 61)], fill=BLK, width=1)
    d.line([(75, 62), (79, 63)], fill=BLK, width=1)
    d.line([(106, 56), (110, 58)], fill=BLK, width=1)
    d.line([(105, 59), (108, 60)], fill=BLK, width=1)
    # Delicate trickle of blood from right corner of mouth down to chin
    draw_splat([(95, 68), (96, 69), (96, 70), (97, 71), (96, 72), (96, 73), (95, 74)], accent=True)
    im.putpixel((95, 69), RED)
    # Organic jagged blood streaks & splatters on jaw, collarbone, shoulder & upper chest
    splat_strokes = [
        # Right jaw / cheek splatter
        [(104, 64), (106, 63), (105, 65), (107, 65), (105, 66), (104, 67), (103, 68)],
        [(108, 61), (109, 62), (108, 63), (109, 64)],
        # Left cheek small scratch & drop
        [(77, 65), (78, 66), (79, 66), (78, 67), (79, 68)],
        # Collarbone / neck injury streaks (below choker)
        [(88, 86), (89, 87), (88, 88), (90, 88), (89, 89), (89, 90), (88, 91)],
        [(99, 85), (100, 86), (101, 86), (100, 87), (101, 88), (102, 89), (101, 90), (100, 91)],
        # Left shoulder / arm splatters
        [(70, 96), (71, 97), (72, 97), (71, 98), (72, 99), (71, 100), (70, 101), (70, 102)],
        [(65, 109), (66, 110), (67, 111), (66, 112), (65, 113), (66, 114), (65, 115)],
        # Upper chest organic blood spatters
        [(82, 101), (83, 102), (84, 101), (83, 103), (82, 104), (84, 104), (83, 105)],
        [(107, 98), (108, 99), (109, 100), (108, 101), (109, 102), (108, 103)],
        [(112, 112), (113, 113), (114, 114), (113, 115), (112, 116), (114, 116), (113, 117), (112, 118)],
        [(76, 121), (77, 122), (78, 123), (77, 124), (76, 125), (78, 125), (77, 126)],
        [(98, 119), (99, 120), (100, 121), (99, 122), (98, 123), (99, 124)],
    ]
    for stroke in splat_strokes:
        draw_splat(stroke, accent=True)
    # Extra crisp scattered micro-droplets
    for dx, dy in [(81, 61), (102, 61), (85, 92), (104, 92), (74, 106), (103, 108), (91, 114), (110, 106)]:
        im.putpixel((dx, dy), RED if ((dx + dy) & 1) else BLK)
    save("low_stamina", im)

    # 2. low_reason (inspired by char_pie): horror manga upper-face gloom shadow,
    #    checkerboard brow dread & darkened lifeless upper irises (preserves anime face aesthetics).
    im, d = new_layer()
    # 50% diagonal checkerboard gloom band across nose bridge & under-brows
    draw_checker_poly(
        im,
        [(75, 48), (109, 46), (108, 53), (98, 55), (86, 56), (76, 54)],
        color=BLK,
    )
    # Heavy oppressive manga dread vertical/diagonal hatch lines descending over eyes
    for hx in range(77, 108, 2):
        top_y = 47 if hx < 92 else 46
        bot_y = 53 if (hx % 4 == 1) else 51
        d.line([(hx, top_y), (hx - 1, bot_y)], fill=BLK, width=1)
    # Furrowed tense brow strokes
    d.line([(76, 50), (82, 49), (87, 52)], fill=BLK, width=2)
    d.line([(108, 48), (102, 47), (97, 50)], fill=BLK, width=2)
    # Darken upper half of both eyes to remove eye shine (haunted lifeless gaze)
    d.rectangle([78, 51, 84, 53], fill=BLK)
    d.rectangle([100, 49, 106, 51], fill=BLK)
    # Delicate dark exhausted eye-bags + tense cheek tremor ticks
    d.line([(77, 57), (80, 58), (84, 57)], fill=BLK, width=1)
    d.line([(99, 55), (103, 56), (107, 55)], fill=BLK, width=1)
    d.line([(74, 55), (75, 58)], fill=BLK, width=1)
    d.line([(110, 53), (109, 56)], fill=BLK, width=1)
    save("low_reason", im)

    # Helpers for the 3 organic face-fitted masks tucked naturally UNDER the bangs
    # Exact shared face contour of portrait_a & portrait_b (carved around center bangs)
    full_mask_poly = [
        (75, 51), (79, 48), (83, 49), (86, 52), (91, 53), (95, 52), (99, 48), (104, 47), (109, 50),
        (110, 58), (108, 65), (104, 70), (99, 74), (93, 76), (87, 74), (81, 70), (77, 65), (75, 58),
    ]
    # Bangs shadow pixels along top contour so the mask looks worn BEHIND the hair
    bangs_top_edge = [
        (75, 51), (79, 48), (83, 49), (86, 52), (91, 53), (95, 52), (99, 48), (104, 47), (109, 50),
    ]

    def draw_full_mask_base() -> tuple[Image.Image, ImageDraw.ImageDraw]:
        m, md = new_layer()
        md.polygon(full_mask_poly, fill=WHT, outline=BLK)
        # Soft dark shadow tucked directly under the front bangs
        md.line(bangs_top_edge, fill=BLK, width=2)
        return m, md

    # 3. ritual_mask (inspired by char_pie): authentic WOH upper-face cult half-mask
    #    tucked under bangs with the iconic 8-pointed occult arrow sigil across the eyes.
    im, d = new_layer()
    half_mask_poly = [
        (74, 51), (79, 48), (84, 49), (87, 52), (91, 53), (95, 52), (99, 48), (105, 47), (110, 50),
        (110, 58), (108, 62), (103, 63), (98, 62), (93, 59), (88, 62), (82, 64), (77, 63), (74, 58),
    ]
    d.polygon(half_mask_poly, fill=WHT, outline=BLK)
    d.line(bangs_top_edge, fill=BLK, width=2)
    # Iconic WORLD OF HORROR Chaos/Cult Star sigil across the mask center (cx=92, cy=56)
    cx, cy = 92, 56
    d.ellipse([cx - 4, cy - 3, cx + 4, cy + 3], outline=BLK, width=1)
    # Horizontal & diagonal occult arrows
    d.line([(cx - 11, cy), (cx + 11, cy)], fill=BLK, width=1)
    d.line([(cx - 8, cy - 4), (cx + 8, cy + 4)], fill=BLK, width=1)
    d.line([(cx - 8, cy + 4), (cx + 8, cy - 4)], fill=BLK, width=1)
    # Crisp 1px arrow tips
    for ax, ay in [
        (cx - 10, cy - 1), (cx - 10, cy + 1),
        (cx + 10, cy - 1), (cx + 10, cy + 1),
        (cx - 7, cy - 5), (cx - 9, cy - 3),
        (cx + 7, cy - 5), (cx + 9, cy - 3),
        (cx - 7, cy + 5), (cx + 7, cy + 5),
    ]:
        im.putpixel((ax, ay), BLK)
    # Subtle side shading on mask cheeks for depth
    d.line([(76, 61), (79, 62)], fill=BLK, width=1)
    d.line([(108, 59), (105, 61)], fill=BLK, width=1)
    save("ritual_mask", im)

    # 4. karukosa (inspired by char_pie & char_ql): organic bandage-fold void mask
    #    tucked under bangs with an irregular abyss hole and paired curving folds.
    im, d = draw_full_mask_base()
    # Irregular jagged abyss void tucked right beneath the center bangs
    abyss_poly = [
        (87, 53), (91, 54), (96, 52), (98, 56), (97, 61), (94, 64), (90, 64), (87, 60), (86, 56),
    ]
    d.polygon(abyss_poly, fill=BLK)
    d.line([(92, 64), (92, 68)], fill=BLK, width=1)  # eerie vertical shadow crack
    # Paired curved organic wrapping folds curving into the abyss (left & right sides)
    curved_folds = [
        # Left side curving strips
        [(75, 55), (80, 54), (86, 55)],
        [(75, 58), (81, 56), (86, 57)],
        [(76, 62), (82, 59), (87, 59)],
        [(78, 66), (84, 62), (88, 62)],
        [(82, 70), (87, 66), (90, 64)],
        [(88, 74), (90, 69), (91, 64)],
        # Right side curving strips
        [(109, 53), (104, 53), (98, 54)],
        [(109, 57), (103, 56), (98, 56)],
        [(108, 61), (102, 59), (97, 59)],
        [(106, 65), (100, 62), (96, 62)],
        [(102, 70), (97, 66), (95, 63)],
        [(97, 74), (95, 69), (94, 64)],
    ]
    for fold in curved_folds:
        d.line(fold, fill=BLK, width=1)
    # Subtle inner edge shadow on left & right temples
    d.line([(76, 52), (76, 58)], fill=BLK, width=1)
    d.line([(109, 51), (109, 57)], fill=BLK, width=1)
    save("karukosa", im)

    # 5. crestfallen (inspired by char_pie): haunting pale porcelain mask with
    #    TRANSPARENT eye cutouts so the character's real eyes peer eerily through!
    im, d = draw_full_mask_base()
    # Sad heavy downturned eye-socket frames & checkerboard brow gloom
    draw_checker_poly(im, [(77, 49), (87, 51), (86, 54), (76, 52)], color=BLK)
    draw_checker_poly(im, [(97, 50), (108, 48), (108, 51), (98, 53)], color=BLK)
    # Outer dark rim of the sad drooping eye holes
    left_eye_hole = [76, 51, 86, 57]
    right_eye_hole = [98, 49, 108, 55]
    d.ellipse([left_eye_hole[0] - 1, left_eye_hole[1] - 1, left_eye_hole[2] + 1, left_eye_hole[3] + 1], fill=BLK)
    d.ellipse([right_eye_hole[0] - 1, right_eye_hole[1] - 1, right_eye_hole[2] + 1, right_eye_hole[3] + 1], fill=BLK)
    # Carve TRANSPARENT eye cutouts (alpha=0 -> #00FF00 green key) so real eyes shine through!
    d.ellipse(left_eye_hole, fill=(0, 0, 0, 0))
    d.ellipse(right_eye_hole, fill=(0, 0, 0, 0))
    # Melancholic nose bridge shadow + sad drooping frown / stitched grimace
    d.line([(87, 61), (91, 59), (95, 59), (98, 61)], fill=BLK, width=2)
    d.point([(92, 63)], fill=BLK)
    # Subtle trembling despair teeth/stitch marks along lower mask (char_pie style)
    for mx in range(86, 100, 2):
        y_off = 1 if (mx % 4 == 0) else 0
        d.line([(mx, 67 + y_off), (mx, 69 + y_off)], fill=BLK, width=1)
    d.line([(85, 68), (92, 67), (100, 68)], fill=BLK, width=1)
    save("crestfallen", im)

    # 6. cursed_sign: creeping eldritch black spiral mark on right cheek/under-eye
    im, d = new_layer()
    sx, sy = 104, 63
    d.ellipse([sx - 3, sy - 3, sx + 3, sy + 3], fill=BLK)
    d.point([(sx, sy)], fill=WHT)
    # Spreading dark eldritch tendrils/veins around the cursed mark
    veins = [
        [(sx - 2, sy - 3), (sx - 5, sy - 6), (sx - 3, sy - 9)],
        [(sx + 1, sy - 3), (sx + 4, sy - 7), (sx + 1, sy - 9)],
        [(sx - 3, sy + 1), (sx - 6, sy + 4), (sx - 4, sy + 8)],
        [(sx + 2, sy + 2), (sx + 5, sy + 5), (sx + 2, sy + 8)],
        [(sx, sy + 3), (sx - 1, sy + 7), (sx + 1, sy + 10)],
        [(sx - 4, sy - 1), (sx - 7, sy + 1)],
        [(sx + 4, sy - 1), (sx + 7, sy + 1)],
    ]
    for v in veins:
        d.line(v, fill=BLK, width=1)
    for vx, vy in [(sx - 4, sy + 6), (sx + 3, sy + 6), (sx - 2, sy + 9), (sx - 6, sy - 3)]:
        im.putpixel((vx, vy), BLK)
    save("cursed_sign", im)

    # 7. broken_nose: cute crisp pixel bandage across nose bridge + crimson nosebleed drip
    im, d = new_layer()
    # Arched bandage across nose (84..95, 58..62)
    d.polygon([(83, 61), (86, 58), (92, 58), (95, 61), (93, 63), (89, 61), (85, 63)], fill=PNK, outline=BLK)
    d.rectangle([88, 59, 90, 61], fill=WHT)
    # Crimson nosebleed trickling down toward upper lip
    d.line([(89, 62), (90, 65)], fill=RED, width=1)
    im.putpixel((90, 66), PNK)
    save("broken_nose", im)

    # 8. insumasu: symmetrical dark fish gills along lower left & right cheeks
    im, d = new_layer()
    # Left cheek gills (3 curved slits)
    d.line([(74, 62), (76, 66), (80, 67)], fill=BLK, width=1)
    d.line([(76, 61), (78, 65), (81, 66)], fill=BLK, width=1)
    d.line([(78, 63), (80, 65)], fill=BLK, width=1)
    # Right cheek gills (3 curved slits)
    d.line([(109, 60), (107, 64), (103, 65)], fill=BLK, width=1)
    d.line([(107, 59), (105, 63), (102, 64)], fill=BLK, width=1)
    d.line([(105, 61), (103, 63)], fill=BLK, width=1)
    save("insumasu", im)

    # 9. slit_mouth (inspired by char_pie): keeps the original center mouth intact,
    #    extending two sharp stitched/bloodied Kuchisake-onna slashes from both corners.
    im, d = new_layer()
    # Left mouth-corner slash going outward/upward onto left cheek (90,68 -> 79,64)
    d.line([(90, 68), (85, 67), (79, 64)], fill=BLK, width=2)
    d.line([(89, 68), (84, 67), (81, 65)], fill=RED, width=1)
    # Crisp diagonal stitch marks across left slash
    d.line([(88, 66), (86, 70)], fill=BLK, width=1)
    d.line([(85, 65), (83, 69)], fill=BLK, width=1)
    d.line([(82, 64), (81, 67)], fill=BLK, width=1)
    im.putpixel((87, 67), WHT)
    im.putpixel((84, 66), WHT)
    # Right mouth-corner slash going outward/upward onto right cheek (95,68 -> 106,62)
    d.line([(95, 68), (100, 66), (106, 62)], fill=BLK, width=2)
    d.line([(96, 68), (101, 65), (104, 63)], fill=RED, width=1)
    # Crisp diagonal stitch marks across right slash
    d.line([(97, 65), (98, 70)], fill=BLK, width=1)
    d.line([(100, 64), (102, 68)], fill=BLK, width=1)
    d.line([(103, 62), (105, 65)], fill=BLK, width=1)
    im.putpixel((99, 66), WHT)
    im.putpixel((102, 64), WHT)
    # Subtle tiny blood drips beneath the stitched scars
    for bx, by, col in [
        (89, 70, BLK), (89, 71, RED),
        (85, 70, RED),
        (96, 70, BLK), (96, 71, RED),
        (101, 68, RED),
    ]:
        im.putpixel((bx, by), col)
    save("slit_mouth", im)

    # 10. hunger (inspired by char_pie): Junji-Ito gaunt hollowed cheeks (vertical shadow lines),
    #     drooping weak brows, sunken checkerboard nose bridge, hollow black pupils & faint neck shadow.
    im, d = new_layer()
    # Weak drooping worried brows (with crisp 1px white upper highlight like char_pie)
    d.line([(76, 49), (80, 49), (84, 47)], fill=BLK, width=1)
    d.line([(76, 48), (80, 48)], fill=WHT, width=1)
    d.line([(107, 47), (103, 47), (99, 45)], fill=BLK, width=1)
    d.line([(103, 46), (107, 46)], fill=WHT, width=1)
    # Sunken checkerboard shadow across bridge between eyes
    draw_checker_poly(im, [(86, 51), (98, 50), (97, 56), (87, 57)], color=BLK)
    # Hollow empty black eyes (compact, fitting original irises cleanly, with tiny 1px pinprick glint)
    d.ellipse([78, 51, 84, 56], fill=BLK)
    im.putpixel((80, 53), WHT)
    d.ellipse([100, 49, 106, 54], fill=BLK)
    im.putpixel((102, 51), WHT)
    # Signature gaunt vertical cheek shading lines (sunken starved cheeks)
    left_cheek_lines = [
        (75, 58, 62), (77, 57, 64), (79, 58, 65), (81, 58, 64), (83, 59, 63),
    ]
    right_cheek_lines = [
        (100, 57, 62), (102, 56, 63), (104, 56, 64), (106, 55, 63), (108, 56, 61),
    ]
    for lx, ly0, ly1 in left_cheek_lines:
        d.line([(lx, ly0), (lx, ly1)], fill=BLK, width=1)
    for rx, ry0, ry1 in right_cheek_lines:
        d.line([(rx, ry0), (rx, ry1)], fill=BLK, width=1)
    # Gaunt chin/mouth weakness shading + hollow throat shadow below choker
    d.line([(89, 69), (92, 68), (96, 69)], fill=BLK, width=1)
    for gx in range(88, 98, 2):
        im.putpixel((gx, 72 + (gx & 1)), BLK)
    draw_checker_poly(im, [(88, 82), (101, 82), (98, 90), (91, 90)], color=BLK)
    save("hunger", im)


MASK_KEYS = ("ritual_mask", "karukosa", "crestfallen")


def _is_checker_pixel(px, x: int, y: int, w: int, h: int) -> bool:
    c = px[x, y]
    if c not in ((0, 0, 0), (255, 255, 255)):
        return False
    opp = (255, 255, 255) if c == (0, 0, 0) else (0, 0, 0)
    matches = 0
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h and px[nx, ny] == opp:
            matches += 1
    return matches >= 3


def _fill_enclosed_holes(mask_grid: list[list[bool]], w: int, h: int) -> None:
    """Fill small interior holes enclosed by True pixels (4-connected from border)."""

    outside = [[False] * w for _ in range(h)]
    dq: deque[tuple[int, int]] = deque()
    for x in range(w):
        if not mask_grid[0][x]:
            outside[0][x] = True
            dq.append((x, 0))
        if not mask_grid[h - 1][x]:
            outside[h - 1][x] = True
            dq.append((x, h - 1))
    for y in range(1, h - 1):
        if not mask_grid[y][0]:
            outside[y][0] = True
            dq.append((0, y))
        if not mask_grid[y][w - 1]:
            outside[y][w - 1] = True
            dq.append((w - 1, y))
    while dq:
        cx, cy = dq.popleft()
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            nx, ny = cx + ox, cy + oy
            if 0 <= nx < w and 0 <= ny < h and not outside[ny][nx] and not mask_grid[ny][nx]:
                outside[ny][nx] = True
                dq.append((nx, ny))
    for y in range(h):
        for x in range(w):
            if not outside[y][x]:
                mask_grid[y][x] = True


def _is_standalone_green_mask(im: Image.Image) -> bool:
    """Return True if the image is a standalone mask on a green canvas (>=52% green)."""

    thumb = im.convert("RGB").resize((64, 64), NEAREST)
    tpx = thumb.load()
    green_cnt = sum(1 for y in range(64) for x in range(64) if _is_green(tpx[x, y]))
    return green_cnt >= int(64 * 64 * 0.52)


def _process_standalone_mask(mask_raw: Image.Image, *, key: str) -> Image.Image:
    """Convert a standalone green-screen mask onto (195, 164).

    If the mask is already positioned at face scale inside the 195:164 canvas
    (like 1.webp & 3.webp), preserve its exact coordinates. If Gemini zoomed in
    so the mask fills >50% of the canvas height (like a close-up 2.webp), crop
    and fit it cleanly onto the shared face box (cx=92, chin y=77).
    """

    w, h = SIZES["portrait_a"]
    cleaned = remove_bg(mask_raw)
    bbox = cleaned.getchannel("A").getbbox()
    if bbox is None:
        raise ValueError(f"面具图 {key} 抠绿幕后为空")

    bx0, by0, bx1, by1 = bbox
    bh = by1 - by0
    bw = bx1 - bx0

    if bh > mask_raw.height * 0.50:
        # Zoomed-in standalone mask -> crop and place precisely over the face
        cropped = cleaned.crop(bbox)
        target_h = 54
        scale = target_h / max(1, bh)
        nw = max(1, round(bw * scale))
        nh = max(1, round(bh * scale))
        ox = 92 - nw // 2
        oy = 78 - nh
        ink_hi = _extract_highres_ink_mask(cropped)
        ink_cov = ink_hi.resize((nw, nh), BOX)
        fill_lo = cropped.resize((nw, nh), LANCZOS)
        alpha_lo = cropped.getchannel("A").resize((nw, nh), BOX)
    else:
        # Already positioned in 195:164 portrait coordinates -> keep exact placement
        nw, nh = w, h
        ox = 0
        oy = -3 if key == "crestfallen" else 0
        ink_hi = _extract_highres_ink_mask(cleaned)
        ink_cov = ink_hi.resize((w, h), BOX)
        fill_lo = cleaned.resize((w, h), LANCZOS)
        alpha_lo = cleaned.getchannel("A").resize((w, h), BOX)

    icpx = ink_cov.load()
    fpx = fill_lo.load()
    apx = alpha_lo.load()

    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    opx = out.load()
    for y in range(nh):
        ty = oy + y
        if not (0 <= ty < h):
            continue
        for x in range(nw):
            tx = ox + x
            if not (0 <= tx < w) or apx[x, y] < 128:
                continue
            c = icpx[x, y]
            is_ink = c >= 100
            if not is_ink and c >= 38:
                left = icpx[x - 1, y] if x > 0 else 0
                right = icpx[x + 1, y] if x + 1 < nw else 0
                up = icpx[x, y - 1] if y > 0 else 0
                down = icpx[x, y + 1] if y + 1 < nh else 0
                if (c >= left and c >= right) or (c >= up and c >= down):
                    is_ink = True
            if is_ink:
                opx[tx, ty] = (0, 0, 0, 255)
            else:
                r, g, b, _ = fpx[x, y]
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                checker = ((tx + ty) & 1) == 0
                if lum >= 205.0:
                    opx[tx, ty] = (255, 255, 255, 255)
                elif lum >= 100.0:
                    opx[tx, ty] = (255, 255, 255, 255) if checker else (0, 0, 0, 255)
                else:
                    opx[tx, ty] = (0, 0, 0, 255)
    return out


def _extract_gemini_mask_overlay(
    mask_raw: Image.Image,
    portrait_b_styled: Image.Image,
    *,
    key: str,
    style: str = DEFAULT_STYLE,
) -> Image.Image:
    """Extract a crisp green-screen mask overlay from a Gemini mask image.

    Automatically handles:
    1. Standalone green-screen masks (mostly ``#00FF00`` canvas with only the mask).
    2. Full-portrait edits of ``portrait_b`` / ``para_portrait_b`` (via blur diff).
    """

    del style
    if _is_standalone_green_mask(mask_raw):
        return _process_standalone_mask(mask_raw, key=key)

    w, h = SIZES["portrait_a"]
    ref_b = _flatten_for_game(portrait_b_styled).convert("RGB")
    rbpx = ref_b.load()

    # If the input is a 1:1 raw portrait_b edit, apply the same bottom crop + fit
    # as portrait_b; if it is already 195:164 aspect (an edit of para_portrait_b),
    # map directly onto the (195, 164) grid to preserve exact pixel registration.
    is_already_framed = abs((mask_raw.width / max(1, mask_raw.height)) - (w / h)) < 0.04
    if is_already_framed:
        im_hi = mask_raw.convert("RGBA")
    else:
        src = mask_raw
        if mask_raw.width == mask_raw.height:
            src = mask_raw.crop((0, 0, mask_raw.width, int(mask_raw.height * 0.85)))
        cleaned = remove_bg(src)
        im_hi = render_sprite(cleaned, (w, h), style="raw", white_outline=False, offset=(5, 2))
        im_hi = _flatten_for_game(im_hi)

    box_lo = im_hi.convert("RGB").resize((w, h), BOX)
    bpx = box_lo.load()

    # Align small 0..2px edit shift using chest/collar/flower region
    best_shift = (0, 0)
    best_err = 10**12
    for dy in range(-2, 3):
        for dx in range(-2, 3):
            err = 0
            for y in range(74, 150, 2):
                for x in range(55, 145, 2):
                    mx, my = x - dx, y - dy
                    if 0 <= mx < w and 0 <= my < h:
                        r1, g1, b1 = rbpx[x, y]
                        r2, g2, b2 = bpx[mx, my]
                        err += abs(r1 - r2) + abs(g1 - g2) + abs(b1 - b2)
            if err < best_err:
                best_err = err
                best_shift = (dx, dy)
    dx, dy = best_shift

    # High-res ink separation directly onto exact (195, 164) grid
    ink_hi = _extract_highres_ink_mask(im_hi)
    ink_cov = ink_hi.resize((w, h), BOX)
    icpx = ink_cov.load()
    fill_lo = im_hi.resize((w, h), LANCZOS).convert("RGB")
    fpx = fill_lo.load()

    q = Image.new("RGB", (w, h), (0, 255, 0))
    qpx = q.load()
    is_red_eye = [[False] * w for _ in range(h)]
    for y in range(h):
        for x in range(w):
            mx, my = x - dx, y - dy
            if not (0 <= mx < w and 0 <= my < h):
                continue
            r, g, b = fpx[mx, my]
            if _is_green((r, g, b)):
                continue
            if key == "crestfallen" and r >= 165 and g <= 90 and b <= 115:
                is_red_eye[y][x] = True
            c = icpx[mx, my]
            is_ink = c >= 100
            if not is_ink and c >= 38:
                left = icpx[mx - 1, my] if mx > 0 else 0
                right = icpx[mx + 1, my] if mx + 1 < w else 0
                up = icpx[mx, my - 1] if my > 0 else 0
                down = icpx[mx, my + 1] if my + 1 < h else 0
                if (c >= left and c >= right) or (c >= up and c >= down):
                    is_ink = True
            if is_ink:
                qpx[x, y] = (0, 0, 0)
            else:
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                qpx[x, y] = (255, 255, 255) if lum >= 165.0 else (0, 0, 0)

    # Build hair mask on ref_b
    ref_hair = [[_is_checker_pixel(rbpx, x, y, w, h) for x in range(w)] for y in range(h)]
    ref_blur = ref_b.convert("L").filter(ImageFilter.GaussianBlur(radius=1.5))
    rblpx = ref_blur.load()

    shifted_box = Image.new("RGB", (w, h), (0, 255, 0))
    sbpx = shifted_box.load()
    for y in range(h):
        for x in range(w):
            mx, my = x - dx, y - dy
            if 0 <= mx < w and 0 <= my < h:
                sbpx[x, y] = bpx[mx, my]
    new_blur = shifted_box.convert("L").filter(ImageFilter.GaussianBlur(radius=1.5))
    nblpx = new_blur.load()

    fx0, fy0, fx1, fy1 = 64, 15, 122, 78
    cand = [[False] * w for _ in range(h)]
    for y in range(fy0, fy1):
        for x in range(fx0, fx1):
            if qpx[x, y] == (0, 255, 0):
                continue
            if y >= 75 and not (84 <= x <= 102):
                continue
            rr, rg, rb = rbpx[x, y]
            blur_diff = abs(nblpx[x, y] - rblpx[x, y])
            if (rr, rg, rb) == (0, 255, 0) or (rr > 200 and rg < 180 and rb > 140):
                if blur_diff < 35:
                    continue
            near_ref_hair = any(
                0 <= x + ox < w and 0 <= y + oy < h and ref_hair[y + oy][x + ox]
                for ox in (-1, 0, 1)
                for oy in (-1, 0, 1)
            )
            if key == "karukosa":
                # Karukosa oval sits over the bangs; exclude only unchanged checkerboard hair
                if near_ref_hair and blur_diff < 28:
                    continue
            else:
                # Ritual & crestfallen masks tuck strictly behind the bangs
                if near_ref_hair or y < 38:
                    continue
            cand[y][x] = True

    if key == "ritual_mask":
        # Exclude unchanged lower chin/mouth area below the half-mask cutout
        unchanged = [[False] * w for _ in range(h)]
        for y in range(58, 79):
            for x in range(74, 114):
                br, bg, bb = sbpx[x, y]
                rr, rg, rb = rbpx[x, y]
                if abs(br - rr) + abs(bg - rg) + abs(bb - rb) < 90 and qpx[x, y] != (0, 0, 0):
                    unchanged[y][x] = True
        dq_chin: deque[tuple[int, int]] = deque([(92, 71), (92, 73), (90, 72), (94, 72)])
        vis = set(dq_chin)
        while dq_chin:
            cx, cy = dq_chin.popleft()
            cand[cy][cx] = False
            for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                nx, ny = cx + ox, cy + oy
                if 74 <= nx < 114 and 58 <= ny < 79 and (nx, ny) not in vis and unchanged[ny][nx]:
                    vis.add((nx, ny))
                    dq_chin.append((nx, ny))
        for y in range(65, 76):
            for x in range(85, 100):
                if qpx[x, y] == (0, 0, 0):
                    cleared_n = sum(1 for ox, oy in ((-2, 0), (2, 0), (0, -2), (0, 2)) if not cand[y + oy][x + ox])
                    if cleared_n >= 3:
                        cand[y][x] = False

    # Keep only the main largest connected component
    seen = [[False] * w for _ in range(h)]
    comps: list[list[tuple[int, int]]] = []
    for y in range(fy0, fy1):
        for x in range(fx0, fx1):
            if cand[y][x] and not seen[y][x]:
                comp: list[tuple[int, int]] = []
                dq_c: deque[tuple[int, int]] = deque([(x, y)])
                seen[y][x] = True
                while dq_c:
                    cx, cy = dq_c.popleft()
                    comp.append((cx, cy))
                    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        nx, ny = cx + ox, cy + oy
                        if fx0 <= nx < fx1 and fy0 <= ny < fy1 and cand[ny][nx] and not seen[ny][nx]:
                            seen[ny][nx] = True
                            dq_c.append((nx, ny))
                comps.append(comp)
    comps.sort(key=len, reverse=True)

    final_mask = [[False] * w for _ in range(h)]
    if comps:
        for cx, cy in comps[0]:
            final_mask[cy][cx] = True
        # Fill any tiny enclosed interior pinholes inside ritual_mask & karukosa
        if key in ("ritual_mask", "karukosa"):
            _fill_enclosed_holes(final_mask, w, h)

    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    opx = out.load()
    for y in range(fy0, fy1):
        for x in range(fx0, fx1):
            if not final_mask[y][x]:
                continue
            if key == "crestfallen" and is_red_eye[y][x]:
                # Keep eye pupils transparent so Kei's teal eyes & Levantia's red eyes both shine through!
                continue
            opx[x, y] = (*qpx[x, y], 255)
    return out


def _apply_custom_masks(
    raw_dir: Path,
    portrait_b_styled: Image.Image,
    stage: Path,
    *,
    style: str = DEFAULT_STYLE,
) -> None:
    """Override procedural masks when user-supplied Gemini mask edits exist in ``raw_dir``."""

    for key in MASK_KEYS:
        src = raw_dir / f"{key}.png"
        if not src.is_file():
            continue
        with Image.open(src) as raw:
            if raw.format not in {"PNG", "WEBP", "JPEG"}:
                raise ValueError(f"{src.name} 格式为 {raw.format or '未知'}，需为 PNG/WEBP/JPEG")
            mask_raw = raw.convert("RGBA")
            mask_raw.load()
        overlay = _extract_gemini_mask_overlay(mask_raw, portrait_b_styled, key=key, style=style)
        _write_game_png(overlay, stage / f"para_{key}.png", SIZES["portrait_a"])
        print(f"[ok]  status {key} (Gemini custom mask overlay)")


def _expected_outputs() -> tuple[str, ...]:
    return tuple(f"para_{key}.png" for key in MAIN_KEYS) + ("para_icon.png",) + tuple(f"para_{key}.png" for key in STATUS_KEYS)


def _size_for_output(name: str) -> tuple[int, int]:
    if name == "para_icon.png":
        return (18, 18)
    key = name.removeprefix("para_").removesuffix(".png")
    return SIZES.get(key, SIZES["portrait_a"])


def process_perk_card(
    key: str,
    raw: Image.Image,
    out_dir: Path,
    *,
    style: str = DEFAULT_STYLE,
) -> Image.Image:
    """Convert a 16:9 Gemini perk card illustration into crisp 170x96 WOH pixel art.

    Uses full-bleed center-cropping to 170:96 and sets pixel (0, 95) to #00FF00 so
    GameMaker's bottom-left transparent key preserves all solid black/white card pixels.
    """
    tw, th = PERK_SIZE
    rw, rh = raw.size
    target_ratio = tw / th
    cur_ratio = rw / rh
    if cur_ratio > target_ratio:
        new_w = max(1, round(rh * target_ratio))
        left = (rw - new_w) // 2
        cropped = raw.crop((left, 0, left + new_w, rh))
    else:
        new_h = max(1, round(rw / target_ratio))
        top = (rh - new_h) // 2
        cropped = raw.crop((0, top, rw, top + new_h))

    # Flatten onto solid black first so alpha is fully opaque across the 170x96 card
    opaque = Image.new("RGBA", cropped.size, (0, 0, 0, 255))
    opaque = Image.alpha_composite(opaque, cropped.convert("RGBA"))

    styled = render_sprite(
        opaque,
        PERK_SIZE,
        style=style,
        allow_teal=False,
        white_outline=False,
        is_pixel_input=False,
    )
    # Bottom-left pixel (0, th-1) = #00FF00 transparency key for GameMaker custom cards
    card = Image.new("RGBA", PERK_SIZE, (0, 0, 0, 255))
    card = Image.alpha_composite(card, styled)
    card.putpixel((0, th - 1), GAME_GREEN)

    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{key}.png"
    card.save(dst, format="PNG", optimize=True)
    _validate_png(dst, PERK_SIZE)

    bg_path = out_dir / "card_bg_black.png"
    if not bg_path.is_file():
        bg = Image.new("RGBA", PERK_SIZE, (0, 0, 0, 255))
        bg.save(bg_path, format="PNG", optimize=True)

    print(f"[ok]  {key:12s} -> {dst.relative_to(HERE)} {PERK_SIZE} (style={style})")
    return card


def process_event_art(
    key: str,
    raw: Image.Image,
    out_dir: Path,
    *,
    style: str = DEFAULT_STYLE,
) -> Image.Image:
    """Convert a 4:3 Gemini event illustration into crisp 195x164 opaque WOH pixel art."""
    tw, th = EVENT_SIZE
    rw, rh = raw.size
    target_ratio = tw / th
    cur_ratio = rw / rh
    if cur_ratio > target_ratio:
        new_w = max(1, round(rh * target_ratio))
        left = (rw - new_w) // 2
        cropped = raw.crop((left, 0, left + new_w, rh))
    else:
        new_h = max(1, round(rw / target_ratio))
        top = (rh - new_h) // 2
        cropped = raw.crop((0, top, rw, top + new_h))

    opaque = Image.new("RGBA", cropped.size, (0, 0, 0, 255))
    opaque = Image.alpha_composite(opaque, cropped.convert("RGBA"))

    styled = render_sprite(
        opaque,
        EVENT_SIZE,
        style=style,
        allow_teal=False,
        white_outline=False,
        is_pixel_input=False,
    )
    panel = Image.new("RGBA", EVENT_SIZE, (0, 0, 0, 255))
    panel = Image.alpha_composite(panel, styled)

    out_dir.mkdir(parents=True, exist_ok=True)
    dst = out_dir / f"{key}.png"
    panel.save(dst, format="PNG", optimize=True)
    _validate_png(dst, EVENT_SIZE)
    print(f"[ok]  {key:12s} -> {dst.relative_to(HERE)} {EVENT_SIZE} (style={style})")
    return panel


def _run_single(key: str, *, raw_dir: Path, style: str, white_outline: bool) -> int:
    """Process one Gemini result and preserve unrelated existing outputs."""

    raw = _load_input(key, raw_dir=raw_dir)
    if key in CARD_KEYS:
        process_perk_card(key, raw, CUSTOM_SPRITES, style=style)
        print(f"\n完成：已处理卡面 {key}.png（style={style}）；输出目录：{CUSTOM_SPRITES}")
        return 0
    if key in EVENT_KEYS:
        process_event_art(key, raw, CUSTOM_SPRITES, style=style)
        print(f"\n完成：已处理事件插图 {key}.png（style={style}）；输出目录：{CUSTOM_SPRITES}")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".char_kei_staging_", dir=OUT.parent) as temp:
        stage = Path(temp)
        styled = process_raw(key, raw, stage, style=style, white_outline=white_outline)
        names = [f"para_{key}.png"]
        if key == "portrait_a":
            derive_icon(styled, stage, style=style)
            derive_status(styled, stage)
            names.extend(["para_icon.png"] + [f"para_{name}.png" for name in STATUS_KEYS])
        for name in names:
            _validate_png(stage / name, _size_for_output(name))
        OUT.mkdir(parents=True, exist_ok=True)
        for name in names:
            shutil.copy2(stage / name, OUT / name)
    print(f"\n完成：已处理 {key}.png（style={style}）；输出目录：{OUT}")
    if key != "portrait_a":
        print("提示：全部 5 张主图生成后，再运行不带 --one 的命令做完整验收。")
    return 0


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="处理 Gemini 生成的角色图，使用高分辨率线稿分离 + 2x2 棋盘格网点算法转为《恐怖的世界》精品像素风。"
    )
    parser.add_argument(
        "--one",
        choices=SINGLE_KEYS,
        metavar="NAME",
        help="只处理一张已放入输入目录的图片，例如 --one portrait_a 或 --one perk_01",
    )
    parser.add_argument(
        "--style",
        choices=STYLE_CHOICES,
        default=DEFAULT_STYLE,
        help="渲染风格：woh=黑白棋盘格网点+局部点缀色（默认），bw=纯黑白网点，raw=原彩缩放",
    )
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=RAW,
        metavar="DIR",
        help="原始素材目录（默认 _raw_gemini）",
    )
    parser.add_argument(
        "--no-outline",
        action="store_true",
        help="禁用角色外围 1px 白色描边",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parse_args(argv)
        raw_dir = args.input_dir if args.input_dir.is_absolute() else (HERE / args.input_dir)
        white_outline = not args.no_outline
        if args.one:
            return _run_single(args.one, raw_dir=raw_dir, style=args.style, white_outline=white_outline)
        inputs = _load_inputs(raw_dir=raw_dir)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        print(f"=== 生成主立绘/背景（style={args.style}, outline={white_outline}） ===")
        with tempfile.TemporaryDirectory(prefix=".char_kei_staging_", dir=OUT.parent) as temp:
            stage = Path(temp)
            results = {
                key: process_raw(
                    key, inputs[key], stage, style=args.style, white_outline=white_outline
                )
                for key in MAIN_KEYS
            }
            print("\n=== 派生 icon ===")
            derive_icon(results["portrait_a"], stage, style=args.style)
            print(f"\n=== 派生 10 张状态图（基准：{STATUS_BASE}） ===")
            derive_status(results[STATUS_BASE], stage)
            _apply_custom_masks(raw_dir, results["portrait_b"], stage, style=args.style)

            expected = _expected_outputs()
            missing = [name for name in expected if not (stage / name).is_file()]
            if missing:
                raise ValueError("输出不完整，缺少：" + ", ".join(missing))
            for name in expected:
                _validate_png(stage / name, _size_for_output(name))

            OUT.mkdir(parents=True, exist_ok=True)
            for name in expected:
                shutil.copy2(stage / name, OUT / name)
        print(f"\n完成：已生成并验证 {len(_expected_outputs())} 个文件到 {OUT}")
        built_cards = []
        for pkey in CARD_KEYS:
            if (raw_dir / f"{pkey}.png").is_file():
                process_perk_card(pkey, _load_input(pkey, raw_dir=raw_dir), CUSTOM_SPRITES, style=args.style)
                built_cards.append(pkey)
        for ekey in EVENT_KEYS:
            if (raw_dir / f"{ekey}.png").is_file():
                process_event_art(ekey, _load_input(ekey, raw_dir=raw_dir), CUSTOM_SPRITES, style=args.style)
                built_cards.append(ekey)
        if built_cards:
            print(f"同时处理了 {len(built_cards)} 张特质/道具/事件图到 {CUSTOM_SPRITES}")
        return 0
    except Exception as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
