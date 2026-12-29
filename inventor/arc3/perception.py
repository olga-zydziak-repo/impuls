"""Deterministic 64x64 object perception, tile-scale & HUD detection, tracking, and ACTION6 reduction.

Strictly pure stdlib + numpy (zero I/O, zero introspection, zero hardcoded game IDs).
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np

FRAME_H: int = 64
FRAME_W: int = 64
ACTION_RESET: int = 0
ACTION_CLICK: int = 6


@dataclass(frozen=True)
class SceneObject:
    """Single 4-connected non-background object extracted from a 64x64 frame."""

    obj_id: int
    color: int
    bbox: tuple[int, int, int, int]  # (r0, c0, r1, c1) inclusive
    centroid: tuple[float, float]    # (cy, cx)
    click_xy: tuple[int, int]        # guaranteed interior pixel (x, y)
    area: int
    shape_sig: tuple[int, int, int]  # (h, w, quantized_aspect_fill)
    zone: str                        # "PLAY", "HUD", "BORDER"
    type_key: tuple[int, int, int, str]  # (color, area_bucket, shape_code, zone)


@dataclass(frozen=True)
class SceneFrame:
    """Structured perception of one 64x64 frame."""

    frame_hash: int
    bg_color: int
    tile_stride: int
    objects: tuple[SceneObject, ...]
    play_objects: tuple[SceneObject, ...]
    hud_digest: tuple[int, ...]
    color_counts: tuple[int, ...]  # length 16


@dataclass(frozen=True)
class Action6Target:
    """Canonical reduced click target for ACTION6(x, y)."""

    x: int
    y: int
    target_type_key: tuple[int, int, int, str]
    target_obj_id: int
    kind: str  # "OBJ_INTERIOR", "OBJ_ADJACENT", "GRID_CELL"


@dataclass(frozen=True)
class ObjectDeltaEvent:
    """Decomposed object-level change across one step (including animation subframes)."""

    event_kind: str  # "MOVE", "SLIDE", "COLOR_CHANGE", "SPAWN", "VANISH", "RESIZE", "NO_CHANGE"
    color_before: int
    color_after: int
    type_before: tuple[int, int, int, str] | None
    type_after: tuple[int, int, int, str] | None
    dy: int
    dx: int
    subframe_hops: int
    pos_before: tuple[int, int]
    pos_after: tuple[int, int]


def fast_frame_hash(frame: np.ndarray) -> int:
    """Deterministic fast hash of a 64x64 int8 frame."""
    return hash(frame.tobytes())


def _area_bucket(area: int) -> int:
    if area <= 1:
        return 1
    if area <= 4:
        return 2
    if area <= 9:
        return 3
    if area <= 16:
        return 4
    if area <= 36:
        return 5
    if area <= 80:
        return 6
    if area <= 200:
        return 7
    return 8


def detect_tile_stride(frame: np.ndarray, prev_stride: int = 1) -> int:
    """Estimate tile grid stride in {1, 2, 3, 4, 6, 8} from color transition run lengths."""
    # Horizontal & vertical edge positions where adjacent pixels differ
    h_diff = frame[:, 1:] != frame[:, :-1]
    v_diff = frame[1:, :] != frame[:-1, :]
    h_cols = np.where(np.any(h_diff, axis=0))[0] + 1
    v_rows = np.where(np.any(v_diff, axis=1))[0] + 1

    gaps: list[int] = []
    if len(h_cols) >= 2:
        gaps.extend(int(d) for d in np.diff(h_cols).tolist() if 1 <= int(d) <= 16)
    if len(v_rows) >= 2:
        gaps.extend(int(d) for d in np.diff(v_rows).tolist() if 1 <= int(d) <= 16)

    if not gaps:
        return max(1, prev_stride)

    # Check divisibility score for candidate strides (prefer largest stride dividing >= 80% of gaps)
    n_gaps = len(gaps)
    for cand in (8, 6, 4, 3, 2):
        div_count = sum(1 for g in gaps if g % cand == 0)
        if div_count >= 0.80 * n_gaps:
            return cand
    return 1


class HudTracker:
    """Online HUD & static frame band detector across level transitions."""

    def __init__(self) -> None:
        self._step_count: int = 0
        self._change_counts: np.ndarray = np.zeros((FRAME_H, FRAME_W), dtype=np.int32)
        self._last_frame: np.ndarray | None = None
        self._hud_mask: np.ndarray = np.zeros((FRAME_H, FRAME_W), dtype=np.bool_)
        self._static_border_rows: set[int] = set()
        self._static_border_cols: set[int] = set()
        self._monotone_edge_rows: set[int] = set()

    def reset_level(self) -> None:
        self._step_count = 0
        self._change_counts.fill(0)
        self._last_frame = None
        self._hud_mask.fill(False)
        self._static_border_rows.clear()
        self._static_border_cols.clear()
        self._monotone_edge_rows.clear()

    def observe_frame(self, frame: np.ndarray) -> None:
        if self._last_frame is not None:
            diff = frame != self._last_frame
            if np.any(diff):
                self._step_count += 1
                self._change_counts += diff.astype(np.int32)
                if self._step_count >= 6:
                    self._recompute_hud_mask(frame)
        else:
            self._init_static_band_prior(frame)
        self._last_frame = frame.copy()

    def _init_static_band_prior(self, frame: np.ndarray) -> None:
        """Detect obvious uniform outer margin strips at step 0 without hardcoding games."""
        self._hud_mask.fill(False)
        # Check extreme 2-pixel top/bottom strips if completely uniform single color matching neither play interior
        # Only mark as HUD once transitions confirm static/monotone behavior; step 0 stays conservative.

    def _recompute_hud_mask(self, frame: np.ndarray) -> None:
        """Separate outer static/counter HUD bands from active playfield."""
        self._hud_mask.fill(False)
        row_changes = self._change_counts.sum(axis=1)
        col_changes = self._change_counts.sum(axis=0)
        interior_active = int(self._change_counts[8:56, 8:56].sum())
        if interior_active <= 0:
            return

        # Top & bottom outer strips (<= 6 px): if completely static while interior moves, or
        # changing on almost every step (>= 75% of dynamic steps) like a step/energy counter bar
        for band_rows in (range(0, 6), range(58, 64)):
            for r in band_rows:
                rc = int(row_changes[r])
                if rc == 0:
                    self._hud_mask[r, :] = True
                elif self._step_count >= 10:
                    # Check if only a small monotone bar changes on almost every step
                    changed_cols = int(np.count_nonzero(self._change_counts[r, :]))
                    max_c = int(self._change_counts[r, :].max())
                    if changed_cols <= 32 and max_c >= int(0.8 * self._step_count):
                        self._hud_mask[r, :] = True

        for band_cols in (range(0, 4), range(60, 64)):
            for c in band_cols:
                if int(col_changes[c]) == 0:
                    self._hud_mask[:, c] = True

    @property
    def hud_mask(self) -> np.ndarray:
        return self._hud_mask

    def compute_hud_digest(self, frame: np.ndarray) -> tuple[int, ...]:
        """Compact summary of HUD pixel non-bg counts in top/bottom strips."""
        bg = int(np.bincount(frame.ravel(), minlength=16).argmax())
        top_nz = int(np.count_nonzero(frame[0:6, :] != bg))
        bot_nz = int(np.count_nonzero(frame[58:64, :] != bg))
        left_nz = int(np.count_nonzero(frame[:, 0:4] != bg))
        right_nz = int(np.count_nonzero(frame[:, 60:64] != bg))
        return (top_nz // 4, bot_nz // 4, left_nz // 4, right_nz // 4)


class ScenePerception:
    """Fast deterministic object extractor, tracker, and ACTION6 target reducer."""

    def __init__(self) -> None:
        self.hud = HudTracker()
        self._tile_stride: int = 1
        self._next_obj_id: int = 1
        self._cache_frame_bytes: bytes | None = None
        self._cache_scene: SceneFrame | None = None
        self._prev_scene: SceneFrame | None = None

    def reset_level(self) -> None:
        self.hud.reset_level()
        self._tile_stride = 1
        self._next_obj_id = 1
        self._cache_frame_bytes = None
        self._cache_scene = None
        self._prev_scene = None

    def extract(self, frame: np.ndarray, *, update_hud: bool = True) -> SceneFrame:
        fb = frame.tobytes()
        if not update_hud and fb == self._cache_frame_bytes and self._cache_scene is not None:
            return self._cache_scene
        if update_hud:
            self.hud.observe_frame(frame)
            if fb == self._cache_frame_bytes and self._cache_scene is not None:
                return self._cache_scene

        counts_arr = np.bincount(frame.ravel(), minlength=16)
        bg_color = int(counts_arr.argmax())
        color_counts = tuple(int(x) for x in counts_arr.tolist())
        stride = detect_tile_stride(frame, self._tile_stride)
        if self._tile_stride == 1 and stride > 1:
            self._tile_stride = stride

        raw_objs = self._extract_components(frame, bg_color)
        # Match object IDs against previous scene for temporal continuity
        tracked = self._assign_tracked_ids(raw_objs)
        play_objs = tuple(o for o in tracked if o.zone == "PLAY")
        scene = SceneFrame(
            frame_hash=hash(fb),
            bg_color=bg_color,
            tile_stride=self._tile_stride,
            objects=tracked,
            play_objects=play_objs,
            hud_digest=self.hud.compute_hud_digest(frame),
            color_counts=color_counts,
        )
        self._cache_frame_bytes = fb
        self._cache_scene = scene
        if update_hud:
            self._prev_scene = scene
        return scene

    def _extract_components(self, frame: np.ndarray, bg_color: int) -> list[SceneObject]:
        flat = frame.ravel().tolist()
        hud_flat = self.hud.hud_mask.ravel().tolist()
        visited = bytearray(FRAME_H * FRAME_W)
        objs: list[SceneObject] = []

        for r in range(FRAME_H):
            row_off = r * FRAME_W
            for c in range(FRAME_W):
                idx = row_off + c
                if visited[idx]:
                    continue
                val = flat[idx]
                if val == bg_color:
                    visited[idx] = 1
                    continue
                stack = [(r, c)]
                visited[idx] = 1
                min_r = max_r = r
                min_c = max_c = c
                sum_r = 0
                sum_c = 0
                area = 0
                hud_px = 0
                sample_pts: list[tuple[int, int]] = []
                while stack:
                    cr, cc = stack.pop()
                    area += 1
                    sum_r += cr
                    sum_c += cc
                    if area <= 64 or (area & 3) == 0:
                        sample_pts.append((cr, cc))
                    if cr < min_r:
                        min_r = cr
                    if cr > max_r:
                        max_r = cr
                    if cc < min_c:
                        min_c = cc
                    if cc > max_c:
                        max_c = cc
                    ci = cr * FRAME_W + cc
                    if hud_flat[ci]:
                        hud_px += 1
                    if cr > 0:
                        ni = ci - FRAME_W
                        if not visited[ni] and flat[ni] == val:
                            visited[ni] = 1
                            stack.append((cr - 1, cc))
                    if cr + 1 < FRAME_H:
                        ni = ci + FRAME_W
                        if not visited[ni] and flat[ni] == val:
                            visited[ni] = 1
                            stack.append((cr + 1, cc))
                    if cc > 0:
                        ni = ci - 1
                        if not visited[ni] and flat[ni] == val:
                            visited[ni] = 1
                            stack.append((cr, cc - 1))
                    if cc + 1 < FRAME_W:
                        ni = ci + 1
                        if not visited[ni] and flat[ni] == val:
                            visited[ni] = 1
                            stack.append((cr, cc + 1))

                cy = sum_r / area
                cx = sum_c / area
                # Pick an actual interior pixel closest to centroid
                best_pt = min(sample_pts, key=lambda p: (p[0] - cy) ** 2 + (p[1] - cx) ** 2)
                click_xy = (best_pt[1], best_pt[0])  # (x, y)

                bh = max_r - min_r + 1
                bw = max_c - min_c + 1
                fill_q = int(round((area * 4) / max(1, bh * bw)))
                shape_code = (min(16, bh) << 8) | (min(16, bw) << 3) | min(4, fill_q)

                touches_outer = min_r == 0 or max_r == FRAME_H - 1 or min_c == 0 or max_c == FRAME_W - 1
                if hud_px * 10 >= area * 7:
                    zone = "HUD"
                elif touches_outer and (area >= 180 or (bh >= 48 and bw >= 48)):
                    zone = "BORDER"
                else:
                    zone = "PLAY"

                type_key = (val, _area_bucket(area), shape_code, zone)
                objs.append(
                    SceneObject(
                        obj_id=0,
                        color=val,
                        bbox=(min_r, min_c, max_r, max_c),
                        centroid=(round(cy, 2), round(cx, 2)),
                        click_xy=click_xy,
                        area=area,
                        shape_sig=(bh, bw, fill_q),
                        zone=zone,
                        type_key=type_key,
                    )
                )

        # Canonical deterministic order by (zone, color, top-left bbox)
        objs.sort(key=lambda o: (o.zone, o.color, o.bbox[0], o.bbox[1], o.area))
        return objs

    def _assign_tracked_ids(self, raw_objs: list[SceneObject]) -> tuple[SceneObject, ...]:
        if self._prev_scene is None or not self._prev_scene.objects:
            out: list[SceneObject] = []
            for o in raw_objs:
                oid = self._next_obj_id
                self._next_obj_id += 1
                out.append(
                    SceneObject(
                        obj_id=oid,
                        color=o.color,
                        bbox=o.bbox,
                        centroid=o.centroid,
                        click_xy=o.click_xy,
                        area=o.area,
                        shape_sig=o.shape_sig,
                        zone=o.zone,
                        type_key=o.type_key,
                    )
                )
            return tuple(out)

        prev_objs = self._prev_scene.objects
        used_prev: set[int] = set()
        assigned: list[SceneObject] = []

        # Build greedy low-cost matches (prefer identical bbox/color, then small displacement)
        pairs: list[tuple[float, int, int]] = []
        for ni, no in enumerate(raw_objs):
            for pi, po in enumerate(prev_objs):
                dy = abs(no.centroid[0] - po.centroid[0])
                dx = abs(no.centroid[1] - po.centroid[1])
                dist = dy + dx
                if dist > 20.0 and no.color != po.color:
                    continue
                c_pen = 0.0 if no.color == po.color else 6.0
                s_pen = 0.0 if no.shape_sig == po.shape_sig else 2.0
                cost = dist + c_pen + s_pen
                if cost <= 24.0:
                    pairs.append((cost, ni, pi))
        pairs.sort(key=lambda t: t[0])

        matched_new: dict[int, int] = {}
        for _, ni, pi in pairs:
            if ni in matched_new or pi in used_prev:
                continue
            matched_new[ni] = prev_objs[pi].obj_id
            used_prev.add(pi)

        for ni, o in enumerate(raw_objs):
            oid = matched_new.get(ni)
            if oid is None:
                oid = self._next_obj_id
                self._next_obj_id += 1
            assigned.append(
                SceneObject(
                    obj_id=oid,
                    color=o.color,
                    bbox=o.bbox,
                    centroid=o.centroid,
                    click_xy=o.click_xy,
                    area=o.area,
                    shape_sig=o.shape_sig,
                    zone=o.zone,
                    type_key=o.type_key,
                )
            )
        return tuple(assigned)

    def decompose_transition(
        self,
        prev_scene: SceneFrame,
        next_scene: SceneFrame,
        subframes: list[np.ndarray],
    ) -> list[ObjectDeltaEvent]:
        """Decompose transition (prev -> subframes -> next) into structured object events."""
        if prev_scene.frame_hash == next_scene.frame_hash:
            return []

        events: list[ObjectDeltaEvent] = []
        prev_by_id = {o.obj_id: o for o in prev_scene.play_objects}
        next_by_id = {o.obj_id: o for o in next_scene.play_objects}
        hops = max(1, len(subframes))

        # Matched objects: check move / slide / color_change / resize
        for oid, po in prev_by_id.items():
            no = next_by_id.get(oid)
            if no is None:
                events.append(
                    ObjectDeltaEvent(
                        event_kind="VANISH",
                        color_before=po.color,
                        color_after=-1,
                        type_before=po.type_key,
                        type_after=None,
                        dy=0,
                        dx=0,
                        subframe_hops=hops,
                        pos_before=(int(round(po.centroid[0])), int(round(po.centroid[1]))),
                        pos_after=(int(round(po.centroid[0])), int(round(po.centroid[1]))),
                    )
                )
                continue
            dy = int(round(no.centroid[0] - po.centroid[0]))
            dx = int(round(no.centroid[1] - po.centroid[1]))
            if dy != 0 or dx != 0:
                stride = max(1, self._tile_stride)
                is_slide = hops > 1 and (abs(dy) > stride or abs(dx) > stride) and (dy == 0 or dx == 0)
                # Refine tile stride from clean axis-aligned single-hop movements
                if hops == 1 and (dy == 0) != (dx == 0):
                    step_mag = abs(dy) + abs(dx)
                    if step_mag in (2, 3, 4, 6, 8) and self._tile_stride == 1:
                        self._tile_stride = step_mag
                events.append(
                    ObjectDeltaEvent(
                        event_kind="SLIDE" if is_slide else "MOVE",
                        color_before=po.color,
                        color_after=no.color,
                        type_before=po.type_key,
                        type_after=no.type_key,
                        dy=dy,
                        dx=dx,
                        subframe_hops=hops,
                        pos_before=(int(round(po.centroid[0])), int(round(po.centroid[1]))),
                        pos_after=(int(round(no.centroid[0])), int(round(no.centroid[1]))),
                    )
                )
            elif no.color != po.color:
                events.append(
                    ObjectDeltaEvent(
                        event_kind="COLOR_CHANGE",
                        color_before=po.color,
                        color_after=no.color,
                        type_before=po.type_key,
                        type_after=no.type_key,
                        dy=0,
                        dx=0,
                        subframe_hops=hops,
                        pos_before=(int(round(po.centroid[0])), int(round(po.centroid[1]))),
                        pos_after=(int(round(no.centroid[0])), int(round(no.centroid[1]))),
                    )
                )
            elif abs(no.area - po.area) >= max(1, po.area // 4):
                events.append(
                    ObjectDeltaEvent(
                        event_kind="RESIZE",
                        color_before=po.color,
                        color_after=no.color,
                        type_before=po.type_key,
                        type_after=no.type_key,
                        dy=0,
                        dx=0,
                        subframe_hops=hops,
                        pos_before=(int(round(po.centroid[0])), int(round(po.centroid[1]))),
                        pos_after=(int(round(no.centroid[0])), int(round(no.centroid[1]))),
                    )
                )

        # Newly spawned objects
        for oid, no in next_by_id.items():
            if oid not in prev_by_id:
                events.append(
                    ObjectDeltaEvent(
                        event_kind="SPAWN",
                        color_before=-1,
                        color_after=no.color,
                        type_before=None,
                        type_after=no.type_key,
                        dy=0,
                        dx=0,
                        subframe_hops=hops,
                        pos_before=(int(round(no.centroid[0])), int(round(no.centroid[1]))),
                        pos_after=(int(round(no.centroid[0])), int(round(no.centroid[1]))),
                    )
                )

        return events

    def extract_action6_targets(
        self,
        scene: SceneFrame,
        *,
        max_targets: int = 48,
        include_adjacent_to_types: set[tuple[int, int, int, str]] | None = None,
    ) -> list[Action6Target]:
        """Canonically reduce 4 096 ACTION6 pixels to representative object & relational targets."""
        targets: list[Action6Target] = []
        seen_xy: set[tuple[int, int]] = set()

        # Pass 1: One representative per distinct PLAY object type (diversity first!)
        play_objs = scene.play_objects if scene.play_objects else scene.objects
        seen_types: set[tuple[int, int, int, str]] = set()
        for o in play_objs:
            if o.type_key in seen_types:
                continue
            seen_types.add(o.type_key)
            xy = o.click_xy
            if xy not in seen_xy:
                seen_xy.add(xy)
                targets.append(
                    Action6Target(
                        x=xy[0],
                        y=xy[1],
                        target_type_key=o.type_key,
                        target_obj_id=o.obj_id,
                        kind="OBJ_INTERIOR",
                    )
                )

        # Pass 2: Remaining PLAY object instances (bounded by max_targets)
        for o in play_objs:
            if len(targets) >= max_targets:
                break
            xy = o.click_xy
            if xy not in seen_xy:
                seen_xy.add(xy)
                targets.append(
                    Action6Target(
                        x=xy[0],
                        y=xy[1],
                        target_type_key=o.type_key,
                        target_obj_id=o.obj_id,
                        kind="OBJ_INTERIOR",
                    )
                )

        # Pass 3: Relational neighbor cells of responsive/active object types
        if include_adjacent_to_types and len(targets) < max_targets:
            step = max(2, scene.tile_stride)
            for o in play_objs:
                if len(targets) >= max_targets:
                    break
                if o.type_key not in include_adjacent_to_types:
                    continue
                cx, cy = o.click_xy
                for dy, dx in ((-step, 0), (step, 0), (0, -step), (0, step)):
                    nx = max(0, min(FRAME_W - 1, cx + dx))
                    ny = max(0, min(FRAME_H - 1, cy + dy))
                    if (nx, ny) not in seen_xy:
                        seen_xy.add((nx, ny))
                        adj_type = (scene.bg_color, 1, 0, "PLAY")
                        targets.append(
                            Action6Target(
                                x=nx,
                                y=ny,
                                target_type_key=adj_type,
                                target_obj_id=-1,
                                kind="OBJ_ADJACENT",
                            )
                        )
                        if len(targets) >= max_targets:
                            break

        return targets
