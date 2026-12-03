import os
from typing import Any, Dict, Optional

import numpy as np
import trimesh


def load_and_normalize_mesh(input_path: str, unit_hint: str = "auto") -> trimesh.Trimesh:
    """
    Load GLB, GLTF, OBJ, STL (or mesh scene) and normalize to millimeters (mm),
    centered at (0,0,0) with canonical orientation Y-up (height), X-right (width), Z-depth.
    """
    loaded = trimesh.load(input_path, force="mesh")
    if isinstance(loaded, trimesh.Scene):
        meshes = [g for g in loaded.geometry.values() if isinstance(g, trimesh.Trimesh)]
        if not meshes:
            raise ValueError(f"No mesh geometry found in {input_path}")
        mesh = trimesh.util.concatenate(meshes)
    else:
        mesh = loaded

    if not isinstance(mesh, trimesh.Trimesh) or len(mesh.vertices) == 0:
        raise ValueError(f"Invalid empty mesh: {input_path}")

    mesh = mesh.copy()
    extents = mesh.extents
    max_ext = float(np.max(extents))

    # Auto-detect meters (< 1.0) vs centimeters (~10-30) vs millimeters (~100-200)
    if unit_hint == "m" or (unit_hint == "auto" and max_ext < 1.0):
        mesh.apply_scale(1000.0)
    elif unit_hint == "cm" or (unit_hint == "auto" and 1.0 <= max_ext < 30.0):
        mesh.apply_scale(10.0)

    # Align principal axes so height (largest) -> Y, width (2nd) -> X, thickness (smallest) -> Z
    extents = mesh.extents
    order = np.argsort(extents)  # [smallest(Z), mid(X), largest(Y)]
    if not (order[2] == 1 and order[1] == 0 and order[0] == 2):
        perm = np.zeros((4, 4), dtype=np.float64)
        perm[0, order[1]] = 1.0  # width -> X
        perm[1, order[2]] = 1.0  # height -> Y
        perm[2, order[0]] = 1.0  # depth -> Z
        perm[3, 3] = 1.0
        if np.linalg.det(perm[:3, :3]) < 0:
            perm[0, :] *= -1.0
        mesh.apply_transform(perm)

    # Center mesh at origin
    mesh.apply_translation(-mesh.bounding_box.centroid)
    return mesh


def build_estimated_parametric_case_mesh(
    phone_length_mm: float,
    phone_width_mm: float,
    phone_thickness_mm: float,
    case_thickness_mm: float = 1.2,
    camera_cutout: Optional[Dict[str, float]] = None,
) -> trimesh.Trimesh:
    """
    Dựng phần hình học bị che khuất (mặt trong ôm theo điện thoại chuẩn + mép ốp tham số)
    khi chưa có CAD hoàn chỉnh. Kết quả luôn được đánh dấu VerificationStatus='Estimated'.
    """
    outer_w = phone_width_mm + 2.0 * case_thickness_mm
    outer_l = phone_length_mm + 2.0 * case_thickness_mm
    outer_t = phone_thickness_mm + case_thickness_mm

    back_plate = trimesh.creation.box(extents=[outer_w, outer_l, case_thickness_mm])
    back_plate.apply_translation([0.0, 0.0, phone_thickness_mm / 2.0 + case_thickness_mm / 2.0])

    # Four perimeter walls around the phone body
    wall_left = trimesh.creation.box(extents=[case_thickness_mm, outer_l, outer_t])
    wall_left.apply_translation([-(phone_width_mm / 2.0 + case_thickness_mm / 2.0), 0.0, case_thickness_mm / 2.0])

    wall_right = trimesh.creation.box(extents=[case_thickness_mm, outer_l, outer_t])
    wall_right.apply_translation([(phone_width_mm / 2.0 + case_thickness_mm / 2.0), 0.0, case_thickness_mm / 2.0])

    wall_top = trimesh.creation.box(extents=[phone_width_mm, case_thickness_mm, outer_t])
    wall_top.apply_translation([0.0, (phone_length_mm / 2.0 + case_thickness_mm / 2.0), case_thickness_mm / 2.0])

    wall_bot = trimesh.creation.box(extents=[phone_width_mm, case_thickness_mm, outer_t])
    wall_bot.apply_translation([0.0, -(phone_length_mm / 2.0 + case_thickness_mm / 2.0), case_thickness_mm / 2.0])

    combined = trimesh.util.concatenate([back_plate, wall_left, wall_right, wall_top, wall_bot])
    return combined


def export_normalized_glb(mesh: trimesh.Trimesh, output_glb_path: str) -> Dict[str, Any]:
    os.makedirs(os.path.dirname(output_glb_path), exist_ok=True)
    # GLTF/Three.js standard unit is meters -> export copy in meters while returning mm metadata
    export_mesh = mesh.copy()
    mm_extents = [round(float(x), 3) for x in export_mesh.extents]
    export_mesh.apply_scale(0.001)
    export_mesh.export(output_glb_path, file_type="glb")
    return {
        "glb_path": output_glb_path,
        "dimensions_mm": {
            "width_x": mm_extents[0],
            "length_y": mm_extents[1],
            "thickness_z": mm_extents[2],
        },
        "canonical_orientation": "Y-up,+Z-back",
        "vertex_count": int(len(mesh.vertices)),
        "face_count": int(len(mesh.faces)),
    }

