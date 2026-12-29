"""ARC3 X-Ray Simulator, HTML5 Viewer Generator, Pure-Python PNG Storyboards, and Live Server.

Zero external image/web dependencies (pure stdlib zlib/struct/http.server + numpy 2.2.6).
Strict Blind Vault & EXAM_ARC3 isolation:
  - Uses ONLY frozen Arc3OfflineBroker on SynthMoore3LevelGame and anonymized DEV_ARC3 (ep00..ep09).
  - Never opens game files in .arc3_offline_vault/; never creates .arc3_exam_vault/.

CLI modes:
  --generate [--seed 71] [--budget 1500]
      Runs Full_OMM_RSI(record_xray=True) on SynthMoore3LevelGame + DEV_ARC3 (ep00..ep09),
      writes self-contained HTML5 viewer (artifacts/arc3_viewer/index.html + traces/*.js),
      pure-Python PNG storyboards + overview PNG + GEMINI_VISION_DIGEST_07.txt in
      artifacts/arc3_gemini_vision/.
  --live [--port 8765] [--seed 71]
      Serves artifacts/arc3_viewer/index.html on localhost:<port> with live JSON API backed
      by frozen Arc3OfflineBroker (agent step-by-step OR human manual keyboard/mouse play).
"""

from __future__ import annotations

import argparse
import json
import struct
import threading
import zlib
from collections import Counter
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np

from inventor.arc3.agent import OmmRsiAgent
from judges.arc3_broker import Arc3EpisodeHandle, Arc3OfflineBroker
from judges.arc3_synth_moore import SynthMoore3LevelGame
from judges.judge_07_arc3 import (
    BUDGET_ACTIONS_07,
    DEV_VAULT_DIR,
    MAX_WALL_SEC_07,
    load_arc3_07_splits,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
VIEWER_DIR = REPO_ROOT / "artifacts" / "arc3_viewer"
TRACES_DIR = VIEWER_DIR / "traces"
VISION_DIR = REPO_ROOT / "artifacts" / "arc3_gemini_vision"

# High-contrast 16-color ARC palette (RGB uint8)
ARC_PALETTE_16: np.ndarray = np.array(
    [
        [11, 15, 23],     # 0: deep dark bg
        [30, 144, 255],   # 1: vivid blue
        [255, 65, 54],    # 2: red
        [46, 204, 64],    # 3: green
        [255, 220, 0],    # 4: yellow
        [170, 170, 170],  # 5: gray
        [240, 18, 190],   # 6: magenta
        [255, 133, 27],   # 7: orange
        [127, 219, 255],  # 8: sky cyan
        [133, 20, 75],    # 9: maroon
        [0, 229, 160],    # 10: mint teal
        [177, 13, 201],   # 11: purple
        [245, 245, 245],  # 12: near-white
        [61, 153, 112],   # 13: olive green
        [255, 107, 157],  # 14: pink
        [201, 162, 39],   # 15: gold
    ],
    dtype=np.uint8,
)

ROLE_COLORS_RGB: dict[str, tuple[int, int, int]] = {
    "actor": (0, 245, 255),
    "wall": (140, 150, 165),
    "pushable": (255, 225, 40),
    "hazard": (255, 45, 65),
    "goal": (50, 255, 100),
    "trigger": (255, 60, 235),
    "click_candidate": (240, 245, 255),
    "hud": (160, 110, 255),
    "static": (95, 105, 120),
}

# Compact 3x5 bitmap font (each char = 5 rows of 3 bits)
_FONT_3X5: dict[str, tuple[int, int, int, int, int]] = {
    "0": (0b111, 0b101, 0b101, 0b101, 0b111),
    "1": (0b010, 0b110, 0b010, 0b010, 0b111),
    "2": (0b111, 0b001, 0b111, 0b100, 0b111),
    "3": (0b111, 0b001, 0b111, 0b001, 0b111),
    "4": (0b101, 0b101, 0b111, 0b001, 0b001),
    "5": (0b111, 0b100, 0b111, 0b001, 0b111),
    "6": (0b111, 0b100, 0b111, 0b101, 0b111),
    "7": (0b111, 0b001, 0b010, 0b010, 0b010),
    "8": (0b111, 0b101, 0b111, 0b101, 0b111),
    "9": (0b111, 0b101, 0b111, 0b001, 0b111),
    "A": (0b010, 0b101, 0b111, 0b101, 0b101),
    "B": (0b110, 0b101, 0b110, 0b101, 0b110),
    "C": (0b111, 0b100, 0b100, 0b100, 0b111),
    "D": (0b110, 0b101, 0b101, 0b101, 0b110),
    "E": (0b111, 0b100, 0b110, 0b100, 0b111),
    "F": (0b111, 0b100, 0b110, 0b100, 0b100),
    "G": (0b111, 0b100, 0b101, 0b101, 0b111),
    "H": (0b101, 0b101, 0b111, 0b101, 0b101),
    "I": (0b111, 0b010, 0b010, 0b010, 0b111),
    "J": (0b001, 0b001, 0b001, 0b101, 0b111),
    "K": (0b101, 0b101, 0b110, 0b101, 0b101),
    "L": (0b100, 0b100, 0b100, 0b100, 0b111),
    "M": (0b101, 0b111, 0b111, 0b101, 0b101),
    "N": (0b111, 0b101, 0b101, 0b101, 0b101),
    "O": (0b111, 0b101, 0b101, 0b101, 0b111),
    "P": (0b111, 0b101, 0b111, 0b100, 0b100),
    "Q": (0b111, 0b101, 0b101, 0b111, 0b001),
    "R": (0b110, 0b101, 0b110, 0b101, 0b101),
    "S": (0b111, 0b100, 0b111, 0b001, 0b111),
    "T": (0b111, 0b010, 0b010, 0b010, 0b010),
    "U": (0b101, 0b101, 0b101, 0b101, 0b111),
    "V": (0b101, 0b101, 0b101, 0b101, 0b010),
    "W": (0b101, 0b101, 0b111, 0b111, 0b101),
    "X": (0b101, 0b101, 0b010, 0b101, 0b101),
    "Y": (0b101, 0b101, 0b010, 0b010, 0b010),
    "Z": (0b111, 0b001, 0b010, 0b100, 0b111),
    ":": (0b000, 0b010, 0b000, 0b010, 0b000),
    "-": (0b000, 0b000, 0b111, 0b000, 0b000),
    ".": (0b000, 0b000, 0b000, 0b000, 0b010),
    ",": (0b000, 0b000, 0b000, 0b010, 0b100),
    "/": (0b001, 0b001, 0b010, 0b100, 0b100),
    "(": (0b010, 0b100, 0b100, 0b100, 0b010),
    ")": (0b010, 0b001, 0b001, 0b001, 0b010),
    "[": (0b110, 0b100, 0b100, 0b100, 0b110),
    "]": (0b011, 0b001, 0b001, 0b001, 0b011),
    "=": (0b000, 0b111, 0b000, 0b111, 0b000),
    ">": (0b100, 0b010, 0b001, 0b010, 0b100),
    "+": (0b000, 0b010, 0b111, 0b010, 0b000),
    "%": (0b101, 0b001, 0b010, 0b100, 0b101),
    "_": (0b000, 0b000, 0b000, 0b000, 0b111),
    "|": (0b010, 0b010, 0b010, 0b010, 0b010),
    " ": (0b000, 0b000, 0b000, 0b000, 0b000),
}


def write_png_rgb(path: Path, rgb: np.ndarray) -> None:
    """Pure-Python PNG encoder using stdlib zlib + struct + numpy (no Pillow/matplotlib)."""
    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.dtype != np.uint8:
        raise ValueError(f"Expected uint8 (H, W, 3) RGB array, got {rgb.shape} {rgb.dtype}")
    h, w, _ = rgb.shape

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    raw_rows = np.hstack([np.zeros((h, 1), dtype=np.uint8), rgb.reshape(h, w * 3)]).tobytes()
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit truecolor RGB
    idat = zlib.compress(raw_rows, level=6)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_bytes)


def draw_text_3x5(
    canvas: np.ndarray,
    x: int,
    y: int,
    text: str,
    *,
    color: tuple[int, int, int] = (235, 242, 255),
    scale: int = 2,
) -> None:
    """Render crisp uppercase ASCII text onto an RGB uint8 numpy canvas."""
    h, w, _ = canvas.shape
    cx = int(x)
    cy = int(y)
    col = np.array(color, dtype=np.uint8)
    for ch in text.upper():
        glyph = _FONT_3X5.get(ch, _FONT_3X5[" "])
        for ry in range(5):
            bits = glyph[ry]
            for rx in range(3):
                if (bits >> (2 - rx)) & 1:
                    y0 = cy + ry * scale
                    x0 = cx + rx * scale
                    y1 = min(h, y0 + scale)
                    x1 = min(w, x0 + scale)
                    if y0 >= 0 and x0 >= 0 and y0 < h and x0 < w:
                        canvas[y0:y1, x0:x1] = col
        cx += 4 * scale


