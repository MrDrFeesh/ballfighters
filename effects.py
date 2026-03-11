"""
Stylistic image corruption effects.
Each function accepts a PIL Image and returns a new corrupted PIL Image.
"""

import io
import math
import random
import struct

import numpy as np
from PIL import Image, ImageFilter


# ---------------------------------------------------------------------------
# Pixel Sorting
# ---------------------------------------------------------------------------

def pixel_sort(img: Image.Image, direction: str = "horizontal",
               mode: str = "brightness", threshold: float = 0.25,
               reverse: bool = False) -> Image.Image:
    """
    Sort pixels along rows or columns by brightness, hue, or saturation.

    direction : "horizontal" | "vertical"
    mode      : "brightness" | "hue" | "saturation" | "red" | "green" | "blue"
    threshold : 0.0–1.0  — pixels with key value above threshold get sorted
    reverse   : sort descending when True
    """
    arr = np.array(img.convert("RGB"), dtype=np.float32) / 255.0

    def key_channel(a):
        if mode == "brightness":
            return 0.299 * a[..., 0] + 0.587 * a[..., 1] + 0.114 * a[..., 2]
        if mode == "red":
            return a[..., 0]
        if mode == "green":
            return a[..., 1]
        if mode == "blue":
            return a[..., 2]
        # hue / saturation: convert to HSV per-pixel
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        cmax = np.maximum(np.maximum(r, g), b)
        cmin = np.minimum(np.minimum(r, g), b)
        delta = cmax - cmin + 1e-9
        if mode == "saturation":
            return np.where(cmax == 0, 0.0, delta / cmax)
        # hue
        h = np.zeros_like(r)
        m = cmax == r
        h[m] = (60 * ((g[m] - b[m]) / delta[m])) % 360
        m = cmax == g
        h[m] = 60 * ((b[m] - r[m]) / delta[m]) + 120
        m = cmax == b
        h[m] = 60 * ((r[m] - g[m]) / delta[m]) + 240
        return h / 360.0

    keys = key_channel(arr)

    if direction == "horizontal":
        for y in range(arr.shape[0]):
            row_keys = keys[y]
            mask = row_keys >= threshold
            indices = np.where(mask)[0]
            if indices.size < 2:
                continue
            sorted_idx = indices[np.argsort(row_keys[indices])[::-1 if reverse else 1]]
            arr[y][indices] = arr[y][sorted_idx]
    else:
        for x in range(arr.shape[1]):
            col_keys = keys[:, x]
            mask = col_keys >= threshold
            indices = np.where(mask)[0]
            if indices.size < 2:
                continue
            sorted_idx = indices[np.argsort(col_keys[indices])[::-1 if reverse else 1]]
            arr[:, x][indices] = arr[:, x][sorted_idx]

    return Image.fromarray((arr * 255).clip(0, 255).astype(np.uint8))


# ---------------------------------------------------------------------------
# RGB Channel Shift / Chromatic Aberration
# ---------------------------------------------------------------------------

def channel_shift(img: Image.Image, r_x: int = 8, r_y: int = 0,
                  g_x: int = 0, g_y: int = 0,
                  b_x: int = -8, b_y: int = 0) -> Image.Image:
    """
    Displace each colour channel independently to create chromatic aberration.
    Positive x shifts right, positive y shifts down.
    """
    arr = np.array(img.convert("RGB"))
    h, w = arr.shape[:2]

    def shift_channel(channel, dx, dy):
        result = np.zeros_like(channel)
        src_x0 = max(0, -dx)
        src_x1 = min(w, w - dx)
        dst_x0 = max(0, dx)
        dst_x1 = min(w, w + dx)
        src_y0 = max(0, -dy)
        src_y1 = min(h, h - dy)
        dst_y0 = max(0, dy)
        dst_y1 = min(h, h + dy)
        result[dst_y0:dst_y1, dst_x0:dst_x1] = channel[src_y0:src_y1, src_x0:src_x1]
        return result

    r = shift_channel(arr[:, :, 0], r_x, r_y)
    g = shift_channel(arr[:, :, 1], g_x, g_y)
    b = shift_channel(arr[:, :, 2], b_x, b_y)

    return Image.fromarray(np.stack([r, g, b], axis=2))


# ---------------------------------------------------------------------------
# Glitch Blocks
# ---------------------------------------------------------------------------

