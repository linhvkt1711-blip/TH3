import os
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import trimesh
from PIL import Image, ImageDraw

from .template_cad_service import (
    TEMPLATE_GROUP_PROFILES,
    map_case_type_to_template_group,
)


def _detect_camera_cutout_in_rectified(
    bgr: np.ndarray,
    camera_mask: Optional[np.ndarray] = None,
) -> Optional[Tuple[float, float, float, float]]:
    """
    Detect the source camera region in the upper-left quadrant of a rectified case texture.
    """
    h, w = bgr.shape[:2]
    roi_x1, roi_x2 = int(w * 0.03), int(w * 0.56)
    roi_y1, roi_y2 = int(h * 0.02), int(h * 0.40)
    roi = bgr[roi_y1:roi_y2, roi_x1:roi_x2]
    if roi.size == 0:
        return None

    if camera_mask is not None and camera_mask.shape[:2] == (h, w) and np.any(camera_mask > 0):
        mask_roi = camera_mask[roi_y1:roi_y2, roi_x1:roi_x2] > 0
        ys, xs = np.where(mask_roi)
        if len(xs) == 0:
            return None
        bx, by = int(xs.min()), int(ys.min())
        bw, bh = int(xs.max() - bx + 1), int(ys.max() - by + 1)
        aspect = float(bh) / max(1.0, float(bw))
        if not (0.5 <= aspect <= 3.5):
            return None
        rh, rw = roi.shape[:2]
        area = bw * bh
        if area < (rw * rh * 0.03) or area > (rw * rh * 0.65):
            return None
        return (
            roi_x1 + bx + bw / 2.0,
            roi_y1 + by + bh / 2.0,
            float(bw),
            float(bh),
        )
    else:
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        med_v = float(np.median(gray))
        # Camera cutout is either much brighter (exposed white phone back/chrome ring on dark case)
        # or much darker (deep lens cutout on light/colored case)
        diff = np.abs(gray.astype(np.float32) - med_v)
        bright_diff = (gray.astype(np.float32) - med_v) > 38.0
        dark_diff = (med_v - gray.astype(np.float32)) > 35.0
        cand_mask = ((bright_diff | dark_diff | (diff > 45.0)).astype(np.uint8)) * 255

    cand_mask = cv2.morphologyEx(cand_mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    cand_mask = cv2.morphologyEx(cand_mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    cnts, _ = cv2.findContours(cand_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None

    rh, rw = roi.shape[:2]
    best = None
    best_score = -1.0
    for c in cnts:
        area = cv2.contourArea(c)
        if area < (rw * rh * 0.03) or area > (rw * rh * 0.65):
            continue
        bx, by, bw, bh = cv2.boundingRect(c)
        # Prefer compact rectangular/oval cutouts not glued strictly to outer edge
        aspect = float(bh) / max(1.0, float(bw))
        if not (0.5 <= aspect <= 3.5):
            continue
        cx_c = roi_x1 + bx + bw / 2.0
        cy_c = roi_y1 + by + bh / 2.0
        score = area * (1.0 if cx_c < w * 0.42 and cy_c < h * 0.30 else 0.5)
        if score > best_score:
            best_score = score
            best = (cx_c, cy_c, float(bw), float(bh))
    return best


def _isolate_primary_case_quad(
    image_bgr: np.ndarray,
    case_mask: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """
    Isolate the main phone/case foreground component (discarding corner watermarks/logos)
    and return (largest_fg_mask, ordered_quad_pts_4x2 or None).
    """
    h, w = image_bgr.shape[:2]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)

    # Check if photo is on a bright studio background (corners bright)
    corner_patches = [
        gray[:max(4, h // 15), :max(4, w // 15)],
        gray[:max(4, h // 15), -max(4, w // 15):],
        gray[-max(4, h // 15):, -max(4, w // 15):],
    ]
    is_light_bg = float(np.mean([np.median(p) for p in corner_patches])) > 215.0

    if is_light_bg:
        fg = ((gray < 238) | (hsv[:, :, 1] > 28)).astype(np.uint8) * 255
    elif case_mask is not None and np.any(case_mask > 0):
        fg = (case_mask > 0).astype(np.uint8) * 255
    else:
        fg = np.full((h, w), 255, dtype=np.uint8)

    kernel = np.ones((5, 5), np.uint8)
    fg = cv2.morphologyEx(fg, cv2.MORPH_CLOSE, kernel)
    fg = cv2.morphologyEx(fg, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    # Keep ONLY the largest connected component so detached watermarks (e.g., bottom-left logos) are dropped
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    if num_labels > 1:
        areas = stats[1:, cv2.CC_STAT_AREA]
        best_lbl = 1 + int(np.argmax(areas))
        if areas[best_lbl - 1] > h * w * 0.04:
            fg = (labels == best_lbl).astype(np.uint8) * 255

    cnts, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return fg, None

    main_cnt = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(main_cnt) < h * w * 0.04:
        return fg, None

    pts = main_cnt.reshape(-1, 2).astype(np.float32)
    # Use convex hull + minAreaRect for clean quadrilateral corner ordering [TL, TR, BR, BL]
    rect = cv2.minAreaRect(main_cnt)
    box = cv2.boxPoints(rect).astype(np.float32)

    # Refine 4 corners directly toward extreme silhouette diagonals for perspective-skewed 3/4 shots
    s = pts[:, 0] + pts[:, 1]
    d = pts[:, 0] - pts[:, 1]  # x - y: max at TR, min at BL
    tl_ext = pts[np.argmin(s)]
    br_ext = pts[np.argmax(s)]
    tr_ext = pts[np.argmax(d)]
    bl_ext = pts[np.argmin(d)]
    ext_quad = np.array([tl_ext, tr_ext, br_ext, bl_ext], dtype=np.float32)

    # Order minAreaRect box similarly [TL, TR, BR, BL]
    bs = box[:, 0] + box[:, 1]
    bd = box[:, 0] - box[:, 1]
    box_ordered = np.array([
        box[np.argmin(bs)],
        box[np.argmax(bd)],
        box[np.argmax(bs)],
        box[np.argmin(bd)],
    ], dtype=np.float32)

    # Blend 55% extreme quad + 45% minAreaRect to follow 3/4 perspective tilt while avoiding rounded corner clip
    quad = 0.55 * ext_quad + 0.45 * box_ordered
    # Shrink slightly inward so white anti-aliased edge never leaks into UV texture;
    # shrink less on straight-on shots, slightly more on 3/4 tilted shots
    tilt_ratio = float(abs(ext_quad[0, 1] - ext_quad[1, 1]) + abs(ext_quad[2, 1] - ext_quad[3, 1])) / max(1.0, float(h))
    shrink = 0.92 if tilt_ratio > 0.04 else 0.97
    center = quad.mean(axis=0, keepdims=True)
    quad = center + (quad - center) * shrink

    phone_quad = _detect_phone_quad_from_edges(image_bgr)
    if phone_quad is not None:
        edge_width = (np.linalg.norm(phone_quad[1] - phone_quad[0]) + np.linalg.norm(phone_quad[2] - phone_quad[3])) / 2.0
        edge_height = (np.linalg.norm(phone_quad[3] - phone_quad[0]) + np.linalg.norm(phone_quad[2] - phone_quad[1])) / 2.0
        mask_aspect = edge_height / max(1.0, edge_width)
        if not (1.45 <= mask_aspect <= 2.8) or cv2.contourArea(quad) > h * w * 0.85:
            phone_center = phone_quad.mean(axis=0, keepdims=True)
            quad = phone_center + (phone_quad - phone_center) * 0.97

    return fg, quad


def _extract_case_roi_and_stats(
    image_bgr: np.ndarray,
    case_mask: Optional[np.ndarray],
) -> Tuple[np.ndarray, Dict[str, Any]]:
    h, w = image_bgr.shape[:2]
    fg_mask, quad = _isolate_primary_case_quad(image_bgr, case_mask)

    if np.any(fg_mask > 0):
        ys, xs = np.where(fg_mask > 0)
        x1, x2 = int(xs.min()), int(xs.max())
        y1, y2 = int(ys.min()), int(ys.max())
        roi = image_bgr[y1:y2 + 1, x1:x2 + 1]
        roi_mask = fg_mask[y1:y2 + 1, x1:x2 + 1]
    else:
        roi = image_bgr
        roi_mask = np.full((h, w), 255, dtype=np.uint8)

    rh, rw = roi.shape[:2]
    # Sample lower 55% center of the backplate (avoiding camera bump & background)
    sub = roi[int(rh * 0.35):max(int(rh * 0.36), int(rh * 0.88)), int(rw * 0.18):max(int(rw * 0.19), int(rw * 0.82))]
    sub_mask = roi_mask[int(rh * 0.35):max(int(rh * 0.36), int(rh * 0.88)), int(rw * 0.18):max(int(rw * 0.19), int(rw * 0.82))]
    if sub.size == 0:
        sub = roi
        sub_mask = roi_mask

    valid_px = sub[sub_mask > 0]
    if len(valid_px) < 16:
        valid_px = sub.reshape(-1, 3)

    med_bgr = np.median(valid_px, axis=0)
    mean_rgb = [int(med_bgr[2]), int(med_bgr[1]), int(med_bgr[0])]
    hex_color = "#{:02x}{:02x}{:02x}".format(*mean_rgb)

    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    s_med = float(np.median(hsv[:, :, 1]))
    sat_p85 = float(np.percentile(hsv[:, :, 1], 85))
    v_med = float(np.median(hsv[:, :, 2]))
    h_med = float(np.median(hsv[:, :, 0]))

    gray = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 35, 110)
    edge_density = float(np.mean(edges > 0))
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    bright_ratio = float(np.mean(gray > 215))

    # Measure outer rim thickness ratio from full mask bounding box vs core
    aspect = float(rh) / max(1.0, float(rw))
    stats = {
        "rgb": mean_rgb,
        "hex": hex_color,
        "hue": h_med,
        "sat": s_med,
        "sat_p85": sat_p85,
        "val": v_med,
        "edge_density": edge_density,
        "texture_var": lap_var,
        "bright_highlight_ratio": bright_ratio,
        "aspect_ratio": aspect,
    }
    return roi, stats


def _detect_phone_quad_from_edges(image_bgr: np.ndarray) -> Optional[np.ndarray]:
    """Find a strong portrait phone outline when the segmentation mask includes the poster background."""
    h, w = image_bgr.shape[:2]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 30, 100)
    min_line_length = int(min(h, w) * 0.30)
    lines = cv2.HoughLinesP(
        edges,
        1,
        np.pi / 180.0,
        threshold=max(30, int(min(h, w) * 0.065)),
        minLineLength=min_line_length,
        maxLineGap=max(12, int(min(h, w) * 0.04)),
    )
    if lines is None:
        return None

    vertical: List[Tuple[float, float]] = []
    horizontal: List[Tuple[float, float]] = []
    for x1, y1, x2, y2 in lines.reshape(-1, 4):
        dx, dy = float(x2 - x1), float(y2 - y1)
        length = float(np.hypot(dx, dy))
        if abs(dx) <= max(16.0, abs(dy) * 0.08):
            vertical.append(((x1 + x2) / 2.0, length))
        elif abs(dy) <= max(16.0, abs(dx) * 0.08):
            horizontal.append(((y1 + y2) / 2.0, length))

    def cluster_positions(items: List[Tuple[float, float]], tolerance: float) -> List[Tuple[float, float]]:
        clusters: List[List[Tuple[float, float]]] = []
        for item in sorted(items):
            if not clusters or item[0] - clusters[-1][-1][0] > tolerance:
                clusters.append([item])
            else:
                clusters[-1].append(item)
        return [
            (
                float(np.average([pos for pos, _ in group], weights=[length for _, length in group])),
                max(length for _, length in group),
            )
            for group in clusters
        ]

    vertical = cluster_positions(vertical, max(6.0, w * 0.02))
    horizontal = cluster_positions(horizontal, max(6.0, h * 0.02))
    best_quad = None
    best_score = 0.0
    for left_index, (left_x, left_len) in enumerate(vertical):
        for right_x, right_len in vertical[left_index + 1:]:
            box_w = right_x - left_x
            if not (w * 0.20 <= box_w <= w * 0.85):
                continue
            for top_index, (top_y, top_len) in enumerate(horizontal):
                for bottom_y, bottom_len in horizontal[top_index + 1:]:
                    box_h = bottom_y - top_y
                    aspect = box_h / max(1.0, box_w)
                    area_ratio = box_w * box_h / float(h * w)
                    if not (1.45 <= aspect <= 2.8 and 0.12 <= area_ratio <= 0.85):
                        continue
                    line_score = min(left_len, right_len) / h + min(top_len, bottom_len) / w
                    aspect_score = max(0.0, 1.0 - abs(aspect - 2.0) / 0.7)
                    score = line_score + 0.4 * aspect_score
                    if score > best_score:
                        best_score = score
                        best_quad = np.array(
                            [[left_x, top_y], [right_x, top_y], [right_x, bottom_y], [left_x, bottom_y]],
                            dtype=np.float32,
                        )
    return best_quad


class AppearanceExtractionService:
    """
    Suy luận không cần huấn luyện lại (Zero-Retrain Inference):
      1. Phân loại nhóm Smart Template CAD (ClearTPU, ShockproofArmor, Leather, Silicone)
         từ ảnh chụp nhiều góc + đặc trưng viền/vật liệu.
      2. Tách riêng Appearance (màu sắc, độ nhám, độ trong suốt, vòng MagSafe, texture UV 512x1024)
         độc lập với Geometry để tái sử dụng hình học khi chỉ đổi màu/họa tiết.
    """

    def classify_template_group(
        self,
        views_with_masks: List[Dict[str, Any]],
        case_type_hint: Optional[str] = None,
        material_hint: Optional[str] = None,
    ) -> Dict[str, Any]:
        best_view = None
        for v in views_with_masks:
            if v.get("view_type") in ("Rear", "Angled"):
                best_view = v
                break
        if best_view is None and views_with_masks:
            best_view = views_with_masks[0]

        if best_view is None:
            grp = map_case_type_to_template_group(case_type_hint, material_hint)
            return {
                "template_group": grp,
                "confidence": 0.55,
                "reason": f"Phân loại theo metadata ({case_type_hint or material_hint or 'default'}).",
                "stats": {},
            }

        _, stats = _extract_case_roi_and_stats(best_view["image_bgr"], best_view.get("case_mask"))
        edge_d = stats["edge_density"]
        sat = stats["sat"]
        val = stats["val"]
        # Check colorfulness across full backplate (printed anime/graphic silicone cases have high max/p85 saturation)
        sat_p85 = float(stats.get("sat_p85", sat))
        bright = stats["bright_highlight_ratio"]
        tex_var = stats["texture_var"]

        # Visual inference scores per Smart Template Group
        scores = {
            "ClearTPU": 0.0,
            "ShockproofArmor": 0.0,
            "Leather": 0.0,
            "Silicone": 0.0,
        }

        if (bright > 0.18 and sat_p85 < 26) or (sat < 22 and val > 195 and sat_p85 < 25):
            scores["ClearTPU"] += 0.65
        if (val < 70 and edge_d > 0.035) or (edge_d > 0.11 and tex_var > 450.0 and sat_p85 < 45):
            scores["ShockproofArmor"] += 0.72
        if (10 <= stats["hue"] <= 30 and sat >= 45 and tex_var > 90) or (0.04 < edge_d <= 0.09 and tex_var > 120 and 70 <= val < 175):
            scores["Leather"] += 0.55
        if sat_p85 >= 35 or (edge_d <= 0.05 and tex_var <= 160 and val >= 50):
            scores["Silicone"] += 0.45

        # Fuse metadata prior if provided by Admin (stronger than generic smooth color, overridden by clear/rugged visual evidence)
        hint_grp = map_case_type_to_template_group(case_type_hint, material_hint) if (case_type_hint or material_hint) else None
        if hint_grp in scores:
            scores[hint_grp] += 0.50

        best_group = max(scores, key=lambda k: scores[k])
        total_s = max(1e-6, sum(scores.values()))
        conf = round(float(np.clip(scores[best_group] / total_s + 0.25, 0.35, 0.96)), 3)

        return {
            "template_group": best_group,
            "confidence": conf,
            "scores": {k: round(v, 3) for k, v in scores.items()},
            "reason": f"Zero-shot visual inference + template profile ({best_group}).",
            "stats": stats,
        }

    def extract_appearance_and_texture(
        self,
        views_with_masks: List[Dict[str, Any]],
        template_group: str,
        output_texture_path: str,
        color_hint: Optional[str] = None,
        material_hint: Optional[str] = None,
    ) -> Dict[str, Any]:
        prof = TEMPLATE_GROUP_PROFILES.get(template_group, TEMPLATE_GROUP_PROFILES["Silicone"])
        best_view = None
        for v in views_with_masks:
            if v.get("view_type") == "Rear":
                best_view = v
                break
        if best_view is None:
            for v in views_with_masks:
                if v.get("view_type") == "Angled":
                    best_view = v
                    break
        if best_view is None and views_with_masks:
            best_view = views_with_masks[0]

        os.makedirs(os.path.dirname(output_texture_path), exist_ok=True)
        tex_w, tex_h = 512, 1024

        if best_view is not None:
            img_bgr = best_view["image_bgr"]
            fg_mask, quad = _isolate_primary_case_quad(img_bgr, best_view.get("case_mask"))
            roi_bgr, stats = _extract_case_roi_and_stats(img_bgr, fg_mask)

            if quad is not None:
                # Perspective-rectify angled 3/4 product photo into straight-on 512x1024 UV backplate
                dst_quad = np.array(
                    [[0, 0], [tex_w - 1, 0], [tex_w - 1, tex_h - 1], [0, tex_h - 1]],
                    dtype=np.float32,
                )
                H_warp = cv2.getPerspectiveTransform(quad, dst_quad)
                warped_bgr = cv2.warpPerspective(img_bgr, H_warp, (tex_w, tex_h), flags=cv2.INTER_CUBIC)
                # Flip vertically if needed? OpenCV top=0..tex_h matches PIL top-to-bottom; UV v=1 is top in Three.js
                resized = cv2.cvtColor(warped_bgr, cv2.COLOR_BGR2RGB)
            else:
                roi_rgb = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2RGB)
                resized = cv2.resize(roi_rgb, (tex_w, tex_h), interpolation=cv2.INTER_CUBIC)

            camera_mask = best_view.get("camera_mask")
            rectified_camera_mask = None
            if camera_mask is not None and camera_mask.shape[:2] == img_bgr.shape[:2]:
                if quad is not None:
                    rectified_camera_mask = cv2.warpPerspective(
                        camera_mask,
                        H_warp,
                        (tex_w, tex_h),
                        flags=cv2.INTER_NEAREST,
                    )
                else:
                    rectified_camera_mask = cv2.resize(
                        camera_mask,
                        (tex_w, tex_h),
                        interpolation=cv2.INTER_NEAREST,
                    )

            resized_bgr = cv2.cvtColor(resized, cv2.COLOR_RGB2BGR)
            cam_det = _detect_camera_cutout_in_rectified(resized_bgr, rectified_camera_mask)

            # Keep the source artwork coordinates; target-specific case geometry supplies
            # the correct camera opening for whichever phone is being previewed.
            cam_inpaint_mask = np.zeros((tex_h, tex_w), dtype=np.uint8)
            if cam_det is not None:
                cx, cy, cw, ch = cam_det
                cv2.ellipse(
                    cam_inpaint_mask,
                    (int(cx), int(cy)),
                    (max(2, int(cw * 0.60)), max(2, int(ch * 0.60))),
                    0, 0, 360, 255, -1,
                )

            if template_group == "ClearTPU":
                blended = 0.35 * resized.astype(np.float32) + 0.65 * np.array([235, 240, 248], dtype=np.float32)
            elif np.any(cam_inpaint_mask > 0):
                resized_bgr2 = cv2.cvtColor(resized, cv2.COLOR_RGB2BGR)
                inpainted_bgr = cv2.inpaint(resized_bgr2, cam_inpaint_mask, 7, cv2.INPAINT_TELEA)
                blended = cv2.cvtColor(inpainted_bgr, cv2.COLOR_BGR2RGB).astype(np.float32)
            else:
                blended = resized.astype(np.float32)
            tex_img = Image.fromarray(np.clip(blended, 0, 255).astype(np.uint8), mode="RGB")
        else:
            stats = {"rgb": [68, 76, 92], "hex": "#444c5c", "edge_density": 0.02}
            tex_img = Image.new("RGB", (tex_w, tex_h), tuple(stats["rgb"]))

        # Overlay subtle group-authentic details if ClearTPU (MagSafe ring) or Leather (edge stitch)
        draw = ImageDraw.Draw(tex_img)
        if template_group == "ClearTPU":
            cx, cy = tex_w // 2, int(tex_h * 0.56)
            r_out = int(tex_w * 0.25)
            draw.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], outline=(255, 255, 255), width=14)
            draw.rounded_rectangle([cx - 8, cy + r_out + 12, cx + 8, cy + r_out + 64], radius=6, fill=(255, 255, 255))
        elif template_group == "Leather":
            draw.rounded_rectangle([18, 18, tex_w - 18, tex_h - 18], radius=48, outline=(215, 195, 165), width=3)

        tex_img.save(output_texture_path, format="PNG")

        appearance = {
            "template_group": template_group,
            "color_name": color_hint or stats.get("hex", "#444c5c"),
            "color_rgb": stats["rgb"],
            "color_hex": stats["hex"],
            "material": material_hint or prof["label"],
            "roughness": prof["roughness"],
            "metallic": prof["metallic"],
            "opacity": prof["opacity"],
            "alpha_mode": "BLEND" if prof["opacity"] < 0.99 else "OPAQUE",
            "texture_path": output_texture_path,
        }
        return appearance


def apply_appearance_and_export_glb(
    geometry_mesh_mm: trimesh.Trimesh,
    appearance: Dict[str, Any],
    output_glb_path: str,
) -> Dict[str, Any]:
    """
    Combine pure Geometry mesh (mm) + extracted Appearance (Texture PNG + PBR properties)
    into a ready-to-render GLB (meters, Y-up, +Z-back).
    """
    os.makedirs(os.path.dirname(output_glb_path), exist_ok=True)
    export_mesh = geometry_mesh_mm.copy()
    mm_extents = [round(float(x), 3) for x in export_mesh.extents]

    uv = None
    if hasattr(export_mesh.visual, "uv") and export_mesh.visual.uv is not None:
        uv = np.asarray(export_mesh.visual.uv, dtype=np.float64)
    else:
        verts = np.asarray(export_mesh.vertices)
        w = max(1e-6, float(mm_extents[0]))
        l = max(1e-6, float(mm_extents[1]))
        uv = np.column_stack([
            np.clip((verts[:, 0] + w / 2.0) / w, 0.0, 1.0),
            np.clip((verts[:, 1] + l / 2.0) / l, 0.0, 1.0),
        ])

    tex_path = appearance.get("texture_path")
    pil_tex = Image.open(tex_path).convert("RGBA") if (tex_path and os.path.isfile(tex_path)) else None
    opacity = float(appearance.get("opacity", 1.0))
    if pil_tex is not None and opacity < 0.99:
        alpha_val = int(np.clip(opacity * 255.0, 40, 245))
        r, g, b, _ = pil_tex.split()
        a = Image.new("L", pil_tex.size, alpha_val)
        pil_tex = Image.merge("RGBA", (r, g, b, a))

    mat = trimesh.visual.material.PBRMaterial(
        baseColorTexture=pil_tex,
        baseColorFactor=[255, 255, 255, int(opacity * 255)],
        roughnessFactor=float(appearance.get("roughness", 0.65)),
        metallicFactor=float(appearance.get("metallic", 0.05)),
        alphaMode="BLEND" if opacity < 0.99 else "OPAQUE",
    )
    export_mesh.visual = trimesh.visual.TextureVisuals(uv=uv, material=mat)
    export_mesh.apply_scale(0.001)  # mm -> meters for glTF/Three.js
    export_mesh.export(output_glb_path, file_type="glb")

    return {
        "glb_path": output_glb_path,
        "dimensions_mm": {
            "width_x": mm_extents[0],
            "length_y": mm_extents[1],
            "thickness_z": mm_extents[2],
        },
        "canonical_orientation": "Y-up,+Z-back",
        "vertex_count": int(len(geometry_mesh_mm.vertices)),
        "face_count": int(len(geometry_mesh_mm.faces)),
    }