def encode_rle_grid(grid: np.ndarray) -> list[int]:
    """Encode a 64x64 int8 or bool array as compact flat [val, run_len, ...] list."""
    flat = np.asarray(grid, dtype=np.uint8).ravel()
    if flat.size == 0:
        return []
    changes = np.nonzero(flat[1:] != flat[:-1])[0] + 1
    starts = np.concatenate(([0], changes))
    ends = np.concatenate((changes, [flat.size]))
    vals = flat[starts].tolist()
    lens = (ends - starts).tolist()
    out: list[int] = []
    for v, ln in zip(vals, lens):
        out.append(int(v))
        out.append(int(ln))
    return out


def _draw_rect_outline(
    img: np.ndarray, r0: int, c0: int, r1: int, c1: int, color: tuple[int, int, int], thickness: int = 2
) -> None:
    h, w, _ = img.shape
    r0 = max(0, min(h - 1, r0))
    c0 = max(0, min(w - 1, c0))
    r1 = max(0, min(h - 1, r1))
    c1 = max(0, min(w - 1, c1))
    col = np.array(color, dtype=np.uint8)
    img[r0 : min(h, r0 + thickness), c0 : c1 + 1] = col
    img[max(0, r1 - thickness + 1) : r1 + 1, c0 : c1 + 1] = col
    img[r0 : r1 + 1, c0 : min(w, c0 + thickness)] = col
    img[r0 : r1 + 1, max(0, c1 - thickness + 1) : c1 + 1] = col


def render_panel_real(snap: dict[str, Any], *, scale: int = 4) -> np.ndarray:
    """Column 1: Real 64x64 frame scaled 4x (256x256) with crisp ACTION6 crosshair."""
    frame = np.clip(snap["frame_after"], 0, 15)
    rgb = ARC_PALETTE_16[frame]
    img = np.repeat(np.repeat(rgb, scale, axis=0), scale, axis=1).copy()
    if snap["action"] == 6 and snap["x"] is not None and snap["y"] is not None:
        cx = int(snap["x"]) * scale + scale // 2
        cy = int(snap["y"]) * scale + scale // 2
        h, w, _ = img.shape
        # High-visibility crosshair ring + ticks
        _draw_rect_outline(img, cy - 6, cx - 6, cy + 6, cx + 6, (255, 255, 255), thickness=2)
        _draw_rect_outline(img, cy - 4, cx - 4, cy + 4, cx + 4, (255, 30, 80), thickness=1)
        img[max(0, cy - 12) : min(h, cy - 6), max(0, cx - 1) : min(w, cx + 2)] = (255, 255, 255)
        img[max(0, cy + 7) : min(h, cy + 13), max(0, cx - 1) : min(w, cx + 2)] = (255, 255, 255)
        img[max(0, cy - 1) : min(h, cy + 2), max(0, cx - 12) : min(w, cx - 6)] = (255, 255, 255)
        img[max(0, cy - 1) : min(h, cy + 2), max(0, cx + 7) : min(w, cx + 13)] = (255, 255, 255)
    return img


def render_panel_eyes(snap: dict[str, Any], *, scale: int = 4) -> np.ndarray:
    """Column 2: Agent perception — dimmed HUD mask + role-colored object bounding boxes."""
    base_frame = np.clip(snap["frame_before"] if snap["action"] >= 0 else snap["frame_after"], 0, 15)
    rgb = ARC_PALETTE_16[base_frame].astype(np.float32)
    hud_mask = snap["hud_mask"]
    # Dim & tint HUD region
    rgb[hud_mask] = rgb[hud_mask] * 0.35 + np.array([65.0, 25.0, 110.0], dtype=np.float32)
    img = np.repeat(np.repeat(np.clip(rgb, 0, 255).astype(np.uint8), scale, axis=0), scale, axis=1).copy()

    for obj in snap["objects"]:
        r0, c0, r1, c1 = obj["bbox"]
        role = obj["role"]
        col = ROLE_COLORS_RGB.get(role, (200, 200, 200))
        thick = 2 if role in ("actor", "hazard", "goal", "trigger", "pushable") else 1
        _draw_rect_outline(
            img,
            r0 * scale,
            c0 * scale,
            (r1 + 1) * scale - 1,
            (c1 + 1) * scale - 1,
            col,
            thickness=thick,
        )
    return img


def render_panel_prediction(snap: dict[str, Any], *, scale: int = 4) -> np.ndarray:
    """Column 3: World model predicted next frame + bright red surprise error overlay."""
    pred = np.clip(snap["predicted_next_frame"], 0, 15)
    rgb = ARC_PALETTE_16[pred].copy()
    err = snap["error_mask"]
    img = np.repeat(np.repeat(rgb, scale, axis=0), scale, axis=1).copy()
    if np.any(err):
        err_up = np.repeat(np.repeat(err, scale, axis=0), scale, axis=1)
        # Red tint inside surprise pixels + bright red outline border
        img_f = img.astype(np.float32)
        img_f[err_up] = img_f[err_up] * 0.45 + np.array([255.0, 25.0, 35.0], dtype=np.float32) * 0.55
        img = np.clip(img_f, 0, 255).astype(np.uint8)
        # Crisp 1px red border around each surprise cell
        ys, xs = np.where(err)
        for y, x in zip(ys.tolist(), xs.tolist()):
            _draw_rect_outline(
                img,
                y * scale,
                x * scale,
                (y + 1) * scale - 1,
                (x + 1) * scale - 1,
                (255, 35, 45),
                thickness=1,
            )
    return img


