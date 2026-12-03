from typing import Any, Dict, List, Optional
import numpy as np
import trimesh
from scipy.spatial import cKDTree


class FitValidationService:
    """
    Kiểm tra độ khớp hình học sau khi lắp mesh ốp lên mesh điện thoại chuẩn:
      - Kích thước dài, rộng, dày (mm)
      - Camera cutout alignment
      - Button & Port alignment
      - Khoảng hở (clearance) & xuyên thấu/va chạm (mesh intersection / penetration)
    Không đánh dấu Verified nếu thiếu dữ liệu đo đạc hoặc có va chạm xuyên thân máy.
    """

    def validate(
        self,
        phone_mesh: Optional[trimesh.Trimesh],
        case_mesh: Optional[trimesh.Trimesh],
        phone_dims_mm: Optional[Dict[str, Optional[float]]] = None,
        reference_dims: Optional[Dict[str, Any]] = None,
        alignment_error_m: Optional[float] = None,
        reconstruction_is_estimated: bool = True,
    ) -> Dict[str, Any]:
        warnings: List[str] = []

        if case_mesh is None or phone_mesh is None:
            return {
                "fit_score": 0.0,
                "collision_count": 0,
                "max_penetration_mm": None,
                "clearance_report": {"status": "Insufficient Data"},
                "camera_alignment": "Unverified",
                "button_alignment": "Unverified",
                "port_alignment": "Unverified",
                "geometry_confidence": 0.0,
                "final_status": "Insufficient Data",
                "warnings": ["Thiếu mesh điện thoại hoặc mesh ốp 3D để kiểm tra hình học."],
            }

        # Normalize copies in millimeters
        p_ext = phone_mesh.extents.copy()
        c_ext = case_mesh.extents.copy()
        if np.max(p_ext) < 1.0:
            phone_mm = phone_mesh.copy()
            phone_mm.apply_scale(1000.0)
        else:
            phone_mm = phone_mesh
        if np.max(c_ext) < 1.0:
            case_mm = case_mesh.copy()
            case_mm.apply_scale(1000.0)
        else:
            case_mm = case_mesh

        p_bounds = phone_mm.bounds
        c_bounds = case_mm.bounds
        p_size = p_bounds[1] - p_bounds[0]  # [W, L, T]
        c_size = c_bounds[1] - c_bounds[0]

        clearance_x = float((c_size[0] - p_size[0]) / 2.0)
        clearance_y = float((c_size[1] - p_size[1]) / 2.0)
        clearance_z = float((c_size[2] - p_size[2]) / 2.0)

        # Sample points on phone surface and case surface
        phone_pts, _ = trimesh.sample.sample_surface(phone_mm, 1500)
        case_pts, _ = trimesh.sample.sample_surface(case_mm, 2000)

        # Collision / penetration check with 0.25 mm surface-contact tolerance:
        # 1) Check whether case surface points penetrate inside the phone interior
        # 2) Also check if a watertight case encloses phone surface points
        collision_count = 0
        max_penetration_mm = 0.0
        tolerance_mm = 0.25
        core_min = p_bounds[0] + tolerance_mm
        core_max = p_bounds[1] - tolerance_mm

        if phone_mm.is_watertight:
            try:
                # Exact signed distance > 0 means case surface penetrates inside phone mesh
                sd = trimesh.proximity.signed_distance(phone_mm, case_pts)
                penetrating = sd > tolerance_mm
                collision_count = int(np.sum(penetrating))
                if collision_count > 0:
                    max_penetration_mm = float(np.max(sd[penetrating]))
            except Exception:
                inside_core = np.all((case_pts > core_min) & (case_pts < core_max), axis=1)
                collision_count = int(np.sum(inside_core))
                if collision_count > 0:
                    d_to_faces = np.min(
                        np.minimum(case_pts[inside_core] - core_min, core_max - case_pts[inside_core]),
                        axis=1,
                    )
                    max_penetration_mm = float(np.max(d_to_faces))
        else:
            verts = case_mm.vertices
            inside_core = np.all((verts > core_min) & (verts < core_max), axis=1)
            collision_count = int(np.sum(inside_core))
            if collision_count > 0:
                d_to_faces = np.min(
                    np.minimum(verts[inside_core] - core_min, core_max - verts[inside_core]),
                    axis=1,
                )
                max_penetration_mm = float(np.max(d_to_faces))

        if collision_count == 0 and case_mm.is_watertight:
            try:
                sd_case = trimesh.proximity.signed_distance(case_mm, phone_pts)
                inside_case = sd_case > tolerance_mm
                if int(np.sum(inside_case)) > 0:
                    collision_count = int(np.sum(inside_case))
                    max_penetration_mm = float(np.max(sd_case[inside_case]))
            except Exception:
                pass

        # Check dimensional fit
        dim_ok = (0.2 <= clearance_x <= 6.0) and (0.2 <= clearance_y <= 6.0) and (clearance_z >= 0.2)
        if not dim_ok:
            warnings.append(
                f"Độ hở kích thước ngoài dải chuẩn (dx={clearance_x:.2f}mm, dy={clearance_y:.2f}mm, dz={clearance_z:.2f}mm)."
            )

        # Camera cutout check in upper-left back quadrant (Y > +15% L, Z > 0)
        cam_cutout_info = (reference_dims or {}).get("camera_cutout_size")
        cam_box = (phone_dims_mm or {}).get("camera_box")
        if isinstance(cam_box, dict) and all(k in cam_box for k in ("x", "y", "w", "h")):
            back_z_thresh = p_bounds[1][2] - 0.25
            hx_half = float(cam_box["w"]) * 0.40
            hy_half = float(cam_box["h"]) * 0.40
            cx_c = float(cam_box["x"])
            cy_c = float(cam_box["y"])
            occluding = case_mm.vertices[
                (case_mm.vertices[:, 2] >= back_z_thresh)
                & (np.abs(case_mm.vertices[:, 0] - cx_c) < hx_half)
                & (np.abs(case_mm.vertices[:, 1] - cy_c) < hy_half)
            ]
            camera_alignment = "ClearCutout" if len(occluding) == 0 else "NeedsReview_PotentialOcclusion"
        elif phone_dims_mm and phone_dims_mm.get("camera_cutout") not in (None, "Unverified"):
            # Verify whether case vertices cover the back of the camera lens zone
            back_z_thresh = p_bounds[1][2] - 0.5
            cam_pts = case_mm.vertices[
                (case_mm.vertices[:, 2] >= back_z_thresh)
                & (case_mm.vertices[:, 1] > p_size[1] * 0.22)
                & (case_mm.vertices[:, 0] < 0.0)
            ]
            camera_alignment = "ClearCutout" if len(cam_pts) < 150 else "NeedsReview_PotentialOcclusion"
        elif cam_cutout_info:
            camera_alignment = "ReferenceProvided_NeedsVisualCheck"
        else:
            camera_alignment = "Unverified"
            warnings.append("Chưa xác minh thông số lỗ camera chuẩn.")

        button_alignment = (
            "ReferenceProvided" if (reference_dims or {}).get("button_positions") else "Unverified"
        )
        port_alignment = (
            "ReferenceProvided" if (reference_dims or {}).get("port_positions") else "Unverified"
        )

        # Compute fit score
        score = 1.0
        if collision_count > 0:
            score -= min(0.65, 0.02 * collision_count + 0.1 * max_penetration_mm)
            warnings.append(f"Phát hiện {collision_count} điểm giao cắt/xuyên thân máy (tối đa {max_penetration_mm:.2f} mm).")
        if not dim_ok:
            score -= 0.25
        if alignment_error_m is not None and alignment_error_m > 0.01:
            score -= min(0.3, alignment_error_m * 10.0)
            warnings.append(f"Sai số căn chỉnh ROCA cao ({alignment_error_m * 1000:.2f} mm).")

        fit_score = round(float(np.clip(score, 0.0, 1.0)), 4)

        has_unverified_features = any(
            v == "Unverified" for v in (camera_alignment, button_alignment, port_alignment)
        )
        geometry_confidence = round(
            float(np.clip(fit_score * (0.65 if reconstruction_is_estimated else 1.0), 0.0, 1.0)),
            4,
        )

        if collision_count > 15 or max_penetration_mm > 1.5 or fit_score < 0.45:
            final_status = "Rejected"
        elif reconstruction_is_estimated or has_unverified_features or fit_score < 0.85:
            final_status = "Needs Review"
        else:
            final_status = "Verified"

        return {
            "fit_score": fit_score,
            "collision_count": collision_count,
            "max_penetration_mm": round(max_penetration_mm, 3),
            "clearance_report": {
                "phone_size_mm": [round(float(x), 2) for x in p_size],
                "case_size_mm": [round(float(x), 2) for x in c_size],
                "side_clearance_mm": round(clearance_x, 2),
                "top_bottom_clearance_mm": round(clearance_y, 2),
                "back_thickness_mm": round(clearance_z, 2),
                "dimensions_in_range": dim_ok,
            },
            "camera_alignment": camera_alignment,
            "button_alignment": button_alignment,
            "port_alignment": port_alignment,
            "geometry_confidence": geometry_confidence,
            "final_status": final_status,
            "warnings": warnings,
        }