def glitch_blocks(img: Image.Image, intensity: float = 0.5,
                  block_height: int = 12, max_shift: int = 80,
                  num_passes: int = 3) -> Image.Image:
    """
    Displace horizontal slices of the image by random amounts, creating
    the classic digital-glitch stutter look.

    intensity   : 0.0–1.0 controls what fraction of rows are glitched
    block_height: maximum height of each glitch slice
    max_shift   : maximum horizontal pixel shift per slice
    num_passes  : number of independent glitch passes to layer
    """
    arr = np.array(img.convert("RGB"))
    h, w = arr.shape[:2]
    result = arr.copy()

    rng = random.Random()

    for _ in range(num_passes):
        y = 0
        while y < h:
            bh = rng.randint(1, max(1, block_height))
            if rng.random() < intensity:
                shift = rng.randint(-max_shift, max_shift)
                y_end = min(y + bh, h)
                slice_arr = result[y:y_end].copy()
                if shift > 0:
                    result[y:y_end, shift:] = slice_arr[:, :w - shift]
                    result[y:y_end, :shift] = slice_arr[:, w - shift:]
                elif shift < 0:
                    s = -shift
                    result[y:y_end, :w - s] = slice_arr[:, s:]
                    result[y:y_end, w - s:] = slice_arr[:, :s]
            y += bh

    return Image.fromarray(result)


# ---------------------------------------------------------------------------
# Databend
# ---------------------------------------------------------------------------

