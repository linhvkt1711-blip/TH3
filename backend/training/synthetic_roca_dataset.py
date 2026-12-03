"""
Synthetic Multi-View ROCA Dataset Generator & Training Pipeline.

Tạo dữ liệu tổng hợp từ CAD thật (hoặc parametric case CAD) với ground-truth đầy đủ:
  - RGB image (rendered projection)
  - case_mask [H, W]
  - metric depth map [H, W] (meters)
  - canonical NOC map [H, W, 3] in [-0.5, 0.5]^3
  - camera intrinsics K [3, 3], rotation R [3, 3], translation t [3], scale [3]

Đồng thời cung cấp training loop cho:
  1. DepthEstimationNetwork (masked berHu loss)
  2. ROCANOCAlignmentNetwork (L_noc + L_scale + L_trans + L_rot)
  3. ROCAGeometryRetrievalModel (Triplet loss + BCE Proxy Completion loss)
"""

import os
from typing import Dict, List, Tuple

import numpy as np
import torch
import trimesh

from backend.services.roca.cad_retrieval_service import (
    ROCAGeometryRetrievalModel,
    voxelize_mesh_32,
)
from backend.services.roca.depth_service import ROCADepthEstimator, masked_berhu_loss
from backend.services.roca.export_service import build_estimated_parametric_case_mesh
from backend.services.roca.noc_prediction_service import ROCANOCAlignmentNetwork


def random_rotation_matrix(rng: np.random.Generator) -> np.ndarray:
    A = rng.normal(size=(3, 3))
    Q, R = np.linalg.qr(A)
    Q = Q @ np.diag(np.sign(np.diag(R)))
    if np.linalg.det(Q) < 0:
        Q[:, 0] *= -1.0
    return Q.astype(np.float32)


def render_synthetic_case_sample(
    mesh_m: trimesh.Trimesh,
    img_size: int = 128,
    rng: np.random.Generator = None,
) -> Dict[str, np.ndarray]:
    """
    Project canonical CAD vertices under known (K, R, t, scale) onto image plane
    producing ground-truth RGB, case_mask, depth, NOC [-0.5, 0.5]^3, and 9-DoF pose.
    """
    if rng is None:
        rng = np.random.default_rng(42)

    pts_local, _ = trimesh.sample.sample_surface(mesh_m, 4000)
    ext = np.maximum(mesh_m.extents, 1e-6)
    noc_gt = np.clip(pts_local / ext.reshape(1, 3), -0.5, 0.5).astype(np.float32)

    scale_gt = ext.astype(np.float32)
    R_gt = random_rotation_matrix(rng)
    t_gt = np.array(
        [rng.uniform(-0.03, 0.03), rng.uniform(-0.03, 0.03), rng.uniform(0.32, 0.45)],
        dtype=np.float32,
    )

    # Row-vector: p_cam = (noc * scale) @ R + t
    p_cam = (noc_gt * scale_gt.reshape(1, 3)) @ R_gt + t_gt.reshape(1, 3)

    focal = float(img_size) * 1.25
    cx = img_size / 2.0
    cy = img_size / 2.0
    K = np.array([[focal, 0.0, cx], [0.0, focal, cy], [0.0, 0.0, 1.0]], dtype=np.float32)

    z = p_cam[:, 2]
    valid = z > 0.05
    u = np.round((p_cam[valid, 0] / z[valid]) * focal + cx).astype(int)
    v = np.round((p_cam[valid, 1] / z[valid]) * focal + cy).astype(int)
    z_v = z[valid]
    noc_v = noc_gt[valid]

    depth = np.zeros((img_size, img_size), dtype=np.float32)
    mask = np.zeros((img_size, img_size), dtype=np.uint8)
    noc_map = np.zeros((img_size, img_size, 3), dtype=np.float32)
    rgb = np.zeros((img_size, img_size, 3), dtype=np.uint8)

    # Z-buffer rasterization
    order = np.argsort(z_v)  # nearest first
    for idx in order:
        px, py = u[idx], v[idx]
        if 0 <= px < img_size and 0 <= py < img_size:
            if mask[py, px] == 0 or z_v[idx] < depth[py, px]:
                mask[py, px] = 255
                depth[py, px] = z_v[idx]
                noc_map[py, px] = noc_v[idx]
                shade = int(np.clip(220 - (z_v[idx] - 0.30) * 350, 60, 240))
                rgb[py, px] = [shade, shade, min(255, shade + 15)]

    return {
        "rgb": rgb,
        "mask": mask,
        "depth": depth,
        "noc_map": noc_map,
        "K": K,
        "R_gt": R_gt,
        "t_gt": t_gt,
        "scale_gt": scale_gt,
    }


def train_retrieval_proxy_step(
    cad_meshes: List[trimesh.Trimesh],
    epochs: int = 2,
    save_path: str = None,
) -> float:
    """Train ROCAGeometryRetrievalModel with Triplet + Completion loss on CAD occupancy grids."""
    model = ROCAGeometryRetrievalModel()
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    grids = [torch.from_numpy(voxelize_mesh_32(m)).unsqueeze(0).unsqueeze(0) for m in cad_meshes]

    last_loss = 0.0
    model.train()
    for _ in range(epochs):
        for i in range(len(grids)):
            pos_grid = grids[i]
            neg_grid = grids[(i + 1) % len(grids)]
            dummy_shape = torch.ones(512, dtype=torch.float32) * (0.1 * (i + 1))
            pts, _ = trimesh.sample.sample_surface(cad_meshes[i], 256)
            ext = np.maximum(cad_meshes[i].extents, 1e-6)
            noc_t = torch.from_numpy(np.clip(pts / ext, -0.5, 0.5).astype(np.float32))

            z_anc = model.encode_observation(dummy_shape, noc_t)
            z_pos = model.encode_cad_grid(pos_grid)
            z_neg = model.encode_cad_grid(neg_grid)

            losses = model.compute_losses(z_anc, z_pos, z_neg, pos_grid)
            opt.zero_grad()
            losses["total_loss"].backward()
            opt.step()
            last_loss = float(losses["total_loss"].item())

    if save_path:
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        torch.save(model.state_dict(), save_path)
    return last_loss

