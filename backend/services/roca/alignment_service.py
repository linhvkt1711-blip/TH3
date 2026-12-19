from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import torch

from .weighted_procrustes import irls_weighted_procrustes


def make_case_to_phone_transform(
    case_rotation: np.ndarray,
    case_translation: np.ndarray,
    phone_rotation: np.ndarray,
    phone_translation: np.ndarray,
) -> Dict[str, np.ndarray]:
    """
    Convert world-space case and phone transforms into phone-local coordinates.
    Row-vector convention: world = local @ R + t.
    """
    phone_rotation_inv = phone_rotation.T

    relative_rotation = case_rotation @ phone_rotation_inv
    relative_translation = (case_translation - phone_translation) @ phone_rotation_inv

    return {
        "rotation": relative_rotation,
        "translation": relative_translation,
    }


def transform_case_mesh(
    case_vertices: np.ndarray,
    rotation: np.ndarray,
    translation: np.ndarray,
    scale: np.ndarray,
) -> np.ndarray:
    """Apply scale, row-vector rotation, and translation to case mesh vertices."""
    scaled = case_vertices * scale.reshape(1, 3)
    transformed = scaled @ rotation + translation.reshape(1, 3)
    return transformed


def row_transform_to_threejs_matrix4(
    rotation: np.ndarray,
    translation: np.ndarray,
    scale: np.ndarray,
) -> List[float]:
    """
    Convert row-vector transform: v_out = (v * s) @ R + t
    into Three.js column-major Matrix4 (16 floats), where Three.js applies M * v_col.
    Since (v_row * s) @ R = R^T * diag(s) * v_col, the upper-left 3x3 is R^T * diag(s)
    and the translation column is t.
    """
    R_col = rotation.T @ np.diag(scale.reshape(3))
    M = np.eye(4, dtype=np.float64)
    M[:3, :3] = R_col
    M[:3, 3] = translation.reshape(3)
    # Three.js Matrix4.elements stores column-major order (transpose of row-major M)
    return M.T.reshape(16).tolist()


def build_alignment_payload(
    case_rotation: np.ndarray,
    case_translation: np.ndarray,
    case_scale: np.ndarray,
    phone_rotation: np.ndarray,
    phone_translation: np.ndarray,
) -> Dict[str, Any]:
    rel = make_case_to_phone_transform(
        case_rotation, case_translation, phone_rotation, phone_translation
    )
    threejs_mat = row_transform_to_threejs_matrix4(
        rel["rotation"], rel["translation"], case_scale
    )
    return {
        "relative_rotation": rel["rotation"].tolist(),
        "relative_translation": rel["translation"].tolist(),
        "scale": case_scale.reshape(3).tolist(),
        "threejs_matrix": threejs_mat,
    }