def select_key_diagnostic_indices(xray_frames: list[dict[str, Any]], *, max_rows: int = 8) -> list[tuple[int, str]]:
    """Automatically select up to 8 key diagnostic frames per episode for storyboard PNG."""
    n = len(xray_frames)
    if n == 0:
        return []

    picks: list[tuple[int, str]] = []
    used: set[int] = set()

    def _add(idx: int, label: str) -> None:
        if 0 <= idx < n and idx not in used and len(picks) < max_rows:
            used.add(idx)
            picks.append((idx, label))

    # 1) t=0 (start Level 1)
    _add(0, "L1 START")

    # 2) First dynamic change step
    for i in range(1, n):
        if xray_frames[i]["changed_pixels"] > 0 and not xray_frames[i]["level_advanced"]:
            _add(i, "FIRST DYN")
            break

    # Partition L1 vs L2+
    l1_idxs = [i for i in range(1, n) if xray_frames[i]["level_before"] == 0]
    l2_idxs = [i for i in range(1, n) if xray_frames[i]["level_before"] >= 1]

    # 3) Max world-model prediction error on Level 1
    if l1_idxs:
        max_err_l1 = max(l1_idxs, key=lambda i: (xray_frames[i]["error_pixels"], -i))
        if xray_frames[max_err_l1]["error_pixels"] > 0:
            _add(max_err_l1, "L1 MAX ERR")

    # 4) Step before and at first GAME_OVER
    go_idxs = [i for i in range(1, n) if xray_frames[i]["game_over"]]
    if go_idxs:
        g0 = go_idxs[0]
        if g0 - 1 > 0 and len(picks) < max_rows - 1:
            _add(g0 - 1, "PRE GAMEOVER")
        _add(g0, "FIRST GAMEOVER")

    # 5) Level-1 winning step OR late-L1 stall/loop point
    l1_win_idxs = [i for i in l1_idxs if xray_frames[i]["level_advanced"]]
    if l1_win_idxs:
        w1 = l1_win_idxs[0]
        _add(w1, "L1 WIN")
        # 6) Level-2 start frame (step right after L1 WIN, or L1 WIN frame_after)
        if w1 + 1 < n:
            _add(w1 + 1, "L2 START/H1")
        # 7) First Level-2 step executing transferred Phi_WIN / H_1
        l2_transfer = [
            i for i in l2_idxs if xray_frames[i]["plan_reason"] in ("macro_H_l", "pursue_phi_win")
        ]
        if l2_transfer:
            _add(l2_transfer[0], "L2 PHI_WIN/H1")
        # 8) Largest surprise or L2 win / late stall on Level 2
        l2_win = [i for i in l2_idxs if xray_frames[i]["level_advanced"]]
        if l2_win:
            _add(l2_win[0], "L2 WIN")
        elif l2_idxs:
            max_err_l2 = max(l2_idxs, key=lambda i: (xray_frames[i]["error_pixels"], i))
            _add(max_err_l2, "L2 MAX ERR/LOOP")
    else:
        # Never completed L1 -> pick mid/late stall point + final frame
        if n > 20:
            _add(min(n - 1, max(10, n // 2)), "L1 MID LOOP")
        _add(n - 1, "L1 FINAL")

    picks.sort(key=lambda item: item[0])
    return picks[:max_rows]


def render_episode_storyboard_png(
    out_path: Path,
    *,
    ep_label: str,
    xray_frames: list[dict[str, Any]],
    picks: list[tuple[int, str]],
    rhae_score: float,
    levels_completed: int,
    win_levels: int,
) -> None:
    """Render up to 8 rows x 3 columns (4x scale = 256x256 per tile) storyboard PNG."""
    scale = 4
    tile = 64 * scale  # 256
    pad = 10
    top_banner = 36
    row_hdr = 26
    n_rows = max(1, len(picks))
    width = pad * 4 + tile * 3
    height = top_banner + n_rows * (row_hdr + tile + pad) + pad

    canvas = np.full((height, width, 3), (18, 22, 32), dtype=np.uint8)
    title = f"{ep_label}  RHAE:{rhae_score:.4f}  LVL:{levels_completed}/{win_levels}  [REAL | EYES | PRED+ERR]"
    draw_text_3x5(canvas, pad, 10, title, color=(235, 245, 255), scale=2)

    for r_idx, (f_idx, tag) in enumerate(picks):
        snap = xray_frames[f_idx]
        y0 = top_banner + r_idx * (row_hdr + tile + pad)
        act = snap["action"]
        if act == 6 and snap["x"] is not None:
            act_str = f"A6({snap['x']},{snap['y']})"
        elif act == 0:
            act_str = "RESET"
        elif act < 0:
            act_str = "INIT"
        else:
            act_str = f"A{act}"

        hdr_text = (
            f"{tag}  T={snap['t']}  L={snap['level_before']}->{snap['level_after']}  "
            f"{act_str}  ERR={snap['error_pixels']}PX  CHG={snap['changed_pixels']}  "
            f"{snap['plan_reason'].upper()}"
        )
        hdr_col = (80, 240, 120) if snap["level_advanced"] else ((255, 95, 95) if snap["game_over"] else (210, 222, 245))
        draw_text_3x5(canvas, pad, y0 + 6, hdr_text[:88], color=hdr_col, scale=2)

        py = y0 + row_hdr
        p1 = render_panel_real(snap, scale=scale)
        p2 = render_panel_eyes(snap, scale=scale)
        p3 = render_panel_prediction(snap, scale=scale)

        x1 = pad
        x2 = pad * 2 + tile
        x3 = pad * 3 + tile * 2
        canvas[py : py + tile, x1 : x1 + tile] = p1
        canvas[py : py + tile, x2 : x2 + tile] = p2
        canvas[py : py + tile, x3 : x3 + tile] = p3

        _draw_rect_outline(canvas, py, x1, py + tile - 1, x1 + tile - 1, (70, 82, 105), thickness=1)
        _draw_rect_outline(canvas, py, x2, py + tile - 1, x2 + tile - 1, (70, 82, 105), thickness=1)
        _draw_rect_outline(canvas, py, x3, py + tile - 1, x3 + tile - 1, (70, 82, 105), thickness=1)

    write_png_rgb(out_path, canvas)


def render_overview_dev_png(out_path: Path, dev_records: list[dict[str, Any]]) -> None:
    """Render single overview PNG showing start (t=0) and final/farthest frame for all 10 DEV_ARC3 episodes."""
    scale = 3
    tile = 64 * scale  # 192
    pad = 10
    top_banner = 36
    cell_hdr = 22
    # 5 rows x 2 episode-columns; each episode cell holds [START | END] side-by-side
    ep_w = tile * 2 + pad
    ep_h = cell_hdr + tile + pad
    width = pad * 3 + ep_w * 2
    height = top_banner + 5 * ep_h + pad

    canvas = np.full((height, width, 3), (16, 20, 29), dtype=np.uint8)
    draw_text_3x5(
        canvas,
        pad,
        10,
        "OVERVIEW DEV07 SEED 71 FULL_OMM_RSI — 10 ANONYMIZED EPISODES [T=0 START | FINAL/MAX LVL]",
        color=(235, 245, 255),
        scale=2,
    )

    for idx, rec in enumerate(dev_records[:10]):
        row = idx // 2
        col = idx % 2
        x0 = pad + col * (ep_w + pad)
        y0 = top_banner + row * ep_h
        lbl = (
            f"EP{idx:02d} LVL:{rec['levels_completed']}/{rec['win_levels']} "
            f"RHAE:{rec['rhae_score']:.3f} GO:{rec['game_overs']} DYN:{rec['dyn_acc']*100:.0f}%"
        )
        col_txt = (80, 245, 130) if rec["levels_completed"] > 0 else (215, 225, 242)
        draw_text_3x5(canvas, x0, y0 + 4, lbl, color=col_txt, scale=2)

        py = y0 + cell_hdr
        f_start = np.clip(rec["xray_frames"][0]["frame_after"], 0, 15)
        f_end = np.clip(rec["xray_frames"][-1]["frame_after"], 0, 15)
        img_s = np.repeat(np.repeat(ARC_PALETTE_16[f_start], scale, axis=0), scale, axis=1)
        img_e = np.repeat(np.repeat(ARC_PALETTE_16[f_end], scale, axis=0), scale, axis=1)
        canvas[py : py + tile, x0 : x0 + tile] = img_s
        canvas[py : py + tile, x0 + tile + pad : x0 + tile * 2 + pad] = img_e
        _draw_rect_outline(canvas, py, x0, py + tile - 1, x0 + tile - 1, (80, 95, 120), thickness=1)
        _draw_rect_outline(
            canvas, py, x0 + tile + pad, py + tile - 1, x0 + tile * 2 + pad - 1, (80, 95, 120), thickness=1
        )

    write_png_rgb(out_path, canvas)


def serialize_trace_for_viewer(
    *,
    ep_id: str,
    title: str,
    rhae_score: float,
    levels_completed: int,
    win_levels: int,
    game_overs: int,
    dyn_acc: float,
    xray_frames: list[dict[str, Any]],
) -> dict[str, Any]:
    """Serialize X-Ray frames with compact RLE compression for instant file:// JS loading."""
    steps_out: list[dict[str, Any]] = []
    prev_hud_bytes: bytes | None = None

    for snap in xray_frames:
        f_after_rle = encode_rle_grid(snap["frame_after"])
        pred_differs = not np.array_equal(snap["predicted_next_frame"], snap["frame_before"])
        pred_rle = encode_rle_grid(snap["predicted_next_frame"]) if pred_differs else None
        err_rle = encode_rle_grid(snap["error_mask"]) if snap["error_pixels"] > 0 else None

        hb = snap["hud_mask"].tobytes()
        hud_rle = encode_rle_grid(snap["hud_mask"]) if hb != prev_hud_bytes else None
        prev_hud_bytes = hb

        # Subframes: keep up to 6 keyframes when animations occur
        sub_rles: list[list[int]] | None = None
        sfs = snap["subframes"]
        if len(sfs) > 1:
            if len(sfs) <= 6:
                chosen_sfs = sfs
            else:
                idxs = sorted({int(round(i * (len(sfs) - 1) / 5)) for i in range(6)})
                chosen_sfs = [sfs[i] for i in idxs]
            sub_rles = [encode_rle_grid(sf) for sf in chosen_sfs]

        steps_out.append(
            {
                "t": snap["t"],
                "lb": snap["level_before"],
                "la": snap["level_after"],
                "wl": snap["win_levels"],
                "sa": snap["state_after"],
                "win": snap["level_advanced"],
                "go": snap["game_over"],
                "noop": snap["is_noop"],
                "act": snap["action"],
                "x": snap["x"],
                "y": snap["y"],
                "pr": snap["plan_reason"],
                "pr_raw": snap["plan_reason_raw"],
                "ms": snap["mental_steps"],
                "chg": snap["changed_pixels"],
                "err": snap["error_pixels"],
                "conf": snap["pred_confidence"],
                "src": snap["pred_rule_source"],
                "ts": snap["tile_stride"],
                "hd": snap["hud_digest"],
                "objs": snap["objects"][:64],
                "fa": f_after_rle,
                "pf": pred_rle,
                "em": err_rle,
                "hm": hud_rle,
                "sf": sub_rles,
                "pw": snap["Phi_WIN"],
                "pl": snap["Phi_LOSE"],
                "hr": snap["hidden_registers"],
                "hl": snap["H_l"],
                "mt": {
                    "actor": snap["M_t"].get("actor_color"),
                    "deltas": snap["M_t"].get("action_deltas"),
                    "walls": snap["M_t"].get("wall_colors"),
                    "clicks": snap["M_t"].get("click_rules_count"),
                },
                "noops": snap["noop_actions"],
            }
        )

    return {
        "id": ep_id,
        "title": title,
        "rhae": round(rhae_score, 6),
        "levels_completed": int(levels_completed),
        "win_levels": int(win_levels),
        "game_overs": int(game_overs),
        "dyn_acc": round(dyn_acc, 4),
        "total_steps": len(steps_out),
        "steps": steps_out,
    }


def write_viewer_html(out_path: Path, trace_ids: list[str]) -> None:
    """Write self-contained 4-panel HTML5 X-Ray viewer supporting both file:// and --live localhost."""
    palette_js = json.dumps(ARC_PALETTE_16.tolist())
    role_colors_js = json.dumps(ROLE_COLORS_RGB)
    script_tags = "\n".join(
        f'  <script src="traces/{tid}.js"></script>' for tid in ["manifest"] + trace_ids
    )

    html = f"""<!DOCTYPE html>
<html lang="pl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>ARC3 X-Ray Simulator — NOGA_07_ARC3_OMM</title>
  <style>
    :root {{
      --bg: #0c1018; --panel: #141b29; --border: #263248; --text: #e6eefc;
      --muted: #8ea0be; --accent: #38bdf8; --green: #2ecc40; --red: #ff4136; --orange: #ff851b;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 14px; background: var(--bg); color: var(--text);
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 13px;
    }}
    header {{
      display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
      gap: 10px; padding: 10px 14px; background: var(--panel); border: 1px solid var(--border);
      border-radius: 8px; margin-bottom: 12px;
    }}
    h1 {{ margin: 0; font-size: 16px; color: var(--accent); letter-spacing: 0.5px; }}
    .row {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }}
    select, button, input[type=number] {{
      background: #1d273b; color: var(--text); border: 1px solid #354666;
      border-radius: 6px; padding: 5px 10px; font-family: inherit; font-size: 12px; cursor: pointer;
    }}
    button:hover {{ background: #273550; border-color: var(--accent); }}
    button.active {{ background: #164e63; border-color: var(--accent); color: #fff; }}
    button.warn {{ border-color: var(--orange); color: #ffd1a6; }}
    button.danger {{ border-color: var(--red); color: #ffb3ae; }}
    button.good {{ border-color: var(--green); color: #b8f7c0; }}
    .grid4 {{
      display: grid; grid-template-columns: repeat(3, 286px) minmax(300px, 1fr);
      gap: 12px; align-items: start;
    }}
    @media (max-width: 1240px) {{ .grid4 {{ grid-template-columns: repeat(2, 1fr); }} }}
    .card {{
      background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 10px;
    }}
    .card h2 {{
      margin: 0 0 8px 0; font-size: 12px; color: var(--muted); text-transform: uppercase;
      display: flex; justify-content: space-between; align-items: center;
    }}
    canvas.board {{
      width: 256px; height: 256px; image-rendering: pixelated; border: 1px solid #33425e;
      background: #05080f; display: block; margin: 0 auto;
    }}
    .controls {{
      margin-top: 12px; padding: 10px 14px; background: var(--panel);
      border: 1px solid var(--border); border-radius: 8px;
    }}
    #timelineCanvas {{
      width: 100%; height: 26px; display: block; margin-top: 8px; border-radius: 4px;
      border: 1px solid #2b3a54; cursor: pointer; background: #0a0f18;
    }}
    input[type=range] {{ width: 100%; margin: 6px 0; }}
    .kv {{ display: grid; grid-template-columns: 125px 1fr; gap: 4px 8px; margin-bottom: 8px; }}
    .kv .k {{ color: var(--muted); }}
    .badge {{
      display: inline-block; padding: 2px 6px; border-radius: 4px; font-size: 11px;
      background: #1f2b42; border: 1px solid #36496b;
    }}
    .badge.win {{ background: #143d22; border-color: var(--green); color: #9cf7a7; }}
    .badge.go {{ background: #47161a; border-color: var(--red); color: #ffaaa5; }}
    .badge.err {{ background: #4a2a0d; border-color: var(--orange); color: #ffd0a0; }}
    pre.box {{
      background: #0c121e; border: 1px solid #233049; border-radius: 6px; padding: 6px 8px;
      margin: 4px 0 8px 0; white-space: pre-wrap; word-break: break-word; font-size: 11px;
      max-height: 115px; overflow-y: auto;
    }}
    .legend {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; font-size: 11px; color: var(--muted); }}
    .dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 3px; vertical-align: middle; }}
    .livebar {{
      display: none; margin-bottom: 10px; padding: 8px 12px; background: #132234;
      border: 1px solid #2a557c; border-radius: 8px;
    }}
    .livebar.show {{ display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }}
  </style>
</head>
<body>
  <header>
    <div>
      <h1>ARC3 X-Ray Simulator &mdash; NOGA_07_ARC3_OMM</h1>
      <div style="color: var(--muted); font-size: 11px;">
        4-panelowy rentgen percepcji, modelu świata (OMM) i transferu Within-Game RSI | Blind Vault (DEV_ARC3 + SynthMoore)
      </div>
    </div>
    <div class="row">
      <button id="btnModeFile" class="active">Tryb Plikowy (file://)</button>
      <button id="btnModeLive">Tryb Żywy (--live)</button>
      <select id="epSelect"></select>
    </div>
  </header>

  <div id="liveBar" class="livebar">
    <div class="row">
      <span class="badge" id="liveStatus">LIVE: rozłączony</span>
      <label>Ziarno: <input id="liveSeed" type="number" value="71" style="width:68px;" /></label>
      <button id="btnLiveStart" class="good">Start / Nowy Epizod</button>
      <button id="btnLiveCtrlAgent" class="active">Sterowanie: Agent OMM-RSI</button>
      <button id="btnLiveCtrlHuman">Sterowanie: Człowiek (klawiatura + mysz)</button>
    </div>
    <div class="row">
      <button id="btnLiveStep">Krok Agenta (+1)</button>
      <button id="btnLivePlay">Auto-Play Live</button>
      <button id="btnLiveReset" class="danger">RESET (step(0))</button>
      <span style="color: var(--muted); font-size: 11px;">Ręcznie: Strzałki=A1..4, Spacja=A5, Klik na Panel 1=A6(x,y)</span>
    </div>
  </div>

  <div class="grid4">
    <div class="card">
      <h2>
        <span>[1] Rzeczywista 64&times;64</span>
        <span id="subframeCtrl" style="font-weight:normal;"></span>
      </h2>
      <canvas id="cvReal" class="board" width="256" height="256"></canvas>
      <div class="legend" id="realMeta"></div>
    </div>

    <div class="card">
      <h2>
        <span>[2] Oczy Agenta (HUD + Role)</span>
        <span id="strideBadge" class="badge">stride=1</span>
      </h2>
      <canvas id="cvEyes" class="board" width="256" height="256"></canvas>
      <div class="legend">
        <span><i class="dot" style="background:#00f5ff"></i>actor</span>
        <span><i class="dot" style="background:#ff2d41"></i>hazard</span>
        <span><i class="dot" style="background:#32ff64"></i>goal</span>
        <span><i class="dot" style="background:#ff3ceb"></i>trigger</span>
        <span><i class="dot" style="background:#ffe128"></i>push</span>
        <span><i class="dot" style="background:#a06eff"></i>HUD</span>
      </div>
    </div>

    <div class="card">
      <h2>
        <span>[3] Predykcja &omega;&#770;<sub>t+1</sub> + Błąd</span>
        <span id="errBadge" class="badge">ERR 0px</span>
      </h2>
      <canvas id="cvPred" class="board" width="256" height="256"></canvas>
      <div class="legend" id="predMeta"></div>
    </div>

    <div class="card">
      <h2>
        <span>[4] Inspektor Stanu OMM-RSI</span>
        <span id="stateBadge" class="badge">INIT</span>
      </h2>
      <div class="kv" id="inspectorKV"></div>
      <div style="color: var(--muted); font-size: 11px;">Phi_WIN &amp; Makro-umiejętności H_l:</div>
      <pre class="box" id="boxWinHl"></pre>
      <div style="color: var(--muted); font-size: 11px;">Phi_LOSE &amp; Rejestry Ukryte Moore'a:</div>
      <pre class="box" id="boxLoseReg"></pre>
      <div style="color: var(--muted); font-size: 11px;">Model M_t &amp; Akcje no-op:</div>
      <pre class="box" id="boxModel"></pre>
    </div>
  </div>

  <div class="controls" id="fileControls">
    <div class="row" style="justify-content: space-between;">
      <div class="row">
        <button id="btnPrev">&larr; Krok</button>
        <button id="btnPlay" class="good">Play</button>
        <button id="btnNext">Krok &rarr;</button>
        <label style="color:var(--muted);">Prędkość:
          <select id="speedSel">
            <option value="1">1x</option>
            <option value="2">2x</option>
            <option value="5" selected>5x</option>
            <option value="10">10x</option>
            <option value="20">20x</option>
          </select>
        </label>
      </div>
      <div class="row">
        <button id="btnJumpErr" class="warn">Następny błąd modelu</button>
        <button id="btnJumpGo" class="danger">Następny GAME_OVER</button>
        <button id="btnJumpWin" class="good">Następny WIN</button>
      </div>
    </div>
    <input id="stepSlider" type="range" min="0" max="0" value="0" />
    <canvas id="timelineCanvas" width="1100" height="26"></canvas>
    <div class="legend" style="margin-top:6px;">
      <span><i class="dot" style="background:#2ecc40"></i>WIN / Awans poziomu</span>
      <span><i class="dot" style="background:#ff4136"></i>GAME_OVER</span>
      <span><i class="dot" style="background:#ff851b"></i>Wysoki błąd modelu (&ge;16 px)</span>
      <span><i class="dot" style="background:#667085"></i>no-op</span>
      <span style="margin-left:auto;">Klawiatura: &larr;/&rarr; krok po kroku, Spacja Play/Pause</span>
    </div>
  </div>

{script_tags}
  <script>
  (function() {{
    const PALETTE = {palette_js};
    const ROLE_COLORS = {role_colors_js};
    const SCALE = 4;

    const cvReal = document.getElementById('cvReal');
    const cvEyes = document.getElementById('cvEyes');
    const cvPred = document.getElementById('cvPred');
    const ctxReal = cvReal.getContext('2d');
    const ctxEyes = cvEyes.getContext('2d');
    const ctxPred = cvPred.getContext('2d');
    const tlCanvas = document.getElementById('timelineCanvas');
    const ctxTl = tlCanvas.getContext('2d');

    const epSelect = document.getElementById('epSelect');
    const stepSlider = document.getElementById('stepSlider');
    const speedSel = document.getElementById('speedSel');
    const liveBar = document.getElementById('liveBar');
    const fileControls = document.getElementById('fileControls');

    let mode = 'file';
    let liveControl = 'agent';
    let liveAutoTimer = null;
    let currentTrace = null;
    let currentIdx = 0;
    let currentSubIdx = -1;
    let playTimer = null;
    let decodedHudCache = new Uint8Array(4096);
    let lastDecodedIdx = -1;
    let liveLastStep = null;
    let livePrevFrame = null;

    function decodeRLE(rle) {{
      const out = new Uint8Array(4096);
      if (!rle) return out;
      let pos = 0;
      for (let i = 0; i < rle.length; i += 2) {{
        const v = rle[i];
        const c = rle[i + 1];
        out.fill(v, pos, pos + c);
        pos += c;
      }}
      return out;
    }}

    function getHudAt(trace, idx) {{
      if (idx < lastDecodedIdx) {{
        decodedHudCache = new Uint8Array(4096);
        lastDecodedIdx = -1;
      }}
      for (let i = Math.max(0, lastDecodedIdx + 1); i <= idx; i++) {{
        if (trace.steps[i].hm) decodedHudCache = decodeRLE(trace.steps[i].hm);
      }}
      lastDecodedIdx = idx;
      return decodedHudCache;
    }}

    function drawGrid64(ctx, grid, hudMask, errMask) {{
      const img = ctx.createImageData(256, 256);
      const d = img.data;
      for (let y = 0; y < 64; y++) {{
        for (let x = 0; x < 64; x++) {{
          const gi = y * 64 + x;
          const col = PALETTE[grid[gi] & 15] || PALETTE[0];
          let r = col[0], g = col[1], b = col[2];
          if (hudMask && hudMask[gi]) {{
            r = Math.min(255, Math.round(r * 0.35 + 65));
            g = Math.min(255, Math.round(g * 0.35 + 25));
            b = Math.min(255, Math.round(b * 0.35 + 110));
          }}
          if (errMask && errMask[gi]) {{
            r = Math.min(255, Math.round(r * 0.45 + 140));
            g = Math.min(255, Math.round(g * 0.45 + 14));
            b = Math.min(255, Math.round(b * 0.45 + 20));
          }}
          for (let dy = 0; dy < SCALE; dy++) {{
            const rowBase = ((y * SCALE + dy) * 256 + x * SCALE) * 4;
            for (let dx = 0; dx < SCALE; dx++) {{
              const p = rowBase + dx * 4;
              d[p] = r; d[p+1] = g; d[p+2] = b; d[p+3] = 255;
            }}
          }}
        }}
      }}
      ctx.putImageData(img, 0, 0);
    }}

    function renderStep(step, prevFrameGrid, hudMask, metaSummary) {{
      const fa = Array.isArray(step.fa) ? decodeRLE(step.fa) : step.fa;
      const fb = prevFrameGrid || fa;
      const pf = step.pf ? decodeRLE(step.pf) : fb;
      const em = step.em ? decodeRLE(step.em) : null;

      // Subframe display
      let displayReal = fa;
      const sfCtrl = document.getElementById('subframeCtrl');
      if (step.sf && step.sf.length > 1) {{
        if (currentSubIdx < 0 || currentSubIdx >= step.sf.length) currentSubIdx = step.sf.length - 1;
        displayReal = decodeRLE(step.sf[currentSubIdx]);
        sfCtrl.innerHTML = 'Podklatka ' + (currentSubIdx+1) + '/' + step.sf.length +
          ' <button id="btnSubPrev" style="padding:1px 5px;">&lt;</button>' +
          ' <button id="btnSubNext" style="padding:1px 5px;">&gt;</button>';
        document.getElementById('btnSubPrev').onclick = () => {{ currentSubIdx = Math.max(0, currentSubIdx - 1); renderCurrent(); }};
        document.getElementById('btnSubNext').onclick = () => {{ currentSubIdx = Math.min(step.sf.length - 1, currentSubIdx + 1); renderCurrent(); }};
      }} else {{
        sfCtrl.textContent = '1 klatka';
      }}

      // Panel 1: Real + ACTION6 crosshair
      drawGrid64(ctxReal, displayReal, null, null);
      if (step.act === 6 && step.x !== null && step.y !== null) {{
        const cx = step.x * SCALE + 2, cy = step.y * SCALE + 2;
        ctxReal.strokeStyle = '#ffffff'; ctxReal.lineWidth = 2;
        ctxReal.strokeRect(cx - 7, cy - 7, 14, 14);
        ctxReal.strokeStyle = '#ff2050'; ctxReal.lineWidth = 1;
        ctxReal.strokeRect(cx - 4, cy - 4, 8, 8);
        ctxReal.beginPath();
        ctxReal.moveTo(cx - 13, cy); ctxReal.lineTo(cx - 7, cy);
        ctxReal.moveTo(cx + 7, cy); ctxReal.lineTo(cx + 13, cy);
        ctxReal.moveTo(cx, cy - 13); ctxReal.lineTo(cx, cy - 7);
        ctxReal.moveTo(cx, cy + 7); ctxReal.lineTo(cx, cy + 13);
        ctxReal.stroke();
      }}
      const actLabel = step.act === 6 ? `ACTION6(${{step.x}}, ${{step.y}})` : (step.act === 0 ? 'RESET (step 0)' : (step.act < 0 ? 'INIT' : `ACTION${{step.act}}`));
      document.getElementById('realMeta').innerHTML = `<span>Akcja: <b>${{actLabel}}</b></span><span>Zmienione px: <b>${{step.chg}}</b></span>`;

      // Panel 2: Agent Eyes (HUD mask + Object role bboxes)
      drawGrid64(ctxEyes, step.act >= 0 ? fb : fa, hudMask, null);
      document.getElementById('strideBadge').textContent = `stride=${{step.ts}} | objs=${{(step.objs||[]).length}}`;
      for (const o of (step.objs || [])) {{
        const rc = ROLE_COLORS[o.role] || [200, 200, 200];
        ctxEyes.strokeStyle = `rgb(${{rc[0]}},${{rc[1]}},${{rc[2]}})`;
        ctxEyes.lineWidth = (['actor','hazard','goal','trigger','pushable'].includes(o.role)) ? 2 : 1;
        const [r0, c0, r1, c1] = o.bbox;
        ctxEyes.strokeRect(c0 * SCALE + 0.5, r0 * SCALE + 0.5, (c1 - c0 + 1) * SCALE - 1, (r1 - r0 + 1) * SCALE - 1);
      }}

      // Panel 3: World Model Prediction + Red Surprise Border
      drawGrid64(ctxPred, pf, null, em);
      if (em) {{
        ctxPred.strokeStyle = '#ff2530'; ctxPred.lineWidth = 1;
        for (let y = 0; y < 64; y++) {{
          for (let x = 0; x < 64; x++) {{
            if (em[y * 64 + x]) ctxPred.strokeRect(x * SCALE + 0.5, y * SCALE + 0.5, SCALE - 1, SCALE - 1);
          }}
        }}
      }}
      const errBadge = document.getElementById('errBadge');
      errBadge.textContent = `ERR ${{step.err}} px`;
      errBadge.className = 'badge' + (step.err >= 16 ? ' err' : '');
      document.getElementById('predMeta').innerHTML = `<span>Reguła: <b>${{step.src}}</b> (conf=${{step.conf}})</span>`;

      // Panel 4: OMM-RSI State Inspector
      const stBadge = document.getElementById('stateBadge');
      stBadge.textContent = step.win ? 'LEVEL WIN' : (step.go ? 'GAME_OVER' : (step.noop ? 'NO-OP' : step.sa));
      stBadge.className = 'badge' + (step.win ? ' win' : (step.go ? ' go' : ''));

      document.getElementById('inspectorKV').innerHTML = `
        <div class="k">Krok / Poziom:</div><div><b>t=${{step.t}}</b> | L=${{step.lb}}&rarr;${{step.la}} / ${{step.wl}}</div>
        <div class="k">Epizod RHAE:</div><div><b>${{metaSummary.rhae.toFixed(6)}}</b> (GO=${{metaSummary.game_overs}}, dynAcc=${{(metaSummary.dyn_acc*100).toFixed(1)}}%)</div>
        <div class="k">Powód planisty:</div><div><b>${{step.pr}}</b> <span style="color:var(--muted)">(${{step.pr_raw}})</span></div>
        <div class="k">Kroki mentalne:</div><div><b>${{step.ms}}</b> | HUD digest: [${{(step.hd||[]).join(',')}}]</div>
      `;
      document.getElementById('boxWinHl').textContent = JSON.stringify({{ Phi_WIN: step.pw, H_l: step.hl }}, null, 2);
      document.getElementById('boxLoseReg').textContent = JSON.stringify({{ Phi_LOSE: step.pl, hidden_registers: step.hr }}, null, 2);
      document.getElementById('boxModel').textContent = JSON.stringify({{ M_t: step.mt, noop_actions: step.noops }}, null, 2);
    }}

    function drawTimeline() {{
      if (!currentTrace) return;
      const w = tlCanvas.width, h = tlCanvas.height;
      ctxTl.fillStyle = '#0a0f18'; ctxTl.fillRect(0, 0, w, h);
      const n = Math.max(1, currentTrace.steps.length - 1);
      for (let i = 0; i < currentTrace.steps.length; i++) {{
        const s = currentTrace.steps[i];
        const x = Math.floor((i / n) * w);
        if (s.win) {{ ctxTl.fillStyle = '#2ecc40'; ctxTl.fillRect(x, 0, Math.max(3, w/n), h); }}
        else if (s.go) {{ ctxTl.fillStyle = '#ff4136'; ctxTl.fillRect(x, 2, Math.max(2, w/n), h - 4); }}
        else if (s.err >= 16) {{ ctxTl.fillStyle = '#ff851b'; ctxTl.fillRect(x, 6, Math.max(2, w/n), h - 12); }}
        else if (s.noop) {{ ctxTl.fillStyle = '#475569'; ctxTl.fillRect(x, 12, Math.max(1, w/n), h - 14); }}
      }}
      const cx = Math.floor((currentIdx / n) * w);
      ctxTl.fillStyle = '#ffffff'; ctxTl.fillRect(cx - 1, 0, 3, h);
    }}

    function renderCurrent() {{
      if (mode === 'live') {{
        if (liveLastStep) renderStep(liveLastStep, livePrevFrame, liveLastStep._hudMask || new Uint8Array(4096), liveLastStep._meta);
        return;
      }}
      if (!currentTrace) return;
      const step = currentTrace.steps[currentIdx];
      const prevF = currentIdx > 0 ? decodeRLE(currentTrace.steps[currentIdx - 1].fa) : decodeRLE(step.fa);
      const hud = getHudAt(currentTrace, currentIdx);
      renderStep(step, prevF, hud, currentTrace);
      stepSlider.value = currentIdx;
      drawTimeline();
    }}

    function loadTrace(id) {{
      stopPlay();
      currentTrace = (window.ARC3_TRACES || {{}})[id];
      if (!currentTrace) return;
      currentIdx = 0; currentSubIdx = -1; lastDecodedIdx = -1; decodedHudCache = new Uint8Array(4096);
      stepSlider.max = Math.max(0, currentTrace.steps.length - 1);
      stepSlider.value = 0;
      renderCurrent();
    }}

    function stopPlay() {{
      if (playTimer) {{ clearInterval(playTimer); playTimer = null; }}
      document.getElementById('btnPlay').textContent = 'Play';
    }}

    function jumpNext(pred) {{
      if (!currentTrace) return;
      for (let i = currentIdx + 1; i < currentTrace.steps.length; i++) {{
        if (pred(currentTrace.steps[i])) {{ currentIdx = i; currentSubIdx = -1; renderCurrent(); return; }}
      }}
      for (let i = 0; i <= currentIdx; i++) {{
        if (pred(currentTrace.steps[i])) {{ currentIdx = i; currentSubIdx = -1; renderCurrent(); return; }}
      }}
    }}

    // Populate episodes
    const manifest = window.ARC3_MANIFEST || [];
    for (const m of manifest) {{
      const opt = document.createElement('option');
      opt.value = m.id;
      opt.textContent = `${{m.title}} (LVL:${{m.levels_completed}}/${{m.win_levels}}, RHAE:${{m.rhae.toFixed(4)}})`;
      epSelect.appendChild(opt);
    }}
    epSelect.onchange = () => {{ if (mode === 'file') loadTrace(epSelect.value); }};
    stepSlider.oninput = () => {{ currentIdx = parseInt(stepSlider.value, 10) || 0; currentSubIdx = -1; renderCurrent(); }};
    tlCanvas.onclick = (ev) => {{
      if (!currentTrace) return;
      const rect = tlCanvas.getBoundingClientRect();
      const frac = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
      currentIdx = Math.round(frac * (currentTrace.steps.length - 1));
      currentSubIdx = -1; renderCurrent();
    }};
    document.getElementById('btnPrev').onclick = () => {{ stopPlay(); currentIdx = Math.max(0, currentIdx - 1); currentSubIdx = -1; renderCurrent(); }};
    document.getElementById('btnNext').onclick = () => {{ stopPlay(); if (currentTrace) currentIdx = Math.min(currentTrace.steps.length - 1, currentIdx + 1); currentSubIdx = -1; renderCurrent(); }};
    document.getElementById('btnPlay').onclick = () => {{
      if (playTimer) {{ stopPlay(); return; }}
      document.getElementById('btnPlay').textContent = 'Pause';
      const fps = parseInt(speedSel.value, 10) || 5;
      playTimer = setInterval(() => {{
        if (!currentTrace || currentIdx >= currentTrace.steps.length - 1) {{ stopPlay(); return; }}
        currentIdx++; currentSubIdx = -1; renderCurrent();
      }}, Math.max(25, Math.round(1000 / fps)));
    }};
    document.getElementById('btnJumpErr').onclick = () => {{ stopPlay(); jumpNext(s => s.err >= 16); }};
    document.getElementById('btnJumpGo').onclick = () => {{ stopPlay(); jumpNext(s => s.go); }};
    document.getElementById('btnJumpWin').onclick = () => {{ stopPlay(); jumpNext(s => s.win); }};

    // Live Mode HTTP API helpers
    function setMode(m) {{
      stopPlay();
      if (liveAutoTimer) {{ clearInterval(liveAutoTimer); liveAutoTimer = null; }}
      mode = m;
      document.getElementById('btnModeFile').classList.toggle('active', m === 'file');
      document.getElementById('btnModeLive').classList.toggle('active', m === 'live');
      liveBar.classList.toggle('show', m === 'live');
      fileControls.style.display = m === 'file' ? 'block' : 'none';
      if (m === 'file' && epSelect.value) loadTrace(epSelect.value);
    }}
    document.getElementById('btnModeFile').onclick = () => setMode('file');
    document.getElementById('btnModeLive').onclick = () => setMode('live');
    document.getElementById('btnLiveCtrlAgent').onclick = () => {{
      liveControl = 'agent';
      document.getElementById('btnLiveCtrlAgent').classList.add('active');
      document.getElementById('btnLiveCtrlHuman').classList.remove('active');
    }};
    document.getElementById('btnLiveCtrlHuman').onclick = () => {{
      liveControl = 'human';
      if (liveAutoTimer) {{ clearInterval(liveAutoTimer); liveAutoTimer = null; }}
      document.getElementById('btnLiveCtrlHuman').classList.add('active');
      document.getElementById('btnLiveCtrlAgent').classList.remove('active');
    }};

    async function livePost(endpoint, payload) {{
      try {{
        const res = await fetch(endpoint, {{
          method: 'POST', headers: {{ 'Content-Type': 'application/json' }}, body: JSON.stringify(payload || {{}})
        }});
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || res.statusText);
        document.getElementById('liveStatus').textContent = `LIVE: ${{data.episode_id}} (t=${{data.step.t}}, RHAE=${{(data.meta.rhae||0).toFixed(4)}})`;
        livePrevFrame = liveLastStep ? decodeRLE(liveLastStep.fa) : decodeRLE(data.step.fa);
        data.step._hudMask = data.step.hm ? decodeRLE(data.step.hm) : new Uint8Array(4096);
        data.step._meta = data.meta;
        liveLastStep = data.step;
        currentSubIdx = -1;
        renderCurrent();
      }} catch (err) {{
        document.getElementById('liveStatus').textContent = 'LIVE BŁĄD: ' + err.message + ' (uruchom --live)';
      }}
    }}

    document.getElementById('btnLiveStart').onclick = () => {{
      liveLastStep = null; livePrevFrame = null;
      livePost('/api/live/start', {{ episode_id: epSelect.value, seed: parseInt(document.getElementById('liveSeed').value, 10) || 71 }});
    }};
    document.getElementById('btnLiveStep').onclick = () => livePost('/api/live/step_agent', {{}});
    document.getElementById('btnLiveReset').onclick = () => livePost('/api/live/step_manual', {{ action: 0 }});
    document.getElementById('btnLivePlay').onclick = () => {{
      if (liveAutoTimer) {{ clearInterval(liveAutoTimer); liveAutoTimer = null; document.getElementById('btnLivePlay').textContent = 'Auto-Play Live'; return; }}
      document.getElementById('btnLivePlay').textContent = 'Stop Live';
      liveAutoTimer = setInterval(() => livePost('/api/live/step_agent', {{}}), 160);
    }};

    cvReal.onclick = (ev) => {{
      if (mode !== 'live' || liveControl !== 'human') return;
      const rect = cvReal.getBoundingClientRect();
      const x = Math.max(0, Math.min(63, Math.floor(((ev.clientX - rect.left) / rect.width) * 64)));
      const y = Math.max(0, Math.min(63, Math.floor(((ev.clientY - rect.top) / rect.height) * 64)));
      livePost('/api/live/step_manual', {{ action: 6, x, y }});
    }};

    window.addEventListener('keydown', (ev) => {{
      if (mode === 'live' && liveControl === 'human') {{
        const map = {{ ArrowUp: 1, ArrowDown: 2, ArrowLeft: 3, ArrowRight: 4, ' ': 5, '7': 7 }};
        if (map[ev.key] !== undefined) {{
          ev.preventDefault();
          livePost('/api/live/step_manual', {{ action: map[ev.key] }});
        }}
        return;
      }}
      if (mode === 'file') {{
        if (ev.key === 'ArrowRight') {{ ev.preventDefault(); document.getElementById('btnNext').click(); }}
        else if (ev.key === 'ArrowLeft') {{ ev.preventDefault(); document.getElementById('btnPrev').click(); }}
        else if (ev.key === ' ') {{ ev.preventDefault(); document.getElementById('btnPlay').click(); }}
      }}
    }});

    if (manifest.length > 0) loadTrace(manifest[0].id);
    if (window.location.protocol.startsWith('http')) setMode('live');
  }})();
  </script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")


def _diagnose_episode_text(rec: dict[str, Any], picks: list[tuple[int, str]]) -> str:
    """Build concise, anonymous diagnostic section for GEMINI_VISION_DIGEST_07.txt."""
    frames = rec["xray_frames"]
    act_counts = Counter(s["action"] for s in frames if s["action"] >= 0)
    noops = sum(1 for s in frames if s["is_noop"])
    high_err = sum(1 for s in frames if s["error_pixels"] >= 16)
    max_err_s = max(frames, key=lambda s: s["error_pixels"])
    hud_px_end = int(np.count_nonzero(frames[-1]["hud_mask"]))
    hud_d0 = frames[0]["hud_digest"]
    hud_dend = frames[-1]["hud_digest"]
    last_snap = frames[-1]

    if rec["levels_completed"] == 0:
        if act_counts.get(6, 0) > 0 and last_snap["M_t"].get("actor_color") is None:
            stall = "Utknął na L1 (gra klikana ACTION6: lokalne zmiany kafelków/kolorów przewidywalne, brak globalnej hipotezy Phi_WIN)."
        else:
            stall = "Utknął na L1 (gra kierunkowa/mieszana: ruch obiektów wykryty, brak globalnego warunku ukończenia lub ukryta mechanika poza kontaktem)."
    elif rec["levels_completed"] == 1:
        stall = (
            f"Ukończył L1 w {rec['level_actions'][0]} akcjach, utknął na L2: "
            f"przeniesione Phi_WIN ({len(last_snap['Phi_WIN'])} hip.) i H_l ({len(last_snap['H_l'])}) "
            "nie wystarczają do rozwiązania globalnej konfiguracji L2 w pozostałym budżecie."
        )
    else:
        stall = f"Ukończył {rec['levels_completed']}/{rec['win_levels']} poziomów (transfer H_l zadziałał na L2+)."

    lines = [
        f"## {rec['id']} — {rec['title']}",
        f"- Wynik: RHAE={rec['rhae_score']:.6f}, poziomy={rec['levels_completed']}/{rec['win_levels']}, "
        f"level_actions={rec['level_actions'][:4]}, GAME_OVER={rec['game_overs']}, "
        f"dyn_acc(>50)={rec['dyn_acc']*100:.2f}%, no-op={noops}, high_err(>=16px)={high_err}, max_err={max_err_s['error_pixels']}px@t={max_err_s['t']}",
        f"- Rozkład akcji: " + ", ".join(f"A{k}={v}" for k, v in sorted(act_counts.items())),
        f"- HUD: maska={hud_px_end} px, stride={last_snap['tile_stride']}, digest start={hud_d0} -> end={hud_dend}",
        f"- Phi_WIN: {json.dumps(last_snap['Phi_WIN'], ensure_ascii=False)}",
        f"- Phi_LOSE: {json.dumps(last_snap['Phi_LOSE'], ensure_ascii=False)}",
        f"- H_l: {json.dumps(last_snap['H_l'], ensure_ascii=False)} | hidden_registers: {json.dumps(last_snap['hidden_registers'], ensure_ascii=False)}",
        f"- Diagnoza: {stall}",
        "- Wybrane klatki w storyboard PNG:",
    ]
    for f_idx, tag in picks:
        s = frames[f_idx]
        act_s = f"A6({s['x']},{s['y']})" if s["action"] == 6 else (f"A{s['action']}" if s["action"] > 0 else ("RESET" if s["action"] == 0 else "INIT"))
        lines.append(
            f"    * t={s['t']:>4} [{tag}] L={s['level_before']}->{s['level_after']} {act_s} "
            f"plan={s['plan_reason']}({s['plan_reason_raw']}) chg={s['changed_pixels']}px err={s['error_pixels']}px "
            f"rule={s['pred_rule_source']}({s['pred_confidence']})"
        )
    lines.append("")
    return "\n".join(lines)


def generate_xray_pack(*, seed: int = 71, max_actions: int = BUDGET_ACTIONS_07) -> dict[str, Any]:
    """Run Full_OMM_RSI(record_xray=True) on SynthMoore + DEV_ARC3 (10 episodes) and emit viewer + PNG + digest."""
    VIEWER_DIR.mkdir(parents=True, exist_ok=True)
    TRACES_DIR.mkdir(parents=True, exist_ok=True)
    VISION_DIR.mkdir(parents=True, exist_ok=True)

    splits = load_arc3_07_splits()
    dev_ids = list(splits["DEV_ARC3"])
    exam_set = set(splits["EXAM_ARC3"])

    records: list[dict[str, Any]] = []

    # 1) SynthMoore3LevelGame
    synth_broker = Arc3OfflineBroker(max_actions_per_game=max_actions, max_wall_sec_per_game=MAX_WALL_SEC_07)
    sh = synth_broker.open_synthetic_episode(SynthMoore3LevelGame("synth-moore-xray"), episode_idx=0)
    sag = OmmRsiAgent(mode="Full_OMM_RSI", seed=seed, record_xray=True)
    sdiag = sag.run_episode(sh)
    ssum = synth_broker.close_episode(sh)
    records.append(
        {
            "id": "synth_moore",
            "title": "SynthMoore3LevelGame (S0.2)",
            "rhae_score": ssum.rhae_score,
            "levels_completed": ssum.levels_completed,
            "win_levels": ssum.win_levels,
            "level_actions": ssum.level_actions,
            "game_overs": ssum.game_overs,
            "dyn_acc": float(sdiag.get("synth_frame_pred_acc", 0.0)),
            "xray_frames": sag.xray_frames,
            "is_dev": False,
        }
    )

    # 2) All 10 anonymized DEV_ARC3 episodes (seed 71 -> ep_seed = 71000 + idx)
    dev_broker = Arc3OfflineBroker(
        environments_dir=DEV_VAULT_DIR,
        forbidden_game_ids=exam_set,
        max_actions_per_game=max_actions,
        max_wall_sec_per_game=MAX_WALL_SEC_07,
    )
    for ep_idx, gid in enumerate(dev_ids):
        ep_seed = int(seed) * 1000 + ep_idx
        h = dev_broker.open_offline_episode(
            gid, episode_idx=ep_idx, seed=ep_seed, max_actions=max_actions, max_wall_sec=MAX_WALL_SEC_07
        )
        ag = OmmRsiAgent(mode="Full_OMM_RSI", seed=ep_seed, record_xray=True)
        diag = ag.run_episode(h)
        summ = dev_broker.close_episode(h)
        records.append(
            {
                "id": f"ep{ep_idx:02d}",
                "title": f"DEV_ARC3 episode_{ep_idx:02d} (seed {seed})",
                "rhae_score": summ.rhae_score,
                "levels_completed": summ.levels_completed,
                "win_levels": summ.win_levels,
                "level_actions": summ.level_actions,
                "game_overs": summ.game_overs,
                "dyn_acc": float(diag.get("dynamic_1step_obj_acc_after_50", 0.0)),
                "xray_frames": ag.xray_frames,
                "is_dev": True,
            }
        )

    # Write JS traces (no CORS on file://), storyboard PNGs, overview PNG, and text digest
    manifest_entries: list[dict[str, Any]] = []
    digest_sections: list[str] = [
        f"# GEMINI_VISION_DIGEST_07 — NOGA_07_ARC3_OMM (Full_OMM_RSI, seed={seed}, budget={max_actions})",
        "Anonimowe epizody DEV_ARC3 (episode_00..episode_09) + SynthMoore3LevelGame | Blind Vault | exam_arc3_runs_executed = 0",
        "Układ storyboard PNG (3 kolumny x 256x256 px): [1: Rzeczywista + celownik A6] | [2: Oczy Agenta HUD+Role] | [3: Predykcja + czerwony błąd]",
        "",
    ]
    generated_pngs: list[str] = []

    for rec in records:
        eid = rec["id"]
        trace_obj = serialize_trace_for_viewer(
            ep_id=eid,
            title=rec["title"],
            rhae_score=rec["rhae_score"],
            levels_completed=rec["levels_completed"],
            win_levels=rec["win_levels"],
            game_overs=rec["game_overs"],
            dyn_acc=rec["dyn_acc"],
            xray_frames=rec["xray_frames"],
        )
        js_path = TRACES_DIR / f"{eid}.js"
        js_payload = (
            "window.ARC3_TRACES = window.ARC3_TRACES || {};\n"
            f"window.ARC3_TRACES[{json.dumps(eid)}] = "
            + json.dumps(trace_obj, separators=(",", ":"), ensure_ascii=False)
            + ";\n"
        )
        js_path.write_text(js_payload, encoding="utf-8")

        manifest_entries.append(
            {
                "id": eid,
                "title": rec["title"],
                "rhae": round(rec["rhae_score"], 6),
                "levels_completed": rec["levels_completed"],
                "win_levels": rec["win_levels"],
                "game_overs": rec["game_overs"],
                "total_steps": trace_obj["total_steps"],
            }
        )

        picks = select_key_diagnostic_indices(rec["xray_frames"], max_rows=8)
        png_path = VISION_DIR / f"{eid}_storyboard.png"
        render_episode_storyboard_png(
            png_path,
            ep_label=eid.upper(),
            xray_frames=rec["xray_frames"],
            picks=picks,
            rhae_score=rec["rhae_score"],
            levels_completed=rec["levels_completed"],
            win_levels=rec["win_levels"],
        )
        generated_pngs.append(png_path.relative_to(REPO_ROOT).as_posix())
        digest_sections.append(_diagnose_episode_text(rec, picks))

    (TRACES_DIR / "manifest.js").write_text(
        "window.ARC3_MANIFEST = " + json.dumps(manifest_entries, indent=2, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )
    write_viewer_html(VIEWER_DIR / "index.html", [r["id"] for r in records])

    dev_only = [r for r in records if r["is_dev"]]
    overview_path = VISION_DIR / f"overview_dev07_seed{seed}.png"
    render_overview_dev_png(overview_path, dev_only)
    generated_pngs.append(overview_path.relative_to(REPO_ROOT).as_posix())

    digest_path = VISION_DIR / "GEMINI_VISION_DIGEST_07.txt"
    digest_path.write_text("\n".join(digest_sections) + "\n", encoding="utf-8")

    return {
        "viewer_html": (VIEWER_DIR / "index.html").relative_to(REPO_ROOT).as_posix(),
        "trace_js_count": len(records),
        "storyboards_and_overview_pngs": generated_pngs,
        "digest_txt": digest_path.relative_to(REPO_ROOT).as_posix(),
        "digest_bytes": digest_path.stat().st_size,
        "exam_arc3_runs_executed": 0,
    }


# ---------------------------------------------------------------------------
# Live Localhost Simulator Server (--live --port 8765) backed by Arc3OfflineBroker
# ---------------------------------------------------------------------------


class _LiveSimulatorSession:
    """Thread-safe live session wrapping frozen Arc3OfflineBroker + OmmRsiAgent(record_xray=True)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._splits = load_arc3_07_splits()
        self._dev_ids = list(self._splits["DEV_ARC3"])
        self._exam_set = set(self._splits["EXAM_ARC3"])
        self._broker: Arc3OfflineBroker | None = None
        self._handle: Arc3EpisodeHandle | None = None
        self._agent: OmmRsiAgent | None = None
        self._episode_id: str = ""
        self._last_rhae: float = 0.0
        self._game_overs: int = 0

    def _close_active(self) -> None:
        if self._broker is not None and self._handle is not None:
            try:
                summ = self._broker.close_episode(self._handle)
                self._last_rhae = summ.rhae_score
            except Exception:
                pass
        self._handle = None
        self._broker = None
        self._agent = None

    def _pack_live_step(self, snap: dict[str, Any]) -> dict[str, Any]:
        assert self._agent is not None
        diag = self._agent.finalize_diagnostics()
        step_ser = serialize_trace_for_viewer(
            ep_id=self._episode_id,
            title=self._episode_id,
            rhae_score=self._last_rhae,
            levels_completed=snap["level_after"],
            win_levels=snap["win_levels"],
            game_overs=self._game_overs,
            dyn_acc=float(diag["dynamic_1step_obj_acc_after_50"]),
            xray_frames=[snap],
        )["steps"][0]
        return {
            "episode_id": self._episode_id,
            "step": step_ser,
            "meta": {
                "rhae": round(self._last_rhae, 6),
                "game_overs": self._game_overs,
                "dyn_acc": float(diag["dynamic_1step_obj_acc_after_50"]),
            },
        }

    def start(self, *, episode_id: str, seed: int) -> dict[str, Any]:
        with self._lock:
            self._close_active()
            self._episode_id = episode_id
            self._last_rhae = 0.0
            self._game_overs = 0
            if episode_id == "synth_moore":
                self._broker = Arc3OfflineBroker(
                    max_actions_per_game=BUDGET_ACTIONS_07, max_wall_sec_per_game=MAX_WALL_SEC_07
                )
                self._handle = self._broker.open_synthetic_episode(
                    SynthMoore3LevelGame("synth-live"), episode_idx=0
                )
                ep_seed = int(seed)
            elif episode_id.startswith("ep") and episode_id[2:].isdigit():
                ep_idx = int(episode_id[2:])
                if not (0 <= ep_idx < len(self._dev_ids)):
                    raise ValueError(f"episode_id out of range: {episode_id}")
                gid = self._dev_ids[ep_idx]
                self._broker = Arc3OfflineBroker(
                    environments_dir=DEV_VAULT_DIR,
                    forbidden_game_ids=self._exam_set,
                    max_actions_per_game=BUDGET_ACTIONS_07,
                    max_wall_sec_per_game=MAX_WALL_SEC_07,
                )
                ep_seed = int(seed) * 1000 + ep_idx
                self._handle = self._broker.open_offline_episode(
                    gid, episode_idx=ep_idx, seed=ep_seed, max_actions=BUDGET_ACTIONS_07
                )
            else:
                raise ValueError(f"Unsupported episode_id: {episode_id!r}")

            self._agent = OmmRsiAgent(mode="Full_OMM_RSI", seed=ep_seed, record_xray=True)
            snap0 = self._agent.begin_episode(self._handle)
            assert snap0 is not None
            return self._pack_live_step(snap0)

    def step_agent(self) -> dict[str, Any]:
        with self._lock:
            if self._handle is None or self._agent is None:
                raise RuntimeError("No active live episode; click 'Start / Nowy Epizod' first.")
            snap = self._agent.step_agent(self._handle)
            if snap is None:
                snap = self._agent.xray_frames[-1]
            elif snap["game_over"]:
                self._game_overs += 1
            return self._pack_live_step(snap)

    def step_manual(self, *, action: int, x: int | None = None, y: int | None = None) -> dict[str, Any]:
        with self._lock:
            if self._handle is None or self._agent is None:
                raise RuntimeError("No active live episode; click 'Start / Nowy Epizod' first.")
            snap = self._agent.step_manual(self._handle, action=action, x=x, y=y)
            if snap is None:
                snap = self._agent.xray_frames[-1]
            elif snap["game_over"]:
                self._game_overs += 1
            return self._pack_live_step(snap)


def create_live_server(port: int = 8765) -> ThreadingHTTPServer:
    """Create localhost HTTP server serving artifacts/arc3_viewer/ + live broker API."""
    session = _LiveSimulatorSession()

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send_json(self, code: int, obj: dict[str, Any]) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            rel = parsed.path.lstrip("/") or "index.html"
            target = (VIEWER_DIR / rel).resolve()
            if not str(target).startswith(str(VIEWER_DIR.resolve())) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "Not found")
                return
            ctype = "text/html; charset=utf-8" if target.suffix == ".html" else "application/javascript; charset=utf-8"
            body = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
                if self.path == "/api/live/start":
                    out = session.start(
                        episode_id=str(payload.get("episode_id", "synth_moore")),
                        seed=int(payload.get("seed", 71)),
                    )
                elif self.path == "/api/live/step_agent":
                    out = session.step_agent()
                elif self.path == "/api/live/step_manual":
                    out = session.step_manual(
                        action=int(payload["action"]),
                        x=payload.get("x"),
                        y=payload.get("y"),
                    )
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {self.path}"})
                    return
                self._send_json(HTTPStatus.OK, out)
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    return ThreadingHTTPServer(("127.0.0.1", int(port)), _Handler)


def main() -> int:
    parser = argparse.ArgumentParser(description="ARC3 X-Ray Simulator & Gemini Vision Pack Generator")
    parser.add_argument("--generate", action="store_true", help="Generate HTML5 viewer, traces, PNGs, and text digest")
    parser.add_argument("--live", action="store_true", help="Start local live simulator HTTP server")
    parser.add_argument("--port", type=int, default=8765, help="Port for --live localhost server")
    parser.add_argument("--seed", type=int, default=71, help="Seed for DEV_ARC3 generation (default: 71)")
    parser.add_argument("--budget", type=int, default=BUDGET_ACTIONS_07, help="Actions per game (default: 1500)")
    args = parser.parse_args()

    if not args.generate and not args.live:
        args.generate = True

    if args.generate:
        res = generate_xray_pack(seed=args.seed, max_actions=args.budget)
        print(json.dumps(res, indent=2, ensure_ascii=False))

    if args.live:
        if not (VIEWER_DIR / "index.html").is_file():
            generate_xray_pack(seed=args.seed, max_actions=args.budget)
        srv = create_live_server(port=args.port)
        print(f"ARC3 X-Ray Live Simulator listening at http://127.0.0.1:{args.port}/ (Ctrl+C to stop)")
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
