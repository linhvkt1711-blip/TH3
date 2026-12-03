import hashlib
import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import trimesh


# Exact millimeter specs synchronized with Three.js 3D phone models (Y-up, +Z-back)
PHONE_SPEC_LIBRARY: Dict[str, Dict[str, Any]] = {
    "iphone-x": {
        "width_mm": 70.9, "body_width_mm": 70.5, "length_mm": 143.6, "thickness_mm": 7.7, "body_depth_mm": 8.1, "corner_radius_mm": 10.9,
        "camera": {"x": -24.06, "y": 53.91, "w": 11.8, "h": 25.6, "r": 5.6},
        "buttons": [
            {"name": "power", "side": "-x", "y": 24.0, "h": 17.5, "always_open": False},
            {"name": "mute", "side": "+x", "y": 49.5, "h": 7.0, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 36.5, "h": 11.8, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 23.3, "h": 11.8, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-17.5, 11.0), (17.5, 11.0)]},
    },
    "iphone-11": {
        "width_mm": 75.7, "body_width_mm": 74.9, "length_mm": 150.9, "thickness_mm": 8.3, "body_depth_mm": 8.3, "corner_radius_mm": 12.0,
        "camera": {"x": -19.64, "y": 55.83, "w": 26.0, "h": 29.5, "r": 7.5},
        "buttons": [
            {"name": "power", "side": "-x", "y": 32.8, "h": 18.0, "always_open": False},
            {"name": "mute", "side": "+x", "y": 52.0, "h": 7.2, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 39.4, "h": 12.2, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 26.2, "h": 12.2, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-17.5, 12.0), (16.5, 10.0)]},
    },
    "iphone-11-prm": {
        "width_mm": 77.8, "body_width_mm": 77.1, "length_mm": 158.0, "thickness_mm": 8.1, "body_depth_mm": 8.2, "corner_radius_mm": 12.8,
        "camera": {"x": -18.9, "y": 58.7, "w": 29.8, "h": 29.8, "r": 7.5},
        "buttons": [
            {"name": "power", "side": "-x", "y": 33.6, "h": 19.2, "always_open": False},
            {"name": "mute", "side": "+x", "y": 54.7, "h": 7.5, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 41.2, "h": 12.5, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 26.2, "h": 12.5, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-18.5, 13.0), (17.0, 10.5)]},
    },
    "iphone-12": {
        "width_mm": 71.5, "body_width_mm": 70.0, "length_mm": 146.7, "thickness_mm": 7.4, "body_depth_mm": 6.6, "corner_radius_mm": 10.8,
        "camera": {"x": -16.7, "y": 53.0, "w": 29.2, "h": 32.2, "r": 7.5},
        "buttons": [
            {"name": "power", "side": "-x", "y": 24.2, "h": 18.0, "always_open": False},
            {"name": "mute", "side": "+x", "y": 44.0, "h": 7.0, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 30.8, "h": 11.5, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 18.0, "h": 11.5, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-17.0, 12.0), (15.5, 9.5)]},
    },
    "iphone-12-prm": {
        "width_mm": 78.1, "body_width_mm": 77.3, "length_mm": 160.8, "thickness_mm": 7.4, "body_depth_mm": 6.0, "corner_radius_mm": 10.7,
        "camera": {"x": -20.1, "y": 61.4, "w": 29.8, "h": 30.2, "r": 7.5},
        "buttons": [
            {"name": "power", "side": "-x", "y": 35.2, "h": 18.5, "always_open": False},
            {"name": "mute", "side": "+x", "y": 54.0, "h": 7.2, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 42.1, "h": 12.2, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 28.2, "h": 12.2, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-18.5, 13.0), (17.0, 10.5)]},
    },
    "iphone-13": {
        "width_mm": 71.5, "body_width_mm": 70.5, "length_mm": 146.7, "thickness_mm": 7.65, "body_depth_mm": 8.1, "corner_radius_mm": 9.7,
        "camera": {"x": -17.6, "y": 55.3, "w": 31.8, "h": 32.8, "r": 8.0},
        "buttons": [
            {"name": "power", "side": "-x", "y": 27.3, "h": 18.2, "always_open": False},
            {"name": "mute", "side": "+x", "y": 48.2, "h": 7.0, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 34.5, "h": 11.8, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 21.2, "h": 11.8, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-17.0, 12.0), (15.5, 9.5)]},
    },
    "iphone-13-prm": {
        "width_mm": 78.1, "body_width_mm": 77.0, "length_mm": 160.8, "thickness_mm": 7.65, "body_depth_mm": 6.9, "corner_radius_mm": 11.4,
        "camera": {"x": -16.8, "y": 57.2, "w": 37.8, "h": 39.8, "r": 8.0},
        "buttons": [
            {"name": "power", "side": "-x", "y": 30.0, "h": 18.0, "always_open": False},
            {"name": "mute", "side": "+x", "y": 48.1, "h": 6.8, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 35.0, "h": 12.0, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 21.5, "h": 12.0, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-18.5, 13.5), (16.5, 10.5)]},
    },
    "iphone-14-prm": {
        "width_mm": 77.6, "body_width_mm": 76.6, "length_mm": 160.7, "thickness_mm": 7.85, "body_depth_mm": 7.7, "corner_radius_mm": 12.0,
        "camera": {"x": -15.50, "y": 56.45, "w": 37.8, "h": 39.8, "r": 8.0},
        "buttons": [
            {"name": "power", "side": "-x", "y": 24.9, "h": 18.6, "always_open": False},
            {"name": "mute", "side": "+x", "y": 49.2, "h": 7.0, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": 35.8, "h": 12.2, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 21.6, "h": 12.2, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.0), "speakers": [(-18.5, 13.5), (16.5, 10.5)]},
    },
    "iphone-15-pro": {
        "width_mm": 70.6, "body_width_mm": 69.8, "length_mm": 146.6, "thickness_mm": 8.25, "body_depth_mm": 7.5, "corner_radius_mm": 10.9,
        "camera": {"x": -14.0, "y": 51.5, "w": 35.6, "h": 37.0, "r": 7.5},
        "buttons": [
            {"name": "power", "side": "-x", "y": 21.8, "h": 17.5, "always_open": False},
            {"name": "action", "side": "+x", "y": 44.3, "h": 7.4, "always_open": False},
            {"name": "vol_up", "side": "+x", "y": 31.9, "h": 11.4, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 18.8, "h": 11.4, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.5), "speakers": [(-17.0, 12.0), (15.5, 9.5)]},
    },
    "iphone-15-pro-max": {
        "width_mm": 76.7, "body_width_mm": 75.7, "length_mm": 159.9, "thickness_mm": 8.25, "body_depth_mm": 8.25, "corner_radius_mm": 11.5,
        "camera": {"x": -15.7, "y": 56.5, "w": 39.2, "h": 41.2, "r": 8.0},
        "buttons": [
            {"name": "power", "side": "-x", "y": 26.0, "h": 18.2, "always_open": False},
            {"name": "action", "side": "+x", "y": 47.0, "h": 7.6, "always_open": False},
            {"name": "vol_up", "side": "+x", "y": 33.2, "h": 11.8, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 19.0, "h": 11.8, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.5), "speakers": [(-18.5, 13.0), (16.5, 10.5)]},
    },
    "iphone-16-pro-max": {
        "width_mm": 77.6, "body_width_mm": 76.5, "length_mm": 163.0, "thickness_mm": 8.25, "body_depth_mm": 8.55, "corner_radius_mm": 11.8,
        "camera": {"x": -15.4, "y": 57.7, "w": 38.6, "h": 40.2, "r": 8.5},
        "buttons": [
            {"name": "power", "side": "-x", "y": 26.2, "h": 18.4, "always_open": False},
            {"name": "action", "side": "+x", "y": 47.4, "h": 7.6, "always_open": False},
            {"name": "vol_up", "side": "+x", "y": 33.3, "h": 11.8, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 19.1, "h": 11.8, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.5), "speakers": [(-18.5, 13.0), (16.5, 10.5)]},
    },
    "iphone-17-prm": {
        "width_mm": 78.0, "body_width_mm": 76.9, "length_mm": 163.4, "thickness_mm": 8.75, "body_depth_mm": 8.58, "corner_radius_mm": 11.8,
        "camera": {"x": 0.0, "y": 57.9, "w": 69.5, "h": 40.0, "r": 9.0},
        "buttons": [
            {"name": "power", "side": "-x", "y": 26.3, "h": 18.4, "always_open": False},
            {"name": "action", "side": "+x", "y": 47.5, "h": 7.6, "always_open": False},
            {"name": "vol_up", "side": "+x", "y": 33.4, "h": 11.8, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 19.2, "h": 11.8, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.5), "speakers": [(-18.5, 13.0), (16.5, 10.5)]},
    },
    "iphone-18-prm": {
        "width_mm": 77.6, "body_width_mm": 76.7, "length_mm": 163.0, "thickness_mm": 8.25, "body_depth_mm": 8.61, "corner_radius_mm": 12.6,
        "camera": {"x": 0.0, "y": 57.5, "w": 70.5, "h": 41.8, "r": 9.0},
        "buttons": [
            {"name": "power", "side": "-x", "y": 26.2, "h": 18.4, "always_open": False},
            {"name": "action", "side": "+x", "y": 47.3, "h": 7.8, "always_open": False},
            {"name": "vol_up", "side": "+x", "y": 33.3, "h": 11.8, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": 19.1, "h": 11.8, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.5), "speakers": [(-18.5, 13.0), (16.5, 10.5)]},
    },
    "redmi-note-10-pro": {
        "width_mm": 76.5, "body_width_mm": 76.5, "length_mm": 164.0, "thickness_mm": 8.1, "body_depth_mm": 8.1, "corner_radius_mm": 9.0,
        "camera": {"x": -21.0, "y": 52.0, "w": 29.2, "h": 47.2, "r": 8.0},
        "buttons": [
            {"name": "power", "side": "+x", "y": 13.1, "h": 17.5, "always_open": True},
            {"name": "volume", "side": "+x", "y": 36.1, "h": 27.0, "always_open": False},
        ],
        "ports": {"bottom_port": (0.0, 12.5), "speakers": [(-17.5, 11.5), (17.5, 11.5)], "top_jack": (-19.1, 5.2)},
    },
}

TEMPLATE_GROUP_PROFILES: Dict[str, Dict[str, Any]] = {
    "ClearTPU": {
        "label": "Ốp Trong Suốt TPU",
        "wall_thickness_mm": 1.15,
        "back_thickness_mm": 1.00,
        "camera_lip_height_mm": 0.90,
        "camera_lip_border_mm": 1.20,
        "reinforced_corners": False,
        "corner_pad_extra_mm": 0.0,
        "roughness": 0.12,
        "metallic": 0.04,
        "opacity": 0.72,
    },
    "ShockproofArmor": {
        "label": "Ốp Chống Sốc / Viền Gia Cố",
        "wall_thickness_mm": 2.45,
        "back_thickness_mm": 1.85,
        "camera_lip_height_mm": 1.60,
        "camera_lip_border_mm": 2.10,
        "reinforced_corners": True,
        "corner_pad_extra_mm": 1.65,
        "roughness": 0.68,
        "metallic": 0.10,
        "opacity": 1.0,
    },
    "Leather": {
        "label": "Ốp Da Cao Cấp",
        "wall_thickness_mm": 1.65,
        "back_thickness_mm": 1.40,
        "camera_lip_height_mm": 1.10,
        "camera_lip_border_mm": 1.50,
        "reinforced_corners": False,
        "corner_pad_extra_mm": 0.0,
        "roughness": 0.64,
        "metallic": 0.05,
        "opacity": 1.0,
    },
    "Silicone": {
        "label": "Ốp Silicon Mềm",
        "wall_thickness_mm": 1.50,
        "back_thickness_mm": 1.25,
        "camera_lip_height_mm": 1.00,
        "camera_lip_border_mm": 1.40,
        "reinforced_corners": False,
        "corner_pad_extra_mm": 0.0,
        "roughness": 0.82,
        "metallic": 0.02,
        "opacity": 1.0,
    },
}


def map_case_type_to_template_group(case_type: Optional[str], material: Optional[str] = None) -> str:
    txt = f"{case_type or ''} {material or ''}".strip().lower()
    if any(k in txt for k in ("clear", "trong", "tpu", "magsafe")):
        if any(k in txt for k in ("shock", "armor", "chống sốc", "hybrid", "cứng", "carbon", "hard")):
            return "ShockproofArmor"
        return "ClearTPU"
    if any(k in txt for k in ("shock", "armor", "chống sốc", "hybrid", "rugged", "defence", "defense", "carbon", "hard", "pc")):
        return "ShockproofArmor"
    if any(k in txt for k in ("leather", "da", "stitch", "khâu")):
        return "Leather"
    if any(k in txt for k in ("silicone", "silicon", "liquid")):
        return "Silicone"
    return "Silicone"


def _rounded_rect_loop(width: float, height: float, radius: float, segs_per_corner: int = 8) -> np.ndarray:
    """Counter-clockwise 2D points around a rounded rectangle centered at (0,0)."""
    r = max(0.5, min(radius, width * 0.45, height * 0.45))
    hw = width / 2.0
    hh = height / 2.0
    corners = [
        (hw - r, hh - r, 0.0, math.pi / 2.0),
        (-hw + r, hh - r, math.pi / 2.0, math.pi),
        (-hw + r, -hh + r, math.pi, 1.5 * math.pi),
        (hw - r, -hh + r, 1.5 * math.pi, 2.0 * math.pi),
    ]
    pts: List[Tuple[float, float]] = []
    for cx, cy, a0, a1 in corners:
        for i in range(segs_per_corner + 1):
            a = a0 + (a1 - a0) * (i / segs_per_corner)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return np.array(pts, dtype=np.float64)


def _clamp_to_rounded_rect(x: float, y: float, hw: float, hh: float, r: float) -> Tuple[float, float]:
    """Clamp 2D point into/onto a rounded rectangle boundary."""
    x = max(-hw, min(hw, x))
    y = max(-hh, min(hh, y))
    ix = hw - r
    iy = hh - r
    if abs(x) > ix and abs(y) > iy:
        cx = ix if x >= 0 else -ix
        cy = iy if y >= 0 else -iy
        dx = x - cx
        dy = y - cy
        dist = math.hypot(dx, dy)
        if dist > r and dist > 1e-8:
            x = cx + dx * (r / dist)
            y = cy + dy * (r / dist)
    return x, y


def _build_slotted_perimeter_ring(
    outer_w: float,
    outer_l: float,
    outer_r: float,
    inner_w: float,
    inner_l: float,
    inner_r: float,
    z_front: float,
    z_back: float,
    side_openings: Dict[str, List[Tuple[float, float, float, float]]],
    segs_per_corner: int = 8,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Build a watertight perimeter rim from z_front to z_back with genuine open Z-window cutouts
    on left (-x), right (+x), bottom (-y), and top (+y) straight edges for buttons, ports, and speakers.
    """
    ro = max(0.5, min(outer_r, outer_w * 0.45, outer_l * 0.45))
    ri = max(0.5, min(inner_r, inner_w * 0.45, inner_l * 0.45))
    ohw, ohh = outer_w / 2.0, outer_l / 2.0
    ihw, ihh = inner_w / 2.0, inner_l / 2.0

    lim_x = min(ohw - ro, ihw - ri) - 0.5
    lim_y = min(ohh - ro, ihh - ri) - 0.5

    def edge_points_and_spans(
        edge_key: str,
        t_start: float,
        t_end: float,
        fixed_o: float,
        fixed_i: float,
        is_x_var: bool,
    ) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]], List[Optional[Tuple[float, float]]]]:
        desc = t_start > t_end
        lo_lim = min(t_start, t_end)
        hi_lim = max(t_start, t_end)
        raw_spans = []
        for s0, s1, cz0, cz1 in side_openings.get(edge_key, []):
            c0 = max(lo_lim + 0.2, min(hi_lim - 0.2, min(s0, s1)))
            c1 = max(lo_lim + 0.2, min(hi_lim - 0.2, max(s0, s1)))
            if c1 - c0 > 0.4:
                raw_spans.append((c0, c1, cz0, cz1))
        raw_spans.sort(key=lambda r: r[0], reverse=desc)

        knots = [t_start]
        for c0, c1, _, _ in raw_spans:
            a, b = (c1, c0) if desc else (c0, c1)
            if abs(a - knots[-1]) > 1e-4:
                knots.append(a)
            if abs(b - knots[-1]) > 1e-4:
                knots.append(b)
        if abs(t_end - knots[-1]) > 1e-4:
            knots.append(t_end)

        op, ip, wins = [], [], []
        for idx, tv in enumerate(knots):
            op.append((tv, fixed_o) if is_x_var else (fixed_o, tv))
            ip.append((tv, fixed_i) if is_x_var else (fixed_i, tv))
            if idx < len(knots) - 1:
                mid = 0.5 * (tv + knots[idx + 1])
                matched = None
                for c0, c1, cz0, cz1 in raw_spans:
                    if c0 <= mid <= c1:
                        matched = (cz0, cz1)
                        break
                wins.append(matched)
        return op, ip, wins

    def corner_arc(
        cxo: float, cyo: float, cxi: float, cyi: float, a0: float, a1: float
    ) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]], List[Optional[Tuple[float, float]]]]:
        op, ip, wins = [], [], []
        for s in range(segs_per_corner + 1):
            a = a0 + (a1 - a0) * (s / segs_per_corner)
            op.append((cxo + ro * math.cos(a), cyo + ro * math.sin(a)))
            ip.append((cxi + ri * math.cos(a), cyi + ri * math.sin(a)))
            if s < segs_per_corner:
                wins.append(None)
        return op, ip, wins

    sections = [
        corner_arc(ohw - ro, ohh - ro, ihw - ri, ihh - ri, 0.0, math.pi / 2.0),
        edge_points_and_spans("top", lim_x, -lim_x, ohh, ihh, True),
        corner_arc(-ohw + ro, ohh - ro, -ihw + ri, ihh - ri, math.pi / 2.0, math.pi),
        edge_points_and_spans("left", lim_y, -lim_y, -ohw, -ihw, False),
        corner_arc(-ohw + ro, -ohh + ro, -ihw + ri, -ihh + ri, math.pi, 1.5 * math.pi),
        edge_points_and_spans("bottom", -lim_x, lim_x, -ohh, -ihh, True),
        corner_arc(ohw - ro, -ohh + ro, ihw - ri, -ihh + ri, 1.5 * math.pi, 2.0 * math.pi),
        edge_points_and_spans("right", -lim_y, lim_y, ohw, ihw, False),
    ]

    outer_pts: List[Tuple[float, float]] = []
    inner_pts: List[Tuple[float, float]] = []
    seg_wins: List[Optional[Tuple[float, float]]] = []
    for sec_idx, (op, ip, wins) in enumerate(sections):
        if sec_idx > 0 and len(op) > 1:
            seg_wins.append(None)
        outer_pts.extend(op)
        inner_pts.extend(ip)
        seg_wins.extend(wins)
    seg_wins.append(None)

    verts_list: List[List[float]] = []
    uvs_list: List[List[float]] = []
    faces_list: List[List[int]] = []

    def add_quad(p00, p01, p11, p10):
        base = len(verts_list)
        for px, py, pz in (p00, p01, p11, p10):
            verts_list.append([px, py, pz])
            u = float(np.clip((px + ohw) / max(outer_w, 1e-6), 0.0, 1.0))
            v = float(np.clip((py + ohh) / max(outer_l, 1e-6), 0.0, 1.0))
            uvs_list.append([u, v])
        faces_list.append([base, base + 1, base + 2])
        faces_list.append([base, base + 2, base + 3])

    def emit_span(i0: int, i1: int, za: float, zb: float):
        ox0, oy0 = outer_pts[i0]
        ox1, oy1 = outer_pts[i1]
        ix0, iy0 = inner_pts[i0]
        ix1, iy1 = inner_pts[i1]
        add_quad((ox0, oy0, za), (ox1, oy1, za), (ox1, oy1, zb), (ox0, oy0, zb))
        add_quad((ix1, iy1, za), (ix0, iy0, za), (ix0, iy0, zb), (ix1, iy1, zb))
        add_quad((ox0, oy0, zb), (ox1, oy1, zb), (ix1, iy1, zb), (ix0, iy0, zb))
        add_quad((ox1, oy1, za), (ox0, oy0, za), (ix0, iy0, za), (ix1, iy1, za))

    n = len(outer_pts)
    for i in range(n):
        j = (i + 1) % n
        win = seg_wins[i]
        if win is None:
            emit_span(i, j, z_front, z_back)
        else:
            cz0, cz1 = max(z_front + 0.15, win[0]), min(z_back - 0.15, win[1])
            if cz0 > z_front + 0.2:
                emit_span(i, j, z_front, cz0)
            if z_back - cz1 > 0.2:
                emit_span(i, j, cz1, z_back)
            ox0, oy0 = outer_pts[i]
            ix0, iy0 = inner_pts[i]
            ox1, oy1 = outer_pts[j]
            ix1, iy1 = inner_pts[j]
            prev_win = seg_wins[(i - 1) % n]
            next_win = seg_wins[j]
            if prev_win is None:
                add_quad((ox0, oy0, cz0), (ix0, iy0, cz0), (ix0, iy0, cz1), (ox0, oy0, cz1))
            if next_win is None:
                add_quad((ix1, iy1, cz0), (ox1, oy1, cz0), (ox1, oy1, cz1), (ix1, iy1, cz1))

    return (
        np.array(verts_list, dtype=np.float64),
        np.array(faces_list, dtype=np.int64),
        np.array(uvs_list, dtype=np.float64),
    )


def _build_prism_ring(
    outer_pts: np.ndarray,
    inner_pts: np.ndarray,
    z0: float,
    z1: float,
    uv_w: float,
    uv_h: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build a closed tubular prism between outer_pts and inner_pts from z0 to z1 with UVs."""
    n = len(outer_pts)
    assert len(inner_pts) == n
    verts = np.zeros((n * 4, 3), dtype=np.float64)
    uvs = np.zeros((n * 4, 2), dtype=np.float64)

    for i in range(n):
        ox, oy = outer_pts[i]
        ix, iy = inner_pts[i]
        verts[i] = [ox, oy, z0]
        verts[n + i] = [ox, oy, z1]
        verts[2 * n + i] = [ix, iy, z0]
        verts[3 * n + i] = [ix, iy, z1]

        u_o = np.clip((ox + uv_w / 2.0) / max(uv_w, 1e-6), 0.0, 1.0)
        v_o = np.clip((oy + uv_h / 2.0) / max(uv_h, 1e-6), 0.0, 1.0)
        u_i = np.clip((ix + uv_w / 2.0) / max(uv_w, 1e-6), 0.0, 1.0)
        v_i = np.clip((iy + uv_h / 2.0) / max(uv_h, 1e-6), 0.0, 1.0)
        uvs[i] = [u_o, v_o]
        uvs[n + i] = [u_o, v_o]
        uvs[2 * n + i] = [u_i, v_i]
        uvs[3 * n + i] = [u_i, v_i]

    faces: List[List[int]] = []
    for i in range(n):
        j = (i + 1) % n
        # Outer wall (+normal outward)
        faces.append([i, j, n + j])
        faces.append([i, n + j, n + i])
        # Inner wall (facing inward)
        faces.append([2 * n + i, 3 * n + j, 2 * n + j])
        faces.append([2 * n + i, 3 * n + i, 3 * n + j])
        # Top cap (z1, +Z normal)
        faces.append([n + i, n + j, 3 * n + j])
        faces.append([n + i, 3 * n + j, 3 * n + i])
        # Bottom cap (z0, -Z normal)
        faces.append([i, 2 * n + j, j])
        faces.append([i, 2 * n + i, 2 * n + j])

    return verts, np.array(faces, dtype=np.int64), uvs


def _build_backplate_with_cutout(
    outer_w: float,
    outer_l: float,
    corner_r: float,
    cam_cx: float,
    cam_cy: float,
    cam_w: float,
    cam_h: float,
    z_in: float,
    z_out: float,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Build a rounded-corner backplate slab with a rectangular camera cutout hole
    using 8 clean surrounding patches so camera lenses remain 100% unobstructed.
    """
    hw = outer_w / 2.0
    hh = outer_l / 2.0
    hx0 = max(-hw + 3.0, cam_cx - cam_w / 2.0)
    hx1 = min(hw - 3.0, cam_cx + cam_w / 2.0)
    hy0 = max(-hh + 3.0, cam_cy - cam_h / 2.0)
    hy1 = min(hh - 3.0, cam_cy + cam_h / 2.0)

    xs = [-hw, hx0, hx1, hw]
    ys = [-hh, hy0, hy1, hh]

    all_verts: List[np.ndarray] = []
    all_faces: List[np.ndarray] = []
    all_uvs: List[np.ndarray] = []
    v_offset = 0

    def add_patch(x0: float, x1: float, y0: float, y1: float, nx: int = 4, ny: int = 4):
        nonlocal v_offset
        if x1 - x0 <= 0.1 or y1 - y0 <= 0.1:
            return
        gx = np.linspace(x0, x1, nx + 1)
        gy = np.linspace(y0, y1, ny + 1)
        verts_f = np.zeros(((nx + 1) * (ny + 1), 3), dtype=np.float64)
        verts_b = np.zeros(((nx + 1) * (ny + 1), 3), dtype=np.float64)
        uv_p = np.zeros(((nx + 1) * (ny + 1), 2), dtype=np.float64)

        for iy, yv in enumerate(gy):
            for ix, xv in enumerate(gx):
                cx_p, cy_p = _clamp_to_rounded_rect(float(xv), float(yv), hw, hh, corner_r)
                idx = iy * (nx + 1) + ix
                verts_f[idx] = [cx_p, cy_p, z_out]
                verts_b[idx] = [cx_p, cy_p, z_in]
                uv_p[idx] = [
                    np.clip((cx_p + hw) / outer_w, 0.0, 1.0),
                    np.clip((cy_p + hh) / outer_l, 0.0, 1.0),
                ]

        n_pts = (nx + 1) * (ny + 1)
        faces_p: List[List[int]] = []
        for iy in range(ny):
            for ix in range(nx):
                a = iy * (nx + 1) + ix
                b = a + 1
                c = a + (nx + 1)
                d = c + 1
                # Outer (+Z) face
                faces_p.append([v_offset + a, v_offset + b, v_offset + d])
                faces_p.append([v_offset + a, v_offset + d, v_offset + c])
                # Inner (-Z) face
                faces_p.append([v_offset + n_pts + a, v_offset + n_pts + d, v_offset + n_pts + b])
                faces_p.append([v_offset + n_pts + a, v_offset + n_pts + c, v_offset + n_pts + d])

        all_verts.append(np.vstack([verts_f, verts_b]))
        all_uvs.append(np.vstack([uv_p, uv_p]))
        all_faces.append(np.array(faces_p, dtype=np.int64))
        v_offset += 2 * n_pts

    # 8 regions skipping center cell (ix=1, iy=1) which is the camera cutout hole
    for iy in range(3):
        for ix in range(3):
            if ix == 1 and iy == 1:
                continue
            add_patch(xs[ix], xs[ix + 1], ys[iy], ys[iy + 1], nx=2, ny=2)

    return np.vstack(all_verts), np.vstack(all_faces), np.vstack(all_uvs)


def build_rounded_phone_proxy_mesh(
    width_mm: float,
    length_mm: float,
    thickness_mm: float,
    corner_radius_mm: float = 9.0,
) -> trimesh.Trimesh:
    """Build a rounded-corner phone body proxy mesh in mm (Y-up, +Z-back) for accurate collision/fit checks."""
    loop = _rounded_rect_loop(width_mm, length_mm, corner_radius_mm, segs_per_corner=8)
    n = len(loop)
    z0 = -thickness_mm / 2.0
    z1 = thickness_mm / 2.0
    verts = np.zeros((2 * n + 2, 3), dtype=np.float64)
    for i, (x, y) in enumerate(loop):
        verts[i] = [x, y, z0]
        verts[n + i] = [x, y, z1]
    verts[2 * n] = [0.0, 0.0, z0]
    verts[2 * n + 1] = [0.0, 0.0, z1]

    faces: List[List[int]] = []
    for i in range(n):
        j = (i + 1) % n
        faces.append([i, j, n + j])
        faces.append([i, n + j, n + i])
        faces.append([2 * n, j, i])
        faces.append([2 * n + 1, n + i, n + j])

    return trimesh.Trimesh(vertices=verts, faces=np.array(faces, dtype=np.int64), process=True)


def _concat_parts_with_uv(parts: List[Tuple[np.ndarray, np.ndarray, np.ndarray]]) -> trimesh.Trimesh:
    verts_list = []
    faces_list = []
    uvs_list = []
    offset = 0
    for v, f, uv in parts:
        verts_list.append(v)
        faces_list.append(f + offset)
        uvs_list.append(uv)
        offset += len(v)

    all_v = np.vstack(verts_list)
    all_f = np.vstack(faces_list)
    all_uv = np.vstack(uvs_list)
    mesh = trimesh.Trimesh(vertices=all_v, faces=all_f, process=False)
    mesh.visual = trimesh.visual.TextureVisuals(uv=all_uv)
    return mesh


def resolve_phone_spec(
    phone_slug: Optional[str] = None,
    phone_dims_mm: Optional[Dict[str, Optional[float]]] = None,
) -> Dict[str, Any]:
    slug = (phone_slug or "").strip().lower()
    preset = PHONE_SPEC_LIBRARY.get(slug)
    dims = phone_dims_mm or {}

    length_mm = float(dims.get("phone_length_mm") or (preset["length_mm"] if preset else 146.6))
    width_mm = float(dims.get("phone_width_mm") or (preset["width_mm"] if preset else 70.6))
    thickness_mm = float(dims.get("phone_thickness_mm") or (preset["thickness_mm"] if preset else 8.25))
    corner_r = float(preset["corner_radius_mm"] if preset else 9.0)
    cam = dict(preset["camera"]) if preset else {"x": -15.0, "y": 52.0, "w": 34.0, "h": 36.0, "r": 7.5}

    cutout_str = str(dims.get("camera_cutout_size") or "").lower()
    if "x" in cutout_str:
        try:
            parts = [float(p.strip().replace("mm", "")) for p in cutout_str.split("x")[:2]]
            if parts[0] > 5 and parts[1] > 5:
                cam["w"], cam["h"] = parts[0], parts[1]
        except Exception:
            pass

    return {
        "phone_slug": slug or "generic-phone",
        "width_mm": width_mm,
        "body_width_mm": float(preset.get("body_width_mm", width_mm)) if preset else width_mm,
        "length_mm": length_mm,
        "thickness_mm": thickness_mm,
        "body_depth_mm": float(preset.get("body_depth_mm", thickness_mm)) if preset else thickness_mm,
        "corner_radius_mm": corner_r,
        "camera": cam,
        "buttons": list(preset.get("buttons", [])) if preset else [
            {"name": "power", "side": "-x", "y": length_mm * 0.16, "h": 17.5, "always_open": False},
            {"name": "mute", "side": "+x", "y": length_mm * 0.30, "h": 6.8, "always_open": True},
            {"name": "vol_up", "side": "+x", "y": length_mm * 0.21, "h": 11.5, "always_open": False},
            {"name": "vol_down", "side": "+x", "y": length_mm * 0.12, "h": 11.5, "always_open": False},
        ],
        "ports": dict(preset.get("ports", {"bottom_port": (0.0, 12.2), "speakers": [(-18.0, 12.0), (16.5, 10.0)]})) if preset else {
            "bottom_port": (0.0, 12.2),
            "speakers": [(-18.0, 12.0), (16.5, 10.0)],
        },
    }


def compute_geometry_signature(
    phone_spec: Dict[str, Any],
    template_group: str,
    case_thickness_mm: float,
) -> str:
    cam = phone_spec["camera"]
    payload = (
        f"v2_fitted_cutouts|{phone_spec['phone_slug']}|{template_group}|"
        f"{phone_spec['width_mm']:.1f}x{phone_spec['length_mm']:.1f}x{phone_spec['thickness_mm']:.1f}|"
        f"r={phone_spec['corner_radius_mm']:.1f}|ct={case_thickness_mm:.2f}|"
        f"cam={cam['x']:.1f},{cam['y']:.1f},{cam['w']:.1f},{cam['h']:.1f}"
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_smart_template_case_mesh(
    phone_slug: Optional[str] = None,
    template_group: str = "Silicone",
    phone_dims_mm: Optional[Dict[str, Optional[float]]] = None,
    case_thickness_mm: Optional[float] = None,
) -> Tuple[trimesh.Trimesh, Dict[str, Any]]:
    """
    Build a canonical (Y-up, +Z-back, millimeter) Smart Template CAD case mesh
    with rounded corners, camera cutout opening, raised camera protection bezel,
    side button reliefs, and group-specific structural features (ShockproofArmor corners, etc.).
    """
    group = template_group if template_group in TEMPLATE_GROUP_PROFILES else "Silicone"
    prof = TEMPLATE_GROUP_PROFILES[group]
    spec = resolve_phone_spec(phone_slug, phone_dims_mm)

    pw = spec["width_mm"]
    pl = spec["length_mm"]
    pt = spec["thickness_mm"]
    cr = spec["corner_radius_mm"]
    cam = spec["camera"]

    wall_t = float(case_thickness_mm) if (case_thickness_mm and case_thickness_mm > 0.4) else prof["wall_thickness_mm"]
    back_t = max(0.8, min(2.4, wall_t * 0.85)) if case_thickness_mm else prof["back_thickness_mm"]

    # 0.35mm internal fit clearance ensures zero penetration into phone body mesh (tolerance=0.25mm)
    clearance = 0.35
    inner_w = pw + 2.0 * clearance
    inner_l = pl + 2.0 * clearance
    outer_w = inner_w + 2.0 * wall_t
    outer_l = inner_l + 2.0 * wall_t
    outer_r = cr + wall_t

    z_front_lip = -pt / 2.0 + 0.55
    z_back_inner = pt / 2.0 + clearance
    z_back_outer = z_back_inner + back_t

    parts: List[Tuple[np.ndarray, np.ndarray, np.ndarray]] = []

    # 1. Precision slotted perimeter wrap rim (openings for buttons, bottom charging port, speakers & top jack)
    side_openings: Dict[str, List[Tuple[float, float, float, float]]] = {
        "left": [],
        "right": [],
        "bottom": [],
        "top": [],
    }
    tactile_buttons: List[Dict[str, Any]] = []
    open_all_buttons = (group == "ClearTPU")
    btn_win_half_z = min(pt * 0.24, 1.85)
    for btn in spec.get("buttons", []):
        edge_key = "left" if btn["side"] == "-x" else "right"
        y_c = float(btn["y"])
        b_h = float(btn["h"])
        if open_all_buttons or btn.get("always_open", False):
            side_openings[edge_key].append((y_c - b_h / 2.0, y_c + b_h / 2.0, -btn_win_half_z, btn_win_half_z))
        else:
            tactile_buttons.append(btn)

    ports = spec.get("ports", {})
    port_win_half_z = min(pt * 0.28, 2.05)
    if "bottom_port" in ports:
        px, pw_hole = ports["bottom_port"]
        side_openings["bottom"].append((px - pw_hole / 2.0, px + pw_hole / 2.0, -port_win_half_z, port_win_half_z))
    spk_win_half_z = min(pt * 0.22, 1.55)
    for spk_cx, spk_w in ports.get("speakers", []):
        side_openings["bottom"].append((spk_cx - spk_w / 2.0, spk_cx + spk_w / 2.0, -spk_win_half_z, spk_win_half_z))
    if "top_jack" in ports and ports["top_jack"] is not None:
        jx, jw = ports["top_jack"]
        side_openings["top"].append((jx - jw / 2.0, jx + jw / 2.0, -1.8, 1.8))

    parts.append(
        _build_slotted_perimeter_ring(
            outer_w=outer_w,
            outer_l=outer_l,
            outer_r=outer_r,
            inner_w=inner_w,
            inner_l=inner_l,
            inner_r=cr + clearance,
            z_front=z_front_lip,
            z_back=z_back_outer,
            side_openings=side_openings,
            segs_per_corner=8,
        )
    )

    # 2. Backplate with camera cutout hole
    parts.append(
        _build_backplate_with_cutout(
            outer_w=outer_w,
            outer_l=outer_l,
            corner_r=outer_r,
            cam_cx=cam["x"],
            cam_cy=cam["y"],
            cam_w=cam["w"],
            cam_h=cam["h"],
            z_in=z_back_inner,
            z_out=z_back_outer,
        )
    )

    # 3. Raised camera protection bezel around cutout
    lip_h = prof["camera_lip_height_mm"]
    lip_b = prof["camera_lip_border_mm"]
    cam_in_loop = _rounded_rect_loop(cam["w"], cam["h"], min(cam["r"], cam["w"] * 0.4), segs_per_corner=5)
    cam_out_loop = _rounded_rect_loop(cam["w"] + 2.0 * lip_b, cam["h"] + 2.0 * lip_b, min(cam["r"] + lip_b, (cam["w"] + 2.0 * lip_b) * 0.4), segs_per_corner=5)
    cam_in_loop[:, 0] += cam["x"]
    cam_in_loop[:, 1] += cam["y"]
    cam_out_loop[:, 0] += cam["x"]
    cam_out_loop[:, 1] += cam["y"]
    parts.append(_build_prism_ring(cam_out_loop, cam_in_loop, z_back_outer, z_back_outer + lip_h, outer_w, outer_l))

    # 4. Side tactile button reliefs (Volume on -X, Power on +X)
    def add_box_part(extents_xyz: List[float], center_xyz: List[float]):
        box = trimesh.creation.box(extents=extents_xyz)
        box.apply_translation(center_xyz)
        v = np.asarray(box.vertices, dtype=np.float64)
        f = np.asarray(box.faces, dtype=np.int64)
        uv = np.column_stack([
            np.clip((v[:, 0] + outer_w / 2.0) / outer_w, 0.0, 1.0),
            np.clip((v[:, 1] + outer_l / 2.0) / outer_l, 0.0, 1.0),
        ])
        parts.append((v, f, uv))

    btn_depth = pt * 0.40
    for btn in tactile_buttons:
        sign_x = -1.0 if btn["side"] == "-x" else 1.0
        add_box_part([0.65, max(5.0, float(btn["h"]) - 0.8), btn_depth], [sign_x * (outer_w / 2.0 + 0.32), float(btn["y"]), 0.0])

    # 5. ShockproofArmor smooth rounded corner bumper band + lower side grip ribs (below buttons)
    if prof["reinforced_corners"]:
        pad_ext = prof["corner_pad_extra_mm"] * 0.65
        bumper_outer = _rounded_rect_loop(outer_w + 2.0 * pad_ext, outer_l + 2.0 * pad_ext, outer_r + pad_ext, segs_per_corner=8)
        bumper_inner = _rounded_rect_loop(outer_w - 0.1, outer_l - 0.1, max(1.0, outer_r - 0.1), segs_per_corner=8)
        parts.append(_build_prism_ring(bumper_outer, bumper_inner, z_front_lip + 0.3, z_back_outer - 0.2, outer_w, outer_l))
        # Side grip ridges positioned strictly below side buttons (negative Y half)
        for ry in np.linspace(-pl * 0.30, -pl * 0.08, 5):
            add_box_part([0.55, 2.2, pt * 0.55], [-(outer_w / 2.0 + pad_ext + 0.2), float(ry), 0.2])
            add_box_part([0.55, 2.2, pt * 0.55], [(outer_w / 2.0 + pad_ext + 0.2), float(ry), 0.2])

    mesh = _concat_parts_with_uv(parts)
    sig = compute_geometry_signature(spec, group, wall_t)
    meta = {
        "geometry_signature": sig,
        "template_group": group,
        "template_label": prof["label"],
        "phone_spec": spec,
        "wall_thickness_mm": round(wall_t, 2),
        "back_thickness_mm": round(back_t, 2),
        "reinforced_corners": prof["reinforced_corners"],
        "camera_cutout_mm": cam,
    }
    return mesh, meta


class GeometryCacheManager:
    """
    Quản lý cache tách riêng Geometry 3D (chỉ hình dáng, lỗ camera, viền, độ dày).
    Nếu sản phẩm mới có cùng Geometry Signature (cùng điện thoại + cùng nhóm template + cùng kích thước),
    hệ thống tái sử dụng mesh Geometry cũ và chỉ áp Appearance (texture/màu/vật liệu) mới.
    """

    def __init__(self, cache_dir: str):
        self.cache_dir = cache_dir
        os.makedirs(self.cache_dir, exist_ok=True)

    def get_or_build_geometry(
        self,
        phone_slug: Optional[str],
        template_group: str,
        phone_dims_mm: Optional[Dict[str, Optional[float]]] = None,
        case_thickness_mm: Optional[float] = None,
    ) -> Dict[str, Any]:
        spec = resolve_phone_spec(phone_slug, phone_dims_mm)
        prof = TEMPLATE_GROUP_PROFILES.get(template_group, TEMPLATE_GROUP_PROFILES["Silicone"])
        wall_t = float(case_thickness_mm) if (case_thickness_mm and case_thickness_mm > 0.4) else prof["wall_thickness_mm"]
        sig = compute_geometry_signature(spec, template_group, wall_t)

        glb_path = os.path.join(self.cache_dir, f"{sig}.glb")
        meta_path = os.path.join(self.cache_dir, f"{sig}.json")

        if os.path.isfile(glb_path) and os.path.isfile(meta_path):
            loaded = trimesh.load(glb_path, force="mesh")
            if isinstance(loaded, trimesh.Trimesh) and len(loaded.vertices) > 0:
                mesh_mm = loaded.copy()
                if float(np.max(mesh_mm.extents)) < 1.0:
                    mesh_mm.apply_scale(1000.0)
                with open(meta_path, "r", encoding="utf-8") as f:
                    meta = json.load(f)
                return {
                    "mesh_mm": mesh_mm,
                    "geometry_signature": sig,
                    "geometry_glb_path": glb_path,
                    "reused_geometry": True,
                    "meta": meta,
                }

        mesh_mm, meta = build_smart_template_case_mesh(
            phone_slug=phone_slug,
            template_group=template_group,
            phone_dims_mm=phone_dims_mm,
            case_thickness_mm=case_thickness_mm,
        )
        export_mesh = mesh_mm.copy()
        export_mesh.apply_scale(0.001)
        export_mesh.export(glb_path, file_type="glb")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=2, ensure_ascii=False)

        return {
            "mesh_mm": mesh_mm,
            "geometry_signature": sig,
            "geometry_glb_path": glb_path,
            "reused_geometry": False,
            "meta": meta,
        }