def databend(img: Image.Image, intensity: float = 0.3,
             chunk_size: int = 512, xor_mask: int = 0) -> Image.Image:
    """
    Corrupt raw image bytes then reload — mimics the "databending" technique
    where artists open binary files in audio editors and re-save them.

    Works by saving to a BMP buffer, corrupting bytes in the pixel data
    region, then reloading. The BMP header (~54 bytes) is preserved so the
    file remains parseable.

    intensity  : 0.0–1.0 fraction of chunks that get corrupted
    chunk_size : byte span of each corruption burst
    xor_mask   : if non-zero, XOR corrupted bytes with this value instead
                 of randomising them (gives more structured glitch patterns)
    """
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="BMP")
    data = bytearray(buf.getvalue())

    header_size = 54  # standard BMP header
    pixel_data = data[header_size:]
    n = len(pixel_data)
    num_corruptions = max(1, int((n // chunk_size) * intensity))

    rng = random.Random()
    for _ in range(num_corruptions):
        start = rng.randint(0, max(0, n - chunk_size))
        end = min(start + chunk_size, n)
        for i in range(start, end):
            if xor_mask:
                pixel_data[i] ^= xor_mask
            else:
                pixel_data[i] = rng.randint(0, 255)

    data[header_size:] = pixel_data
    try:
        result = Image.open(io.BytesIO(bytes(data))).convert("RGB")
        result.load()
    except Exception:
        result = img.convert("RGB")

    return result


# ---------------------------------------------------------------------------
# VHS Effect
# ---------------------------------------------------------------------------

def vhs(img: Image.Image, scanline_opacity: float = 0.35,
        bleed_strength: float = 0.6, noise_amount: float = 0.05,
        chroma_bleed: int = 6, head_switching_lines: int = 4) -> Image.Image:
    """
    Composite VHS tape degradation effect:
    - Luminance blur (luma retained, chroma smeared)
    - Horizontal chroma bleed
    - Horizontal scanlines
    - Slight random noise
    - Head-switching noise at the bottom
    """
    rgb = np.array(img.convert("RGB"), dtype=np.float32)
    h, w = rgb.shape[:2]

    # --- Chroma bleed: blur U and V (chrominance) channels horizontally ---
    # approximate YUV: Y=luma, U and V are chroma
    r, g, b_ch = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    y_ch  =  0.299 * r + 0.587 * g + 0.114 * b_ch
    u_ch  = -0.147 * r - 0.289 * g + 0.436 * b_ch
    v_ch  =  0.615 * r - 0.515 * g - 0.100 * b_ch

    # horizontal box blur on chroma
    kernel = np.ones(max(1, chroma_bleed * 4)) / max(1, chroma_bleed * 4)
    u_blur = np.apply_along_axis(lambda row: np.convolve(row, kernel, mode="same"), 1, u_ch)
    v_blur = np.apply_along_axis(lambda row: np.convolve(row, kernel, mode="same"), 1, v_ch)

    u_blended = u_ch * (1 - bleed_strength) + u_blur * bleed_strength
    v_blended = v_ch * (1 - bleed_strength) + v_blur * bleed_strength

    # back to RGB
    r2 = (y_ch + 1.140 * v_blended).clip(0, 255)
    g2 = (y_ch - 0.395 * u_blended - 0.581 * v_blended).clip(0, 255)
    b2 = (y_ch + 2.032 * u_blended).clip(0, 255)
    rgb = np.stack([r2, g2, b2], axis=2)

    # --- Scanlines ---
    scanlines = np.ones((h, w, 3), dtype=np.float32)
    scanlines[::2] = 1.0 - scanline_opacity
    rgb = (rgb * scanlines).clip(0, 255)

    # --- Random noise ---
    if noise_amount > 0:
        noise = np.random.uniform(-noise_amount * 255, noise_amount * 255, rgb.shape)
        rgb = (rgb + noise).clip(0, 255)

    # --- Head-switching noise: corrupt bottom N lines ---
    for i in range(head_switching_lines):
        y_pos = h - 1 - i
        if 0 <= y_pos < h:
            shift = random.randint(-w // 8, w // 8)
            row = rgb[y_pos].copy()
            rgb[y_pos] = np.roll(row, shift, axis=0)

    return Image.fromarray(rgb.astype(np.uint8))


# ---------------------------------------------------------------------------
# Wave / Warp Distortion
# ---------------------------------------------------------------------------

def wave_warp(img: Image.Image,
              h_amplitude: float = 10.0, h_frequency: float = 0.05,
              v_amplitude: float = 10.0, v_frequency: float = 0.05,
              phase_h: float = 0.0, phase_v: float = 0.0) -> Image.Image:
    """
    Apply sine-wave spatial distortion.

    h_amplitude / h_frequency : horizontal wave applied to x-coordinates
    v_amplitude / v_frequency : vertical wave applied to y-coordinates
    phase_*                   : phase offset in radians (0–2π)
    """
    arr = np.array(img.convert("RGB"))
    h, w = arr.shape[:2]

    # Build coordinate maps
    xs = np.arange(w, dtype=np.float32)
    ys = np.arange(h, dtype=np.float32)
    xv, yv = np.meshgrid(xs, ys)

    # Distort x by a wave on y, and y by a wave on x
    map_x = (xv + h_amplitude * np.sin(2 * math.pi * h_frequency * yv + phase_h)).astype(np.float32)
    map_y = (yv + v_amplitude * np.sin(2 * math.pi * v_frequency * xv + phase_v)).astype(np.float32)

    # Clip to valid range
    map_x = np.clip(map_x, 0, w - 1).astype(np.int32)
    map_y = np.clip(map_y, 0, h - 1).astype(np.int32)

    result = arr[map_y, map_x]
    return Image.fromarray(result)


# ---------------------------------------------------------------------------
# Convenience: apply a named preset
# ---------------------------------------------------------------------------

PRESETS = {
    "mild_glitch": {
        "description": "Subtle horizontal glitch + soft chroma shift",
        "steps": [
            ("glitch_blocks",  {"intensity": 0.15, "block_height": 8,  "max_shift": 30}),
            ("channel_shift",  {"r_x": 4, "b_x": -4}),
        ],
    },
    "heavy_glitch": {
        "description": "Aggressive block corruption + databend",
        "steps": [
            ("glitch_blocks",  {"intensity": 0.55, "block_height": 20, "max_shift": 100, "num_passes": 5}),
            ("databend",       {"intensity": 0.25, "chunk_size": 256}),
            ("channel_shift",  {"r_x": 12, "b_x": -12}),
        ],
    },
    "vhs_tape": {
        "description": "Retro VHS with chroma bleed and scanlines",
        "steps": [
            ("vhs",            {"scanline_opacity": 0.4, "bleed_strength": 0.7, "chroma_bleed": 8}),
            ("channel_shift",  {"r_x": 3, "b_x": -3}),
        ],
    },
    "pixel_dream": {
        "description": "Psychedelic pixel sort + wave warp",
        "steps": [
            ("pixel_sort",     {"direction": "horizontal", "mode": "brightness", "threshold": 0.3}),
            ("wave_warp",      {"h_amplitude": 8, "h_frequency": 0.03, "v_amplitude": 5, "v_frequency": 0.04}),
        ],
    },
    "databend_art": {
        "description": "Heavy databend with structured XOR patterns",
        "steps": [
            ("databend",       {"intensity": 0.4, "chunk_size": 1024, "xor_mask": 0x55}),
            ("glitch_blocks",  {"intensity": 0.2, "block_height": 6, "max_shift": 20}),
        ],
    },
    "full_chaos": {
        "description": "Everything at once — maximum entropy",
        "steps": [
            ("databend",       {"intensity": 0.15, "chunk_size": 256}),
            ("glitch_blocks",  {"intensity": 0.4, "block_height": 16, "max_shift": 60, "num_passes": 4}),
            ("channel_shift",  {"r_x": 10, "b_x": -10, "g_y": 4}),
            ("vhs",            {"scanline_opacity": 0.3, "bleed_strength": 0.5}),
            ("wave_warp",      {"h_amplitude": 6, "h_frequency": 0.05, "v_amplitude": 4, "v_frequency": 0.04}),
        ],
    },
}

EFFECT_FN = {
    "pixel_sort":    pixel_sort,
    "channel_shift": channel_shift,
    "glitch_blocks": glitch_blocks,
    "databend":      databend,
    "vhs":           vhs,
    "wave_warp":     wave_warp,
}


def apply_preset(img: Image.Image, preset_name: str) -> Image.Image:
    preset = PRESETS[preset_name]
    for effect_name, kwargs in preset["steps"]:
        img = EFFECT_FN[effect_name](img, **kwargs)
    return img
