from typing import Any, Dict, List, Optional, Tuple
import torch


def _is_valid_pose(camera_R: torch.Tensor, camera_t: torch.Tensor) -> bool:
    if camera_R.shape != (3, 3) or camera_t.shape != (3,):
        return False
    if not (torch.isfinite(camera_R).all() and torch.isfinite(camera_t).all()):
        return False
    det = torch.det(camera_R)
    ortho_err = torch.norm(camera_R.T @ camera_R - torch.eye(3, device=camera_R.device, dtype=camera_R.dtype))
    return bool(abs(float(det) - 1.0) < 1e-2 and float(ortho_err) < 1e-2)


def merge_multiview_correspondences(view_results: List[Dict[str, Any]]) -> Dict[str, torch.Tensor]:
    """
    Merge multi-view dense correspondences into common world coordinates.
    Convention: world_point = camera_point @ camera_R + camera_t.
    Validates camera poses before fusion and raises ValueError if no valid views remain.
    """
    all_q = []
    all_p = []
    all_weights = []

    for idx, view in enumerate(view_results):
        q = view["q"]
        p_camera = view["p_camera"]
        weights = view["weights"]
        camera_R = view["camera_R"]
        camera_t = view["camera_t"]

        if not _is_valid_pose(camera_R, camera_t):
            raise ValueError(f"Unreliable or invalid camera pose at view index {idx}")

        if q.shape[0] == 0 or p_camera.shape != q.shape:
            continue

        # Convert to common world coordinates
        p_world = p_camera @ camera_R + camera_t

        all_q.append(q)
        all_p.append(p_world)
        all_weights.append(weights)

    if not all_q:
        raise ValueError("No valid correspondences across views to merge")

    return {
        "q": torch.cat(all_q, dim=0),
        "p": torch.cat(all_p, dim=0),
        "weights": torch.cat(all_weights, dim=0),
    }


def filter_correspondence_outliers(
    q: torch.Tensor,
    p: torch.Tensor,
    weights: torch.Tensor,
    scale: torch.Tensor,
    residual_sigma: float = 2.5,
    min_weight: float = 0.05,
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """
    Two-stage outlier rejection before final Weighted Procrustes refinement:
    1) Drop low-confidence / non-finite correspondences.
    2) Run initial weighted Procrustes and reject high-residual points via MAD.
    """
    from .weighted_procrustes import weighted_procrustes

    finite = torch.isfinite(q).all(dim=1) & torch.isfinite(p).all(dim=1) & torch.isfinite(weights)
    keep = finite & (weights >= min_weight)
    if int(keep.sum()) < 6:
        keep = finite
    q_k, p_k, w_k = q[keep], p[keep], weights[keep]
    if q_k.shape[0] < 6:
        return q_k, p_k, w_k

    init = weighted_procrustes(q_k, p_k, w_k, scale)
    residuals = torch.linalg.norm(init["aligned_points"] - p_k, dim=1)
    med = torch.median(residuals)
    mad = torch.median(torch.abs(residuals - med)).clamp(min=1e-5)
    inliers = residuals <= (med + residual_sigma * 1.4826 * mad)

    if int(inliers.sum()) >= 6:
        return q_k[inliers], p_k[inliers], w_k[inliers]
    return q_k, p_k, w_k