def build_case_phone_correspondences(
    case_bounds: Dict[str, Any],
    phone_bounds: Dict[str, Any],
    camera: Optional[Dict[str, float]] = None,
    back_offset: float = 0.0014,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Build dense non-coplanar 3D-3D structural correspondences (q_case, p_phone, weights)
    and anisotropic CAD scale vector s = [sx, sy, sz] between a canonical case mesh
    and the target phone body bounds (Y-up, +Z-back).
    """
    p_bw = float(max(1e-5, phone_bounds.get("bodyWidth", phone_bounds.get("width", 0.077))))
    c_bw = float(max(1e-5, case_bounds.get("bodyWidth", case_bounds.get("width", p_bw + 0.003))))
    p_bh = float(max(1e-5, phone_bounds.get("bodyHeight", phone_bounds.get("height", 0.160))))
    c_bh = float(max(1e-5, case_bounds.get("bodyHeight", case_bounds.get("height", p_bh + 0.003))))

    p_min_z = float(phone_bounds.get("bodyMinZ", -0.004))
    p_max_z = float(phone_bounds.get("bodyMaxZ", 0.004))
    c_min_z = float(case_bounds.get("bodyMinZ", p_min_z - 0.001))
    c_max_z = float(case_bounds.get("bodyMaxZ", p_max_z + back_offset))

    wall_allow_x = max(0.0022 if p_bw < 1.0 else 2.2, c_bw - p_bw)
    wall_cap = 0.0060 if p_bw < 1.0 else 6.0
    target_c_w = p_bw + min(wall_cap, wall_allow_x)
    wall_allow_y = max(0.0022 if p_bh < 1.0 else 2.2, c_bh - p_bh)
    target_c_h = p_bh + min(wall_cap, wall_allow_y)

    p_depth = max(0.005 if p_bw < 1.0 else 5.0, p_max_z - p_min_z)
    c_depth = max(0.005 if c_bw < 1.0 else 5.0, c_max_z - c_min_z)
    depth_pad = 0.0024 if p_bw < 1.0 else 2.4

    sx = target_c_w / c_bw
    sy = target_c_h / c_bh
    sz = max(0.92, (p_depth + depth_pad) / c_depth)
    scale = np.array([sx, sy, sz], dtype=np.float64)

    c_cx = float(case_bounds.get("bodyCenterX", case_bounds.get("centerX", 0.0)))
    c_cy = float(case_bounds.get("centerY", 0.0))
    p_cx = float(phone_bounds.get("bodyCenterX", phone_bounds.get("centerX", 0.0)))
    p_cy = float(phone_bounds.get("centerY", 0.0))

    target_back_z = p_max_z + back_offset
    c_z_mid = 0.5 * (c_min_z + c_max_z)
    p_z_mid = target_back_z - (c_max_z - c_z_mid) * sz
    p_z_front = target_back_z - (c_max_z - c_min_z) * sz

    c_hw = 0.5 * c_bw
    p_hw = 0.5 * target_c_w
    c_hh = 0.5 * c_bh
    p_hh = 0.5 * target_c_h

    pairs: List[Tuple[List[float], List[float], float]] = [
        # Backplane anchors (+Z)
        ([c_cx, c_cy - 0.12 * c_bh, c_max_z], [p_cx, p_cy - 0.12 * target_c_h, target_back_z], 0.92),
        ([c_cx - 0.30 * c_bw, c_cy - 0.25 * c_bh, c_max_z], [p_cx - 0.30 * target_c_w, p_cy - 0.25 * target_c_h, target_back_z], 0.90),
        ([c_cx + 0.30 * c_bw, c_cy - 0.25 * c_bh, c_max_z], [p_cx + 0.30 * target_c_w, p_cy - 0.25 * target_c_h, target_back_z], 0.90),
        ([c_cx + 0.28 * c_bw, c_cy + 0.25 * c_bh, c_max_z], [p_cx + 0.28 * target_c_w, p_cy + 0.25 * target_c_h, target_back_z], 0.88),
        # Lower-mid sidewall rails (-X / +X, unbiased by buttons/bumpers)
        ([c_cx - c_hw, c_cy - 0.20 * c_bh, c_z_mid], [p_cx - p_hw, p_cy - 0.20 * target_c_h, p_z_mid], 0.92),
        ([c_cx + c_hw, c_cy - 0.20 * c_bh, c_z_mid], [p_cx + p_hw, p_cy - 0.20 * target_c_h, p_z_mid], 0.92),
        ([c_cx - c_hw, c_cy - 0.34 * c_bh, c_min_z], [p_cx - p_hw, p_cy - 0.34 * target_c_h, p_z_front], 0.86),
        ([c_cx + c_hw, c_cy - 0.34 * c_bh, c_min_z], [p_cx + p_hw, p_cy - 0.34 * target_c_h, p_z_front], 0.86),
        # Top / bottom perimeter anchors (+Y / -Y)
        ([c_cx, c_cy + c_hh, c_z_mid], [p_cx, p_cy + p_hh, p_z_mid], 0.88),
        ([c_cx, c_cy - c_hh, c_z_mid], [p_cx, p_cy - p_hh, p_z_mid], 0.88),
        # Front lip corners for full-rank 3D Z spread
        ([c_cx - 0.32 * c_bw, c_cy + 0.36 * c_bh, c_min_z], [p_cx - 0.32 * target_c_w, p_cy + 0.36 * target_c_h, p_z_front], 0.84),
        ([c_cx + 0.32 * c_bw, c_cy - 0.38 * c_bh, c_min_z], [p_cx + 0.32 * target_c_w, p_cy - 0.38 * target_c_h, p_z_front], 0.84),
    ]

    if camera is not None:
        cam_x = float(camera.get("x", 0.0))
        cam_y = float(camera.get("y", 0.0))
        case_cam_x = float(case_bounds.get("camX", cam_x - p_cx + c_cx))
        case_cam_y = float(case_bounds.get("camY", cam_y - p_cy + c_cy))
        pairs.append(([case_cam_x, case_cam_y, c_max_z], [cam_x, cam_y, target_back_z], 0.96))

    q = np.array([item[0] for item in pairs], dtype=np.float64)
    p = np.array([item[1] for item in pairs], dtype=np.float64)
    w = np.array([item[2] for item in pairs], dtype=np.float64)
    return q, p, w, scale


def solve_case_to_phone_roca_mount(
    q_points: np.ndarray,
    p_points: np.ndarray,
    weights: np.ndarray,
    scale: np.ndarray,
    num_iters: int = 3,
) -> Dict[str, Any]:
    """
    Solve real 3D case-to-phone mounting alignment via ROCA IRLS Weighted Procrustes (SVD).
    Returns orthogonal R in SO(3), translation t, anisotropic scale s, and Three.js column-major Matrix4.
    """
    q_t = torch.from_numpy(np.asarray(q_points, dtype=np.float64))
    p_t = torch.from_numpy(np.asarray(p_points, dtype=np.float64))
    w_t = torch.from_numpy(np.asarray(weights, dtype=np.float64))
    s_t = torch.from_numpy(np.asarray(scale, dtype=np.float64).reshape(3))

    wp = irls_weighted_procrustes(q_t, p_t, w_t, s_t, num_iters=num_iters)
    R = wp["rotation"].cpu().numpy()
    t = wp["translation"].cpu().numpy()
    s = wp["scale"].cpu().numpy()
    threejs_mat = row_transform_to_threejs_matrix4(R, t, s)
    return {
        "algorithm": "ROCA_IRLS_WeightedProcrustes",
        "iterations": int(wp.get("iterations", num_iters)),
        "correspondence_count": int(q_t.shape[0]),
        "weighted_error": round(float(wp["weighted_error"].item()), 8),
        "rotation": R.tolist(),
        "translation": t.tolist(),
        "scale": s.tolist(),
        "threejs_matrix": threejs_mat,
    }


